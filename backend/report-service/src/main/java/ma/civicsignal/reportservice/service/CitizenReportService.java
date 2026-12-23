package ma.civicsignal.reportservice.service;

import static ma.civicsignal.reportservice.exception.ReportFailure.Reason.*;

import java.time.OffsetDateTime;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.function.Function;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.Detail;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.Photo;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.ReportPage;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.Summary;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.StatusChange;
import ma.civicsignal.reportservice.dto.SubmitReport;
import ma.civicsignal.reportservice.entity.Attachment;
import ma.civicsignal.reportservice.entity.Category;
import ma.civicsignal.reportservice.entity.Report;
import ma.civicsignal.reportservice.exception.ReportFailure;
import ma.civicsignal.reportservice.repository.AttachmentRepository;
import ma.civicsignal.reportservice.messaging.ReportOutbox;
import ma.civicsignal.reportservice.repository.CategoryRepository;
import ma.civicsignal.reportservice.repository.ReportRepository;
import ma.civicsignal.reportservice.storage.PhotoStorageException;
import ma.civicsignal.reportservice.storage.ReportPhotoStorage;
import ma.civicsignal.reportservice.storage.ReportPhotoStorage.PhotoDownload;
import ma.civicsignal.reportservice.storage.ReportPhotoStorage.StoredPhoto;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.multipart.MultipartFile;

@Service
public class CitizenReportService {
    private static final Logger LOG = LoggerFactory.getLogger(CitizenReportService.class);
    private static final Set<String> SORT_FIELDS = Set.of("createdAt", "updatedAt");
    public static final String MODE_MANUAL_APPROVAL = "MANUAL_APPROVAL";
    public static final String MODE_ACADEMIC_AUTO = "ACADEMIC_AUTO";
    public static final String ACADEMIC_CONSENT_BASIS = "ACADEMIC_TEST_PARTICIPANT_CONSENT";

    private final ReportRepository reports;
    private final CategoryRepository categories;
    private final AttachmentRepository attachments;
    private final ObjectProvider<ReportPhotoStorage> photoStorage;
    private final ReportOutbox outbox;
    private final WorkflowReportAccess workflowAccess;
    private final JdbcTemplate db;
    private final String externalProcessingMode;

    public CitizenReportService(ReportRepository reports, CategoryRepository categories,
                                AttachmentRepository attachments, ObjectProvider<ReportPhotoStorage> photoStorage,
                                ReportOutbox outbox, WorkflowReportAccess workflowAccess, JdbcTemplate db) {
        this(reports, categories, attachments, photoStorage, outbox, workflowAccess, db, MODE_MANUAL_APPROVAL);
    }

    @Autowired
    public CitizenReportService(ReportRepository reports, CategoryRepository categories,
                                AttachmentRepository attachments, ObjectProvider<ReportPhotoStorage> photoStorage,
                                ReportOutbox outbox, WorkflowReportAccess workflowAccess, JdbcTemplate db,
                                @Value("${AI_EXTERNAL_PROCESSING_MODE:MANUAL_APPROVAL}") String externalProcessingMode) {
        this.reports = reports;
        this.categories = categories;
        this.attachments = attachments;
        this.photoStorage = photoStorage;
        this.outbox = outbox;
        this.workflowAccess = workflowAccess;
        this.db = db;
        this.externalProcessingMode = normalizeMode(externalProcessingMode);
    }

    public static String normalizeMode(String raw) {
        if (raw != null && MODE_ACADEMIC_AUTO.equalsIgnoreCase(raw.trim())) {
            return MODE_ACADEMIC_AUTO;
        }
        return MODE_MANUAL_APPROVAL;
    }

    public Map<String, Object> aiProcessingPolicy() {
        boolean auto = MODE_ACADEMIC_AUTO.equals(externalProcessingMode);
        return Map.of(
                "mode", externalProcessingMode,
                "academicAutoEnabled", auto,
                "consentBasis", ACADEMIC_CONSENT_BASIS
        );
    }

    @Transactional
    public Detail submit(JwtAuthenticationToken citizen, SubmitReport request, List<MultipartFile> photos) {
        UUID ownerId = citizenId(citizen);
        var storage = requireStorage();
        Category category = null;
        if (request.categoryCode() != null) {
            category = categories.findById(request.categoryCode()).filter(Category::isActive)
                    .orElseThrow(() -> new ReportFailure(INVALID_CATEGORY));
        }
        boolean academicConsentGranted = MODE_ACADEMIC_AUTO.equals(externalProcessingMode)
                && Boolean.TRUE.equals(request.externalAiConsent());
        String consentBasis = academicConsentGranted ? ACADEMIC_CONSENT_BASIS : null;
        var report = reports.saveAndFlush(new Report(ownerId, request.description(), category,
                request.latitude().doubleValue(), request.longitude().doubleValue(),
                academicConsentGranted, consentBasis));
        UUID reportId = report.getId();

        var staged = storage.storeBatch(reportId, photos);
        cleanupAfterRollback(storage, reportId, staged);
        var saved = attachments.saveAllAndFlush(staged.stream().map(photo -> new Attachment(report, photo.objectKey(),
                photo.fileName(), photo.contentType(), photo.sizeBytes())).toList());
        outbox.recordCreated(report, saved);
        return citizenDetail(citizen, report, saved);
    }

    @Transactional(readOnly = true)
    public ReportPage list(JwtAuthenticationToken citizen, int page, int size, String sort, Report.Status status) {
        UUID ownerId = citizenId(citizen);
        var paging = pageRequest(page, size, sort);
        var result = status == null ? reports.findByOwnerId(ownerId, paging)
                : reports.findByOwnerIdAndStatus(ownerId, status, paging);
        return new ReportPage(result.getContent().stream().map(this::summary).toList(),
                result.getNumber(), result.getSize(), result.getTotalElements(), result.getTotalPages());
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Detail get(JwtAuthenticationToken caller, UUID reportId) {
        if (isCitizen(caller)) {
            var own = reports.findByIdAndOwnerId(reportId, citizenId(caller));
            if (own.isPresent()) {
                return citizenDetail(caller, own.get(), attachments.findByReportIdOrderByUploadedAtAscIdAsc(reportId));
            }
            if (!WorkflowReportAccess.isStaff(caller)) {
                throw new ReportFailure(REPORT_NOT_FOUND);
            }
        }
        var grant = workflowAccess.authorize(caller, reportId);
        var report = reports.findById(reportId)
                .orElseThrow(() -> new ReportFailure(REPORT_NOT_FOUND));
        return detail(report, attachments.findByReportIdOrderByUploadedAtAscIdAsc(reportId),
                attachment -> requireStorage().issueStaffDownload(grant, attachment.getObjectKey()));
    }

    private void cleanupAfterRollback(ReportPhotoStorage storage, UUID reportId, List<StoredPhoto> staged) {
        TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
            @Override
            public void afterCompletion(int status) {
                if (status == STATUS_ROLLED_BACK) {
                    try {
                        storage.discardBatch(reportId, staged);
                    } catch (PhotoStorageException failure) {
                        LOG.warn("Report {} rolled back and staged photos need reconciliation", reportId);
                    }
                } else if (status == STATUS_UNKNOWN) {
                    LOG.warn("Report {} commit outcome is unknown. Reconcile persisted attachments before object removal",
                            reportId);
                }
            }
        });
    }

    private Detail citizenDetail(JwtAuthenticationToken citizen, Report report, List<Attachment> pending) {
        return detail(report, pending,
                attachment -> requireStorage().issueCitizenDownload(citizen, report.getId(), attachment.getId()));
    }

    private Detail detail(Report report, List<Attachment> pending, Function<Attachment, PhotoDownload> sign) {
        var photos = pending.stream().map(attachment -> {
            var link = sign.apply(attachment);
            return new Photo(attachment.getId(), attachment.getFileName(), attachment.getContentType(),
                    attachment.getSizeBytes(), link.downloadUrl(), link.expiresAt());
        }).toList();
        var summary = summary(report);
        return new Detail(summary.id(), summary.userId(), summary.description(), summary.categoryCode(),
                summary.citizenCategoryCode(), summary.citizenCategoryProvenance(), summary.latitude(),
                summary.longitude(), summary.severity(), summary.priority(), summary.status(), summary.createdAt(),
                summary.updatedAt(), photos, db.query("""
                        SELECT old_status, new_status, changed_at, public_comment
                        FROM report.public_status_history WHERE report_id=? ORDER BY revision
                        """, (rs, row) -> new StatusChange(Report.Status.valueOf(rs.getString("old_status")),
                        Report.Status.valueOf(rs.getString("new_status")),
                        rs.getObject("changed_at", OffsetDateTime.class).toInstant(), rs.getString("public_comment")), report.getId()));
    }

    private Summary summary(Report report) {
        var category = report.getCategory();
        return new Summary(report.getId(), report.getOwnerId(), report.getDescription(),
                category == null ? null : category.getCode(), report.getCitizenCategoryCode(),
                report.getCitizenCategoryProvenance(),
                report.getLatitude(), report.getLongitude(),
                report.getSeverity(), report.getPriority(), report.getStatus(), report.getCreatedAt(), report.getUpdatedAt());
    }

    private ReportPhotoStorage requireStorage() {
        return photoStorage.getIfAvailable(() -> { throw new ReportFailure(STORAGE_UNAVAILABLE); });
    }

    private static UUID citizenId(JwtAuthenticationToken citizen) {
        if (!isCitizen(citizen)) {
            throw new ReportFailure(FORBIDDEN);
        }
        return UUID.fromString(citizen.getToken().getSubject());
    }

    private static boolean isCitizen(JwtAuthenticationToken caller) {
        return caller != null && caller.isAuthenticated() && caller.getAuthorities().stream()
                .anyMatch(authority -> "ROLE_CITIZEN".equals(authority.getAuthority()));
    }

    private static PageRequest pageRequest(int page, int size, String sort) {
        String[] fields = sort.split(",", -1);
        if (page < 0 || size < 1 || size > 100 || (long) page * size > Integer.MAX_VALUE
                || fields.length != 2 || !SORT_FIELDS.contains(fields[0])) {
            throw new ReportFailure(INVALID_QUERY);
        }
        var direction = Sort.Direction.fromOptionalString(fields[1])
                .orElseThrow(() -> new ReportFailure(INVALID_QUERY));
        return PageRequest.of(page, size, Sort.by(direction, fields[0]).and(Sort.by("id")));
    }
}

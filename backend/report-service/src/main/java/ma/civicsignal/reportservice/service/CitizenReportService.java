package ma.civicsignal.reportservice.service;

import static ma.civicsignal.reportservice.exception.ReportFailure.Reason.*;

import java.util.List;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.Detail;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.Photo;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.ReportPage;
import ma.civicsignal.reportservice.dto.CitizenReportResponses.Summary;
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
import ma.civicsignal.reportservice.storage.ReportPhotoStorage.StoredPhoto;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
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

    private final ReportRepository reports;
    private final CategoryRepository categories;
    private final AttachmentRepository attachments;
    private final ObjectProvider<ReportPhotoStorage> photoStorage;
    private final ReportOutbox outbox;

    public CitizenReportService(ReportRepository reports, CategoryRepository categories,
                                AttachmentRepository attachments, ObjectProvider<ReportPhotoStorage> photoStorage, ReportOutbox outbox) {
        this.reports = reports;
        this.categories = categories;
        this.attachments = attachments;
        this.photoStorage = photoStorage;
        this.outbox = outbox;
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
        var report = reports.saveAndFlush(new Report(ownerId, request.description(), category,
                request.latitude().doubleValue(), request.longitude().doubleValue()));
        UUID reportId = report.getId();

        var staged = storage.storeBatch(reportId, photos);
        cleanupAfterRollback(storage, reportId, staged);
        var saved = attachments.saveAllAndFlush(staged.stream().map(photo -> new Attachment(report, photo.objectKey(),
                photo.fileName(), photo.contentType(), photo.sizeBytes())).toList());
        outbox.recordCreated(report, saved);
        return detail(citizen, report, saved);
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

    @Transactional(readOnly = true)
    public Detail get(JwtAuthenticationToken citizen, UUID reportId) {
        var report = reports.findByIdAndOwnerId(reportId, citizenId(citizen))
                .orElseThrow(() -> new ReportFailure(REPORT_NOT_FOUND));
        return detail(citizen, report, attachments.findByReportIdOrderByUploadedAtAscIdAsc(reportId));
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

    private Detail detail(JwtAuthenticationToken citizen, Report report, List<Attachment> pending) {
        var photos = pending.stream().map(attachment -> {
            var link = requireStorage().issueCitizenDownload(citizen, report.getId(), attachment.getId());
            return new Photo(attachment.getId(), attachment.getFileName(), attachment.getContentType(),
                    attachment.getSizeBytes(), link.downloadUrl(), link.expiresAt());
        }).toList();
        var summary = summary(report);
        return new Detail(summary.id(), summary.userId(), summary.description(), summary.categoryCode(), summary.latitude(),
                summary.longitude(), summary.severity(), summary.priority(), summary.status(), summary.createdAt(),
                summary.updatedAt(), photos, List.of());
    }

    private Summary summary(Report report) {
        var category = report.getCategory();
        return new Summary(report.getId(), report.getOwnerId(), report.getDescription(),
                category == null ? null : category.getCode(), report.getLatitude(), report.getLongitude(),
                report.getSeverity(), report.getPriority(), report.getStatus(), report.getCreatedAt(), report.getUpdatedAt());
    }

    private ReportPhotoStorage requireStorage() {
        return photoStorage.getIfAvailable(() -> { throw new ReportFailure(STORAGE_UNAVAILABLE); });
    }

    private static UUID citizenId(JwtAuthenticationToken citizen) {
        if (citizen == null || !citizen.isAuthenticated() || citizen.getAuthorities().stream()
                .noneMatch(authority -> "ROLE_CITIZEN".equals(authority.getAuthority()))) {
            throw new ReportFailure(FORBIDDEN);
        }
        return UUID.fromString(citizen.getToken().getSubject());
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

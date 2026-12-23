package ma.civicsignal.workflowservice.service;

import static ma.civicsignal.workflowservice.dto.WorkflowDtos.*;
import static ma.civicsignal.workflowservice.service.WorkflowProblem.*;
import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.*;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

/**
 * Explicit operator-controlled external Gemini approval and content-hash verification.
 *
 * Security & workflow invariants:
 * - Only live MANAGER or ADMIN staff within department scope may inspect, approve, or trigger reassessment.
 * - Citizen consent alone is NEVER accepted; explicit confirmation of manual review of all photographs,
 *   the description, and absence of sensitive personal data is mandatory.
 * - Every approval is cryptographically bound to the exact reviewed photo SHA-256 list and normalized
 *   description SHA-256; any content modification invalidates prior approval.
 * - Reassessment outcomes NEVER overwrite citizen categories, original EfficientNet predictions,
 *   existing staff decisions, confirmed duplicate links, or resolved/rejected workflow history.
 */
@Service
public class WorkflowExternalAiService {
    public static final Set<String> ALLOWED_APPROVAL_BASES = Set.of(
            "MANUALLY_REVIEWED_NON_SENSITIVE",
            "SYNTHETIC_FIXTURE"
    );
    public static final String MODE_MANUAL_APPROVAL = "MANUAL_APPROVAL";
    public static final String MODE_ACADEMIC_AUTO = "ACADEMIC_AUTO";

    private final JdbcTemplate db;
    private final JsonMapper json;
    private final StaffDirectory directory;
    private final EligibilityReservations eligibility;
    private final WorkflowDuplicateService duplicates;
    private final String externalProcessingMode;

    public WorkflowExternalAiService(JdbcTemplate db, JsonMapper json, StaffDirectory directory,
                                     EligibilityReservations eligibility, WorkflowDuplicateService duplicates) {
        this(db, json, directory, eligibility, duplicates, MODE_MANUAL_APPROVAL);
    }

    @Autowired
    public WorkflowExternalAiService(JdbcTemplate db, JsonMapper json, StaffDirectory directory,
                                     EligibilityReservations eligibility, WorkflowDuplicateService duplicates,
                                     @Value("${AI_EXTERNAL_PROCESSING_MODE:MANUAL_APPROVAL}") String externalProcessingMode) {
        this.db = db;
        this.json = json;
        this.directory = directory;
        this.eligibility = eligibility;
        this.duplicates = duplicates;
        this.externalProcessingMode = normalizeMode(externalProcessingMode);
    }

    public static String normalizeMode(String raw) {
        if (raw != null && MODE_ACADEMIC_AUTO.equalsIgnoreCase(raw.trim())) {
            return MODE_ACADEMIC_AUTO;
        }
        return MODE_MANUAL_APPROVAL;
    }

    public String processingMode() {
        return externalProcessingMode;
    }

    private record Principal(Actor actor, UUID department) {
        boolean admin() { return actor.role() == Role.ADMIN; }
    }

    private record CaseContext(UUID caseId, UUID reportId, Status status, UUID assignmentDept) {}

    private record SnapshotRow(UUID reportId, UUID userId, List<String> imageKeys, double latitude, double longitude,
                               String description, String citizenCategoryCode, OffsetDateTime createdAt) {}

    private record ApprovalRow(UUID id, UUID caseId, UUID reportId, String approvalBasis, List<String> photoSha256s,
                               String descriptionSha256, UUID approvedBy, String approvedByRole, String approvalReason,
                               OffsetDateTime approvedAt, String status, UUID requestEventId,
                               OffsetDateTime requestedAt, OffsetDateTime completedAt, String lastOutcomeStatus) {}

    private record ContentHashes(List<String> photoSha256s, String descriptionSha256) {}

    public static String normalizeDescriptionForHash(String text) {
        if (text == null) return "";
        return text.replace("\r\n", "\n").replace("\r", "\n").trim();
    }

    public static String sha256Hex(String text) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] digest = md.digest(normalizeDescriptionForHash(text).getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder(digest.length * 2);
            for (byte b : digest) {
                sb.append(String.format("%02x", b));
            }
            return sb.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    private static List<String> normalizeHashes(List<String> raw) {
        if (raw == null) return List.of();
        List<String> clean = new ArrayList<>();
        for (String h : raw) {
            if (h == null) continue;
            String t = h.trim().toLowerCase(Locale.ROOT);
            if (t.length() == 64 && t.matches("[0-9a-f]{64}")) {
                clean.add(t);
            }
        }
        Collections.sort(clean);
        return List.copyOf(clean);
    }

    @Transactional
    public void recordReportSnapshot(UUID reportId, String reportCreatedBody) {
        if (reportCreatedBody == null || reportCreatedBody.isBlank()) return;
        JsonNode root;
        try {
            root = json.readTree(reportCreatedBody);
        } catch (RuntimeException ignored) {
            return;
        }
        if (!"ReportCreated".equals(root.path("eventType").asText())) return;
        var data = root.path("data");
        String userIdStr = data.path("userId").asText(null);
        String desc = data.path("description").asText(null);
        String createdAt = data.path("createdAt").asText(null);
        var keys = data.path("imageKeys");
        if (userIdStr == null || desc == null || createdAt == null || !keys.isArray() || keys.isEmpty()) return;
        String citizenCat = data.hasNonNull("citizenCategoryCode") ? data.get("citizenCategoryCode").asText() : null;
        db.update("""
                INSERT INTO workflow.report_event_snapshots (
                    report_id, user_id, image_keys, latitude, longitude, description, citizen_category_code, created_at
                ) VALUES (?, ?, CAST(? AS jsonb), ?, ?, ?, ?, ?::timestamptz)
                ON CONFLICT (report_id) DO NOTHING
                """,
                reportId, UUID.fromString(userIdStr), json.writeValueAsString(keys),
                data.path("latitude").asDouble(), data.path("longitude").asDouble(),
                desc, citizenCat, createdAt);
    }

    /**
     * Applies an authorized asynchronous Gemini reassessment AIAnalysisCompleted event without touching
     * workflow lifecycle transitions, staff validation/priority decisions, or resolved/rejected history.
     */
    @Transactional
    public boolean applyReassessmentCompleted(UUID eventId, UUID reportId, String rawBody) {
        JsonNode root = json.readTree(rawBody);
        var data = root.path("data");
        if (!data.path("reassessment").asBoolean(false)) {
            return false;
        }
        String approvalIdText = data.path("approvalId").asText(null);
        UUID approvalId = parseUuid(approvalIdText);
        if (approvalId == null) {
            return false;
        }

        // Idempotent deduplication by event_id
        if (db.update("""
                INSERT INTO workflow.processed_events (consumer, event_id) VALUES (?, ?)
                ON CONFLICT DO NOTHING
                """, WorkflowLifecycle.CONSUMER, eventId) == 0) {
            return true;
        }

        // Lock case row; never overwrite RESOLVED or REJECTED workflow history
        var cases = db.query("""
                SELECT id, status FROM workflow.workflow_cases WHERE report_id = ? FOR UPDATE
                """, (rs, n) -> Map.of("id", rs.getObject("id", UUID.class), "status", rs.getString("status")), reportId);
        if (cases.isEmpty()) {
            return true;
        }
        Status caseStatus = Status.valueOf((String) cases.getFirst().get("status"));
        if (caseStatus == Status.RESOLVED || caseStatus == Status.REJECTED) {
            return true;
        }

        // Verify approval belongs to this report
        var approvals = db.query("""
                SELECT id, status FROM workflow.external_ai_approvals WHERE id = ? AND report_id = ? FOR UPDATE
                """, (rs, n) -> Map.of("id", rs.getObject("id", UUID.class), "status", rs.getString("status")),
                approvalId, reportId);
        if (approvals.isEmpty()) {
            return true;
        }

        var sevAssessment = data.path("severityAssessment");
        String sevStatus = sevAssessment.hasNonNull("status") ? sevAssessment.get("status").asText() : "PROVIDER_ERROR";
        String nextApprovalStatus;
        if ("ASSESSED".equals(sevStatus) || "UNAVAILABLE".equals(sevStatus)) {
            nextApprovalStatus = "COMPLETED";
        } else if ("APPROVAL_INVALIDATED_CONTENT_CHANGED".equals(sevStatus)) {
            nextApprovalStatus = "INVALIDATED_CONTENT_CHANGED";
        } else {
            nextApprovalStatus = "FAILED";
        }

        // Preserve original EfficientNet prediction and citizen-selected category from initial analysis!
        String mergedBody = preserveOriginalClassificationAndCitizenCategory(reportId, root);

        // Only replace analysis_inbox view when we obtained a genuine assessment OR no prior ASSESSED analysis exists
        boolean hasPriorAssessed = hasAssessedAnalysis(reportId);
        if ("COMPLETED".equals(nextApprovalStatus) || !hasPriorAssessed) {
            db.update("""
                    INSERT INTO workflow.analysis_inbox(event_id, report_id, body) VALUES (?, ?, ?)
                    ON CONFLICT DO NOTHING
                    """, eventId, reportId, mergedBody);
        }

        // Update eligible duplicate candidates (WorkflowDuplicateService preserves CONFIRMED/DISMISSED links!)
        if (!"INVALIDATED_CONTENT_CHANGED".equals(nextApprovalStatus)) {
            duplicates.recordCandidatesFromAnalysis(reportId, mergedBody);
        }

        db.update("""
                UPDATE workflow.external_ai_approvals
                SET status = ?, last_outcome_status = ?, completed_at = now(), updated_at = now()
                WHERE id = ?
                """, nextApprovalStatus, trimTo(sevStatus, 64), approvalId);

        return true;
    }

    @Transactional(readOnly = true)
    public ExternalAiApprovalView getForCase(Jwt jwt, UUID caseId) {
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER);
        var ctx = loadCase(caseId, false);
        scope(actor, ctx);
        return buildView(ctx);
    }

    @Transactional
    public ExternalAiApprovalView approve(Jwt jwt, UUID caseId, ExternalAiApprovalInput input) {
        var actor = mutationPrincipal(jwt, Role.ADMIN, Role.MANAGER);
        if (input == null) {
            throw invalid("Approval payload is required");
        }
        if (!Boolean.TRUE.equals(input.confirmedAllPhotosReviewed())
                || !Boolean.TRUE.equals(input.confirmedDescriptionReviewed())
                || !Boolean.TRUE.equals(input.confirmedNoSensitiveData())) {
            throw invalid("Explicit staff confirmation of full photo review, description review, and absence of sensitive personal data is required");
        }
        String basis = input.approvalBasis() == null ? "" : input.approvalBasis().trim().toUpperCase(Locale.ROOT);
        if (!ALLOWED_APPROVAL_BASES.contains(basis)) {
            throw invalid("approvalBasis must be MANUALLY_REVIEWED_NON_SENSITIVE or SYNTHETIC_FIXTURE");
        }
        String reason = text(input.reason(), 500);

        var ctx = loadCase(caseId, true);
        scope(actor, ctx);
        if (ctx.status() == Status.RESOLVED || ctx.status() == Status.REJECTED) {
            throw conflict("External AI approval is not allowed on resolved or rejected cases");
        }

        var snapshot = loadSnapshot(ctx.reportId());
        if (snapshot == null) {
            throw conflict("Report content snapshot is unavailable for external AI approval");
        }
        var currentHashes = loadCurrentContentHashes(ctx.reportId(), snapshot);
        if (currentHashes == null || currentHashes.photoSha256s().isEmpty()) {
            throw conflict("Initial local analysis hashes are not available yet; wait for local EfficientNet analysis first");
        }

        // Verify caller-reviewed hashes if supplied (reject if content changed between UI render and submission!)
        if (input.reviewedPhotoSha256s() != null && !input.reviewedPhotoSha256s().isEmpty()) {
            var submittedPhotos = normalizeHashes(input.reviewedPhotoSha256s());
            if (!submittedPhotos.equals(currentHashes.photoSha256s())) {
                throw problem(HttpStatus.CONFLICT, "CONTENT_HASH_MISMATCH",
                        "Reviewed photograph hashes no longer match the current report content");
            }
        }
        if (input.reviewedDescriptionSha256() != null && !input.reviewedDescriptionSha256().isBlank()) {
            String submittedDesc = input.reviewedDescriptionSha256().trim().toLowerCase(Locale.ROOT);
            if (!submittedDesc.equals(currentHashes.descriptionSha256())) {
                throw problem(HttpStatus.CONFLICT, "CONTENT_HASH_MISMATCH",
                        "Reviewed description hash no longer matches the current report content");
            }
        }

        boolean requestNow = input.requestAnalysis() == null || Boolean.TRUE.equals(input.requestAnalysis());
        var latest = latestApproval(ctx.caseId());
        if (latest != null
                && latest.photoSha256s().equals(currentHashes.photoSha256s())
                && latest.descriptionSha256().equals(currentHashes.descriptionSha256())
                && ("REQUESTED".equals(latest.status()) || "COMPLETED".equals(latest.status()))) {
            // Idempotent return if identical reviewed content is already pending or completed
            return buildView(ctx);
        }

        UUID approvalId = UUID.randomUUID();
        UUID requestEventId = requestNow ? UUID.randomUUID() : null;
        String initialStatus = requestNow ? "REQUESTED" : "APPROVED";
        db.update("""
                INSERT INTO workflow.external_ai_approvals (
                    id, case_id, report_id, approval_basis, approved_photo_sha256s, approved_description_sha256,
                    approved_by, approved_by_role, approval_reason, status, request_event_id, requested_at
                ) VALUES (
                    ?, ?, ?, ?, CAST(? AS jsonb), ?,
                    ?, ?, ?, ?, ?, CASE WHEN ? THEN now() ELSE NULL END
                )
                """,
                approvalId, ctx.caseId(), ctx.reportId(), basis,
                json.writeValueAsString(currentHashes.photoSha256s()), currentHashes.descriptionSha256(),
                actor.actor().id(), actor.actor().role().name(), reason,
                initialStatus, requestEventId, requestNow);

        return buildView(ctx);
    }

    @Transactional
    public ExternalAiApprovalView requestReassessment(Jwt jwt, UUID caseId) {
        var actor = mutationPrincipal(jwt, Role.ADMIN, Role.MANAGER);
        var ctx = loadCase(caseId, true);
        scope(actor, ctx);
        if (ctx.status() == Status.RESOLVED || ctx.status() == Status.REJECTED) {
            throw conflict("External AI reassessment is not allowed on resolved or rejected cases");
        }
        var latest = latestApproval(ctx.caseId());
        if (latest == null) {
            throw conflict("Explicit staff approval is required before requesting external Gemini analysis");
        }
        var snapshot = loadSnapshot(ctx.reportId());
        var currentHashes = snapshot == null ? null : loadCurrentContentHashes(ctx.reportId(), snapshot);
        if (currentHashes == null
                || !latest.photoSha256s().equals(currentHashes.photoSha256s())
                || !latest.descriptionSha256().equals(currentHashes.descriptionSha256())) {
            db.update("""
                    UPDATE workflow.external_ai_approvals
                    SET status = 'INVALIDATED_CONTENT_CHANGED', last_outcome_status = 'APPROVAL_INVALIDATED_CONTENT_CHANGED',
                        updated_at = now()
                    WHERE id = ?
                    """, latest.id());
            throw problem(HttpStatus.CONFLICT, "APPROVAL_INVALIDATED_CONTENT_CHANGED",
                    "Report content changed after approval; a fresh staff review and approval are required");
        }
        if ("REQUESTED".equals(latest.status()) || "COMPLETED".equals(latest.status())) {
            return buildView(ctx);
        }
        if ("INVALIDATED_CONTENT_CHANGED".equals(latest.status())) {
            throw problem(HttpStatus.CONFLICT, "APPROVAL_INVALIDATED_CONTENT_CHANGED",
                    "Prior approval was invalidated due to content change; approve again after reviewing updated content");
        }
        db.update("""
                UPDATE workflow.external_ai_approvals
                SET status = 'REQUESTED', request_event_id = ?, requested_at = now(), updated_at = now()
                WHERE id = ?
                """, UUID.randomUUID(), latest.id());
        return buildView(ctx);
    }

    /**
     * Internal RS256 machine endpoint payload for AIAnalysisWorker: returns pending operator-approved
     * reassessment tasks alongside active content-hash-bound approvals for eligible duplicate candidates.
     */
    @Transactional(readOnly = true)
    public Map<String, Object> fetchPendingRequests(int limit) {
        int safeLimit = Math.max(1, Math.min(20, limit));
        var tasks = db.query("""
                SELECT a.id AS approval_id, a.case_id, a.report_id, a.approval_basis,
                       a.approved_photo_sha256s, a.approved_description_sha256, a.request_event_id,
                       s.user_id, s.image_keys, s.latitude, s.longitude, s.description,
                       s.citizen_category_code, s.created_at
                FROM workflow.external_ai_approvals a
                JOIN workflow.workflow_cases c ON c.id = a.case_id
                JOIN workflow.report_event_snapshots s ON s.report_id = a.report_id
                WHERE a.status = 'REQUESTED'
                  AND c.status NOT IN ('RESOLVED', 'REJECTED')
                ORDER BY a.requested_at ASC, a.id ASC
                LIMIT ?
                """, (rs, n) -> {
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("approvalId", rs.getObject("approval_id", UUID.class).toString());
            row.put("caseId", rs.getObject("case_id", UUID.class).toString());
            row.put("reportId", rs.getObject("report_id", UUID.class).toString());
            row.put("approvalBasis", rs.getString("approval_basis"));
            row.put("approvedPhotoSha256s", readStringList(rs.getString("approved_photo_sha256s")));
            row.put("approvedDescriptionSha256", rs.getString("approved_description_sha256").trim());
            UUID reqId = rs.getObject("request_event_id", UUID.class);
            row.put("requestEventId", reqId != null ? reqId.toString() : rs.getObject("approval_id", UUID.class).toString());
            row.put("userId", rs.getObject("user_id", UUID.class).toString());
            row.put("imageKeys", readStringList(rs.getString("image_keys")));
            row.put("latitude", rs.getDouble("latitude"));
            row.put("longitude", rs.getDouble("longitude"));
            row.put("description", rs.getString("description"));
            row.put("citizenCategoryCode", rs.getString("citizen_category_code"));
            row.put("createdAt", rs.getObject("created_at", OffsetDateTime.class).toInstant().toString());
            return row;
        }, safeLimit);

        // Active content-hash-bound approvals for candidate duplicate reports (distinct latest per report_id)
        Map<String, Object> approvedCandidates = new LinkedHashMap<>();
        db.query("""
                SELECT DISTINCT ON (report_id) report_id, approval_basis, approved_photo_sha256s, approved_description_sha256, status
                FROM workflow.external_ai_approvals
                ORDER BY report_id, approved_at DESC
                """, rs -> {
            String st = rs.getString("status");
            if ("APPROVED".equals(st) || "REQUESTED".equals(st) || "COMPLETED".equals(st)) {
                approvedCandidates.put(rs.getObject("report_id", UUID.class).toString(), Map.of(
                        "approvalBasis", rs.getString("approval_basis"),
                        "approvedPhotoSha256s", readStringList(rs.getString("approved_photo_sha256s")),
                        "approvedDescriptionSha256", rs.getString("approved_description_sha256").trim()
                ));
            }
        });

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("tasks", tasks);
        result.put("approvedCandidates", approvedCandidates);
        return result;
    }

    private ExternalAiApprovalView buildView(CaseContext ctx) {
        var snapshot = loadSnapshot(ctx.reportId());
        var hashes = snapshot == null ? null : loadCurrentContentHashes(ctx.reportId(), snapshot);
        var latest = latestApproval(ctx.caseId());
        boolean assessed = hasAssessedAnalysis(ctx.reportId());
        boolean caseMutable = ctx.status() != Status.RESOLVED && ctx.status() != Status.REJECTED;
        boolean hasHashes = hashes != null && !hashes.photoSha256s().isEmpty();

        boolean contentChanged = false;
        if (latest != null && hasHashes) {
            contentChanged = !latest.photoSha256s().equals(hashes.photoSha256s())
                    || !latest.descriptionSha256().equals(hashes.descriptionSha256());
        }

        if (MODE_ACADEMIC_AUTO.equals(externalProcessingMode)) {
            boolean hasCompleted = hasCompletedAnalysis(ctx.reportId());
            String displayState;
            if (!hasCompleted && (ctx.status() == Status.SUBMITTED || ctx.status() == Status.UNDER_ANALYSIS)) {
                displayState = "IN_PROGRESS";
            } else if (assessed) {
                displayState = "COMPLETED";
            } else {
                displayState = "PARTIAL";
            }
            return new ExternalAiApprovalView(
                    ctx.caseId(),
                    ctx.reportId(),
                    displayState,
                    false,
                    false,
                    hashes == null ? List.of() : hashes.photoSha256s(),
                    hashes == null ? null : hashes.descriptionSha256(),
                    latest == null ? null : latest.id(),
                    latest == null ? null : latest.approvalBasis(),
                    latest == null ? null : latest.approvedBy(),
                    latest == null ? null : latest.approvedByRole(),
                    latest == null ? null : latest.approvedAt(),
                    latest == null ? null : latest.approvalReason(),
                    latest == null ? null : latest.status(),
                    latest == null ? null : latest.requestedAt(),
                    latest == null ? null : latest.completedAt(),
                    latest == null ? null : latest.lastOutcomeStatus(),
                    MODE_ACADEMIC_AUTO
            );
        }

        String displayState;
        if (latest != null) {
            if (contentChanged || "INVALIDATED_CONTENT_CHANGED".equals(latest.status())) {
                displayState = "INVALIDATED_CONTENT_CHANGED";
            } else if ("REQUESTED".equals(latest.status())) {
                displayState = "PENDING_ANALYSIS";
            } else if ("COMPLETED".equals(latest.status())) {
                displayState = "COMPLETED";
            } else if ("FAILED".equals(latest.status())) {
                displayState = "UNAVAILABLE";
            } else {
                displayState = "APPROVED_READY";
            }
        } else if (assessed) {
            displayState = "COMPLETED";
        } else {
            displayState = "AWAITING_APPROVAL";
        }

        boolean canApprove = caseMutable && hasHashes
                && !"PENDING_ANALYSIS".equals(displayState)
                && !"COMPLETED".equals(displayState);
        boolean canRequestReassessment = caseMutable && hasHashes && latest != null && !contentChanged
                && ("APPROVED".equals(latest.status()) || "FAILED".equals(latest.status()));

        return new ExternalAiApprovalView(
                ctx.caseId(),
                ctx.reportId(),
                displayState,
                canApprove,
                canRequestReassessment,
                hashes == null ? List.of() : hashes.photoSha256s(),
                hashes == null ? null : hashes.descriptionSha256(),
                latest == null ? null : latest.id(),
                latest == null ? null : latest.approvalBasis(),
                latest == null ? null : latest.approvedBy(),
                latest == null ? null : latest.approvedByRole(),
                latest == null ? null : latest.approvedAt(),
                latest == null ? null : latest.approvalReason(),
                latest == null ? null : latest.status(),
                latest == null ? null : latest.requestedAt(),
                latest == null ? null : latest.completedAt(),
                latest == null ? null : latest.lastOutcomeStatus(),
                MODE_MANUAL_APPROVAL
        );
    }

    private String preserveOriginalClassificationAndCitizenCategory(UUID reportId, JsonNode incomingRoot) {
        var originals = db.queryForList("""
                SELECT body FROM workflow.analysis_inbox
                WHERE report_id = ? AND body::jsonb->>'eventType' = 'AIAnalysisCompleted'
                ORDER BY received_at ASC, event_id ASC LIMIT 1
                """, String.class, reportId);
        if (originals.isEmpty()) {
            return json.writeValueAsString(incomingRoot);
        }
        try {
            var origData = json.readTree(originals.getFirst()).path("data");
            ObjectNode copyRoot = (ObjectNode) incomingRoot.deepCopy();
            ObjectNode copyData = (ObjectNode) copyRoot.path("data");
            if (origData.hasNonNull("predictedCategory")) {
                copyData.set("predictedCategory", origData.get("predictedCategory").deepCopy());
            }
            if (origData.has("citizenCategoryCode") && !origData.get("citizenCategoryCode").isNull()) {
                copyData.set("citizenCategoryCode", origData.get("citizenCategoryCode").deepCopy());
            }
            if (origData.hasNonNull("categoryDisagreement")) {
                copyData.set("categoryDisagreement", origData.get("categoryDisagreement").deepCopy());
            }
            return json.writeValueAsString(copyRoot);
        } catch (RuntimeException ignored) {
            return json.writeValueAsString(incomingRoot);
        }
    }

    private boolean hasCompletedAnalysis(UUID reportId) {
        Integer count = db.queryForObject("""
                SELECT COUNT(*) FROM workflow.analysis_inbox
                WHERE report_id = ? AND body::jsonb->>'eventType' = 'AIAnalysisCompleted'
                """, Integer.class, reportId);
        return count != null && count > 0;
    }

    private boolean hasAssessedAnalysis(UUID reportId) {
        var rows = db.queryForList("""
                SELECT body FROM workflow.analysis_inbox
                WHERE report_id = ? AND body::jsonb->>'eventType' = 'AIAnalysisCompleted'
                ORDER BY received_at DESC, event_id DESC LIMIT 1
                """, String.class, reportId);
        if (rows.isEmpty()) return false;
        try {
            var sa = json.readTree(rows.getFirst()).path("data").path("severityAssessment");
            return "ASSESSED".equals(sa.path("status").asText(""));
        } catch (RuntimeException ignored) {
            return false;
        }
    }

    private ContentHashes loadCurrentContentHashes(UUID reportId, SnapshotRow snapshot) {
        String currentDescHash = sha256Hex(snapshot.description());
        var rows = db.queryForList("""
                SELECT body FROM workflow.analysis_inbox
                WHERE report_id = ? AND body::jsonb->>'eventType' = 'AIAnalysisCompleted'
                ORDER BY received_at DESC, event_id DESC LIMIT 5
                """, String.class, reportId);
        for (String body : rows) {
            try {
                var hashesNode = json.readTree(body).path("data").path("contentHashes");
                var photosNode = hashesNode.path("photoSha256s");
                if (photosNode.isArray() && !photosNode.isEmpty()) {
                    List<String> raw = new ArrayList<>();
                    for (var item : photosNode) {
                        if (item.isTextual()) raw.add(item.asText());
                    }
                    var clean = normalizeHashes(raw);
                    if (!clean.isEmpty()) {
                        return new ContentHashes(clean, currentDescHash);
                    }
                }
            } catch (RuntimeException ignored) {
                // ignore malformed legacy row
            }
        }
        return null;
    }

    private SnapshotRow loadSnapshot(UUID reportId) {
        var rows = db.query("""
                SELECT report_id, user_id, image_keys, latitude, longitude, description, citizen_category_code, created_at
                FROM workflow.report_event_snapshots WHERE report_id = ?
                """, (rs, n) -> new SnapshotRow(
                rs.getObject("report_id", UUID.class),
                rs.getObject("user_id", UUID.class),
                readStringList(rs.getString("image_keys")),
                rs.getDouble("latitude"),
                rs.getDouble("longitude"),
                rs.getString("description"),
                rs.getString("citizen_category_code"),
                rs.getObject("created_at", OffsetDateTime.class)), reportId);
        return rows.isEmpty() ? null : rows.getFirst();
    }

    private ApprovalRow latestApproval(UUID caseId) {
        var rows = db.query("""
                SELECT id, case_id, report_id, approval_basis, approved_photo_sha256s, approved_description_sha256,
                       approved_by, approved_by_role, approval_reason, approved_at, status, request_event_id,
                       requested_at, completed_at, last_outcome_status
                FROM workflow.external_ai_approvals
                WHERE case_id = ?
                ORDER BY approved_at DESC, id DESC
                LIMIT 1
                """, (rs, n) -> new ApprovalRow(
                rs.getObject("id", UUID.class),
                rs.getObject("case_id", UUID.class),
                rs.getObject("report_id", UUID.class),
                rs.getString("approval_basis"),
                normalizeHashes(readStringList(rs.getString("approved_photo_sha256s"))),
                rs.getString("approved_description_sha256").trim().toLowerCase(Locale.ROOT),
                rs.getObject("approved_by", UUID.class),
                rs.getString("approved_by_role"),
                rs.getString("approval_reason"),
                rs.getObject("approved_at", OffsetDateTime.class),
                rs.getString("status"),
                rs.getObject("request_event_id", UUID.class),
                rs.getObject("requested_at", OffsetDateTime.class),
                rs.getObject("completed_at", OffsetDateTime.class),
                rs.getString("last_outcome_status")), caseId);
        return rows.isEmpty() ? null : rows.getFirst();
    }

    private CaseContext loadCase(UUID caseId, boolean lock) {
        String sql = """
                SELECT c.id, c.report_id, c.status, a.department_id
                FROM workflow.workflow_cases c
                LEFT JOIN workflow.assignments a ON a.case_id = c.id AND a.ended_at IS NULL
                WHERE c.id = ?
                """ + (lock ? " FOR UPDATE OF c" : "");
        var rows = db.query(sql, (rs, n) -> new CaseContext(
                rs.getObject("id", UUID.class),
                rs.getObject("report_id", UUID.class),
                Status.valueOf(rs.getString("status")),
                rs.getObject("department_id", UUID.class)), caseId);
        if (rows.isEmpty()) throw missing();
        return rows.getFirst();
    }

    private Principal principal(Jwt jwt, Role... allowed) {
        if (jwt == null) throw denied();
        var id = UUID.fromString(jwt.getSubject());
        var staff = directory.lookup(id);
        if (staff == null || !staff.enabled()) throw denied();
        var roles = jwt.getClaimAsStringList("roles");
        if (roles == null) throw denied();
        for (Role role : allowed) {
            if (roles.contains(role.name()) && staff.roles().contains(role.name())) {
                if (role != Role.ADMIN && !eligibility.activeDepartment(staff.departmentId())) throw denied();
                return new Principal(new Actor(role, id), staff.departmentId());
            }
        }
        throw denied();
    }

    private Principal mutationPrincipal(Jwt jwt, Role... allowed) {
        eligibility.lock();
        var actor = principal(jwt, allowed);
        eligibility.assertStaffAvailable(actor.actor().id());
        return actor;
    }

    private void scope(Principal actor, CaseContext ctx) {
        if (actor.admin()) return;
        if (ctx.assignmentDept() != null && !ctx.assignmentDept().equals(actor.department())) throw denied();
        if (ctx.assignmentDept() == null
                && (ctx.status() == Status.ASSIGNED || ctx.status() == Status.IN_PROGRESS || ctx.status() == Status.RESOLVED)) {
            throw denied();
        }
    }

    private List<String> readStringList(String jsonText) {
        if (jsonText == null || jsonText.isBlank()) return List.of();
        try {
            var node = json.readTree(jsonText);
            if (!node.isArray()) return List.of();
            List<String> out = new ArrayList<>();
            for (var el : node) {
                if (el.isTextual()) out.add(el.asText());
            }
            return List.copyOf(out);
        } catch (RuntimeException ignored) {
            return List.of();
        }
    }

    private static UUID parseUuid(String value) {
        if (value == null || value.isBlank()) return null;
        try {
            return UUID.fromString(value.trim());
        } catch (IllegalArgumentException ignored) {
            return null;
        }
    }

    private static String text(String raw, int max) {
        if (raw == null) return null;
        String t = raw.trim();
        if (t.isEmpty()) return null;
        if (t.length() > max) throw invalid("Value exceeds max length " + max);
        return t;
    }

    private static String trimTo(String raw, int max) {
        if (raw == null) return null;
        String t = raw.trim();
        return t.length() <= max ? t : t.substring(0, max);
    }
}

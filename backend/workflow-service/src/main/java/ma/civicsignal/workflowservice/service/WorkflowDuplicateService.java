package ma.civicsignal.workflowservice.service;

import static ma.civicsignal.workflowservice.dto.WorkflowDtos.*;
import static ma.civicsignal.workflowservice.service.WorkflowProblem.*;
import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.*;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * Persistence, authorized municipal review, non-destructive canonical linking, cycle prevention,
 * and audit logging for Issue #22 duplicate report candidates.
 */
@Service
public class WorkflowDuplicateService {
    private static final Set<String> VALID_ASSESSMENTS = Set.of(
            "LIKELY_DUPLICATE", "POSSIBLE_DUPLICATE", "DIFFERENT_INCIDENT", "INSUFFICIENT_EVIDENCE");

    private final JdbcTemplate db;
    private final JsonMapper json;
    private final StaffDirectory directory;
    private final EligibilityReservations eligibility;

    public WorkflowDuplicateService(JdbcTemplate db, JsonMapper json, StaffDirectory directory,
                                    EligibilityReservations eligibility) {
        this.db = db;
        this.json = json;
        this.directory = directory;
        this.eligibility = eligibility;
    }

    private record Principal(Actor actor, UUID department) {
        boolean admin() { return actor.role() == Role.ADMIN; }
    }

    private record CandidateRow(UUID id, UUID sourceReportId, UUID candidateReportId, String reviewStatus,
                                UUID canonicalReportId, UUID reviewedBy, OffsetDateTime reviewedAt, String reviewReason) {}

    /**
     * Persists duplicate candidates from an accepted AIAnalysisCompleted envelope.
     * Never creates self-links, never duplicates unordered pairs {A, B}, and never overwrites
     * an already-reviewed (CONFIRMED_DUPLICATE / DISMISSED) staff decision.
     */
    @Transactional
    public void recordCandidatesFromAnalysis(UUID reportId, String analysisBody) {
        if (analysisBody == null || analysisBody.isBlank()) return;
        JsonNode root;
        try {
            root = json.readTree(analysisBody);
        } catch (RuntimeException ignored) {
            return;
        }
        if (!"AIAnalysisCompleted".equals(root.path("eventType").asText())) return;
        var data = root.path("data");
        String defaultModelVersion = data.hasNonNull("modelVersion") ? data.get("modelVersion").asText() : null;
        String occurredAt = root.hasNonNull("occurredAt") ? root.get("occurredAt").asText() : Instant.now().toString();

        var rich = data.path("duplicateCandidates");
        if (rich.isArray() && !rich.isEmpty()) {
            for (var item : rich) {
                UUID candidateId = parseUuid(item.path("candidateReportId").asText(null));
                if (candidateId == null || candidateId.equals(reportId)) continue;
                double distance = Math.max(0.0, item.path("distanceMeters").asDouble(0.0));
                long timeDiff = Math.max(0L, item.path("timeDifferenceSeconds").asLong(0L));
                boolean exactMatch = item.path("exactImageMatch").asBoolean(false);
                int matchedCount = Math.max(0, item.path("matchedHashCount").asInt(0));
                String assessment = normalizeAssessment(item.path("geminiAssessment").asText(null));
                String geminiStatus = trimTo(item.path("geminiStatus").asText(null), 48);
                String modelVersion = trimTo(item.path("modelVersion").asText(defaultModelVersion), 128);
                String detectedAt = item.hasNonNull("detectedAt") ? item.get("detectedAt").asText() : occurredAt;

                upsertCandidate(
                        reportId, candidateId, distance, timeDiff,
                        toJsonOrNull(item.get("categoryComparison")),
                        exactMatch, matchedCount,
                        toJsonOrNull(item.get("exactImageEvidence")),
                        assessment, geminiStatus,
                        toJsonOrNull(item.get("geminiComparison")),
                        modelVersion, detectedAt);
            }
            return;
        }

        // Fallback for legacy similarReports payloads
        var similar = data.path("similarReports");
        if (similar.isArray()) {
            for (var item : similar) {
                UUID candidateId = parseUuid(item.path("reportId").asText(null));
                if (candidateId == null || candidateId.equals(reportId)) continue;
                double distance = Math.max(0.0, item.path("distanceMeters").asDouble(0.0));
                boolean exactMatch = item.path("imageSimilarity").asDouble(0.0) >= 0.9999;
                upsertCandidate(
                        reportId, candidateId, distance, 0L,
                        null, exactMatch, exactMatch ? 1 : 0, null,
                        null, "LEGACY_SIMILARITY", null, defaultModelVersion, occurredAt);
            }
        }
    }

    private void upsertCandidate(UUID sourceReportId, UUID candidateReportId, double distanceMeters,
                                 long timeDiffSeconds, String categoryComparisonJson, boolean exactImageMatch,
                                 int matchedHashCount, String exactImageEvidenceJson, String geminiAssessment,
                                 String geminiStatus, String geminiEvidenceJson, String modelVersion, String detectedAt) {
        db.update("""
                INSERT INTO workflow.duplicate_candidates (
                    id, source_report_id, candidate_report_id, distance_meters, time_difference_seconds,
                    category_comparison, exact_image_match, matched_hash_count, exact_image_evidence,
                    gemini_assessment, gemini_status, gemini_evidence, model_version, detected_at
                ) VALUES (
                    ?, ?, ?, ?, ?,
                    CAST(? AS jsonb), ?, ?, CAST(? AS jsonb),
                    ?, ?, CAST(? AS jsonb), ?, ?::timestamptz
                )
                ON CONFLICT (pair_report_a, pair_report_b) DO UPDATE SET
                    distance_meters = EXCLUDED.distance_meters,
                    time_difference_seconds = EXCLUDED.time_difference_seconds,
                    category_comparison = COALESCE(EXCLUDED.category_comparison, workflow.duplicate_candidates.category_comparison),
                    exact_image_match = EXCLUDED.exact_image_match,
                    matched_hash_count = EXCLUDED.matched_hash_count,
                    exact_image_evidence = COALESCE(EXCLUDED.exact_image_evidence, workflow.duplicate_candidates.exact_image_evidence),
                    gemini_assessment = COALESCE(EXCLUDED.gemini_assessment, workflow.duplicate_candidates.gemini_assessment),
                    gemini_status = COALESCE(EXCLUDED.gemini_status, workflow.duplicate_candidates.gemini_status),
                    gemini_evidence = COALESCE(EXCLUDED.gemini_evidence, workflow.duplicate_candidates.gemini_evidence),
                    model_version = COALESCE(EXCLUDED.model_version, workflow.duplicate_candidates.model_version),
                    detected_at = EXCLUDED.detected_at
                WHERE workflow.duplicate_candidates.review_status = 'PENDING_REVIEW'
                """,
                UUID.randomUUID(), sourceReportId, candidateReportId, distanceMeters, timeDiffSeconds,
                categoryComparisonJson, exactImageMatch, matchedHashCount, exactImageEvidenceJson,
                geminiAssessment, geminiStatus, geminiEvidenceJson, modelVersion, detectedAt);
    }

    @Transactional(readOnly = true)
    public CaseDuplicatesResponse listForCase(Jwt jwt, UUID caseId) {
        var actor = principal(jwt, Role.ADMIN, Role.MANAGER);
        var rows = db.query("""
                SELECT c.id, c.report_id, c.status, a.department_id
                FROM workflow.workflow_cases c
                LEFT JOIN workflow.assignments a ON a.case_id = c.id AND a.ended_at IS NULL
                WHERE c.id = ?
                """, (rs, n) -> Map.of(
                "id", rs.getObject("id", UUID.class),
                "reportId", rs.getObject("report_id", UUID.class),
                "status", rs.getString("status"),
                "dept", rs.getObject("department_id", UUID.class) == null ? "" : rs.getObject("department_id", UUID.class).toString()
        ), caseId);
        if (rows.isEmpty()) throw missing();
        var row = rows.getFirst();
        UUID reportId = (UUID) row.get("reportId");
        String deptStr = (String) row.get("dept");
        if (!actor.admin() && !deptStr.isEmpty() && !deptStr.equals(String.valueOf(actor.department()))) {
            throw denied();
        }

        var canonicalLink = db.query("""
                SELECT merged_report_id, canonical_report_id, duplicate_candidate_id, linked_by, linked_at, reason
                FROM workflow.duplicate_links WHERE merged_report_id = ?
                """, (rs, n) -> new DuplicateLinkView(
                rs.getObject("merged_report_id", UUID.class),
                rs.getObject("canonical_report_id", UUID.class),
                rs.getObject("duplicate_candidate_id", UUID.class),
                rs.getObject("linked_by", UUID.class),
                rs.getObject("linked_at", OffsetDateTime.class),
                rs.getString("reason")
        ), reportId).stream().findFirst().orElse(null);

        var candidates = db.query("""
                SELECT * FROM workflow.duplicate_candidates
                WHERE source_report_id = ? OR candidate_report_id = ?
                ORDER BY CASE review_status WHEN 'PENDING_REVIEW' THEN 0 WHEN 'CONFIRMED_DUPLICATE' THEN 1 ELSE 2 END,
                         exact_image_match DESC, distance_meters ASC, detected_at DESC, id ASC
                """, (rs, n) -> mapCandidate(rs, reportId), reportId, reportId);

        return new CaseDuplicatesResponse(caseId, reportId, canonicalLink, candidates);
    }

    @Transactional
    public DuplicateResult merge(Jwt jwt, UUID duplicateId, DuplicateDecision input) {
        var actor = mutationPrincipal(jwt, Role.ADMIN, Role.MANAGER);
        String reason = text(input == null ? null : input.reason(), 1000);
        var candidate = lockCandidate(duplicateId);

        // Default canonical report to candidateReportId (the earlier existing report) unless explicitly chosen.
        UUID canonical = (input != null && input.canonicalReportId() != null)
                ? input.canonicalReportId()
                : candidate.candidateReportId();
        if (!canonical.equals(candidate.sourceReportId()) && !canonical.equals(candidate.candidateReportId())) {
            throw invalid("canonicalReportId must be one of the two reports in this duplicate pair");
        }
        UUID merged = canonical.equals(candidate.sourceReportId())
                ? candidate.candidateReportId()
                : candidate.sourceReportId();

        // Idempotent repeat or conflicting decision check
        if ("CONFIRMED_DUPLICATE".equals(candidate.reviewStatus())) {
            if (Objects.equals(candidate.canonicalReportId(), canonical)) {
                return new DuplicateResult(candidate.id(), "MERGED", candidate.canonicalReportId(), merged,
                        candidate.reviewStatus(), candidate.reviewedBy(), candidate.reviewedAt(), candidate.reviewReason());
            }
            throw conflict("DUPLICATE_ALREADY_REVIEWED", "Duplicate candidate was already confirmed with a different canonical report");
        }
        if ("DISMISSED".equals(candidate.reviewStatus())) {
            throw conflict("DUPLICATE_ALREADY_REVIEWED", "Duplicate candidate has already been dismissed");
        }

        // Deterministically lock both cases (sorted by UUID) to prevent deadlocks & concurrent races.
        List<UUID> sortedReports = canonical.compareTo(merged) < 0 ? List.of(canonical, merged) : List.of(merged, canonical);
        var cases = db.query("""
                SELECT c.id, c.report_id, a.department_id
                FROM workflow.workflow_cases c
                LEFT JOIN workflow.assignments a ON a.case_id = c.id AND a.ended_at IS NULL
                WHERE c.report_id IN (?, ?)
                ORDER BY c.report_id
                FOR UPDATE OF c
                """, (rs, n) -> Map.of(
                "caseId", rs.getObject("id", UUID.class),
                "reportId", rs.getObject("report_id", UUID.class),
                "dept", rs.getObject("department_id", UUID.class) == null ? "" : rs.getObject("department_id", UUID.class).toString()
        ), sortedReports.get(0), sortedReports.get(1));

        UUID canonicalCaseId = null;
        for (var c : cases) {
            String deptStr = (String) c.get("dept");
            if (!actor.admin() && !deptStr.isEmpty() && !deptStr.equals(String.valueOf(actor.department()))) {
                throw denied();
            }
            if (canonical.equals(c.get("reportId"))) {
                canonicalCaseId = (UUID) c.get("caseId");
            }
        }

        // Lock existing links and strictly prevent circular / conflicting canonical chains!
        db.query("""
                SELECT merged_report_id, canonical_report_id FROM workflow.duplicate_links
                WHERE merged_report_id IN (?, ?) OR canonical_report_id IN (?, ?)
                ORDER BY merged_report_id
                FOR UPDATE
                """, (rs, n) -> rs.getObject(1, UUID.class), canonical, merged, canonical, merged);

        var existingMergedLink = db.queryForList(
                "SELECT canonical_report_id FROM workflow.duplicate_links WHERE merged_report_id = ?",
                UUID.class, merged);
        if (!existingMergedLink.isEmpty() && !existingMergedLink.getFirst().equals(canonical)) {
            throw conflict("DUPLICATE_LINK_CONFLICT", "Report is already linked to a different canonical report");
        }

        Integer childrenOfMerged = db.queryForObject(
                "SELECT count(*) FROM workflow.duplicate_links WHERE canonical_report_id = ?",
                Integer.class, merged);
        if (childrenOfMerged != null && childrenOfMerged > 0) {
            throw conflict("DUPLICATE_CHAIN_CONFLICT", "Report is already a canonical report for other merged duplicates");
        }

        // Walk upward from canonical to block direct or transitive cycles
        UUID cursor = canonical;
        Set<UUID> visited = new HashSet<>();
        visited.add(merged);
        for (int hop = 0; hop < 16; hop++) {
            var parent = db.queryForList(
                    "SELECT canonical_report_id FROM workflow.duplicate_links WHERE merged_report_id = ?",
                    UUID.class, cursor);
            if (parent.isEmpty()) break;
            UUID next = parent.getFirst();
            if (visited.contains(next)) {
                throw conflict("DUPLICATE_CYCLE_CONFLICT", "Merging these reports would create a circular duplicate relationship");
            }
            visited.add(next);
            throw conflict("DUPLICATE_CHAIN_CONFLICT", "Selected canonical report is itself already merged into another canonical report");
        }

        OffsetDateTime now = OffsetDateTime.now(java.time.ZoneOffset.UTC);
        db.update("""
                INSERT INTO workflow.duplicate_links (merged_report_id, canonical_report_id, duplicate_candidate_id, linked_by, linked_at, reason)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (merged_report_id) DO NOTHING
                """, merged, canonical, candidate.id(), actor.actor().id(), now, reason);

        db.update("""
                UPDATE workflow.duplicate_candidates
                SET review_status = 'CONFIRMED_DUPLICATE',
                    canonical_report_id = ?,
                    reviewed_by = ?,
                    reviewed_at = ?,
                    review_reason = ?
                WHERE id = ?
                """, canonical, actor.actor().id(), now, reason, candidate.id());

        db.update("""
                INSERT INTO workflow.duplicate_review_audit
                    (id, duplicate_candidate_id, decision, canonical_report_id, merged_report_id, reviewer_id, reason, reviewed_at)
                VALUES (?, ?, 'CONFIRMED_DUPLICATE', ?, ?, ?, ?, ?)
                """, UUID.randomUUID(), candidate.id(), canonical, merged, actor.actor().id(), reason, now);

        // Emit v1 DuplicatesMerged event via workflow.event_outbox when canonical case exists
        if (canonicalCaseId != null) {
            long revision = db.queryForObject("""
                    UPDATE workflow.workflow_cases
                    SET workflow_revision = workflow_revision + 1, updated_at = now()
                    WHERE id = ? RETURNING workflow_revision
                    """, Long.class, canonicalCaseId);
            UUID eventId = UUID.randomUUID();
            Map<String, Object> data = new LinkedHashMap<>();
            data.put("canonicalReportId", canonical.toString());
            data.put("mergedReportIds", List.of(merged.toString()));
            data.put("workflowRevision", revision);
            var envelope = Map.of(
                    "eventId", eventId.toString(),
                    "eventType", "DuplicatesMerged",
                    "schemaVersion", 1,
                    "occurredAt", Instant.now().toString(),
                    "producer", "workflow-service",
                    "correlationId", canonical.toString(),
                    "data", data);
            db.update("""
                    INSERT INTO workflow.event_outbox(event_id, case_id, revision, routing_key, body)
                    VALUES (?, ?, ?, 'workflow.duplicates.merged', ?)
                    """, eventId, canonicalCaseId, revision, json.writeValueAsString(envelope));
        }

        return new DuplicateResult(candidate.id(), "MERGED", canonical, merged,
                "CONFIRMED_DUPLICATE", actor.actor().id(), now, reason);
    }

    @Transactional
    public DuplicateResult dismiss(Jwt jwt, UUID duplicateId, DuplicateDecision input) {
        var actor = mutationPrincipal(jwt, Role.ADMIN, Role.MANAGER);
        String reason = text(input == null ? null : input.reason(), 1000);
        var candidate = lockCandidate(duplicateId);

        if ("DISMISSED".equals(candidate.reviewStatus())) {
            return new DuplicateResult(candidate.id(), "DISMISSED", null, null,
                    candidate.reviewStatus(), candidate.reviewedBy(), candidate.reviewedAt(), candidate.reviewReason());
        }
        if ("CONFIRMED_DUPLICATE".equals(candidate.reviewStatus())) {
            throw conflict("DUPLICATE_ALREADY_REVIEWED", "Cannot dismiss a duplicate candidate that has already been confirmed");
        }

        OffsetDateTime now = OffsetDateTime.now(java.time.ZoneOffset.UTC);
        db.update("""
                UPDATE workflow.duplicate_candidates
                SET review_status = 'DISMISSED',
                    canonical_report_id = NULL,
                    reviewed_by = ?,
                    reviewed_at = ?,
                    review_reason = ?
                WHERE id = ?
                """, actor.actor().id(), now, reason, candidate.id());

        db.update("""
                INSERT INTO workflow.duplicate_review_audit
                    (id, duplicate_candidate_id, decision, canonical_report_id, merged_report_id, reviewer_id, reason, reviewed_at)
                VALUES (?, ?, 'DISMISSED', NULL, NULL, ?, ?, ?)
                """, UUID.randomUUID(), candidate.id(), actor.actor().id(), reason, now);

        return new DuplicateResult(candidate.id(), "DISMISSED", null, null,
                "DISMISSED", actor.actor().id(), now, reason);
    }

    private DuplicateCandidateView mapCandidate(ResultSet rs, UUID viewedReportId) throws SQLException {
        UUID id = rs.getObject("id", UUID.class);
        UUID sourceId = rs.getObject("source_report_id", UUID.class);
        UUID candidateId = rs.getObject("candidate_report_id", UUID.class);
        UUID otherId = viewedReportId.equals(sourceId) ? candidateId : sourceId;
        var audit = db.query("""
                SELECT id, decision, canonical_report_id, merged_report_id, reviewer_id, reason, reviewed_at
                FROM workflow.duplicate_review_audit
                WHERE duplicate_candidate_id = ?
                ORDER BY reviewed_at ASC, id ASC
                """, (ars, n) -> new DuplicateAuditEntry(
                ars.getObject("id", UUID.class),
                ars.getString("decision"),
                ars.getObject("canonical_report_id", UUID.class),
                ars.getObject("merged_report_id", UUID.class),
                ars.getObject("reviewer_id", UUID.class),
                ars.getString("reason"),
                ars.getObject("reviewed_at", OffsetDateTime.class)
        ), id);
        return new DuplicateCandidateView(
                id,
                sourceId,
                candidateId,
                otherId,
                rs.getDouble("distance_meters"),
                rs.getLong("time_difference_seconds"),
                readJson(rs.getString("category_comparison")),
                rs.getBoolean("exact_image_match"),
                rs.getInt("matched_hash_count"),
                readJson(rs.getString("exact_image_evidence")),
                rs.getString("gemini_assessment"),
                rs.getString("gemini_status"),
                readJson(rs.getString("gemini_evidence")),
                rs.getString("model_version"),
                rs.getObject("detected_at", OffsetDateTime.class),
                rs.getString("review_status"),
                rs.getObject("canonical_report_id", UUID.class),
                rs.getObject("reviewed_by", UUID.class),
                rs.getObject("reviewed_at", OffsetDateTime.class),
                rs.getString("review_reason"),
                audit);
    }

    private CandidateRow lockCandidate(UUID id) {
        var found = db.query("""
                SELECT id, source_report_id, candidate_report_id, review_status,
                       canonical_report_id, reviewed_by, reviewed_at, review_reason
                FROM workflow.duplicate_candidates WHERE id = ? FOR UPDATE
                """, (rs, n) -> new CandidateRow(
                rs.getObject("id", UUID.class),
                rs.getObject("source_report_id", UUID.class),
                rs.getObject("candidate_report_id", UUID.class),
                rs.getString("review_status"),
                rs.getObject("canonical_report_id", UUID.class),
                rs.getObject("reviewed_by", UUID.class),
                rs.getObject("reviewed_at", OffsetDateTime.class),
                rs.getString("review_reason")
        ), id);
        if (found.isEmpty()) throw missing();
        return found.getFirst();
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

    private JsonNode readJson(String raw) {
        if (raw == null || raw.isBlank()) return null;
        return json.readTree(raw);
    }

    private String toJsonOrNull(JsonNode node) {
        if (node == null || node.isNull() || node.isMissingNode()) return null;
        return json.writeValueAsString(node);
    }

    private static UUID parseUuid(String raw) {
        if (raw == null || raw.isBlank()) return null;
        try {
            return UUID.fromString(raw.strip());
        } catch (IllegalArgumentException ignored) {
            return null;
        }
    }

    private static String normalizeAssessment(String raw) {
        if (raw == null || raw.isBlank()) return null;
        String upper = raw.strip().toUpperCase();
        return VALID_ASSESSMENTS.contains(upper) ? upper : null;
    }

    private static String trimTo(String raw, int max) {
        if (raw == null || raw.isBlank()) return null;
        String s = raw.strip();
        return s.length() <= max ? s : s.substring(0, max);
    }

    private static String text(String value, int max) {
        if (value == null || value.isBlank()) return null;
        String trimmed = value.strip();
        if (trimmed.codePointCount(0, trimmed.length()) > max) throw invalid("Reason exceeds allowed length");
        return trimmed;
    }

    private static org.springframework.web.server.ResponseStatusException conflict(String code, String detail) {
        return problem(HttpStatus.CONFLICT, code, detail);
    }
}

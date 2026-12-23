package ma.civicsignal.workflowservice.dto;

import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.workflowservice.service.WorkflowStateMachine.Status;
import tools.jackson.databind.JsonNode;

public final class WorkflowDtos {
    public record EligibleAgent(UUID id, String firstName, String lastName) {}
    private WorkflowDtos() {}
    public enum Decision { APPROVE, CORRECT, REJECT }
    public enum Severity { LOW, MEDIUM, HIGH, CRITICAL }
    public enum Priority { P1, P2, P3, P4 }
    public record Validation(Decision decision, String categoryCode, Severity severity, Priority priority, String reason) {}
    public record AssignmentInput(UUID departmentId, UUID agentId, LocalDate dueDate) {}
    public record StatusChange(Status status, String comment) {}
    public record CommentInput(String message) {}
    public record DepartmentWrite(String name, String description, Boolean active) {}
    public record PriorityRule(String categoryCode, Severity severity, Priority basePriority) {}
    public record Analysis(JsonNode predictedCategory, JsonNode predictedSeverity, JsonNode similarReports,
                           String modelVersion, String analysisDate, String citizenCategoryCode,
                           JsonNode categoryDisagreement, JsonNode severityAssessment, JsonNode costEstimate,
                           Boolean requiresManualReview, JsonNode manualReviewReasons,
                           String externalProcessingMode) {
        public Analysis(JsonNode predictedCategory, JsonNode predictedSeverity, JsonNode similarReports,
                        String modelVersion, String analysisDate) {
            this(predictedCategory, predictedSeverity, similarReports, modelVersion, analysisDate,
                    null, null, null, null, null, null, null);
        }
        public Analysis(JsonNode predictedCategory, JsonNode predictedSeverity, JsonNode similarReports,
                        String modelVersion, String analysisDate, String citizenCategoryCode,
                        JsonNode categoryDisagreement, JsonNode severityAssessment, JsonNode costEstimate,
                        Boolean requiresManualReview, JsonNode manualReviewReasons) {
            this(predictedCategory, predictedSeverity, similarReports, modelVersion, analysisDate,
                    citizenCategoryCode, categoryDisagreement, severityAssessment, costEstimate,
                    requiresManualReview, manualReviewReasons, null);
        }
    }
    public record Case(UUID id, UUID reportId, String categoryCode, Severity severity, Priority priority,
                       Status status, Analysis analysis, UUID validatedBy, OffsetDateTime validatedAt) {}
    public record Assignment(UUID id, UUID caseId, UUID reportId, UUID departmentId, UUID agentId,
                             UUID assignedBy, OffsetDateTime assignedAt, LocalDate dueDate) {}
    public record Department(UUID id, String name, String description, boolean active) {}
    public record Comment(UUID id, String message, UUID authorId, OffsetDateTime createdAt) {}
    public record CaseRow(Case detail, Assignment assignment, OffsetDateTime createdAt) {}
    public record MapScopeRequest(List<UUID> reportIds, UUID departmentId) {}
    public record MapScopeEntry(UUID reportId, Status status, String categoryCode, Priority priority) {}
    public record DashboardStats(java.util.Map<String,Long> totals, java.util.Map<String,Long> byStatus,
                                 java.util.Map<String,Long> byCategory, java.util.Map<String,Long> byDay) {}
    public record Page<T>(List<T> items, int page, int size, long totalItems, long totalPages) {}

    public record DuplicateDecision(String reason, UUID canonicalReportId) {}
    public record DuplicateResult(UUID id, String decision, UUID canonicalReportId, UUID mergedReportId,
                                  String reviewStatus, UUID reviewedBy, OffsetDateTime reviewedAt, String reason) {}
    public record DuplicateAuditEntry(UUID id, String decision, UUID canonicalReportId, UUID mergedReportId,
                                      UUID reviewerId, String reason, OffsetDateTime reviewedAt) {}
    public record DuplicateLinkView(UUID mergedReportId, UUID canonicalReportId, UUID duplicateCandidateId,
                                    UUID linkedBy, OffsetDateTime linkedAt, String reason) {}
    public record DuplicateCandidateView(UUID id, UUID sourceReportId, UUID candidateReportId, UUID otherReportId,
                                         double distanceMeters, long timeDifferenceSeconds,
                                         JsonNode categoryComparison, boolean exactImageMatch, int matchedHashCount,
                                         JsonNode exactImageEvidence, String geminiAssessment, String geminiStatus,
                                         JsonNode geminiEvidence, String modelVersion, OffsetDateTime detectedAt,
                                         String reviewStatus, UUID canonicalReportId, UUID reviewedBy,
                                         OffsetDateTime reviewedAt, String reviewReason,
                                         List<DuplicateAuditEntry> auditHistory) {}
    public record CaseDuplicatesResponse(UUID caseId, UUID reportId, DuplicateLinkView canonicalLink,
                                         List<DuplicateCandidateView> candidates) {}

    public record ExternalAiApprovalInput(String approvalBasis, Boolean confirmedAllPhotosReviewed,
                                          Boolean confirmedDescriptionReviewed, Boolean confirmedNoSensitiveData,
                                          List<String> reviewedPhotoSha256s, String reviewedDescriptionSha256,
                                          String reason, Boolean requestAnalysis) {}
    public record ExternalAiApprovalView(UUID caseId, UUID reportId, String displayState,
                                         boolean canApprove, boolean canRequestReassessment,
                                         List<String> currentPhotoSha256s, String currentDescriptionSha256,
                                         UUID approvalId, String approvalBasis, UUID approvedBy,
                                         String approvedByRole, OffsetDateTime approvedAt, String approvalReason,
                                         String approvalStatus, OffsetDateTime requestedAt,
                                         OffsetDateTime completedAt, String lastOutcomeStatus,
                                         String processingMode) {
        public ExternalAiApprovalView(UUID caseId, UUID reportId, String displayState,
                                      boolean canApprove, boolean canRequestReassessment,
                                      List<String> currentPhotoSha256s, String currentDescriptionSha256,
                                      UUID approvalId, String approvalBasis, UUID approvedBy,
                                      String approvedByRole, OffsetDateTime approvedAt, String approvalReason,
                                      String approvalStatus, OffsetDateTime requestedAt,
                                      OffsetDateTime completedAt, String lastOutcomeStatus) {
            this(caseId, reportId, displayState, canApprove, canRequestReassessment,
                    currentPhotoSha256s, currentDescriptionSha256, approvalId, approvalBasis,
                    approvedBy, approvedByRole, approvedAt, approvalReason, approvalStatus,
                    requestedAt, completedAt, lastOutcomeStatus, "MANUAL_APPROVAL");
        }
    }
}

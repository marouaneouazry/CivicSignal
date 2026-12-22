package ma.civicsignal.reportservice.dto;

import com.fasterxml.jackson.annotation.JsonInclude;
import java.net.URI;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Report.CitizenCategoryProvenance;
import ma.civicsignal.reportservice.entity.Report.Priority;
import ma.civicsignal.reportservice.entity.Report.Severity;
import ma.civicsignal.reportservice.entity.Report.Status;

public final class CitizenReportResponses {
    private CitizenReportResponses() {
    }

    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record Summary(UUID id, UUID userId, String description, String categoryCode, String citizenCategoryCode,
                          CitizenCategoryProvenance citizenCategoryProvenance,
                          double latitude, double longitude, Severity severity, Priority priority, Status status,
                          Instant createdAt, Instant updatedAt) {
    }

    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record Detail(UUID id, UUID userId, String description, String categoryCode, String citizenCategoryCode,
                         CitizenCategoryProvenance citizenCategoryProvenance,
                         double latitude, double longitude, Severity severity, Priority priority, Status status,
                         Instant createdAt, Instant updatedAt, List<Photo> attachments, List<StatusChange> statusHistory) {
    }

    public record Photo(UUID id, String fileName, String contentType, long sizeBytes, URI downloadUrl, Instant expiresAt) {
    }

    @JsonInclude(JsonInclude.Include.NON_NULL)
    public record StatusChange(Status oldStatus, Status newStatus, Instant changedAt, String publicComment) {
    }

    public record ReportPage(List<Summary> items, int page, int size, long totalItems, int totalPages) {
    }
}

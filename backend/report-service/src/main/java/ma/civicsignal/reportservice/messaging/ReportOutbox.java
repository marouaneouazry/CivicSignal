package ma.civicsignal.reportservice.messaging;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Attachment;
import ma.civicsignal.reportservice.entity.Report;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.json.JsonMapper;

@Service
public class ReportOutbox {
    private final JdbcTemplate db;
    private final JsonMapper json;

    public ReportOutbox(JdbcTemplate db, JsonMapper json) {
        this.db = db;
        this.json = json;
    }

    @Transactional(propagation = Propagation.MANDATORY)
    public void recordCreated(Report report, List<Attachment> attachments) {
        UUID eventId = UUID.randomUUID();
        var data = new LinkedHashMap<String, Object>();
        data.put("reportId", report.getId().toString());
        data.put("userId", report.getOwnerId().toString());
        data.put("imageKeys", attachments.stream().map(Attachment::getObjectKey).toList());
        data.put("latitude", report.getLatitude());
        data.put("longitude", report.getLongitude());
        data.put("description", report.getDescription());
        if (report.getCitizenCategoryCode() != null) {
            data.put("citizenCategoryCode", report.getCitizenCategoryCode());
        }
        if (report.isExternalAiConsent() && report.getExternalAiConsentBasis() != null) {
            data.put("externalProcessingApproved", true);
            data.put("externalProcessingApprovalBasis", report.getExternalAiConsentBasis());
        }
        data.put("createdAt", report.getCreatedAt().toString());
        String body = json.writeValueAsString(Map.of("eventId", eventId.toString(), "eventType", "ReportCreated",
                "schemaVersion", 1, "occurredAt", report.getCreatedAt().toString(), "producer", "report-service",
                "correlationId", report.getId().toString(), "data", data));
        db.update("INSERT INTO report.event_outbox (event_id, report_id, routing_key, body) VALUES (?, ?, ?, ?)",
                eventId, report.getId(), "report.created", body);
    }
}

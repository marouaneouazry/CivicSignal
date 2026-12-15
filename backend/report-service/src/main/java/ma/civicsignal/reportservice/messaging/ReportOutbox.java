package ma.civicsignal.reportservice.messaging;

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
        var data = Map.of("reportId", report.getId().toString(), "userId", report.getOwnerId().toString(),
                "imageKeys", attachments.stream().map(Attachment::getObjectKey).toList(),
                "latitude", report.getLatitude(), "longitude", report.getLongitude(),
                "description", report.getDescription(), "createdAt", report.getCreatedAt().toString());
        String body = json.writeValueAsString(Map.of("eventId", eventId.toString(), "eventType", "ReportCreated",
                "schemaVersion", 1, "occurredAt", report.getCreatedAt().toString(), "producer", "report-service",
                "correlationId", report.getId().toString(), "data", data));
        db.update("INSERT INTO report.event_outbox (event_id, report_id, routing_key, body) VALUES (?, ?, ?, ?)",
                eventId, report.getId(), "report.created", body);
    }
}

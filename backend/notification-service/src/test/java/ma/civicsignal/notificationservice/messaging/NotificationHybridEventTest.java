package ma.civicsignal.notificationservice.messaging;

import static org.junit.jupiter.api.Assertions.assertEquals;

import com.rabbitmq.client.AMQP;
import com.rabbitmq.client.Envelope;
import com.rabbitmq.client.GetResponse;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

class NotificationHybridEventTest {
    @Test
    void acceptsAIAnalysisCompletedWithNullableSeverity() {
        var mapper = JsonMapper.builder().build();
        String eventId = UUID.randomUUID().toString();
        String reportId = UUID.randomUUID().toString();
        String body = """
                {
                  "eventId": "%s",
                  "eventType": "AIAnalysisCompleted",
                  "schemaVersion": 1,
                  "occurredAt": "2026-12-22T16:00:00Z",
                  "producer": "ai-service",
                  "correlationId": "%s",
                  "data": {
                    "reportId": "%s",
                    "predictedCategory": { "code": "POTHOLE", "confidence": 0.96 },
                    "predictedSeverity": null,
                    "imageEmbeddingReference": null,
                    "possibleDuplicate": false,
                    "similarReports": [],
                    "modelVersion": "efficientnet_b0_cls_v1"
                  }
                }
                """.formatted(eventId, reportId, reportId);

        var props = new AMQP.BasicProperties.Builder()
                .contentType("application/json")
                .deliveryMode(2)
                .messageId(eventId)
                .headers(Map.of("civicsignal-attempt", 1))
                .build();
        var env = new Envelope(1L, false, "civicsignal.events", "ai.analysis.completed");
        var parsed = NotificationEvent.parse(new GetResponse(env, props, body.getBytes(StandardCharsets.UTF_8), 0), mapper);
        assertEquals("AIAnalysisCompleted", parsed.type());
        assertEquals(UUID.fromString(reportId), parsed.reportId());
    }
}

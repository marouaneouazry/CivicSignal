package ma.civicsignal.workflowservice.messaging;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.rabbitmq.client.AMQP;
import com.rabbitmq.client.Envelope;
import com.rabbitmq.client.GetResponse;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.UUID;
import ma.civicsignal.workflowservice.service.WorkflowStateMachine.Trigger;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

class WorkflowHybridEventTest {
    private final JsonMapper mapper = JsonMapper.builder().build();

    private GetResponse message(String eventId, String json) {
        var props = new AMQP.BasicProperties.Builder()
                .contentType("application/json")
                .deliveryMode(2)
                .messageId(eventId)
                .headers(Map.of("civicsignal-attempt", 1))
                .build();
        var env = new Envelope(1L, false, "civicsignal.events", "ai.analysis.completed");
        return new GetResponse(env, props, json.getBytes(StandardCharsets.UTF_8), 0);
    }

    @Test
    void acceptsNullableSeverityAndEmbeddingWhenSeverityIsUnavailable() {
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
                    "modelVersion": "efficientnet_b0_cls_v1",
                    "citizenCategoryCode": "WASTE",
                    "requiresManualReview": true
                  }
                }
                """.formatted(eventId, reportId, reportId);

        var parsed = WorkflowEvent.parse(message(eventId, body), mapper);
        assertEquals(Trigger.ANALYSIS_COMPLETED, parsed.trigger());
        assertEquals(UUID.fromString(reportId), parsed.reportId());
    }

    @Test
    void acceptsUncalibratedGeminiAssistedSeverityAndRejectsInvalidLevel() {
        String eventId = UUID.randomUUID().toString();
        String reportId = UUID.randomUUID().toString();
        String validBody = """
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
                    "predictedSeverity": { "level": "HIGH", "confidence": null, "calibrated": false, "provider": "gemini" },
                    "imageEmbeddingReference": null,
                    "possibleDuplicate": false,
                    "similarReports": [],
                    "modelVersion": "efficientnet_b0_cls_v1"
                  }
                }
                """.formatted(eventId, reportId, reportId);
        var parsed = WorkflowEvent.parse(message(eventId, validBody), mapper);
        assertEquals(Trigger.ANALYSIS_COMPLETED, parsed.trigger());

        String badBody = validBody.replace("\"HIGH\"", "\"EXTREME\"");
        assertThrows(IllegalArgumentException.class, () -> WorkflowEvent.parse(message(eventId, badBody), mapper));
    }
}

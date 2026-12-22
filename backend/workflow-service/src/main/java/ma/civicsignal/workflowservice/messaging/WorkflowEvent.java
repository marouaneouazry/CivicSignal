package ma.civicsignal.workflowservice.messaging;

import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.Trigger.*;

import com.rabbitmq.client.GetResponse;
import java.time.OffsetDateTime;
import java.util.HashSet;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.workflowservice.service.WorkflowStateMachine.Trigger;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Validates the v1 envelope and the three payloads subscribed by Workflow. */
record WorkflowEvent(UUID id, UUID reportId, UUID correlationId, Trigger trigger, int attempt, byte[] body) {
    static WorkflowEvent parse(GetResponse message, JsonMapper mapper) {
        var properties = message.getProps();
        require("application/json".equals(properties.getContentType()) && Integer.valueOf(2).equals(properties.getDeliveryMode()));
        var root = mapper.readTree(message.getBody());
        UUID id = uuid(root, "eventId"), correlation = uuid(root, "correlationId");
        if (root.has("causationId")) uuid(root, "causationId");
        require(id.toString().equalsIgnoreCase(properties.getMessageId()));
        require(root.path("schemaVersion").isIntegralNumber() && root.path("schemaVersion").asLong() == 1);
        utc(root, "occurredAt");
        String type = string(root, "eventType"), producer = string(root, "producer");
        var data = root.path("data");
        require(data.isObject());
        UUID report = uuid(data, "reportId");
        Trigger trigger; String route;
        switch (type) {
            case "ReportCreated" -> {
                require(producer.equals("report-service"));
                route = "report.created"; trigger = REPORT_CREATED;
                uuid(data, "userId"); utc(data, "createdAt");
                number(data, "latitude", -90, 90); number(data, "longitude", -180, 180);
                require(string(data, "description").codePointCount(0, string(data, "description").length()) <= 1000);
                var keys = data.path("imageKeys");
                require(keys.isArray() && keys.size() >= 1 && keys.size() <= 5);
                var unique = new HashSet<String>();
                for (var key : keys) require(key.isTextual() && !key.asText().isBlank() && unique.add(key.asText()));
            }
            case "AIAnalysisCompleted" -> {
                require(producer.equals("ai-service"));
                route = "ai.analysis.completed"; trigger = ANALYSIS_COMPLETED;
                var category = data.path("predictedCategory"); string(category, "code"); number(category, "confidence", 0, 1);
                require(data.has("predictedSeverity"));
                var severity = data.get("predictedSeverity");
                if (!severity.isNull()) {
                    require(severity.isObject());
                    require(Set.of("LOW", "MEDIUM", "HIGH", "CRITICAL").contains(string(severity, "level")));
                    if (severity.has("confidence") && !severity.get("confidence").isNull()) {
                        number(severity, "confidence", 0, 1);
                    }
                }
                require(data.has("imageEmbeddingReference"));
                var emb = data.get("imageEmbeddingReference");
                if (!emb.isNull()) {
                    require(emb.isTextual() && !emb.asText().isBlank());
                }
                string(data, "modelVersion");
                require(data.path("possibleDuplicate").isBoolean());
                var similar = data.path("similarReports"); require(similar.isArray());
                for (var candidate : similar) {
                    uuid(candidate, "reportId"); number(candidate, "imageSimilarity", 0, 1);
                    number(candidate, "textSimilarity", 0, 1); number(candidate, "distanceMeters", 0, Double.MAX_VALUE);
                }
            }
            case "AIAnalysisFailed" -> {
                require(producer.equals("ai-service"));
                route = "ai.analysis.failed"; trigger = ANALYSIS_FAILED;
                string(data, "reason");
                require(data.path("attempts").isIntegralNumber() && data.path("attempts").asLong() >= 1
                        && data.path("attempts").asLong() <= 3);
            }
            default -> throw new IllegalArgumentException("Unsupported event");
        }
        var headers = properties.getHeaders();
        Object header = headers == null ? null : headers.get("civicsignal-attempt");
        require(header == null || header instanceof Integer || header instanceof Long || header instanceof Byte || header instanceof Short);
        long attempt = header == null ? 1 : ((Number) header).longValue();
        var envelope = message.getEnvelope();
        require(attempt >= 1 && attempt <= 3);
        if (envelope.getExchange().equals("civicsignal.events"))
            require(attempt == 1 && envelope.getRoutingKey().equals(route));
        else require(envelope.getExchange().equals("civicsignal.retry.return")
                && envelope.getRoutingKey().equals("workflow") && attempt >= 2);
        return new WorkflowEvent(id, report, correlation, trigger, (int) attempt, message.getBody());
    }

    private static void require(boolean condition) {
        if (!condition) throw new IllegalArgumentException("Invalid v1 event");
    }
    private static String string(JsonNode node, String field) {
        var value = node.path(field);
        require(value.isTextual() && !value.asText().isBlank()); return value.asText();
    }
    private static UUID uuid(JsonNode node, String field) {
        String value = string(node, field);
        UUID id = UUID.fromString(value);
        require(id.toString().equalsIgnoreCase(value)); return id;
    }
    private static void utc(JsonNode node, String field) {
        String value = string(node, field);
        require(value.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]+)?(Z|\\+00:00)"));
        require(OffsetDateTime.parse(value).getOffset().getTotalSeconds() == 0);
    }
    private static void number(JsonNode node, String field, double min, double max) {
        var value = node.path(field);
        require(value.isNumber() && Double.isFinite(value.asDouble()) && value.asDouble() >= min && value.asDouble() <= max);
    }
}

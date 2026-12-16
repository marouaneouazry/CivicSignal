package ma.civicsignal.reportservice.messaging;

import com.rabbitmq.client.GetResponse;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Report.*;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

record ReportProjectionEvent(UUID id, UUID reportId, long revision, Facet facet, OffsetDateTime occurredAt,
                             Status oldStatus, Status newStatus, String publicComment, String category,
                             Severity severity, Priority priority, UUID department, UUID agent, LocalDate dueDate,
                             int attempt, byte[] body) {
    enum Facet { STATUS, VALIDATION, ASSIGNMENT }

    static ReportProjectionEvent parse(GetResponse message, JsonMapper json) {
        var props = message.getProps();
        require("application/json".equals(props.getContentType()) && Integer.valueOf(2).equals(props.getDeliveryMode()));
        require(message.getBody().length <= 1_000_000);
        var root = json.readTree(message.getBody());
        var id = uuid(root, "eventId");
        uuid(root, "correlationId");
        if (root.has("causationId")) uuid(root, "causationId");
        require(id.toString().equalsIgnoreCase(props.getMessageId()));
        require(root.path("schemaVersion").isIntegralNumber() && root.path("schemaVersion").asLong() == 1);
        require("workflow-service".equals(text(root, "producer")));
        var time = OffsetDateTime.parse(text(root, "occurredAt"));
        require(time.getOffset().getTotalSeconds() == 0);
        var data = root.path("data");
        require(data.isObject());
        UUID report = uuid(data, "reportId");
        var number = data.path("workflowRevision");
        require(number.isIntegralNumber() && number.canConvertToLong() && number.asLong() > 0);

        Facet facet;
        String route, category = null, publicComment = null;
        Status oldStatus = null, newStatus = null;
        Severity severity = null;
        Priority priority = null;
        UUID department = null, agent = null;
        LocalDate dueDate = null;
        switch (text(root, "eventType")) {
            case "ReportStatusChanged" -> {
                facet = Facet.STATUS;
                route = "workflow.status.changed";
                oldStatus = Status.valueOf(text(data, "oldStatus"));
                newStatus = Status.valueOf(text(data, "newStatus"));
                require(oldStatus != newStatus);
                require(data.has("changedBy") && data.has("comment"));
                if (!data.path("changedBy").isNull()) uuid(data, "changedBy");
                require(data.path("comment").isNull() || data.path("comment").isTextual());
                if (data.has("publicComment")) {
                    require((oldStatus == Status.ASSIGNED && newStatus == Status.IN_PROGRESS)
                            || (oldStatus == Status.IN_PROGRESS && newStatus == Status.RESOLVED));
                    publicComment = text(data, "publicComment");
                    require(publicComment.codePointCount(0, publicComment.length()) <= 1000);
                }
            }
            case "ReportValidated" -> {
                facet = Facet.VALIDATION;
                route = "workflow.validated";
                category = text(data, "category");
                require(category.matches("[A-Z][A-Z0-9_]{0,63}"));
                severity = Severity.valueOf(text(data, "severity"));
                priority = Priority.valueOf(text(data, "priority"));
                uuid(data, "validatedBy");
            }
            case "ReportAssigned" -> {
                facet = Facet.ASSIGNMENT;
                route = "workflow.assigned";
                department = uuid(data, "departmentId");
                agent = uuid(data, "agentId");
                require(data.has("dueDate"));
                if (!data.path("dueDate").isNull()) dueDate = LocalDate.parse(text(data, "dueDate"));
            }
            default -> throw new IllegalArgumentException("Unsupported Report projection event");
        }
        Object header = props.getHeaders() == null ? null : props.getHeaders().get("civicsignal-attempt");
        require(header == null || header instanceof Integer || header instanceof Long || header instanceof Byte || header instanceof Short);
        long attempt = header == null ? 1 : ((Number) header).longValue();
        var envelope = message.getEnvelope();
        require(attempt >= 1 && attempt <= 3);
        require(attempt == 1
                ? (envelope.getExchange().equals("civicsignal.events")
                   || envelope.getExchange().equals("civicsignal.report-projection.replay"))
                  && envelope.getRoutingKey().equals(route)
                : envelope.getExchange().equals("civicsignal.retry.return")
                  && envelope.getRoutingKey().equals(ReportProjectionConsumer.LANE));
        return new ReportProjectionEvent(id, report, number.asLong(), facet, time, oldStatus, newStatus, publicComment,
                category, severity, priority, department, agent, dueDate, (int) attempt, message.getBody());
    }

    private static String text(JsonNode node, String field) {
        var value = node.path(field);
        require(value.isTextual() && !value.asText().isBlank());
        return value.asText();
    }

    private static UUID uuid(JsonNode node, String field) {
        var value = text(node, field);
        var uuid = UUID.fromString(value);
        require(uuid.toString().equalsIgnoreCase(value));
        return uuid;
    }

    private static void require(boolean valid) {
        if (!valid) throw new IllegalArgumentException("Invalid Report projection envelope");
    }
}

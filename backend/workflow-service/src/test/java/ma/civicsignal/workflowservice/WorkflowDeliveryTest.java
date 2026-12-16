package ma.civicsignal.workflowservice;

import static org.junit.jupiter.api.Assertions.*;

import com.rabbitmq.client.Channel;
import com.rabbitmq.client.Connection;
import com.rabbitmq.client.ConnectionFactory;
import java.nio.charset.StandardCharsets;
import java.sql.DriverManager;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import ma.civicsignal.workflowservice.messaging.Broker;
import ma.civicsignal.workflowservice.messaging.WorkflowConsumer;
import ma.civicsignal.workflowservice.messaging.WorkflowOutboxDispatcher;
import ma.civicsignal.workflowservice.service.WorkflowLifecycle;
import ma.civicsignal.workflowservice.service.WorkflowStateMachine.Actor;
import ma.civicsignal.workflowservice.service.WorkflowStateMachine.Role;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.jdbc.core.JdbcTemplate;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.wait.strategy.Wait;
import org.testcontainers.containers.wait.strategy.WaitAllStrategy;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers
class WorkflowDeliveryTest {
    private static final String PASSWORD = UUID.randomUUID().toString();
    private static final String BROKER_PASSWORD = UUID.randomUUID().toString();
    @Container
    static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer(DockerImageName.parse(
            "postgis/postgis:17-3.7@sha256:0ea2759d63dae90e778f689bb65b5bc698929697ee188a1ca0aba104b3772264")
            .asCompatibleSubstituteFor("postgres")).withDatabaseName("workflow_db")
            .withUsername("workflow_test").withPassword(PASSWORD);
    @Container
    static final GenericContainer<?> RABBIT = new GenericContainer<>(DockerImageName.parse(
            "rabbitmq:4.2.9-management@sha256:ccc474914a27f60b402c0945847b4b95987968525bc608a25f91b4baab299055"))
            .withEnv("RABBITMQ_DEFAULT_USER", "workflow_test").withEnv("RABBITMQ_DEFAULT_PASS", BROKER_PASSWORD)
            .withExposedPorts(5672).waitingFor(new WaitAllStrategy()
                    .withStrategy(Wait.forListeningPort())
                    .withStrategy(Wait.forLogMessage(".*Server startup complete.*\\n", 1)));

    @BeforeAll
    static void provision() throws Exception {
        try (var connection = connection(); var channel = connection.createChannel()) {
            channel.exchangeDeclare("civicsignal.events", "topic", true);
            for (String exchange : new String[]{"civicsignal.retry", "civicsignal.retry.return", "civicsignal.dead"})
                channel.exchangeDeclare(exchange, "direct", true);
            channel.queueDeclare("civicsignal.workflow.dlq", true, false, false, Map.of("x-queue-type", "quorum"));
            channel.queueBind("civicsignal.workflow.dlq", "civicsignal.dead", "workflow");
            channel.queueDeclare("civicsignal.workflow.events", true, false, false, Map.of(
                    "x-queue-type", "quorum", "x-dead-letter-strategy", "at-least-once", "x-overflow", "reject-publish",
                    "x-dead-letter-exchange", "civicsignal.dead", "x-dead-letter-routing-key", "workflow", "x-delivery-limit", -1));
            for (String key : new String[]{"report.created", "ai.analysis.failed", "ai.analysis.completed"})
                channel.queueBind("civicsignal.workflow.events", "civicsignal.events", key);
            channel.queueBind("civicsignal.workflow.events", "civicsignal.retry.return", "workflow");
            for (int attempt : new int[]{2, 3}) {
                String queue = "civicsignal.workflow.retry." + attempt;
                channel.queueDeclare(queue, true, false, false, Map.of(
                        "x-queue-type", "quorum", "x-dead-letter-strategy", "at-least-once", "x-overflow", "reject-publish",
                        "x-message-ttl", attempt == 2 ? 5000 : 10000,
                        "x-dead-letter-exchange", "civicsignal.retry.return", "x-dead-letter-routing-key", "workflow"));
                channel.queueBind(queue, "civicsignal.retry", "workflow." + attempt);
            }
            channel.queueDeclare("test.workflow.projection", true, false, false, Map.of("x-queue-type", "quorum"));
            channel.queueBind("test.workflow.projection", "civicsignal.events", "workflow.status.changed");
        }
    }

    @Test
    void actualBrokerReplayTransientRecoveryAndThreeAttemptLimit() throws Exception {
        try (var app = new SpringApplicationBuilder(WorkflowServiceApplication.class).run(
                "--spring.config.location=classpath:/application.yml", "--spring.config.import=",
                "--spring.datasource.url=" + POSTGRES.getJdbcUrl(), "--spring.datasource.username=" + POSTGRES.getUsername(),
                "--spring.datasource.password=" + PASSWORD,
                "--RABBITMQ_HOST=" + RABBIT.getHost(), "--RABBITMQ_PORT=" + RABBIT.getMappedPort(5672),
                "--RABBITMQ_USER=workflow_test", "--RABBITMQ_PASSWORD=" + BROKER_PASSWORD,
                "--civicsignal.messaging.enabled=false",
                "--server.port=0", "--eureka.client.enabled=false", "--spring.cloud.discovery.enabled=false");
             var conn = connection(); var channel = conn.createChannel()) {
            var db = app.getBean(JdbcTemplate.class);
            var consumer = app.getBean(WorkflowConsumer.class);
            var broker = app.getBean(Broker.class);
            var json = app.getBean(JsonMapper.class);
            UUID report = UUID.randomUUID(), created = UUID.randomUUID(), failed = UUID.randomUUID();

            // First AI outcome is out of order: first attempt rolls back, then waits for TTL tier 2.
            byte[] failedBody = body(json, failed, report, false);
            send(broker, conn, "ai.analysis.failed", failed, failedBody);
            assertTrue(consumer.pollOne());
            assertEquals("RETRY", disposition(db, failed));
            assertEquals(0, count(db, "processed_events", failed));
            assertEquals(1, attempt(db, failed));

            byte[] createdBody = body(json, created, report, true);
            send(broker, conn, "report.created", created, createdBody);
            assertTrue(consumer.pollOne());
            send(broker, conn, "report.created", created, createdBody);
            assertTrue(consumer.pollOne());
            assertEquals(1, count(db, "processed_events", created));
            assertEquals(1, attempt(db, created));
            await(() -> { consumer.pollOne(); return "DONE".equals(disposition(db, failed)); }, 20);
            assertEquals(2, attempt(db, failed));
            assertEquals("AWAITING_VALIDATION", db.queryForObject(
                    "SELECT status FROM workflow.workflow_cases WHERE report_id = ?", String.class, report));
            assertEquals(1, count(db, "analysis_inbox", failed));
            assertEquals(2, db.queryForObject("SELECT count(*) FROM workflow.event_outbox", Integer.class));
            var dispatcher = app.getBean(WorkflowOutboxDispatcher.class);
            assertTrue(dispatcher.dispatchOne()); assertTrue(dispatcher.dispatchOne()); assertFalse(dispatcher.dispatchOne());
            var projection = channel.basicGet("test.workflow.projection", true);
            assertNotNull(projection);
            var payload = json.readTree(projection.getBody());
            assertEquals("ReportStatusChanged", payload.path("eventType").asText());
            assertEquals(report.toString(), payload.path("correlationId").asText());
            assertNotNull(channel.basicGet("test.workflow.projection", true));

            // Persistent missing case: exactly 3 claimed attempts, 2 TTL tiers, then own DLQ.
            UUID orphan = UUID.randomUUID(), unknownReport = UUID.randomUUID();
            byte[] orphanBody = body(json, orphan, unknownReport, false);
            send(broker, conn, "ai.analysis.failed", orphan, orphanBody);
            assertTrue(consumer.pollOne());
            await(() -> { consumer.pollOne(); return "DEAD".equals(disposition(db, orphan)); }, 40);
            assertEquals(3, attempt(db, orphan));
            assertEquals(0, count(db, "processed_events", orphan));
            assertEquals(0, count(db, "analysis_inbox", orphan));
            await(() -> channel.messageCount("civicsignal.workflow.dlq") == 1, 10);
            var dead = channel.basicGet("civicsignal.workflow.dlq", true);
            assertEquals(orphan.toString(), dead.getProps().getMessageId());
            assertEquals(3, ((Number)dead.getProps().getHeaders().get("civicsignal-attempt")).intValue());
            assertArrayEquals(orphanBody, dead.getBody());
            send(broker, conn, "ai.analysis.failed", orphan, orphanBody);
            assertTrue(consumer.pollOne());
            assertEquals(3, attempt(db, orphan));

            // A crash after a durable claim (before the effect) consumes attempt one.
            UUID crashId = UUID.randomUUID(), crashReport = UUID.randomUUID();
            byte[] crashBody = body(json, crashId, crashReport, true);
            String hash = java.util.HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(crashBody));
            db.update("INSERT INTO workflow.delivery_attempts(event_id, body_hash, attempt, disposition) VALUES (?, ?, 1, 'RUNNING')", crashId, hash);
            send(broker, conn, "report.created", crashId, crashBody);
            assertTrue(consumer.pollOne());
            assertEquals("RETRY", disposition(db, crashId));
            assertEquals(0, count(db, "processed_events", crashId));
            await(() -> { consumer.pollOne(); return "DONE".equals(disposition(db, crashId)); }, 20);
            assertEquals(2, attempt(db, crashId));
            assertEquals(1, count(db, "processed_events", crashId));

            // A malformed event goes straight to DLQ without taking a business attempt.
            UUID malformed = UUID.randomUUID();
            send(broker, conn, "report.created", malformed, "{}".getBytes(StandardCharsets.UTF_8));
            assertTrue(consumer.pollOne());
            await(() -> channel.messageCount("civicsignal.workflow.dlq") == 1, 10);
            assertEquals(malformed.toString(), channel.basicGet("civicsignal.workflow.dlq", true).getProps().getMessageId());
            assertEquals(0, count(db, "delivery_attempts", malformed));

            // The case timed out through manual review. Late outcomes commit as consumed without exposing suggestions.
            db.update("""
                    UPDATE workflow.status_history SET changed_at = now() - interval '2 hours'
                    WHERE case_id = (SELECT id FROM workflow.workflow_cases WHERE report_id = ?)
                      AND trigger = 'REPORT_CREATED'
                    """, crashReport);
            var lifecycle = app.getBean(WorkflowLifecycle.class);
            var requester = new Actor(Role.MANAGER, UUID.randomUUID());
            var manual = lifecycle.requestManualReview(crashReport, requester);
            UUID lateFailure = UUID.randomUUID(), lateCompletion = UUID.randomUUID();
            byte[] lateFailureBody = body(json, lateFailure, crashReport, false);
            byte[] lateCompletionBody = json.writeValueAsBytes(Map.of("eventId", lateCompletion.toString(),
                    "eventType", "AIAnalysisCompleted", "schemaVersion", 1, "occurredAt", Instant.now().toString(),
                    "producer", "ai-service", "correlationId", crashReport.toString(),
                    "data", Map.of("reportId", crashReport.toString(), "predictedCategory", Map.of("code", "POTHOLE", "confidence", 0.9),
                            "predictedSeverity", Map.of("level", "HIGH", "confidence", 0.8), "modelVersion", "synthetic-fixture",
                            "imageEmbeddingReference", "fixture/embedding", "possibleDuplicate", false, "similarReports", java.util.List.of())));
            send(broker, conn, "ai.analysis.failed", lateFailure, lateFailureBody);
            assertTrue(consumer.pollOne());
            send(broker, conn, "ai.analysis.completed", lateCompletion, lateCompletionBody);
            assertTrue(consumer.pollOne());
            send(broker, conn, "ai.analysis.completed", lateCompletion, lateCompletionBody);
            assertTrue(consumer.pollOne());
            for (var late : java.util.List.of(lateFailure, lateCompletion)) {
                assertEquals("DONE", disposition(db, late));
                assertEquals(1, attempt(db, late));
                assertEquals(1, count(db, "processed_events", late));
                assertEquals(0, count(db, "analysis_inbox", late));
            }
            assertEquals(manual.revision(), db.queryForObject(
                    "SELECT workflow_revision FROM workflow.workflow_cases WHERE id = ?", Long.class, manual.id()));
            assertEquals(2, db.queryForObject(
                    "SELECT count(*) FROM workflow.event_outbox WHERE case_id = ?", Integer.class, manual.id()));
            assertEquals(0, channel.messageCount("civicsignal.workflow.dlq"));
        }
    }

    private static Connection connection() throws Exception {
        var f = new ConnectionFactory(); f.setHost(RABBIT.getHost()); f.setPort(RABBIT.getMappedPort(5672));
        f.setUsername("workflow_test"); f.setPassword(BROKER_PASSWORD); return f.newConnection();
    }
    private static byte[] body(JsonMapper json, UUID id, UUID report, boolean created) {
        String now = Instant.now().toString();
        Map<String, Object> data = created
                ? Map.of("reportId", report.toString(), "userId", UUID.randomUUID().toString(), "imageKeys", java.util.List.of("fixture/photo.png"),
                         "latitude", 33.5, "longitude", -7.5, "description", "Synthetic", "createdAt", now)
                : Map.of("reportId", report.toString(), "reason", "Synthetic failure", "attempts", 3);
        return json.writeValueAsBytes(Map.of("eventId", id.toString(), "eventType", created ? "ReportCreated" : "AIAnalysisFailed",
                "schemaVersion", 1, "occurredAt", now, "producer", created ? "report-service" : "ai-service",
                "correlationId", report.toString(), "data", data));
    }
    private static void send(Broker broker, Connection conn, String key, UUID id, byte[] body) throws Exception {
        broker.publish(conn, "civicsignal.events", key, id.toString(), body, 1);
    }
    private static int attempt(JdbcTemplate db, UUID id) {
        return db.queryForObject("SELECT attempt FROM workflow.delivery_attempts WHERE event_id = ?", Integer.class, id);
    }
    private static String disposition(JdbcTemplate db, UUID id) {
        return db.queryForObject("SELECT disposition FROM workflow.delivery_attempts WHERE event_id = ?", String.class, id);
    }
    private static int count(JdbcTemplate db, String table, UUID id) {
        return db.queryForObject("SELECT count(*) FROM workflow." + table + " WHERE event_id = ?", Integer.class, id);
    }
    private static void await(CheckedCondition condition, int seconds) throws Exception {
        long until = System.nanoTime() + java.time.Duration.ofSeconds(seconds).toNanos();
        while (System.nanoTime() < until) {
            if (condition.test()) return;
            Thread.sleep(250);
        }
        fail("Timed out waiting for broker delivery");
    }
    @FunctionalInterface interface CheckedCondition { boolean test() throws Exception; }
}

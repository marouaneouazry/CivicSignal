package ma.civicsignal.workflowservice;

import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.*;
import static ma.civicsignal.workflowservice.service.WorkflowLifecycle.EventResult.*;
import static org.junit.jupiter.api.Assertions.*;

import java.sql.DriverManager;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.Executors;
import ma.civicsignal.workflowservice.service.WorkflowLifecycle;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.web.server.ResponseStatusException;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

@Testcontainers
class WorkflowSchemaTest {
    private static final String PASSWORD = UUID.randomUUID().toString();
    @Container
    static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer(DockerImageName.parse(
            "postgis/postgis:17-3.7@sha256:0ea2759d63dae90e778f689bb65b5bc698929697ee188a1ca0aba104b3772264")
            .asCompatibleSubstituteFor("postgres"))
            .withDatabaseName("postgres").withUsername("bootstrap_admin")
            .withPassword(UUID.randomUUID().toString());

    @BeforeAll
    static void provision() throws Exception {
        try (var connection = DriverManager.getConnection(POSTGRES.getJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword());
             var statement = connection.createStatement()) {
            statement.execute("CREATE ROLE workflow_test LOGIN NOSUPERUSER PASSWORD '" + PASSWORD + "'");
            statement.execute("CREATE DATABASE workflow_db OWNER workflow_test TEMPLATE template0");
            statement.execute("REVOKE CONNECT, TEMPORARY ON DATABASE workflow_db FROM PUBLIC");
        }
    }

    private ConfigurableApplicationContext start() {
        return new SpringApplicationBuilder(WorkflowServiceApplication.class).run(
                "--spring.config.location=classpath:/application.yml", "--spring.config.import=",
                "--spring.datasource.url=jdbc:postgresql://" + POSTGRES.getHost() + ":" + POSTGRES.getMappedPort(5432) + "/workflow_db",
                "--spring.datasource.username=workflow_test", "--spring.datasource.password=" + PASSWORD,
                "--civicsignal.messaging.enabled=false",
                "--server.port=0", "--eureka.client.enabled=false", "--spring.cloud.discovery.enabled=false");
    }

    @Test
    void migratesAppliesTransitionsAndReplaysAcrossRestart() throws Exception {
        UUID report = UUID.randomUUID(), creation = UUID.randomUUID(), analysis = UUID.randomUUID();
        var manager = new Actor(Role.MANAGER, UUID.randomUUID());
        var agent = new Actor(Role.AGENT, UUID.randomUUID());
        UUID caseId;
        Integer checksum;
        try (var app = start()) {
            var db = app.getBean(JdbcTemplate.class);
            var lifecycle = app.getBean(WorkflowLifecycle.class);
            assertEquals("workflow_db", db.queryForObject("SELECT current_database()", String.class));
            assertEquals("workflow_test", db.queryForObject("SELECT current_user", String.class));
            checksum = checksum(db);
            // Out-of-order event must not be marked processed before the report exists.
            assertEquals(404, assertThrows(ResponseStatusException.class,
                    () -> lifecycle.applyEvent(analysis, report, Trigger.ANALYSIS_COMPLETED)).getStatusCode().value());
            assertEquals(0, eventCount(db, analysis));

            try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
                Callable<WorkflowLifecycle.EventResult> task = () -> lifecycle.applyEvent(creation, report, Trigger.REPORT_CREATED);
                var results = executor.invokeAll(List.of(task, task));
                assertNotEquals(results.get(0).get(), results.get(1).get());
                assertTrue(List.of(results.get(0).get(), results.get(1).get()).contains(APPLIED));
                assertTrue(List.of(results.get(0).get(), results.get(1).get()).contains(REPLAYED));
            }
            assertEquals(APPLIED, lifecycle.applyEvent(analysis, report, Trigger.ANALYSIS_COMPLETED));
            assertEquals(REPLAYED, lifecycle.applyEvent(analysis, report, Trigger.ANALYSIS_COMPLETED));
            UUID bad = UUID.randomUUID();
            conflict(() -> lifecycle.applyEvent(bad, report, Trigger.ANALYSIS_FAILED));
            assertEquals(0, eventCount(db, bad));

            conflict(() -> lifecycle.transition(report, new Command(Trigger.ASSIGN, manager, agent.id(), null)));
            lifecycle.recordValidation(report, manager);
            assertEquals(3, lifecycle.transition(report, new Command(Trigger.CORRECT, manager, null, "corrected")).revision());
            conflict(() -> lifecycle.transition(report, new Command(Trigger.ASSIGN, manager, agent.id(), null)));
            lifecycle.recordValidation(report, manager);
            var assigned = lifecycle.transition(report, new Command(Trigger.ASSIGN, manager, agent.id(), null));
            caseId = assigned.id();
            assertEquals(4, assigned.revision());
            var replacement = new Actor(Role.AGENT, UUID.randomUUID());
            assertEquals(5, lifecycle.transition(report, new Command(Trigger.REASSIGN, manager, replacement.id(), null)).revision());
            conflict(() -> lifecycle.transition(report, new Command(Trigger.START, agent, null, null)));
            assertEquals(Status.IN_PROGRESS, lifecycle.transition(report, new Command(Trigger.START, replacement, null, null)).status());
            assertEquals(Status.RESOLVED, lifecycle.transition(report, new Command(Trigger.RESOLVE, replacement, null, null)).status());
            conflict(() -> lifecycle.transition(report, new Command(Trigger.START, replacement, null, null)));

            assertEquals(List.of(1L, 2L, 3L, 4L, 5L, 6L, 7L), db.queryForList(
                    "SELECT revision FROM workflow.status_history WHERE case_id = ? ORDER BY revision", Long.class, caseId));
            assertEquals(List.of("SYSTEM", "SYSTEM", "MANAGER", "MANAGER", "MANAGER", "AGENT", "AGENT"),
                    db.queryForList("SELECT actor_role FROM workflow.status_history WHERE case_id = ? ORDER BY revision", String.class, caseId));
            assertEquals(replacement.id(), db.queryForObject(
                    "SELECT changed_by FROM workflow.status_history WHERE case_id = ? AND revision = 7", UUID.class, caseId));
            assertThrows(DataAccessException.class, () -> db.update(
                    "UPDATE workflow.workflow_cases SET status = 'INVALID' WHERE id = ?", caseId));

            // Manual route after failure and timeout, rejection requires a reason.
            for (Trigger trigger : List.of(Trigger.ANALYSIS_FAILED, Trigger.ANALYSIS_TIMED_OUT)) {
                UUID another = UUID.randomUUID();
                lifecycle.applyEvent(UUID.randomUUID(), another, Trigger.REPORT_CREATED);
                if (trigger == Trigger.ANALYSIS_FAILED) lifecycle.applyEvent(UUID.randomUUID(), another, trigger);
                else lifecycle.transition(another, new Command(trigger, Actor.system(), null, null));
                conflict(() -> lifecycle.transition(another, new Command(Trigger.REJECT, manager, null, " ")));
                assertEquals(Status.REJECTED, lifecycle.transition(another, new Command(Trigger.REJECT, manager, null, "reason")).status());
            }
        }
        try (var app = start()) {
            var db = app.getBean(JdbcTemplate.class);
            var lifecycle = app.getBean(WorkflowLifecycle.class);
            assertEquals(checksum, checksum(db));
            assertEquals(REPLAYED, lifecycle.applyEvent(creation, report, Trigger.REPORT_CREATED));
            assertEquals(REPLAYED, lifecycle.applyEvent(analysis, report, Trigger.ANALYSIS_COMPLETED));
            assertEquals("RESOLVED", db.queryForObject("SELECT status FROM workflow.workflow_cases WHERE id = ?", String.class, caseId));
            assertEquals(7L, db.queryForObject("SELECT count(*) FROM workflow.status_history WHERE case_id = ?", Long.class, caseId));
        }
    }

    private static Integer checksum(JdbcTemplate db) {
        return db.queryForObject("SELECT checksum FROM workflow.flyway_schema_history WHERE version = '1' AND success", Integer.class);
    }

    private static Integer eventCount(JdbcTemplate db, UUID event) {
        return db.queryForObject("SELECT count(*) FROM workflow.processed_events WHERE event_id = ?", Integer.class, event);
    }

    private static void conflict(Runnable operation) {
        var error = assertThrows(ResponseStatusException.class, operation::run);
        assertEquals(409, error.getStatusCode().value());
        assertEquals("ILLEGAL_WORKFLOW_TRANSITION", error.getBody().getProperties().get("code"));
    }
}

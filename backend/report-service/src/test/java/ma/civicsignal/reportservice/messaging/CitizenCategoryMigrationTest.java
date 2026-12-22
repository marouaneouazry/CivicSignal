package ma.civicsignal.reportservice.messaging;

import static org.assertj.core.api.Assertions.assertThat;

import java.sql.DriverManager;
import java.sql.SQLException;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.UUID;
import ma.civicsignal.reportservice.ReportTestFixtures;
import ma.civicsignal.reportservice.entity.Report;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.SingleConnectionDataSource;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

@Testcontainers
class CitizenCategoryMigrationTest {
    private static final UUID REPORT_PASSWORD = UUID.randomUUID();

    @Container
    private static final PostgreSQLContainer POSTGRES = ReportTestFixtures.postgres();

    @BeforeAll
    static void provisionDatabase() throws SQLException {
        ReportTestFixtures.provisionReportDatabase(POSTGRES, REPORT_PASSWORD);
    }

    @Test
    void v6DoesNotMisattributeStaffCorrectedHistoricalCategoryAndRecoversAuthoritativeCases() throws Exception {
        String url = ReportTestFixtures.reportJdbcUrl(POSTGRES);

        // Migrate only through V5 to simulate an existing production database before V6.
        Flyway.configure()
                .dataSource(url, "report_test", REPORT_PASSWORD.toString())
                .schemas("report")
                .locations("classpath:db/migration")
                .target("5")
                .load()
                .migrate();

        UUID staffCorrectedId = UUID.randomUUID();
        UUID outboxRecoverableId = UUID.randomUUID();
        UUID unvalidatedWithCategoryId = UUID.randomUUID();
        UUID unvalidatedWithoutCategoryId = UUID.randomUUID();
        UUID rejectedHistoricalId = UUID.randomUUID();
        UUID ownerId = UUID.randomUUID();

        try (var conn = DriverManager.getConnection(url, "report_test", REPORT_PASSWORD.toString())) {
            var db = new JdbcTemplate(new SingleConnectionDataSource(conn, true));
            db.update("INSERT INTO report.categories (code, label, active) VALUES ('POTHOLE', 'Nid-de-poule', true)");
            db.update("INSERT INTO report.categories (code, label, active) VALUES ('WASTE', 'Déchets', true)");

            // 1. Previously validated report where staff corrected category_code to WASTE (legacy outbox lacks citizenCategoryCode).
            db.update("""
                    INSERT INTO report.reports
                        (id, user_id, description, category_code, latitude, longitude, severity, priority, status, workflow_validation_revision)
                    VALUES (?, ?, 'Signalement corrigé par la municipalité', 'WASTE', 33.59, -7.62, 'HIGH', 'P2', 'ASSIGNED', 1)
                    """, staffCorrectedId, ownerId);
            db.update("""
                    INSERT INTO report.projection_events (event_id, report_id, facet, revision)
                    VALUES (?, ?, 'VALIDATION', 1)
                    """, UUID.randomUUID(), staffCorrectedId);
            db.update("""
                    INSERT INTO report.event_outbox (event_id, report_id, routing_key, body)
                    VALUES (?, ?, 'report.created', ?)
                    """, UUID.randomUUID(), staffCorrectedId,
                    "{\"eventType\":\"ReportCreated\",\"data\":{\"reportId\":\"" + staffCorrectedId + "\"}}");

            // 2. Validated report whose ReportCreated outbox authoritatively records citizenCategoryCode = POTHOLE.
            db.update("""
                    INSERT INTO report.reports
                        (id, user_id, description, category_code, latitude, longitude, severity, priority, status, workflow_validation_revision)
                    VALUES (?, ?, 'Signalement corrigé avec preuve outbox', 'WASTE', 33.59, -7.62, 'MEDIUM', 'P3', 'ASSIGNED', 1)
                    """, outboxRecoverableId, ownerId);
            db.update("""
                    INSERT INTO report.event_outbox (event_id, report_id, routing_key, body)
                    VALUES (?, ?, 'report.created', ?)
                    """, UUID.randomUUID(), outboxRecoverableId,
                    "{\"eventType\":\"ReportCreated\",\"data\":{\"reportId\":\"" + outboxRecoverableId
                            + "\",\"citizenCategoryCode\":\"POTHOLE\"}}");

            // 3. Unvalidated historical report with citizen-selected category POTHOLE.
            db.update("""
                    INSERT INTO report.reports
                        (id, user_id, description, category_code, latitude, longitude, status, workflow_validation_revision)
                    VALUES (?, ?, 'Nid-de-poule en attente', 'POTHOLE', 33.59, -7.62, 'AWAITING_VALIDATION', 0)
                    """, unvalidatedWithCategoryId, ownerId);

            // 4. Unvalidated historical report with no category selected.
            db.update("""
                    INSERT INTO report.reports
                        (id, user_id, description, category_code, latitude, longitude, status, workflow_validation_revision)
                    VALUES (?, ?, 'Sans catégorie', NULL, 33.59, -7.62, 'SUBMITTED', 0)
                    """, unvalidatedWithoutCategoryId, ownerId);

            // 5. Historical report already in terminal REJECTED state without outbox citizenCategoryCode.
            db.update("""
                    INSERT INTO report.reports
                        (id, user_id, description, category_code, latitude, longitude, status, workflow_validation_revision)
                    VALUES (?, ?, 'Signalement rejeté historique', 'WASTE', 33.59, -7.62, 'REJECTED', 0)
                    """, rejectedHistoricalId, ownerId);

            // Now apply V6 migration.
            Flyway.configure()
                    .dataSource(url, "report_test", REPORT_PASSWORD.toString())
                    .schemas("report")
                    .locations("classpath:db/migration")
                    .load()
                    .migrate();

            // Staff-corrected historical report MUST NOT misrepresent WASTE as citizen selection.
            var staffCorrected = db.queryForMap(
                    "SELECT category_code, citizen_category_code, citizen_category_provenance FROM report.reports WHERE id = ?",
                    staffCorrectedId);
            assertThat(staffCorrected.get("category_code")).isEqualTo("WASTE");
            assertThat(staffCorrected.get("citizen_category_code")).isNull();
            assertThat(staffCorrected.get("citizen_category_provenance")).isEqualTo("UNKNOWN_HISTORICAL");

            // Authoritative outbox evidence recovers original POTHOLE while keeping staff-validated WASTE.
            var outboxRecovered = db.queryForMap(
                    "SELECT category_code, citizen_category_code, citizen_category_provenance FROM report.reports WHERE id = ?",
                    outboxRecoverableId);
            assertThat(outboxRecovered.get("category_code")).isEqualTo("WASTE");
            assertThat(outboxRecovered.get("citizen_category_code")).isEqualTo("POTHOLE");
            assertThat(outboxRecovered.get("citizen_category_provenance")).isEqualTo("RECOVERED_FROM_OUTBOX");

            // Unvalidated row recovers citizen selection accurately.
            var unvalidatedWithCat = db.queryForMap(
                    "SELECT category_code, citizen_category_code, citizen_category_provenance FROM report.reports WHERE id = ?",
                    unvalidatedWithCategoryId);
            assertThat(unvalidatedWithCat.get("category_code")).isEqualTo("POTHOLE");
            assertThat(unvalidatedWithCat.get("citizen_category_code")).isEqualTo("POTHOLE");
            assertThat(unvalidatedWithCat.get("citizen_category_provenance")).isEqualTo("RECOVERED_UNVALIDATED_ROW");

            // Unvalidated row with NULL category marks CITIZEN_UNSELECTED.
            var unvalidatedWithoutCat = db.queryForMap(
                    "SELECT category_code, citizen_category_code, citizen_category_provenance FROM report.reports WHERE id = ?",
                    unvalidatedWithoutCategoryId);
            assertThat(unvalidatedWithoutCat.get("category_code")).isNull();
            assertThat(unvalidatedWithoutCat.get("citizen_category_code")).isNull();
            assertThat(unvalidatedWithoutCat.get("citizen_category_provenance")).isEqualTo("CITIZEN_UNSELECTED");

            // Terminal historical row without authoritative outbox remains NULL / UNKNOWN_HISTORICAL.
            var rejectedRow = db.queryForMap(
                    "SELECT category_code, citizen_category_code, citizen_category_provenance FROM report.reports WHERE id = ?",
                    rejectedHistoricalId);
            assertThat(rejectedRow.get("category_code")).isEqualTo("WASTE");
            assertThat(rejectedRow.get("citizen_category_code")).isNull();
            assertThat(rejectedRow.get("citizen_category_provenance")).isEqualTo("UNKNOWN_HISTORICAL");

            // Subsequent staff validation via ReportProjection updates category_code to WASTE while preserving citizen_category_code = POTHOLE.
            var projection = new ReportProjection(db);
            projection.apply(new ReportProjectionEvent(
                    UUID.randomUUID(), unvalidatedWithCategoryId, 1L, ReportProjectionEvent.Facet.VALIDATION,
                    OffsetDateTime.of(2026, 12, 22, 18, 0, 0, 0, ZoneOffset.UTC),
                    null, null, null,
                    "WASTE", Report.Severity.HIGH, Report.Priority.P2,
                    null, null, null, 1, new byte[0]));

            var afterValidation = db.queryForMap(
                    "SELECT category_code, citizen_category_code, citizen_category_provenance FROM report.reports WHERE id = ?",
                    unvalidatedWithCategoryId);
            assertThat(afterValidation.get("category_code")).isEqualTo("WASTE");
            assertThat(afterValidation.get("citizen_category_code")).isEqualTo("POTHOLE");
            assertThat(afterValidation.get("citizen_category_provenance")).isEqualTo("RECOVERED_UNVALIDATED_ROW");
        }
    }
}

package ma.civicsignal.reportservice;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.within;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.entity.Attachment;
import ma.civicsignal.reportservice.entity.Category;
import ma.civicsignal.reportservice.entity.Report;
import ma.civicsignal.reportservice.repository.AttachmentRepository;
import ma.civicsignal.reportservice.repository.CategoryRepository;
import ma.civicsignal.reportservice.repository.ReportRepository;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

@Testcontainers
class ReportSchemaTest {
    private static final String REPORT_PASSWORD = UUID.randomUUID().toString();
    private static final double LATITUDE = 33.59;
    private static final double LONGITUDE = -7.62;

    @Container
    private static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer(DockerImageName.parse(
            "postgis/postgis:17-3.7@sha256:0ea2759d63dae90e778f689bb65b5bc698929697ee188a1ca0aba104b3772264")
            .asCompatibleSubstituteFor("postgres"))
            .withDatabaseName("postgres")
            .withUsername("bootstrap_admin")
            .withPassword(UUID.randomUUID().toString());

    @BeforeAll
    static void provisionDatabaseAsInfrastructureDoes() throws SQLException {
        try (var admin = DriverManager.getConnection(POSTGRES.getJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword());
             var ddl = admin.createStatement()) {
            ddl.execute("CREATE ROLE report_test LOGIN NOSUPERUSER PASSWORD '" + REPORT_PASSWORD + "'");
            ddl.execute("CREATE DATABASE report_db OWNER report_test TEMPLATE template0");
            ddl.execute("REVOKE CONNECT, TEMPORARY ON DATABASE report_db FROM PUBLIC");
        }
        try (var database = DriverManager.getConnection(reportJdbcUrl(), POSTGRES.getUsername(), POSTGRES.getPassword());
             var ddl = database.createStatement()) {
            ddl.execute("CREATE EXTENSION postgis WITH SCHEMA public");
        }
    }

    @Test
    void migratesAsReportOwnerAndPreservesDataOnRestart() throws Exception {
        UUID owner = UUID.randomUUID();
        UUID reportId;
        UUID attachmentId;
        List<Integer> initialChecksums;
        try (var app = startReportService()) {
            var db = app.getBean(JdbcTemplate.class);
            initialChecksums = assertMigrationHistory(db);
            assertHealth(app);
            var category = app.getBean(CategoryRepository.class)
                    .saveAndFlush(new Category("POTHOLE", "Nid-de-poule", true));
            var reports = app.getBean(ReportRepository.class);
            var report = reports.saveAndFlush(new Report(owner, "Chaussée dégradée", category, LATITUDE, LONGITUDE));
            reportId = report.getId();
            attachmentId = app.getBean(AttachmentRepository.class).saveAndFlush(
                    new Attachment(report, "reports/test/photo.webp", "photo.webp", "image/webp", 5_242_880)).getId();
            var attachments = app.getBean(AttachmentRepository.class);
            assertThat(attachments.findOwnedObjectKey(attachmentId, reportId, owner)).contains("reports/test/photo.webp");
            assertThat(attachments.findOwnedObjectKey(attachmentId, reportId, UUID.randomUUID())).isEmpty();
            assertThat(attachments.findOwnedObjectKey(attachmentId, UUID.randomUUID(), owner)).isEmpty();

            assertThat(reports.findByIdAndOwnerId(reportId, UUID.randomUUID())).isEmpty();
            assertThat(db.queryForObject("""
                    SELECT public.ST_SRID(location) FROM report.reports WHERE id = ?
                    """, Integer.class, reportId)).isEqualTo(4326);
            assertThat(db.queryForObject("""
                    SELECT public.ST_AsText(location::public.geometry) FROM report.reports WHERE id = ?
                    """, String.class, reportId)).isEqualTo("POINT(-7.62 33.59)");

            assertConstraints(db, reportId);
            db.update("UPDATE report.reports SET longitude = -7.63 WHERE id = ?", reportId);
            assertThat(db.queryForObject("""
                    SELECT public.ST_X(location::public.geometry) FROM report.reports WHERE id = ?
                    """, Double.class, reportId)).isEqualTo(-7.63);
            assertSpatialQueries(app, owner, reportId);
        }

        try (var app = startReportService()) {
            assertThat(assertMigrationHistory(app.getBean(JdbcTemplate.class))).isEqualTo(initialChecksums);
            assertHealth(app);
            var report = app.getBean(ReportRepository.class).findByIdAndOwnerId(reportId, owner).orElseThrow();
            assertThat(report.getDescription()).isEqualTo("Chaussée dégradée");
            assertThat(report.getStatus()).isEqualTo(Report.Status.SUBMITTED);
            assertThat(report.getLongitude()).isEqualTo(-7.63);
            assertThat(app.getBean(CategoryRepository.class).findById("POTHOLE").orElseThrow().isActive()).isTrue();
            assertThat(app.getBean(AttachmentRepository.class).findById(attachmentId).orElseThrow().getObjectKey())
                    .isEqualTo("reports/test/photo.webp");
        }
    }

    private static String reportJdbcUrl() {
        return "jdbc:postgresql://" + POSTGRES.getHost() + ":" + POSTGRES.getMappedPort(5432) + "/report_db";
    }

    private ConfigurableApplicationContext startReportService() {
        return new SpringApplicationBuilder(ReportServiceApplication.class).run(
                "--spring.config.location=classpath:/application.yml",
                "--spring.config.import=",
                "--spring.datasource.url=" + reportJdbcUrl(),
                "--spring.datasource.username=report_test",
                "--spring.datasource.password=" + REPORT_PASSWORD,
                "--server.port=0",
                "--eureka.client.enabled=false",
                "--spring.cloud.discovery.enabled=false");
    }

    private List<Integer> assertMigrationHistory(JdbcTemplate db) {
        assertThat(db.queryForObject("SELECT current_database()", String.class)).isEqualTo("report_db");
        assertThat(db.queryForObject("SELECT current_user", String.class)).isEqualTo("report_test");
        assertThat(db.queryForObject("SELECT public.postgis_lib_version()", String.class)).startsWith("3.7");
        assertThat(db.queryForList("""
                SELECT version FROM report.flyway_schema_history
                WHERE success AND version IS NOT NULL ORDER BY installed_rank
                """, String.class)).containsExactly("1", "2");
        return db.queryForList("""
                SELECT checksum FROM report.flyway_schema_history WHERE version IS NOT NULL ORDER BY installed_rank
                """, Integer.class);
    }

    private void assertHealth(ConfigurableApplicationContext app) throws Exception {
        int port = ((WebServerApplicationContext) app).getWebServer().getPort();
        var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/actuator/health"))
                .timeout(Duration.ofSeconds(5)).build();
        try (var client = HttpClient.newHttpClient()) {
            var response = client.send(request, HttpResponse.BodyHandlers.ofString());
            assertThat(response.statusCode()).isEqualTo(200);
            assertThat(response.body()).contains("\"status\":\"UP\"");
        }
    }

    private void assertConstraints(JdbcTemplate db, UUID reportId) {
        for (double value : new double[]{-90.01, 90.01, Double.NaN, Double.POSITIVE_INFINITY}) {
            assertSqlState("23514", () -> db.update("UPDATE report.reports SET latitude = ? WHERE id = ?", value, reportId));
        }
        for (double value : new double[]{-180.01, 180.01, Double.NEGATIVE_INFINITY}) {
            assertSqlState("23514", () -> db.update("UPDATE report.reports SET longitude = ? WHERE id = ?", value, reportId));
        }
        assertSqlState("23502", () -> db.update("UPDATE report.reports SET longitude = NULL WHERE id = ?", reportId));
        assertSqlState("23514", () -> db.update("UPDATE report.reports SET description = E' \\t' WHERE id = ?", reportId));
        assertSqlState("23503", () -> db.update("""
                UPDATE report.reports SET category_code = 'UNREGISTERED' WHERE id = ?
                """, reportId));
        assertSqlState("23514", () -> db.update("UPDATE report.reports SET status = 'INVALID' WHERE id = ?", reportId));
        assertSqlState("23503", () -> db.update("UPDATE report.attachments SET report_id = ?", UUID.randomUUID()));
        assertSqlState("23514", () -> db.update("UPDATE report.attachments SET size_bytes = 5242881"));
        assertSqlState("23514", () -> db.update("UPDATE report.attachments SET content_type = 'text/plain'"));
        assertSqlState("23505", () -> db.update("""
                INSERT INTO report.attachments (id, report_id, object_key, file_name, content_type, size_bytes)
                SELECT gen_random_uuid(), report_id, object_key, file_name, content_type, size_bytes
                FROM report.attachments
                """));
    }

    private void assertSpatialQueries(ConfigurableApplicationContext app, UUID owner, UUID distantId) {
        var reports = app.getBean(ReportRepository.class);
        var center = reports.saveAndFlush(new Report(owner, "Center", null, LATITUDE, LONGITUDE));
        var edge = reports.saveAndFlush(new Report(owner, "Corner", null, LATITUDE, LONGITUDE + .001));
        var pole = reports.saveAndFlush(new Report(owner, "WGS84 boundary", null, 90, -180));
        Instant from = Instant.now().minusSeconds(60);
        Instant to = from.plusSeconds(120);
        var nearby = reports.findNearby(LATITUDE, LONGITUDE, 100, from, to, null, 10);
        assertThat(nearby).extracting(ReportRepository.NearbyReport::getReportId)
                .containsExactly(center.getId(), edge.getId());
        assertThat(nearby.getFirst().getDistanceMeters()).isZero();
        assertThat(nearby.getLast().getDistanceMeters()).isCloseTo(92.8, within(1.0));
        assertThat(nearby.getLast().getCreatedAt()).isBetween(from, to);
        assertThat(reports.findNearby(LATITUDE, LONGITUDE, 90, from, to, center.getId(), 10)).isEmpty();
        assertThat(reports.findNearby(LATITUDE, LONGITUDE, 100, from, to, center.getId(), 1))
                .extracting(ReportRepository.NearbyReport::getReportId).containsExactly(edge.getId());
        assertThat(reports.findNearby(LATITUDE, LONGITUDE, 100, from.minusSeconds(10), from, null, 10)).isEmpty();

        var justOutside = reports.saveAndFlush(new Report(owner, "Outside bounds", null,
                LATITUDE, LONGITUDE + .001000001));
        var bounded = reports.findWithinBounds(LONGITUDE - .001, LATITUDE - .001, LONGITUDE + .001, LATITUDE, 10);
        assertThat(bounded).extracting(Report::getId).containsExactlyInAnyOrder(center.getId(), edge.getId())
                .doesNotContain(distantId, pole.getId(), justOutside.getId());
        assertThat(reports.findWithinBounds(LONGITUDE - .001, LATITUDE - .001, LONGITUDE + .001, LATITUDE, 1))
                .hasSize(1);

        var db = app.getBean(JdbcTemplate.class);
        new TransactionTemplate(app.getBean(PlatformTransactionManager.class)).executeWithoutResult(transaction -> {
            db.execute("SET LOCAL enable_seqscan = off");
            assertThat(db.queryForList("""
                    EXPLAIN SELECT id FROM report.reports
                    WHERE public.ST_DWithin(location, 'SRID=4326;POINT(-7.62 33.59)'::public.geography, 100)
                    """, String.class)).anyMatch(line -> line.contains("reports_location_gist"));
            assertThat(db.queryForList("""
                    EXPLAIN SELECT id FROM report.reports
                    WHERE public.ST_Intersects(location::public.geometry,
                                               public.ST_MakeEnvelope(-7.621, 33.589, -7.619, 33.59, 4326))
                    """, String.class)).anyMatch(line -> line.contains("reports_bounds_gist"));
        });
    }

    private void assertSqlState(String expected, Runnable operation) {
        var exception = assertThrows(DataAccessException.class, operation::run);
        assertThat(exception.getMostSpecificCause()).isInstanceOfSatisfying(SQLException.class,
                sql -> assertThat(sql.getSQLState()).isEqualTo(expected));
    }
}

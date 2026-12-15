package ma.civicsignal.reportservice;

import io.minio.MakeBucketArgs;
import io.minio.MinioClient;
import io.minio.admin.MinioAdminClient;
import io.minio.admin.UserInfo;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.time.Duration;
import java.util.UUID;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.containers.wait.strategy.Wait;
import org.testcontainers.postgresql.PostgreSQLContainer;
import org.testcontainers.utility.DockerImageName;

public final class ReportTestFixtures {
    public static final String REPORT_USER = "report_test";
    public static final String PHOTO_BUCKET = "civicsignal-report-photos";
    public static final String PHOTO_USER = "test-report-storage";
    private static final String ROOT_USER = "test-bootstrap";
    private static final String ROOT_SECRET = UUID.randomUUID().toString();

    private ReportTestFixtures() {
    }

    public static PostgreSQLContainer postgres() {
        return new PostgreSQLContainer(DockerImageName.parse(
                "postgis/postgis:17-3.7@sha256:0ea2759d63dae90e778f689bb65b5bc698929697ee188a1ca0aba104b3772264")
                .asCompatibleSubstituteFor("postgres"))
                .withDatabaseName("postgres")
                .withUsername("bootstrap_admin")
                .withPassword(UUID.randomUUID().toString());
    }

    public static void provisionReportDatabase(PostgreSQLContainer container, UUID password) throws SQLException {
        try (var admin = DriverManager.getConnection(container.getJdbcUrl(), container.getUsername(), container.getPassword());
             var ddl = admin.createStatement()) {
            ddl.execute("CREATE ROLE " + REPORT_USER + " LOGIN NOSUPERUSER PASSWORD '" + password + "'");
            ddl.execute("CREATE DATABASE report_db OWNER " + REPORT_USER + " TEMPLATE template0");
            ddl.execute("REVOKE CONNECT, TEMPORARY ON DATABASE report_db FROM PUBLIC");
        }
        try (var db = DriverManager.getConnection(reportJdbcUrl(container), container.getUsername(), container.getPassword());
             var ddl = db.createStatement()) {
            ddl.execute("CREATE EXTENSION postgis WITH SCHEMA public");
        }
    }

    public static String reportJdbcUrl(PostgreSQLContainer container) {
        return "jdbc:postgresql://" + container.getHost() + ":" + container.getMappedPort(5432) + "/report_db";
    }

    public static GenericContainer<?> minio() {
        return new GenericContainer<>(DockerImageName.parse("civicsignal/minio:RELEASE.2025-10-15T17-29-55Z"))
                .withEnv("MINIO_ROOT_USER", ROOT_USER)
                .withEnv("MINIO_ROOT_PASSWORD", ROOT_SECRET)
                .withCommand("server", "/data")
                .withExposedPorts(9000)
                .waitingFor(Wait.forHttp("/minio/health/ready").forPort(9000).withStartupTimeout(Duration.ofSeconds(60)));
    }

    public static void provisionPhotoBucket(GenericContainer<?> container, UUID password) throws Exception {
        String endpoint = photoEndpoint(container);
        try (var root = minioRoot(container)) {
            root.makeBucket(MakeBucketArgs.builder().bucket(PHOTO_BUCKET).build());
        }
        var admin = MinioAdminClient.builder().endpoint(endpoint).credentials(ROOT_USER, ROOT_SECRET).build();
        String policy = Files.readString(Path.of("../../infrastructure/minio/report-photos-policy.json"));
        admin.addCannedPolicy("report-photos-test", policy);
        admin.addUser(PHOTO_USER, UserInfo.Status.ENABLED, password.toString(), null, null);
        admin.setPolicy(PHOTO_USER, false, "report-photos-test");
    }

    public static MinioClient minioRoot(GenericContainer<?> container) {
        return MinioClient.builder().endpoint(photoEndpoint(container)).credentials(ROOT_USER, ROOT_SECRET)
                .region("us-east-1").build();
    }

    public static String photoEndpoint(GenericContainer<?> container) {
        return "http://" + container.getHost() + ":" + container.getMappedPort(9000);
    }
}

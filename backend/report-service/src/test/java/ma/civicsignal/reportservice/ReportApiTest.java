package ma.civicsignal.reportservice;

import static org.assertj.core.api.Assertions.assertThat;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import com.sun.net.httpserver.HttpServer;
import io.minio.ListObjectsArgs;
import io.minio.MinioClient;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpRequest.BodyPublisher;
import java.net.http.HttpRequest.BodyPublishers;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import com.rabbitmq.client.ConnectionFactory;
import ma.civicsignal.reportservice.messaging.ReportOutboxDispatcher;
import ma.civicsignal.reportservice.messaging.Broker;
import ma.civicsignal.reportservice.messaging.ReportProjectionConsumer;
import org.testcontainers.containers.wait.strategy.Wait;
import org.testcontainers.utility.DockerImageName;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.testcontainers.containers.GenericContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers
class ReportApiTest {
    private static final String ISSUER = "https://auth.example.test";
    private static final String AUDIENCE = "report-api-test";
    private static final String BOUNDARY = "report-api-synthetic-multipart";
    private static final String REPORT = """
            {"description":"  Nid de poule à Casablanca  ","latitude":33.59,"longitude":-7.62,"categoryCode":"POTHOLE"}
            """;
    private static final UUID POSTGRES_PASSWORD = UUID.randomUUID();
    private static final UUID PHOTO_PASSWORD = UUID.randomUUID();
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final Map<String, WorkflowReply> WORKFLOW = new ConcurrentHashMap<>();
    private static final Map<String, WorkflowReply> MAP_SCOPE = new ConcurrentHashMap<>();
    private static final Map<String, JsonNode> MAP_REQUESTS = new ConcurrentHashMap<>();
    private static final Map<String, String> AUTH_USERS = new ConcurrentHashMap<>();

    @Container
    private static final PostgreSQLContainer POSTGRES = ReportTestFixtures.postgres();

    @Container
    private static final GenericContainer<?> MINIO = ReportTestFixtures.minio();

    private static final String BROKER_PASSWORD = UUID.randomUUID().toString();
    @Container
    private static final GenericContainer<?> RABBIT = new GenericContainer<>(DockerImageName.parse(
            "rabbitmq:4.2.9-management@sha256:ccc474914a27f60b402c0945847b4b95987968525bc608a25f91b4baab299055"))
            .withEnv("RABBITMQ_DEFAULT_USER", "report_test").withEnv("RABBITMQ_DEFAULT_PASS", BROKER_PASSWORD)
            .withExposedPorts(5672).waitingFor(Wait.forListeningPort());

    private static ConfigurableApplicationContext app;
    private static HttpServer jwks;
    private static HttpClient http;
    private static MinioClient minioRoot;
    private static RSAKey key;
    private static byte[] png;

    @BeforeAll
    static void start() throws Exception {
        ReportTestFixtures.provisionReportDatabase(POSTGRES, POSTGRES_PASSWORD);
        ReportTestFixtures.provisionPhotoBucket(MINIO, PHOTO_PASSWORD);
        minioRoot = ReportTestFixtures.minioRoot(MINIO);
        http = HttpClient.newHttpClient();
        key = new RSAKeyGenerator(2048).keyIDFromThumbprint(true).generate();
        byte[] keys = new JWKSet(key.toPublicJWK()).toString().getBytes(StandardCharsets.UTF_8);
        jwks = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        jwks.createContext("/jwks", exchange -> {
            try (exchange) {
                exchange.getResponseHeaders().set("Content-Type", "application/json");
                exchange.sendResponseHeaders(200, keys.length);
                exchange.getResponseBody().write(keys);
            }
        });
        jwks.createContext("/workflow/cases", exchange -> {
            try (exchange) {
                var reply = WORKFLOW.getOrDefault(exchange.getRequestHeaders().getFirst("Authorization"),
                        new WorkflowReply(403, ""));
                if (!"GET".equals(exchange.getRequestMethod())
                        || !exchange.getRequestURI().getRawQuery().startsWith("reportId=")) {
                    exchange.sendResponseHeaders(400, -1);
                    return;
                }
                byte[] body = reply.body().getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", "application/json");
                exchange.sendResponseHeaders(reply.status(), body.length == 0 ? -1 : body.length);
                exchange.getResponseBody().write(body);
            }
        });
        jwks.createContext("/users/me", exchange -> {
            try (exchange) {
                var body = AUTH_USERS.get(exchange.getRequestHeaders().getFirst("Authorization"));
                if (body == null) {
                    exchange.sendResponseHeaders(503, -1);
                    return;
                }
                byte[] payload = body.getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", "application/json");
                exchange.sendResponseHeaders(200, payload.length);
                exchange.getResponseBody().write(payload);
            }
        });
        jwks.createContext("/internal/workflow/report-map-scope", exchange -> {
            try (exchange) {
                var body = JSON.readTree(exchange.getRequestBody());
                String caller = exchange.getRequestHeaders().getFirst("Authorization");
                MAP_REQUESTS.put(caller, body);
                var reply = MAP_SCOPE.getOrDefault(caller, new WorkflowReply(403, ""));
                if (!"POST".equals(exchange.getRequestMethod()) || !body.path("reportIds").isArray()
                        || body.path("reportIds").size() > 1000) reply = new WorkflowReply(400, "");
                byte[] bytes = reply.body().getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", "application/json");
                exchange.sendResponseHeaders(reply.status(), bytes.length == 0 ? -1 : bytes.length);
                exchange.getResponseBody().write(bytes);
            }
        });
        jwks.start();
        try (var bytes = new ByteArrayOutputStream()) {
            assertThat(ImageIO.write(new BufferedImage(3, 3, BufferedImage.TYPE_INT_RGB), "png", bytes)).isTrue();
            png = bytes.toByteArray();
        }
        app = startApplication();
        db().update("INSERT INTO report.categories (code, label, active) VALUES ('POTHOLE', 'Nid de poule', true), "
                + "('INACTIVE', 'Inactive test category', false)");
    }

    @AfterAll
    static void close() throws Exception {
        if (app != null) {
            app.close();
        }
        if (jwks != null) {
            jwks.stop(0);
        }
        if (http != null) {
            http.close();
        }
        if (minioRoot != null) {
            minioRoot.close();
        }
    }

    @Test
    void staffMapUsesIndexedBoundsAndLiveAuthorizationBeforeReturningCoordinates() throws Exception {
        UUID permitted = UUID.randomUUID(), denied = UUID.randomUUID(), outside = UUID.randomUUID();
        String sql = """
                INSERT INTO report.reports (id,user_id,description,latitude,longitude,category_code,citizen_category_code,created_at)
                VALUES (?, ?, 'Synthetic map marker', ?, ?, 'POTHOLE', 'POTHOLE', '2026-12-10T10:00:00Z')
                """;
        db().update(sql, permitted, UUID.randomUUID(), 31.1, -6.2);
        db().update(sql, denied, UUID.randomUUID(), 31.12, -6.23);
        db().update(sql, outside, UUID.randomUUID(), 30.2, -6.2);
        var staff = token(UUID.randomUUID(), "MANAGER");
        String path = "/reports/map?west=-6.3&south=31.0&east=-6.1&north=31.2";
        String grant = JSON.writeValueAsString(List.of(Map.of("reportId", permitted, "status", "ASSIGNED",
                "categoryCode", "POTHOLE", "priority", "P2")));
        MAP_SCOPE.put("Bearer " + staff, new WorkflowReply(200, grant));
        var result = send(request(path + "&from=2026-12-10&to=2026-12-10&status=ASSIGNED&priority=P2&categoryCode=POTHOLE", staff).GET());
        assertThat(result.statusCode()).isEqualTo(200);
        assertThat(result.headers().firstValue("Cache-Control")).hasValue("no-store");
        var points = JSON.readTree(result.body());
        assertThat(points.size()).isEqualTo(1);
        assertThat(points.get(0).path("reportId").asText()).isEqualTo(permitted.toString());
        assertThat(points.get(0).path("latitude").asDouble()).isEqualTo(31.1);
        assertThat(result.body()).doesNotContain(denied.toString(), outside.toString(), "userId", "downloadUrl", "description");
        assertThat(MAP_REQUESTS.get("Bearer " + staff).path("reportIds").toString())
                .contains(permitted.toString(), denied.toString()).doesNotContain(outside.toString());
        assertThat(JSON.readTree(send(request(path + "&priority=P1", staff).GET()).body()).isEmpty()).isTrue();
        MAP_SCOPE.put("Bearer " + staff, new WorkflowReply(200, "[]"));
        assertThat(JSON.readTree(send(request(path + "&from=2026-12-11", staff).GET()).body()).isEmpty()).isTrue();
        assertThat(MAP_REQUESTS.get("Bearer " + staff).path("reportIds").isEmpty()).isTrue();
        assertThat(JSON.readTree(send(request(path, staff).GET()).body()).isEmpty()).isTrue();
        MAP_SCOPE.put("Bearer " + staff, new WorkflowReply(200, grant.replace(permitted.toString(), outside.toString())));
        problem(send(request(path, staff).GET()), 503, "WORKFLOW_UNAVAILABLE");
        MAP_SCOPE.put("Bearer " + staff, new WorkflowReply(503, ""));
        problem(send(request(path, staff).GET()), 503, "WORKFLOW_UNAVAILABLE");
        problem(send(request(path, token(UUID.randomUUID(), "CITIZEN")).GET()), 403, "FORBIDDEN");
        problem(send(request("/reports/map?west=-100&east=5&south=30&north=35", staff).GET()), 400, "MAP_VIEW_TOO_WIDE");
        problem(send(request("/reports/map?west=NaN&east=5&south=30&north=35", staff).GET()), 400, "INVALID_MAP_QUERY");
    }

    @Test
    void submitsAndReloadsWithScopedPhotosAndTracking() throws Exception {
        UUID owner = UUID.randomUUID();
        String ownerToken = token(owner, "CITIZEN");
        String other = token(UUID.randomUUID(), "CITIZEN");
        var submission = send(request("/reports", ownerToken).header("X-User-Id", UUID.randomUUID().toString())
                .header("Content-Type", "multipart/form-data; boundary=" + BOUNDARY)
                .POST(multipart(REPORT, "application/json", List.of(photo("road.png"), photo("side.png")))));
        assertThat(submission.statusCode()).isEqualTo(201);
        var detail = JSON.readTree(submission.body());
        String id = detail.get("id").asText();
        assertThat(submission.headers().firstValue("Location")).contains("/api/reports/" + id);
        assertThat(submission.headers().firstValue("Cache-Control")).contains("no-store");
        assertThat(detail.get("userId").asText()).isEqualTo(owner.toString());
        assertThat(detail.get("description").asText()).isEqualTo("Nid de poule à Casablanca");
        assertThat(detail.get("latitude").asDouble()).isEqualTo(33.59);
        assertThat(detail.get("longitude").asDouble()).isEqualTo(-7.62);
        assertThat(detail.get("categoryCode").asText()).isEqualTo("POTHOLE");
        assertThat(detail.get("status").asText()).isEqualTo("SUBMITTED");
        assertThat(detail.get("statusHistory").size()).isZero();
        assertThat(detail.get("attachments").size()).isEqualTo(2);
        assertThat(submission.body()).doesNotContain("objectKey", "embeddingRef");
        assertThat(objects().stream().filter(object -> object.startsWith("reports/" + id + "/"))).hasSize(2);

        String body = db().queryForObject("SELECT body FROM report.event_outbox WHERE report_id = ?", String.class, UUID.fromString(id));
        var event = JSON.readTree(body);
        assertThat(event.get("eventType").asText()).isEqualTo("ReportCreated");
        assertThat(event.path("data").path("userId").asText()).isEqualTo(owner.toString());
        assertThat(event.path("data").path("reportId").asText()).isEqualTo(id);
        assertThat(event.path("data").path("imageKeys").size()).isEqualTo(2);
        assertThat(body).doesNotContain("downloadUrl", "expiresAt", "X-Amz");
        var eventId = UUID.fromString(event.path("eventId").asText());

        // Broker outage must leave the committed body available for a later dispatch.
        assertThat(RABBIT.execInContainer("rabbitmqctl", "stop_app").getExitCode()).isZero();
        try {
            org.junit.jupiter.api.Assertions.assertThrows(Exception.class,
                    () -> app.getBean(ReportOutboxDispatcher.class).dispatchOne());
            assertThat(db().queryForObject("SELECT published_at IS NULL FROM report.event_outbox WHERE event_id = ?",
                    Boolean.class, eventId)).isTrue();
        } finally {
            assertThat(RABBIT.execInContainer("rabbitmqctl", "start_app").getExitCode()).isZero();
        }

        app.close();
        app = startApplication();
        var factory = new ConnectionFactory();
        factory.setHost(RABBIT.getHost()); factory.setPort(RABBIT.getMappedPort(5672));
        factory.setUsername("report_test"); factory.setPassword(BROKER_PASSWORD);
        try (var conn = factory.newConnection(); var channel = conn.createChannel()) {
            channel.exchangeDeclare("civicsignal.events", "topic", true);
            // A broker confirmation without a route is NOT a successful dispatch.
            org.junit.jupiter.api.Assertions.assertThrows(Exception.class,
                    () -> app.getBean(ReportOutboxDispatcher.class).dispatchOne());
            assertThat(db().queryForObject("SELECT published_at IS NULL FROM report.event_outbox WHERE event_id = ?",
                    Boolean.class, eventId)).isTrue();
            channel.queueDeclare("test.report.created", true, false, false, java.util.Map.of("x-queue-type", "quorum"));
            channel.queueBind("test.report.created", "civicsignal.events", "report.created");
            assertThat(app.getBean(ReportOutboxDispatcher.class).dispatchOne()).isTrue();
            assertThat(app.getBean(ReportOutboxDispatcher.class).dispatchOne()).isFalse();
            var delivery = channel.basicGet("test.report.created", true);
            assertThat(delivery).isNotNull();
            assertThat(delivery.getProps().getMessageId()).isEqualTo(eventId.toString());
            assertThat(delivery.getProps().getDeliveryMode()).isEqualTo(2);
            assertThat(new String(delivery.getBody(), StandardCharsets.UTF_8)).isEqualTo(body);
            assertThat(db().queryForObject("SELECT published_at IS NOT NULL FROM report.event_outbox WHERE event_id = ?",
                    Boolean.class, eventId)).isTrue();
            assertThat(channel.basicGet("test.report.created", true)).isNull();
        }
        var reloaded = send(request("/reports/" + id, ownerToken).GET());
        assertThat(reloaded.statusCode()).isEqualTo(200);
        var fresh = JSON.readTree(reloaded.body());
        assertThat(fresh.get("attachments").size()).isEqualTo(2);
        var attachment = fresh.get("attachments").get(0);
        assertThat(attachment.get("id").asText()).isNotBlank();
        assertThat(attachment.get("contentType").asText()).isEqualTo("image/png");
        assertThat(attachment.get("sizeBytes").asLong()).isEqualTo(png.length);
        assertThat(Instant.parse(attachment.get("expiresAt").asText())).isAfter(Instant.now());
        var download = http.send(HttpRequest.newBuilder(URI.create(attachment.get("downloadUrl").asText()))
                .timeout(Duration.ofSeconds(10)).GET().build(), HttpResponse.BodyHandlers.ofByteArray());
        assertThat(download.statusCode()).isEqualTo(200);
        assertThat(download.body()).isEqualTo(png);

        var denied = problem(send(request("/reports/" + id, other).GET()), 404, "REPORT_NOT_FOUND");
        var missing = problem(send(request("/reports/" + UUID.randomUUID(), other).GET()), 404, "REPORT_NOT_FOUND");
        assertThat(denied.get("detail")).isEqualTo(missing.get("detail"));
        problem(send(request("/reports/" + id, null).GET()), 401, "UNAUTHENTICATED");
        problem(send(request("/reports/" + id, token(owner, "MANAGER")).GET()), 403, "FORBIDDEN");
        assertThat(page("/reports/my", other).get("totalItems").asInt()).isZero();

        var page = page("/reports/my?status=SUBMITTED&sort=updatedAt,asc&page=0&size=1", ownerToken);
        assertThat(page.get("items").get(0).get("id").asText()).isEqualTo(id);
        assertThat(page.get("items").get(0).has("attachments")).isFalse();
        assertThat(page.get("page").asInt()).isZero();
        assertThat(page.get("size").asInt()).isEqualTo(1);
        assertThat(page.get("totalItems").asInt()).isEqualTo(1);
        assertThat(page.get("totalPages").asInt()).isEqualTo(1);
        db().update("UPDATE report.reports SET status = 'IN_PROGRESS' WHERE id = ?", UUID.fromString(id));
        assertThat(page("/reports/my?status=SUBMITTED", ownerToken).get("items").size()).isZero();
        assertThat(page("/reports/my?status=IN_PROGRESS", ownerToken).get("items").get(0).get("status").asText())
                .isEqualTo("IN_PROGRESS");
    }

    @Test
    void staffDetailRequiresLiveWorkflowAuthorizationAndKeepsPhotosPrivate() throws Exception {
        String citizen = token(UUID.randomUUID(), "CITIZEN");
        var submitted = post(citizen, REPORT, "application/json", List.of(photo("staff-review.png")));
        assertThat(submitted.statusCode()).isEqualTo(201);
        String reportId = JSON.readTree(submitted.body()).path("id").asText();
        String path = "/reports/" + reportId;
        String manager = token(UUID.randomUUID(), "MANAGER");
        String admin = token(UUID.randomUUID(), "ADMIN");
        String firstAgent = token(UUID.randomUUID(), "AGENT");
        String replacement = token(UUID.randomUUID(), "AGENT");
        String otherManager = token(UUID.randomUUID(), "MANAGER");
        var allowed = new WorkflowReply(200, JSON.writeValueAsString(Map.of("id", UUID.randomUUID(),
                "reportId", reportId, "status", "ASSIGNED")));
        for (String staff : List.of(manager, admin, firstAgent)) {
            WORKFLOW.put("Bearer " + staff, allowed);
            var detail = send(request(path, staff).GET());
            assertThat(detail.statusCode()).isEqualTo(200);
            assertThat(detail.headers().firstValue("Cache-Control")).contains("no-store");
            var attachment = JSON.readTree(detail.body()).path("attachments").get(0);
            var url = URI.create(attachment.path("downloadUrl").asText());
            var signed = http.send(HttpRequest.newBuilder(url).GET().build(), HttpResponse.BodyHandlers.ofByteArray());
            assertThat(signed.statusCode()).isEqualTo(200);
            assertThat(signed.body()).isEqualTo(png);
            assertThat(Instant.parse(attachment.path("expiresAt").asText()))
                    .isBetween(Instant.now(), Instant.now().plusSeconds(60));
            var unsigned = http.send(HttpRequest.newBuilder(url.resolve(url.getRawPath())).GET().build(),
                    HttpResponse.BodyHandlers.discarding());
            assertThat(unsigned.statusCode()).isEqualTo(403);
        }
        var denied = problem(send(request(path, otherManager).GET()), 403, "FORBIDDEN");
        assertThat(denied.has("attachments")).isFalse();
        problem(send(request(path, replacement).GET()), 403, "FORBIDDEN");
        WORKFLOW.remove("Bearer " + firstAgent);
        WORKFLOW.put("Bearer " + replacement, allowed);
        problem(send(request(path, firstAgent).GET()), 403, "FORBIDDEN");
        assertThat(send(request(path, replacement).GET()).statusCode()).isEqualTo(200);
        WORKFLOW.remove("Bearer " + replacement);
        problem(send(request(path, replacement).GET()), 403, "FORBIDDEN");

        WORKFLOW.put("Bearer " + manager, new WorkflowReply(404, ""));
        problem(send(request(path, manager).GET()), 404, "REPORT_NOT_FOUND");
        WORKFLOW.put("Bearer " + manager, new WorkflowReply(200, "{\"id\":\"wrong\",\"reportId\":\"other\"}"));
        problem(send(request(path, manager).GET()), 503, "WORKFLOW_UNAVAILABLE");
        WORKFLOW.put("Bearer " + manager, new WorkflowReply(200, "{malformed"));
        problem(send(request(path, manager).GET()), 503, "WORKFLOW_UNAVAILABLE");
        WORKFLOW.put("Bearer " + manager, new WorkflowReply(503, ""));
        problem(send(request(path, manager).GET()), 503, "WORKFLOW_UNAVAILABLE");
        assertThat(send(request(path, citizen).GET()).statusCode()).isEqualTo(200);
        problem(send(request(path, token(UUID.randomUUID(), "CITIZEN")).GET()), 404, "REPORT_NOT_FOUND");
    }

    private record WorkflowReply(int status, String body) {}

    @Test
    void activeCategoryCatalogIsAuthenticatedAndOmitsInactiveCategories() throws Exception {
        var citizen = token(UUID.randomUUID(), "CITIZEN");
        var response = send(request("/categories", citizen).GET());
        assertThat(response.statusCode()).isEqualTo(200);
        var categories = JSON.readTree(response.body());
        assertThat(categories.isArray()).isTrue();
        assertThat(categories.size()).isEqualTo(1);
        assertThat(categories.get(0).path("code").asText()).isEqualTo("POTHOLE");
        assertThat(categories.get(0).path("active").asBoolean()).isTrue();
        problem(send(request("/categories", null).GET()), 401, "UNAUTHENTICATED");
    }

    @Test
    void rejectsInvalidMultipartMetadataFilesAndQueries() throws Exception {
        String citizen = token(UUID.randomUUID(), "CITIZEN");
        long baseline = countReports();
        var before = objects();
        var photos = List.of(photo("valid.png"));
        problem(post(citizen, REPORT.replace("33.59", "90.001"), "application/json", photos), 400, "VALIDATION_ERROR");
        problem(post(citizen, REPORT.replace("-7.62", "null"), "application/json", photos), 400, "VALIDATION_ERROR");
        problem(post(citizen, REPORT.replace("33.59", "\"33.59\""), "application/json", photos), 400, "INVALID_BODY");
        problem(post(citizen, REPORT.replace("  Nid de poule à Casablanca  ", " "), "application/json", photos),
                400, "VALIDATION_ERROR");
        problem(post(citizen, REPORT.replace("POTHOLE", "INACTIVE"), "application/json", photos), 400, "INVALID_CATEGORY");
        problem(post(citizen, REPORT.replace("POTHOLE", "UNKNOWN"), "application/json", photos), 400, "INVALID_CATEGORY");
        String spoofed = REPORT.strip().substring(1);
        problem(post(citizen, "{\"userId\":\"" + UUID.randomUUID() + "\"," + spoofed, "application/json", photos),
                400, "INVALID_BODY");
        problem(post(citizen, REPORT, "text/plain", photos), 415, "UNSUPPORTED_MEDIA_TYPE");
        problem(post(citizen, REPORT, "application/json", List.of()), 400, "INVALID_MULTIPART");
        problem(post(citizen, REPORT, "application/json", java.util.Collections.nCopies(6, photo("valid.png"))),
                400, "INVALID_PHOTO_COUNT");
        problem(post(citizen, REPORT, "application/json", List.of(new Upload("wrong.jpg", "image/jpeg", png))),
                415, "UNSUPPORTED_IMAGE");
        problem(post(citizen, REPORT, "application/json", List.of(new Upload("huge.png", "image/png", new byte[5 * 1024 * 1024 + 1]))),
                413, "PAYLOAD_TOO_LARGE");
        var largePart = new Upload("large.png", "image/png", new byte[4_600_000]);
        problem(post(citizen, REPORT, "application/json", java.util.Collections.nCopies(6, largePart)), 413, "PAYLOAD_TOO_LARGE");
        problem(send(request("/reports/my?size=101", citizen).GET()), 400, "INVALID_QUERY");
        problem(send(request("/reports/my?sort=description,asc", citizen).GET()), 400, "INVALID_QUERY");
        problem(send(request("/reports/my?status=INVALID", citizen).GET()), 400, "INVALID_QUERY");
        assertThat(countReports()).isEqualTo(baseline);
        assertThat(objects()).containsExactlyElementsOf(before);
    }

    @Test
    void rollsBackRowsAndRemovesTheUploadedBatchOnAnAttachmentWriteFailure() throws Exception {
        var before = objects();
        long baseline = countReports();
        long eventCount = db().queryForObject("SELECT count(*) FROM report.event_outbox", Long.class);
        long attachmentCount = db().queryForObject("SELECT count(*) FROM report.attachments", Long.class);
        db().execute("""
                CREATE FUNCTION report.reject_fixture_attachment() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    IF NEW.file_name = 'reject-db.png' THEN
                        RAISE EXCEPTION 'synthetic attachment failure' USING ERRCODE = '23514';
                    END IF;
                    RETURN NEW;
                END $$;
                """);
        db().execute("""
                CREATE TRIGGER reject_fixture_attachment BEFORE INSERT ON report.attachments
                FOR EACH ROW EXECUTE FUNCTION report.reject_fixture_attachment()
                """);
        try {
            var citizen = token(UUID.randomUUID(), "CITIZEN");
            problem(post(citizen, REPORT, "application/json", List.of(photo("valid.png"), photo("reject-db.png"))),
                    500, "PERSISTENCE_ERROR");
            assertThat(countReports()).isEqualTo(baseline);
            assertThat(db().queryForObject("SELECT count(*) FROM report.event_outbox", Long.class)).isEqualTo(eventCount);
            assertThat(db().queryForObject("SELECT count(*) FROM report.attachments", Long.class)).isEqualTo(attachmentCount);
            assertThat(objects()).containsExactlyElementsOf(before);
            assertThat(page("/reports/my", citizen).get("totalItems").asInt()).isZero();
        } finally {
            db().execute("DROP TRIGGER reject_fixture_attachment ON report.attachments");
            db().execute("DROP FUNCTION report.reject_fixture_attachment()");
        }
    }

    @Test
    void administersCategoriesOnlyForLiveAdminsAndAuditsActualChanges() throws Exception {
        UUID actor = UUID.randomUUID();
        String admin = token(actor, "ADMIN");
        String manager = token(UUID.randomUUID(), "MANAGER");
        String citizen = token(UUID.randomUUID(), "CITIZEN");
        String code = "ADMIN_TEST";
        String input = categoryJson(code, "  Panne locale  ", false);
        AUTH_USERS.put("Bearer " + admin, liveUser(actor, true, "ADMIN"));
        try {
            problem(send(request("/categories/admin", citizen).GET()), 403, "FORBIDDEN");
            problem(categoryWrite("POST", "/categories", manager, input), 403, "FORBIDDEN");
            problem(categoryWrite("POST", "/categories", admin, categoryJson("bad-code", "Libellé", true)),
                    400, "VALIDATION_ERROR");
            var createdResponse = categoryWrite("POST", "/categories", admin, input);
            assertThat(createdResponse.statusCode()).isEqualTo(201);
            var created = JSON.readTree(createdResponse.body());
            assertThat(created.path("label").asText()).isEqualTo("Panne locale");
            UUID id = UUID.fromString(created.path("id").asText());
            String path = "/categories/" + id;
            problem(categoryWrite("POST", "/categories", admin, input), 409, "CATEGORY_CODE_CONFLICT");
            problem(categoryWrite("PUT", path, admin, categoryJson("CHANGED", "Panne locale", true)),
                    409, "CATEGORY_CODE_IMMUTABLE");
            problem(categoryWrite("PUT", "/categories/" + UUID.randomUUID(), admin, input),
                    404, "CATEGORY_NOT_FOUND");
            assertThat(page("/categories", citizen).toString()).doesNotContain(code);
            assertThat(page("/categories/admin", admin).path("items").toString()).contains(code, "INACTIVE");
            problem(send(request("/categories/admin?size=101", admin).GET()), 400, "INVALID_QUERY");
            problem(send(request("/categories/admin?page=2147483647&size=100", admin).GET()), 400, "INVALID_QUERY");

            db().update("""
                    INSERT INTO report.reports (id, user_id, description, latitude, longitude, category_code)
                    VALUES (?, ?, 'Historical category fixture', 33.59, -7.62, ?)
                    """, id, actor, code);
            String update = categoryJson(code, "Panne publique", true);
            assertThat(categoryWrite("PUT", path, admin, update).statusCode()).isEqualTo(200);
            assertThat(categoryWrite("PUT", path, admin, update).statusCode()).isEqualTo(200);
            assertThat(page("/categories", citizen).toString()).contains(code);
            assertThat(db().queryForObject("SELECT category_code FROM report.reports WHERE id=?", String.class, id))
                    .isEqualTo(code);
            assertThat(db().queryForList("SELECT operation FROM report.category_audit WHERE category_id=? ORDER BY id",
                    String.class, id)).containsExactly("CREATE", "UPDATE");
            assertThat(db().queryForObject("""
                    SELECT count(*) FROM report.category_audit
                    WHERE category_id=? AND actor_id=? AND previous_label='Panne locale'
                      AND NOT previous_active AND label='Panne publique' AND active
                    """, Long.class, id, actor)).isEqualTo(1);

            AUTH_USERS.put("Bearer " + admin, liveUser(actor, false, "ADMIN"));
            problem(categoryWrite("PUT", path, admin, input), 403, "FORBIDDEN");
            AUTH_USERS.put("Bearer " + admin, liveUser(actor, true, "MANAGER"));
            problem(categoryWrite("POST", "/categories/import", admin, ""), 403, "FORBIDDEN");
            problem(send(request("/categories/admin", admin).GET()), 403, "FORBIDDEN");
            AUTH_USERS.put("Bearer " + admin, liveUser(UUID.randomUUID(), true, "ADMIN"));
            problem(categoryWrite("PUT", path, admin, input), 503, "AUTH_UNAVAILABLE");
            AUTH_USERS.remove("Bearer " + admin);
            problem(categoryWrite("PUT", path, admin, input), 503, "AUTH_UNAVAILABLE");
            assertThat(db().queryForObject("SELECT active FROM report.categories WHERE id=?", Boolean.class, id)).isTrue();
            db().update("DELETE FROM report.reports WHERE id=?", id);
        } finally {
            AUTH_USERS.remove("Bearer " + admin);
            db().update("DELETE FROM report.reports WHERE category_code=?", code);
            deleteCategoryFixture(code);
        }
    }

    @Test
    void importsMissingStarterCategoriesWithoutOverwritingExistingConfiguration() throws Exception {
        UUID actor = UUID.randomUUID();
        String admin = token(actor, "ADMIN");
        AUTH_USERS.put("Bearer " + admin, liveUser(actor, true, "ADMIN"));
        db().update("INSERT INTO report.categories(code,label,active) VALUES ('WASTE','Libellé local',false)");
        try {
            var first = http.sendAsync(request("/categories/import", admin).POST(BodyPublishers.noBody()).build(),
                    HttpResponse.BodyHandlers.ofString());
            var second = http.sendAsync(request("/categories/import", admin).POST(BodyPublishers.noBody()).build(),
                    HttpResponse.BodyHandlers.ofString());
            var responses = List.of(first.orTimeout(15, java.util.concurrent.TimeUnit.SECONDS).join(),
                    second.orTimeout(15, java.util.concurrent.TimeUnit.SECONDS).join());
            int created = 0;
            for (var response : responses) {
                assertThat(response.statusCode()).isEqualTo(200);
                created += JSON.readTree(response.body()).path("created").asInt();
            }
            assertThat(created).isEqualTo(1);
            assertThat(db().queryForObject("SELECT label FROM report.categories WHERE code='STREETLIGHT'", String.class))
                    .isEqualTo("Éclairage public");
            assertThat(db().queryForObject("SELECT label FROM report.categories WHERE code='POTHOLE'", String.class))
                    .isEqualTo("Nid de poule");
            assertThat(db().queryForObject("SELECT label FROM report.categories WHERE code='WASTE'", String.class))
                    .isEqualTo("Libellé local");
            assertThat(db().queryForObject("SELECT active FROM report.categories WHERE code='WASTE'", Boolean.class)).isFalse();
            assertThat(db().queryForObject("""
                    SELECT count(*) FROM report.category_audit WHERE actor_id=? AND operation='IMPORT'
                    """, Long.class, actor)).isEqualTo(1);
            var repeated = categoryWrite("POST", "/categories/import", admin, "");
            assertThat(JSON.readTree(repeated.body()).path("created").asInt()).isZero();
        } finally {
            AUTH_USERS.remove("Bearer " + admin);
            deleteCategoryFixture("WASTE");
            deleteCategoryFixture("STREETLIGHT");
        }
    }

    private void deleteCategoryFixture(String code) {
        db().update("DELETE FROM report.category_audit WHERE category_id=(SELECT id FROM report.categories WHERE code=?)", code);
        db().update("DELETE FROM report.categories WHERE code=?", code);
    }

    private static String categoryJson(String code, String label, boolean active) {
        return JSON.writeValueAsString(Map.of("code", code, "label", label, "active", active));
    }

    private static String liveUser(UUID actor, boolean enabled, String role) {
        return JSON.writeValueAsString(Map.of("id", actor, "enabled", enabled, "roles", List.of(role)));
    }

    private HttpResponse<String> categoryWrite(String method, String path, String token, String input) throws Exception {
        return send(request(path, token).header("Content-Type", "application/json")
                .method(method, input.isEmpty() ? BodyPublishers.noBody() : BodyPublishers.ofString(input)));
    }

    @Test
    void projectsOutOfOrderWorkflowEventsAndReturnsOnlyPublicHistory() throws Exception {
        UUID owner = UUID.randomUUID();
        String citizen = token(owner, "CITIZEN");
        String other = token(UUID.randomUUID(), "CITIZEN");
        UUID report = UUID.randomUUID();
        // Seed only the disposable read-model fixture. The independent outbox test owns its publish sequence.
        db().update("""
                INSERT INTO report.reports (id, user_id, description, latitude, longitude, category_code)
                VALUES (?, ?, 'Synthetic projection fixture', 33.59, -7.62, 'POTHOLE')
                """, report, owner);
        UUID agent = UUID.randomUUID();
        var broker = app.getBean(Broker.class);
        var consumer = app.getBean(ReportProjectionConsumer.class);
        assertThat(app.containsBean("reportProjectionPump")).isFalse();
        try (var conn = broker.connect(); var ch = conn.createChannel()) {
            ch.exchangeDeclare("civicsignal.events", "topic", true);
            for (String exchange : List.of("civicsignal.retry", "civicsignal.retry.return", "civicsignal.dead"))
                ch.exchangeDeclare(exchange, "direct", true);
            ch.queueDeclare("civicsignal.report-projection.events", true, false, false, Map.of(
                    "x-queue-type", "quorum", "x-dead-letter-strategy", "at-least-once", "x-overflow", "reject-publish",
                    "x-dead-letter-exchange", "civicsignal.dead", "x-dead-letter-routing-key", "report-projection", "x-delivery-limit", -1));
            ch.queueDeclare("civicsignal.report-projection.dlq", true, false, false, Map.of("x-queue-type", "quorum"));
            ch.queueBind("civicsignal.report-projection.dlq", "civicsignal.dead", "report-projection");
            for (String route : List.of("workflow.status.changed", "workflow.validated", "workflow.assigned"))
                ch.queueBind("civicsignal.report-projection.events", "civicsignal.events", route);
            ch.queueBind("civicsignal.report-projection.events", "civicsignal.retry.return", "report-projection");
            for (int attempt : List.of(2, 3)) {
                var queue = "civicsignal.report-projection.retry." + attempt;
                ch.queueDeclare(queue, true, false, false, Map.of(
                        "x-queue-type", "quorum", "x-dead-letter-strategy", "at-least-once", "x-overflow", "reject-publish",
                        "x-message-ttl", attempt * 500, "x-dead-letter-exchange", "civicsignal.retry.return",
                        "x-dead-letter-routing-key", "report-projection"));
                ch.queueBind(queue, "civicsignal.retry", "report-projection." + attempt);
            }

            ch.exchangeDeclare("civicsignal.report-projection.replay", "direct", true);
            ch.queueBind("civicsignal.report-projection.events", "civicsignal.report-projection.replay", "workflow.status.changed");
            ch.queueDeclare("civicsignal.report.events", true, false, false, Map.of("x-queue-type", "quorum"));
            UUID legacyOrphan = UUID.randomUUID();
            broker.publish(conn, "", "civicsignal.report.events", legacyOrphan.toString(),
                    projectionBody(legacyOrphan, UUID.randomUUID(), 1L, "ReportStatusChanged",
                            Map.of("oldStatus", "SUBMITTED", "newStatus", "UNDER_ANALYSIS",
                                   "changedBy", agent, "comment", "Synthetic contamination")), 1);
            assertThat(consumer.pollOne()).isFalse();

            UUID resolved = UUID.randomUUID();
            byte[] status = projectionBody(resolved, report, 6L, "ReportStatusChanged", Map.of(
                    "oldStatus", "IN_PROGRESS", "newStatus", "RESOLVED", "changedBy", agent,
                    "comment", "Legacy private text", "publicComment", "Public resolution note"));
            for (int i = 0; i < 2; i++) {
                broker.publish(conn, "civicsignal.report-projection.replay", "workflow.status.changed", resolved.toString(), status, 1);
                assertThat(consumer.pollOne()).isTrue();
            }
            dispatchProjection(broker, conn, consumer, report, 4, "workflow.assigned", "ReportAssigned",
                    Map.of("departmentId", UUID.randomUUID(), "agentId", agent, "dueDate", "2026-12-21"));
            dispatchProjection(broker, conn, consumer, report, 4, "workflow.status.changed", "ReportStatusChanged",
                    Map.of("oldStatus", "AWAITING_VALIDATION", "newStatus", "ASSIGNED", "changedBy", agent, "comment", "Private reason"));
            dispatchProjection(broker, conn, consumer, report, 5, "workflow.status.changed", "ReportStatusChanged",
                    Map.of("oldStatus", "ASSIGNED", "newStatus", "IN_PROGRESS", "changedBy", agent, "comment", "Legacy private text"));
            dispatchProjection(broker, conn, consumer, report, 3, "workflow.validated", "ReportValidated",
                    Map.of("category", "POTHOLE", "severity", "HIGH", "priority", "P2", "validatedBy", agent));
            dispatchProjection(broker, conn, consumer, report, 2, "workflow.validated", "ReportValidated",
                    Map.of("category", "INACTIVE", "severity", "LOW", "priority", "P4", "validatedBy", agent));

            assertThat(page("/reports/my?status=RESOLVED", citizen).path("totalItems").asLong()).isEqualTo(1);
            var detail = page("/reports/" + report, citizen);
            assertThat(detail.path("status").asText()).isEqualTo("RESOLVED");
            assertThat(detail.path("categoryCode").asText()).isEqualTo("POTHOLE");
            assertThat(detail.path("severity").asText()).isEqualTo("HIGH");
            assertThat(detail.path("priority").asText()).isEqualTo("P2");
            var history = detail.path("statusHistory");
            assertThat(history.size()).isEqualTo(3);
            assertThat(history.get(0).path("newStatus").asText()).isEqualTo("ASSIGNED");
            assertThat(history.get(1).path("newStatus").asText()).isEqualTo("IN_PROGRESS");
            assertThat(history.get(2).path("publicComment").asText()).isEqualTo("Public resolution note");
            assertThat(detail.toString()).doesNotContain(agent.toString(), "Legacy private text", "Private reason", "workflowAgent");
            assertThat(send(request("/reports/" + report, other).GET()).statusCode()).isEqualTo(404);
            assertThat(db().queryForObject("SELECT workflow_agent_id FROM report.reports WHERE id=?", UUID.class, report)).isEqualTo(agent);

            UUID recovery = dispatchProjection(broker, conn, consumer, report, 7, "workflow.validated", "ReportValidated",
                    Map.of("category", "PROJECTION_RECOVERY", "severity", "MEDIUM", "priority", "P3", "validatedBy", agent));
            assertThat(disposition(recovery)).isEqualTo("RETRY");
            db().update("INSERT INTO report.categories(code,label) VALUES ('PROJECTION_RECOVERY','Synthetic retry')");
            awaitProjection(consumer, recovery, "DONE");
            assertThat(db().queryForObject("SELECT attempt FROM report.projection_attempts WHERE event_id=?", Integer.class, recovery)).isEqualTo(2);
            assertThat(page("/reports/" + report, citizen).path("categoryCode").asText()).isEqualTo("PROJECTION_RECOVERY");

            UUID exhausted = dispatchProjection(broker, conn, consumer, report, 8, "workflow.validated", "ReportValidated",
                    Map.of("category", "PROJECTION_MISSING", "severity", "LOW", "priority", "P4", "validatedBy", agent));
            awaitProjection(consumer, exhausted, "DEAD");
            assertThat(db().queryForObject("SELECT attempt FROM report.projection_attempts WHERE event_id=?", Integer.class, exhausted)).isEqualTo(3);
            assertThat(page("/reports/" + report, citizen).path("categoryCode").asText()).isEqualTo("PROJECTION_RECOVERY");
            long deadline = System.nanoTime() + Duration.ofSeconds(15).toNanos();
            while (ch.messageCount("civicsignal.report-projection.dlq") == 0 && System.nanoTime() < deadline) Thread.sleep(100);
            var dead = ch.basicGet("civicsignal.report-projection.dlq", true);
            assertThat(dead).isNotNull();
            assertThat(dead.getProps().getMessageId()).isEqualTo(exhausted.toString());
            assertThat(ch.messageCount("civicsignal.report.events")).isEqualTo(1);
            assertThat(db().queryForObject("SELECT count(*) FROM report.projection_attempts WHERE event_id=?",
                    Long.class, legacyOrphan)).isZero();

            UUID conflict = dispatchProjection(broker, conn, consumer, report, 6, "workflow.status.changed", "ReportStatusChanged",
                    Map.of("oldStatus", "ASSIGNED", "newStatus", "IN_PROGRESS", "changedBy", agent, "comment", "conflict"));
            assertThat(disposition(conflict)).isEqualTo("DEAD");
            UUID orphan = dispatchProjection(broker, conn, consumer, UUID.randomUUID(), 1,
                    "workflow.status.changed", "ReportStatusChanged",
                    Map.of("oldStatus", "SUBMITTED", "newStatus", "UNDER_ANALYSIS", "changedBy", agent, "comment", "Fixture"));
            assertThat(disposition(orphan)).isEqualTo("DEAD");

            // A misleading publicity marker must not publish a private rejection reason.
            UUID untrusted = dispatchProjection(broker, conn, consumer, report, 9,
                    "workflow.status.changed", "ReportStatusChanged",
                    Map.of("oldStatus", "AWAITING_VALIDATION", "newStatus", "REJECTED", "changedBy", agent,
                            "comment", "Private rejection reason", "publicComment", "Private rejection reason"));
            assertThat(db().queryForObject("SELECT count(*) FROM report.projection_events WHERE event_id=?",
                    Integer.class, untrusted)).isZero();

            // Even a structurally valid body cannot reuse a successfully processed event ID.
            var altered = projectionBody(resolved, report, 10, "ReportStatusChanged", Map.of(
                    "oldStatus", "AWAITING_VALIDATION", "newStatus", "REJECTED", "changedBy", agent,
                    "comment", "Altered fixture"));
            broker.publish(conn, "civicsignal.events", "workflow.status.changed", resolved.toString(), altered, 1);
            assertThat(consumer.pollOne()).isTrue();
            assertThat(disposition(resolved)).isEqualTo("DONE");
            assertThat(page("/reports/" + report, citizen).path("statusHistory").size()).isEqualTo(3);
            assertThat(page("/reports/" + report, citizen).path("status").asText()).isEqualTo("RESOLVED");
        }
    }

    private static byte[] projectionBody(UUID id, UUID report, long revision, String type, Map<String,Object> fields) {
        var data = new java.util.LinkedHashMap<>(fields);
        data.put("reportId", report);
        data.put("workflowRevision", revision);
        return JSON.writeValueAsBytes(Map.of("eventId", id, "correlationId", report, "schemaVersion", 1,
                "producer", "workflow-service", "occurredAt", Instant.now().toString(), "eventType", type, "data", data));
    }

    private static UUID dispatchProjection(Broker broker, com.rabbitmq.client.Connection conn, ReportProjectionConsumer consumer,
                                           UUID report, long revision, String route, String type, Map<String,Object> fields) throws Exception {
        UUID id = UUID.randomUUID();
        broker.publish(conn, "civicsignal.events", route, id.toString(), projectionBody(id, report, revision, type, fields), 1);
        assertThat(consumer.pollOne()).isTrue();
        return id;
    }

    private static String disposition(UUID id) {
        return db().queryForObject("SELECT disposition FROM report.projection_attempts WHERE event_id=?", String.class, id);
    }

    private static void awaitProjection(ReportProjectionConsumer consumer, UUID id, String target) throws InterruptedException {
        long deadline = System.nanoTime() + Duration.ofSeconds(25).toNanos();
        while (!target.equals(disposition(id)) && System.nanoTime() < deadline) {
            consumer.pollOne();
            Thread.sleep(100);
        }
        assertThat(disposition(id)).isEqualTo(target);
    }

    private static ConfigurableApplicationContext startApplication() {
        return new SpringApplicationBuilder(ReportServiceApplication.class).run(
                "--spring.datasource.url=" + ReportTestFixtures.reportJdbcUrl(POSTGRES),
                "--spring.datasource.username=" + ReportTestFixtures.REPORT_USER,
                "--spring.datasource.password=" + POSTGRES_PASSWORD,
                "--REPORT_PHOTO_ENABLED=true", "--REPORT_PHOTO_ENDPOINT=" + ReportTestFixtures.photoEndpoint(MINIO),
                "--REPORT_PHOTO_ACCESS_KEY=" + ReportTestFixtures.PHOTO_USER,
                "--REPORT_PHOTO_SECRET_KEY=" + PHOTO_PASSWORD,
                "--AUTH_JWT_ISSUER=" + ISSUER, "--AUTH_JWT_AUDIENCE=" + AUDIENCE,
                "--AUTH_JWKS_URI=http://127.0.0.1:" + jwks.getAddress().getPort() + "/jwks",
                "--REPORT_AUTH_URL=http://127.0.0.1:" + jwks.getAddress().getPort(),
                "--REPORT_WORKFLOW_URL=http://127.0.0.1:" + jwks.getAddress().getPort(),
                "--RABBITMQ_HOST=" + RABBIT.getHost(), "--RABBITMQ_PORT=" + RABBIT.getMappedPort(5672),
                "--RABBITMQ_USER=report_test", "--RABBITMQ_PASSWORD=" + BROKER_PASSWORD,
                "--server.port=0", "--eureka.client.enabled=false", "--spring.cloud.discovery.enabled=false");
    }

    private static JdbcTemplate db() {
        return app.getBean(JdbcTemplate.class);
    }

    private static long countReports() {
        return db().queryForObject("SELECT count(*) FROM report.reports", Long.class);
    }

    private List<String> objects() throws Exception {
        var names = new ArrayList<String>();
        for (var entry : minioRoot.listObjects(ListObjectsArgs.builder()
                .bucket(ReportTestFixtures.PHOTO_BUCKET).recursive(true).build())) {
            names.add(entry.get().objectName());
        }
        return names.stream().sorted().toList();
    }

    private static String token(UUID subject, String role) throws Exception {
        Instant now = Instant.now();
        var claims = new JWTClaimsSet.Builder().issuer(ISSUER).audience(AUDIENCE).subject(subject.toString())
                .issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(900)))
                .jwtID(UUID.randomUUID().toString()).claim("roles", List.of(role)).build();
        var jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(), claims);
        jwt.sign(new RSASSASigner(key));
        return jwt.serialize();
    }

    private static HttpRequest.Builder request(String path, String token) {
        int port = ((WebServerApplicationContext) app).getWebServer().getPort();
        var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path)).timeout(Duration.ofSeconds(20));
        return token == null ? request : request.header("Authorization", "Bearer " + token);
    }

    private HttpResponse<String> post(String token, String metadata, String type, List<Upload> uploads) throws Exception {
        return send(request("/reports", token).header("Content-Type", "multipart/form-data; boundary=" + BOUNDARY)
                .POST(multipart(metadata, type, uploads)));
    }

    private static BodyPublisher multipart(String metadata, String type, List<Upload> uploads) {
        var body = new ArrayList<BodyPublisher>();
        body.add(BodyPublishers.ofString("--" + BOUNDARY + "\r\nContent-Disposition: form-data; name=\"report\"\r\n"
                + "Content-Type: " + type + "\r\n\r\n" + metadata + "\r\n"));
        for (var photo : uploads) {
            body.add(BodyPublishers.ofString("--" + BOUNDARY
                    + "\r\nContent-Disposition: form-data; name=\"photos\"; filename=\"" + photo.name() + "\"\r\n"
                    + "Content-Type: " + photo.type() + "\r\n\r\n"));
            body.add(BodyPublishers.ofByteArray(photo.bytes()));
            body.add(BodyPublishers.ofString("\r\n"));
        }
        body.add(BodyPublishers.ofString("--" + BOUNDARY + "--\r\n"));
        return BodyPublishers.concat(body.toArray(BodyPublisher[]::new));
    }

    private HttpResponse<String> send(HttpRequest.Builder request) throws IOException, InterruptedException {
        return http.send(request.build(), HttpResponse.BodyHandlers.ofString());
    }

    private JsonNode page(String path, String token) throws Exception {
        var result = send(request(path, token).GET());
        assertThat(result.statusCode()).isEqualTo(200);
        return JSON.readTree(result.body());
    }

    private JsonNode problem(HttpResponse<String> response, int status, String code) {
        assertThat(response.statusCode()).as("problem code %s", code).isEqualTo(status);
        assertThat(response.headers().firstValue("Content-Type")).contains("application/problem+json");
        var problem = JSON.readTree(response.body());
        assertThat(problem.get("code").asText()).isEqualTo(code);
        assertThat(problem.get("traceId").asText()).isNotBlank();
        return problem;
    }

    private static Upload photo(String name) {
        return new Upload(name, "image/png", png);
    }

    private record Upload(String name, String type, byte[] bytes) {
    }
}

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
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.SQLException;
import java.time.Duration;
import java.time.Instant;
import java.util.Date;
import java.util.List;
import java.util.UUID;
import ma.civicsignal.reportservice.config.AiWorkloadSecurity;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers
class NearbyCandidatesTest {
    private static final UUID REPORT_PASSWORD = UUID.randomUUID();
    private static final JsonMapper JSON = JsonMapper.builder().build();

    @Container
    private static final PostgreSQLContainer POSTGRES = ReportTestFixtures.postgres();

    @BeforeAll
    static void provision() throws SQLException {
        ReportTestFixtures.provisionReportDatabase(POSTGRES, REPORT_PASSWORD);
    }

    @Test
    void enforcesWorkloadAuthPostGisRadiusTimeWindowStatusAndOmitsPii(@TempDir Path tmp) throws Exception {
        var userKey = new RSAKeyGenerator(2048).keyID("user-k1").generate();
        var aiKey = new RSAKeyGenerator(2048).keyID("ai-k1").generate();
        Path aiPubFile = Files.writeString(tmp.resolve("ai-pub.json"), aiKey.toPublicJWK().toJSONString());

        var jwks = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        byte[] jwksBody = new JWKSet(userKey.toPublicJWK()).toString().getBytes(StandardCharsets.UTF_8);
        jwks.createContext("/jwks", ex -> {
            try (ex) {
                ex.getResponseHeaders().set("Content-Type", "application/json");
                ex.sendResponseHeaders(200, jwksBody.length);
                ex.getResponseBody().write(jwksBody);
            }
        });
        jwks.start();

        try (var app = new SpringApplicationBuilder(ReportServiceApplication.class).run(
                "--spring.datasource.url=" + ReportTestFixtures.reportJdbcUrl(POSTGRES),
                "--spring.datasource.username=report_test",
                "--spring.datasource.password=" + REPORT_PASSWORD,
                "--AUTH_JWKS_URI=http://127.0.0.1:" + jwks.getAddress().getPort() + "/jwks",
                "--AUTH_JWT_ISSUER=https://auth.example.test",
                "--AUTH_JWT_AUDIENCE=report-test",
                "--civicsignal.ai-nearby.enabled=true",
                "--AI_WORKLOAD_PUBLIC_JWK_FILE=" + aiPubFile,
                "--server.port=0",
                "--eureka.client.enabled=false",
                "--spring.cloud.discovery.enabled=false");
             var http = HttpClient.newHttpClient()) {

            var db = app.getBean(JdbcTemplate.class);
            db.update("INSERT INTO report.categories (code, label, active) VALUES ('POTHOLE', 'Nid-de-poule', true), ('WASTE', 'Déchets', true)");

            UUID owner = UUID.randomUUID();
            UUID selfId = UUID.randomUUID();
            UUID nearbySameCatId = UUID.randomUUID();
            UUID nearbyDiffCatId = UUID.randomUUID();
            UUID distantId = UUID.randomUUID();
            UUID oldWindowId = UUID.randomUUID();
            UUID rejectedId = UUID.randomUUID();
            UUID resolvedId = UUID.randomUUID();

            Instant now = Instant.now();
            insertReport(db, selfId, owner, "Current pothole", "POTHOLE", 33.5900, -7.6200, "UNDER_ANALYSIS", now, true, "ACADEMIC_TEST_PARTICIPANT_CONSENT");
            insertReport(db, nearbySameCatId, owner, "Nearby pothole 25m away", "POTHOLE", 33.5902, -7.6200, "AWAITING_VALIDATION", now.minus(Duration.ofHours(2)), true, "ACADEMIC_TEST_PARTICIPANT_CONSENT");
            // Different category MUST NOT be excluded (declined consent stays false/null)
            insertReport(db, nearbyDiffCatId, owner, "Nearby report mislabeled as waste", "WASTE", 33.5904, -7.6200, "ASSIGNED", now.minus(Duration.ofDays(2)), false, null);
            // ~500m away -> outside 100m radius
            insertReport(db, distantId, owner, "Distant pothole", "POTHOLE", 33.5950, -7.6200, "AWAITING_VALIDATION", now.minus(Duration.ofHours(1)), false, null);
            // 45 days old -> outside 30-day window
            insertReport(db, oldWindowId, owner, "Old pothole", "POTHOLE", 33.5901, -7.6200, "AWAITING_VALIDATION", now.minus(Duration.ofDays(45)), false, null);
            // Rejected & resolved -> excluded
            insertReport(db, rejectedId, owner, "Rejected report", "POTHOLE", 33.5901, -7.6200, "REJECTED", now.minus(Duration.ofHours(3)), false, null);
            insertReport(db, resolvedId, owner, "Resolved report", "POTHOLE", 33.5901, -7.6200, "RESOLVED", now.minus(Duration.ofHours(4)), false, null);

            db.update("""
                    INSERT INTO report.attachments (id, report_id, object_key, file_name, content_type, size_bytes)
                    VALUES (?, ?, ?, 'p1.jpg', 'image/jpeg', 1024),
                           (?, ?, ?, 'p2.jpg', 'image/jpeg', 2048)
                    """,
                    UUID.randomUUID(), nearbySameCatId, "reports/" + nearbySameCatId + "/" + UUID.randomUUID() + ".jpg",
                    UUID.randomUUID(), nearbyDiffCatId, "reports/" + nearbyDiffCatId + "/" + UUID.randomUUID() + ".jpg");

            int port = ((WebServerApplicationContext) app).getWebServer().getPort();
            String query = String.format(
                    "/reports/nearby?latitude=33.5900&longitude=-7.6200&radiusMeters=100&from=%s&to=%s&excludeReportId=%s&limit=10",
                    now.minus(Duration.ofDays(30)), now.plus(Duration.ofMinutes(1)), selfId);

            // 1. User JWT (even ADMIN) MUST be rejected on internal /reports/nearby
            String adminJwt = sign(userKey, "https://auth.example.test", "report-test", UUID.randomUUID().toString(), null, List.of("ADMIN"));
            var deniedUser = http.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + query))
                    .header("Authorization", "Bearer " + adminJwt).GET().build(), HttpResponse.BodyHandlers.ofString());
            assertThat(deniedUser.statusCode()).isIn(401, 403);

            // 2. Wrong-scope workload JWT MUST be rejected
            String badScopeJwt = sign(aiKey, AiWorkloadSecurity.ISSUER, AiWorkloadSecurity.AUDIENCE, AiWorkloadSecurity.SUBJECT, "other:scope", null);
            var deniedScope = http.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + query))
                    .header("Authorization", "Bearer " + badScopeJwt).GET().build(), HttpResponse.BodyHandlers.ofString());
            assertThat(deniedScope.statusCode()).isEqualTo(401);

            // 3. Valid AI workload JWT succeeds and returns ONLY nearby unresolved candidates (including category disagreement!)
            String aiJwt = sign(aiKey, AiWorkloadSecurity.ISSUER, AiWorkloadSecurity.AUDIENCE, AiWorkloadSecurity.SUBJECT, AiWorkloadSecurity.SCOPE, null);
            var ok = http.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + query))
                    .header("Authorization", "Bearer " + aiJwt).GET().build(), HttpResponse.BodyHandlers.ofString());
            assertThat(ok.statusCode()).isEqualTo(200);

            var arr = JSON.readTree(ok.body());
            assertThat(arr.size()).isEqualTo(2);
            assertThat(arr.get(0).path("reportId").asText()).isEqualTo(nearbySameCatId.toString());
            assertThat(arr.get(0).path("distanceMeters").asDouble()).isBetween(15.0, 30.0);
            assertThat(arr.get(0).path("imageKeys").size()).isEqualTo(1);
            assertThat(arr.get(0).path("externalProcessingApproved").asBoolean()).isTrue();
            assertThat(arr.get(0).path("externalApprovalBasis").asText()).isEqualTo("ACADEMIC_TEST_PARTICIPANT_CONSENT");
            assertThat(arr.get(1).path("reportId").asText()).isEqualTo(nearbyDiffCatId.toString());
            assertThat(arr.get(1).path("categoryCode").asText()).isEqualTo("WASTE");
            assertThat(arr.get(1).path("externalProcessingApproved").asBoolean()).isFalse();
            assertThat(arr.get(1).path("externalApprovalBasis").asText(null)).isNull();

            // 4. AI processing policy endpoint returns MANUAL_APPROVAL by default and requires auth
            var unauthPolicy = http.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/reports/ai-processing-policy"))
                    .GET().build(), HttpResponse.BodyHandlers.ofString());
            assertThat(unauthPolicy.statusCode()).isEqualTo(401);
            var authPolicy = http.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/reports/ai-processing-policy"))
                    .header("Authorization", "Bearer " + adminJwt).GET().build(), HttpResponse.BodyHandlers.ofString());
            assertThat(authPolicy.statusCode()).isEqualTo(200);
            var policyJson = JSON.readTree(authPolicy.body());
            assertThat(policyJson.path("mode").asText()).isEqualTo("MANUAL_APPROVAL");
            assertThat(policyJson.path("academicAutoEnabled").asBoolean()).isFalse();

            // Precise coordinates and citizen userId MUST NOT appear in nearby response
            assertThat(ok.body()).doesNotContain(owner.toString(), "\"latitude\"", "\"longitude\"", "\"userId\"");
        } finally {
            jwks.stop(0);
        }
    }

    private static void insertReport(JdbcTemplate db, UUID id, UUID owner, String desc, String cat,
                                     double lat, double lon, String status, Instant createdAt,
                                     boolean externalAiConsent, String externalAiConsentBasis) {
        db.update("""
                INSERT INTO report.reports
                    (id, user_id, description, category_code, citizen_category_code, citizen_category_provenance,
                     external_ai_consent, external_ai_consent_basis,
                     latitude, longitude, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'CITIZEN_SUBMITTED', ?, ?, ?, ?, ?, ?::timestamptz, ?::timestamptz)
                """, id, owner, desc, cat, cat, externalAiConsent, externalAiConsentBasis, lat, lon, status, createdAt.toString(), createdAt.toString());
    }

    private static String sign(RSAKey key, String iss, String aud, String sub, String scope, List<String> roles) throws Exception {
        Instant now = Instant.now();
        var builder = new JWTClaimsSet.Builder()
                .issuer(iss).audience(aud).subject(sub)
                .issueTime(Date.from(now)).expirationTime(Date.from(now.plusSeconds(30)));
        if (scope != null) builder.claim("scope", scope);
        if (roles != null) builder.claim("roles", roles);
        var jwt = new SignedJWT(new JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.getKeyID()).build(), builder.build());
        jwt.sign(new RSASSASigner(key));
        return jwt.serialize();
    }
}

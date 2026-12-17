package ma.civicsignal.authservice;

import static org.assertj.core.api.Assertions.assertThat;

import com.nimbusds.jose.crypto.RSASSAVerifier;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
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
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import ma.civicsignal.authservice.service.StaffEligibilityOperations;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers
class StaffEligibilityTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final String PASSWORD = "eligibility-fixture-password";
    @Container
    private static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("auth_db").withUsername("eligibility_test").withPassword(UUID.randomUUID().toString());

    @Test
    void commitsOnlyAfterReservationAndRecoversCommittedAndAbortedOutcomes(@TempDir Path keys) throws Exception {
        var signing = AuthTestSupport.createSigningKey(keys);
        var workload = new RSAKeyGenerator(2048).keyID("auth-eligibility-test").generate();
        var privateKey = Files.writeString(keys.resolve("auth-eligibility-test.jwk"), workload.toJSONString());
        var outcomes = new ConcurrentHashMap<UUID, String>();
        var mostRecent = new AtomicReference<UUID>();
        var rejection = new AtomicReference<String>();
        var reserveUnavailable = new AtomicBoolean();
        var completionUnavailable = new AtomicBoolean();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/internal/auth/eligibility/", exchange -> {
            int status = 200;
            String response;
            try {
                var token = SignedJWT.parse(exchange.getRequestHeaders().getFirst("Authorization").substring(7));
                var claims = token.getJWTClaimsSet();
                if (!token.verify(new RSASSAVerifier(workload.toPublicJWK()))
                        || !List.of("civicsignal-workflow-eligibility").equals(claims.getAudience())
                        || !"staff-eligibility:write".equals(claims.getStringClaim("scope"))) {
                    throw new IllegalArgumentException("Invalid workload token");
                }
                var parts = exchange.getRequestURI().getPath().split("/");
                var id = UUID.fromString(parts[4]);
                var body = JSON.readTree(exchange.getRequestBody());
                if (parts.length == 6) {
                    String outcome = body.path("outcome").asString();
                    if (completionUnavailable.get()) {
                        status = 503;
                        response = "{}";
                    } else {
                        outcomes.put(id, outcome);
                        response = JSON.writeValueAsString(Map.of("state", outcome));
                    }
                } else {
                    mostRecent.set(id);
                    if (reserveUnavailable.get()) {
                        outcomes.put(id, "RESERVED");
                        status = 503;
                        response = "{}";
                    } else if (rejection.get() != null) {
                        status = 409;
                        response = JSON.writeValueAsString(Map.of("code", rejection.get()));
                    } else {
                        outcomes.put(id, "RESERVED");
                        response = JSON.writeValueAsString(Map.of("state", "RESERVED"));
                    }
                }
            } catch (Exception failure) {
                status = 401;
                response = "{}";
            }
            byte[] bytes = response.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, bytes.length);
            try (var output = exchange.getResponseBody()) {
                output.write(bytes);
            }
        });
        server.start();
        try (var app = new SpringApplicationBuilder(AuthServiceApplication.class).run(
                "--spring.datasource.url=" + POSTGRES.getJdbcUrl(), "--spring.datasource.username=" + POSTGRES.getUsername(),
                "--spring.datasource.password=" + POSTGRES.getPassword(), "--civicsignal.auth.private-key=" + signing.location().toUri(),
                "--civicsignal.auth.allowed-origins=https://portal.example.test", "--server.port=0",
                "--eureka.client.enabled=false", "--spring.cloud.discovery.enabled=false",
                "--AUTH_WORKFLOW_URL=http://127.0.0.1:" + server.getAddress().getPort(),
                "--AUTH_ELIGIBILITY_PRIVATE_JWK_FILE=" + privateKey);
             var http = HttpClient.newHttpClient()) {
            var db = app.getBean(JdbcTemplate.class);
            var recovery = app.getBean(StaffEligibilityOperations.class);
            String base = "http://127.0.0.1:" + ((WebServerApplicationContext) app).getWebServer().getPort();
            UUID actor = UUID.randomUUID(), agent = UUID.randomUUID(), department = UUID.randomUUID();
            var hash = app.getBean(PasswordEncoder.class).encode(PASSWORD);
            account(db, actor, hash, "ADMIN", true);
            account(db, agent, hash, "AGENT", false);
            String admin = login(http, base, actor).path("accessToken").asString();
            String path = "/users/" + agent;

            rejection.set("DEPARTMENT_INACTIVE");
            var invalid = send(http, base, admin, "PUT", path + "/department", Map.of("departmentId", department), null);
            assertThat(invalid.statusCode()).isEqualTo(409);
            assertThat(JSON.readTree(invalid.body()).path("code").asString()).isEqualTo("DEPARTMENT_INACTIVE");
            assertThat(db.queryForObject("SELECT department_id FROM users WHERE id=?", UUID.class, agent)).isNull();

            rejection.set(null);
            completionUnavailable.set(true);
            var membership = send(http, base, admin, "PUT", path + "/department", Map.of("departmentId", department), null);
            assertThat(membership.statusCode()).isEqualTo(200);
            UUID committed = mostRecent.get();
            assertThat(outcomes.get(committed)).isEqualTo("RESERVED");
            assertThat(state(db, committed)).isEqualTo("COMMITTED");
            assertThat(db.queryForObject("SELECT department_id FROM users WHERE id=?", UUID.class, agent)).isEqualTo(department);
            completionUnavailable.set(false);
            retry(db, recovery, committed);
            assertThat(outcomes.get(committed)).isEqualTo("COMMITTED");

            var profile = Map.of("firstName", "Test", "lastName", "Staff", "enabled", true);
            assertThat(send(http, base, admin, "PUT", path, profile, null).statusCode()).isEqualTo(200);
            var session = send(http, base, null, "POST", "/auth/login", credentials(agent), null);
            assertThat(session.statusCode()).isEqualTo(200);
            var cookie = session.headers().firstValue("Set-Cookie").orElseThrow().split(";", 2)[0];
            rejection.set("UNRESOLVED_ASSIGNMENTS");
            assertThat(send(http, base, admin, "DELETE", path, null, null).statusCode()).isEqualTo(409);
            assertThat(db.queryForObject("SELECT enabled FROM users WHERE id=?", Boolean.class, agent)).isTrue();
            rejection.set(null);
            reserveUnavailable.set(true);
            completionUnavailable.set(true);
            assertThat(send(http, base, admin, "DELETE", path, null, null).statusCode()).isEqualTo(503);
            var aborted = mostRecent.get();
            assertThat(outcomes.get(aborted)).isEqualTo("RESERVED");
            assertThat(state(db, aborted)).isEqualTo("ABORTED");
            assertThat(db.queryForObject("SELECT enabled FROM users WHERE id=?", Boolean.class, agent)).isTrue();
            reserveUnavailable.set(false);
            completionUnavailable.set(false);
            retry(db, recovery, aborted);
            assertThat(outcomes.get(aborted)).isEqualTo("ABORTED");

            assertThat(send(http, base, admin, "DELETE", path, null, null).statusCode()).isEqualTo(204);
            assertThat(send(http, base, null, "POST", "/auth/refresh", null, cookie).statusCode()).isEqualTo(401);
            assertThat(db.queryForObject("SELECT count(*) FROM staff_admin_audit WHERE action='ELIGIBILITY_CHANGED'",
                    Integer.class)).isEqualTo(3);
        } finally {
            server.stop(0);
        }
    }

    private static void retry(JdbcTemplate db, StaffEligibilityOperations recovery, UUID id) {
        db.update("UPDATE staff_eligibility_operations SET next_attempt_at=now() WHERE id=?", id);
        recovery.recover();
        assertThat(db.queryForObject("SELECT delivered_at IS NOT NULL FROM staff_eligibility_operations WHERE id=?",
                Boolean.class, id)).isTrue();
    }

    private static String state(JdbcTemplate db, UUID id) {
        return db.queryForObject("SELECT state FROM staff_eligibility_operations WHERE id=?", String.class, id);
    }

    private static void account(JdbcTemplate db, UUID id, String hash, String role, boolean enabled) {
        db.update("INSERT INTO users(id,email,password_hash,first_name,last_name,enabled) VALUES (?,?,?,?,?,?)",
                id, id + "@example.test", hash, "Test", "Staff", enabled);
        db.update("INSERT INTO user_roles(user_id,role_id) SELECT ?,id FROM roles WHERE name=?", id, role);
    }

    private static tools.jackson.databind.JsonNode login(HttpClient http, String base, UUID account) throws Exception {
        var response = send(http, base, null, "POST", "/auth/login", credentials(account), null);
        assertThat(response.statusCode()).isEqualTo(200);
        return JSON.readTree(response.body());
    }

    private static Map<String, String> credentials(UUID account) {
        return Map.of("email", account + "@example.test", "password", PASSWORD);
    }

    private static HttpResponse<String> send(HttpClient http, String base, String token, String method,
                                             String path, Object body, String cookie) throws Exception {
        var request = HttpRequest.newBuilder(URI.create(base + path)).timeout(Duration.ofSeconds(20))
                .header("Origin", "https://portal.example.test").header("Content-Type", "application/json");
        if (token != null) request.header("Authorization", "Bearer " + token);
        if (cookie != null) request.header("Cookie", cookie);
        return http.send(request.method(method, body == null ? HttpRequest.BodyPublishers.noBody()
                : HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body))).build(), HttpResponse.BodyHandlers.ofString());
    }
}

package ma.civicsignal.authservice;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.HttpCookie;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers(disabledWithoutDocker = true)
class AuthSessionTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final String PASSWORD = "session-fixture-passphrase";
    private static final String ORIGIN = "https://portal.example.test";
    private static final String COOKIE = "civicsignal_refresh";

    @Container
    private static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("auth_db")
            .withUsername("auth_test")
            .withPassword(UUID.randomUUID().toString());

    @Test
    void rotatesAtomicallyAndCommitsFamilyRevocationOnConcurrentReuse(@TempDir Path keys) throws Exception {
        var signingKey = AuthTestSupport.createSigningKey(keys);
        try (var http = HttpClient.newHttpClient(); var app = AuthTestSupport.startAuth(POSTGRES, signingKey)) {
            String email = "rotation@example.test";
            register(http, app, email);
            var initial = login(http, app, email);
            var unrelated = login(http, app, email);
            var db = app.getBean(JdbcTemplate.class);
            String initialDigest = digest(initial.getValue());
            UUID family = family(db, initial);
            db.update("""
                    UPDATE refresh_tokens
                    SET created_at = date_trunc('second', now()) - interval '7 days' + interval '10 minutes',
                        expires_at = date_trunc('second', now()) + interval '10 minutes'
                    WHERE token_hash = ?
                    """, initialDigest);
            var expiry = expiry(db, initial);

            var request = sessionRequest(app, "/auth/refresh", initial, ORIGIN);
            var first = http.sendAsync(request, HttpResponse.BodyHandlers.ofString());
            var second = http.sendAsync(request, HttpResponse.BodyHandlers.ofString());
            var responses = List.of(first.get(), second.get());
            assertThat(responses).extracting(HttpResponse::statusCode).containsExactlyInAnyOrder(200, 401);

            var success = responses.stream().filter(r -> r.statusCode() == 200).findFirst().orElseThrow();
            var rejected = responses.stream().filter(r -> r.statusCode() == 401).findFirst().orElseThrow();
            var replacement = assertSession(success);
            assertInvalid(rejected);
            assertThat(replacement.getValue()).isNotEqualTo(initial.getValue());
            assertThat(replacement.getMaxAge()).isPositive().isLessThanOrEqualTo(600);
            assertThat(family(db, replacement)).isEqualTo(family);
            assertThat(expiry(db, replacement)).isEqualTo(expiry);
            assertThat(db.queryForObject("""
                    SELECT count(*) FROM refresh_tokens WHERE family_id = ?
                    """, Integer.class, family)).isEqualTo(2);
            assertThat(db.queryForObject("""
                    SELECT count(*) FROM refresh_tokens WHERE family_id = ? AND NOT revoked
                    """, Integer.class, family)).isZero();
            assertThat(db.queryForObject("""
                    SELECT used_at IS NOT NULL FROM refresh_tokens WHERE token_hash = ?
                    """, Boolean.class, initialDigest)).isTrue();

            assertInvalid(sendSession(http, app, "/auth/refresh", replacement, ORIGIN));
            assertSession(sendSession(http, app, "/auth/refresh", unrelated, ORIGIN));
        }
    }

    @Test
    void validatesOriginsAndRejectsExpiredDisabledOrInvalidSessions(@TempDir Path keys) throws Exception {
        var signingKey = AuthTestSupport.createSigningKey(keys);
        try (var http = HttpClient.newHttpClient(); var app = AuthTestSupport.startAuth(POSTGRES, signingKey)) {
            String email = "session-guards@example.test";
            register(http, app, email);
            var existing = login(http, app, email);
            assertThat(sendSession(http, app, "/auth/refresh", existing, "https://other.example.test").statusCode())
                    .isEqualTo(403);
            assertThat(sendSession(http, app, "/auth/logout", existing, null).statusCode()).isEqualTo(403);

            assertInvalid(sendSession(http, app, "/auth/refresh", null, ORIGIN));
            assertInvalid(sendSession(http, app, "/auth/refresh", new HttpCookie(COOKIE, "x".repeat(43)), ORIGIN));
            var db = app.getBean(JdbcTemplate.class);
            db.update("UPDATE users SET enabled = false WHERE normalized_email = ?", email);
            assertInvalid(sendSession(http, app, "/auth/refresh", existing, ORIGIN));
            db.update("UPDATE users SET enabled = true WHERE normalized_email = ?", email);
            db.update("""
                    UPDATE refresh_tokens SET created_at = now() - interval '8 days',
                        expires_at = now() - interval '1 day' WHERE token_hash = ?
                    """, digest(existing.getValue()));
            assertInvalid(sendSession(http, app, "/auth/refresh", existing, ORIGIN));

            var active = login(http, app, email);
            var rotated = assertSession(sendSession(http, app, "/auth/refresh", active, ORIGIN));
            assertLogout(sendSession(http, app, "/auth/logout", rotated, ORIGIN));
            assertLogout(sendSession(http, app, "/auth/logout", rotated, ORIGIN));
            assertLogout(sendSession(http, app, "/auth/logout", null, null));
            assertInvalid(sendSession(http, app, "/auth/refresh", rotated, ORIGIN));
            assertThat(db.queryForObject("""
                    SELECT count(*) FROM refresh_tokens WHERE family_id = ? AND NOT revoked
                    """, Integer.class, family(db, rotated))).isZero();
        }
    }

    private void register(HttpClient http, ConfigurableApplicationContext app, String email) throws Exception {
        var response = sendJson(http, app, "/auth/register", Map.of(
                "email", email, "password", PASSWORD, "firstName", "Test", "lastName", "Citizen"));
        assertThat(response.statusCode()).isEqualTo(201);
    }

    private HttpCookie login(HttpClient http, ConfigurableApplicationContext app, String email) throws Exception {
        return assertSession(sendJson(http, app, "/auth/login", Map.of("email", email, "password", PASSWORD)));
    }

    private HttpCookie assertSession(HttpResponse<String> response) {
        assertThat(response.statusCode()).isEqualTo(200);
        var session = JSON.readTree(response.body());
        assertThat(session.path("accessToken").asString()).isNotBlank();
        assertThat(session.path("tokenType").asString()).isEqualTo("Bearer");
        assertThat(session.path("expiresIn").asInt()).isEqualTo(900);
        var cookie = sessionCookie(response);
        assertThat(response.body()).doesNotContain(cookie.getValue());
        return cookie;
    }

    private void assertLogout(HttpResponse<String> response) {
        assertThat(response.statusCode()).isEqualTo(204);
        assertThat(response.body()).isEmpty();
        var expired = sessionCookie(response);
        assertThat(expired.getValue()).isEmpty();
        assertThat(expired.getMaxAge()).isZero();
    }

    private HttpCookie sessionCookie(HttpResponse<String> response) {
        String header = response.headers().firstValue("Set-Cookie").orElseThrow();
        assertThat(header.substring(header.indexOf(';'))).contains("HttpOnly", "Secure", "SameSite=Lax", "Path=/api/auth");
        var cookie = HttpCookie.parse(header).getFirst();
        assertThat(cookie.getName()).isEqualTo(COOKIE);
        assertThat(response.headers().firstValue("Cache-Control")).contains("no-store");
        return cookie;
    }

    private void assertInvalid(HttpResponse<String> response) {
        assertThat(response.statusCode()).isEqualTo(401);
        assertThat(response.headers().firstValue("Set-Cookie")).isEmpty();
        assertThat(response.headers().firstValue("Content-Type").orElseThrow()).startsWith("application/problem+json");
        var problem = JSON.readTree(response.body());
        assertThat(problem.path("code").asString()).isEqualTo("INVALID_REFRESH_TOKEN");
        assertThat(problem.path("accessToken").isMissingNode()).isTrue();
    }

    private UUID family(JdbcTemplate db, HttpCookie cookie) throws Exception {
        return db.queryForObject("SELECT family_id FROM refresh_tokens WHERE token_hash = ?",
                UUID.class, digest(cookie.getValue()));
    }

    private OffsetDateTime expiry(JdbcTemplate db, HttpCookie cookie) throws Exception {
        return db.queryForObject("SELECT expires_at FROM refresh_tokens WHERE token_hash = ?",
                OffsetDateTime.class, digest(cookie.getValue()));
    }

    private String digest(String value) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(value.getBytes(StandardCharsets.US_ASCII)));
    }

    private HttpResponse<String> sendJson(HttpClient http, ConfigurableApplicationContext app, String path,
                                          Map<String, String> payload) throws Exception {
        var request = baseRequest(app, path).header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(payload))).build();
        return http.send(request, HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> sendSession(HttpClient http, ConfigurableApplicationContext app, String path,
                                             HttpCookie cookie, String origin) throws Exception {
        return http.send(sessionRequest(app, path, cookie, origin), HttpResponse.BodyHandlers.ofString());
    }

    private HttpRequest sessionRequest(ConfigurableApplicationContext app, String path, HttpCookie cookie, String origin) {
        var request = baseRequest(app, path).POST(HttpRequest.BodyPublishers.noBody());
        if (cookie != null) request.header("Cookie", COOKIE + "=" + cookie.getValue());
        if (origin != null) request.header("Origin", origin);
        return request.build();
    }

    private HttpRequest.Builder baseRequest(ConfigurableApplicationContext app, String path) {
        int port = ((WebServerApplicationContext) app).getWebServer().getPort();
        return HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path)).timeout(Duration.ofSeconds(15));
    }
}

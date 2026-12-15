package ma.civicsignal.authservice;

import static org.assertj.core.api.Assertions.assertThat;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.crypto.RSASSAVerifier;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jwt.SignedJWT;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.interfaces.RSAPublicKey;
import java.time.Duration;
import java.time.Instant;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import ma.civicsignal.authservice.repository.AccountRepository;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers(disabledWithoutDocker = true)
class AuthLoginTest {
    private static final String PASSWORD = "test-fixture-passphrase";
    private static final String EMAIL = "citizen@example.test";
    private static final JsonMapper JSON = JsonMapper.builder().build();

    @Container
    private static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("auth_db")
            .withUsername("auth_test")
            .withPassword(UUID.randomUUID().toString());

    @Test
    void registersCitizensAndIssuesTokensWithStableSigningIdentity(@TempDir Path keys) throws Exception {
        var key = AuthTestSupport.createSigningKey(keys);
        String firstToken;
        UUID accountId;
        try (var http = HttpClient.newHttpClient(); var app = AuthTestSupport.startAuth(POSTGRES, key)) {
            accountId = registerCitizen(http, app);
            assertInvalidRegistration(http, app);
            assertConcurrentDuplicate(http, app);
            assertProblem(post(http, app, "/auth/register", registration(" CITIZEN@EXAMPLE.TEST ", PASSWORD)),
                    409, "EMAIL_ALREADY_REGISTERED");

            var forbidden = http.send(request(app, "/auth/login", credentials(EMAIL, PASSWORD))
                    .header("Origin", "https://other.example.test").build(), HttpResponse.BodyHandlers.ofString());
            assertProblem(forbidden, 403, "ORIGIN_FORBIDDEN");

            var login = http.send(request(app, "/auth/login", credentials(" CITIZEN@EXAMPLE.TEST ", PASSWORD))
                    .header("Origin", "https://portal.example.test").build(), HttpResponse.BodyHandlers.ofString());
            firstToken = assertSession(login, accountId, key);
            assertRefreshSession(app, login, accountId);
            assertGenericFailures(http, app, accountId);
        }

        try (var http = HttpClient.newHttpClient(); var app = AuthTestSupport.startAuth(POSTGRES, key)) {
            var second = post(http, app, "/auth/login", credentials(EMAIL, PASSWORD));
            var secondToken = SignedJWT.parse(assertSession(second, accountId, key));
            var original = assertAccessToken(firstToken, accountId, key);
            assertIdentityEnforcement(http, app, accountId, firstToken, original);
            assertThat(secondToken.getHeader().getKeyID()).isEqualTo(original.getHeader().getKeyID());
            assertThat(secondToken.getJWTClaimsSet().getJWTID()).isNotEqualTo(original.getJWTClaimsSet().getJWTID());
        }
    }

    private void assertIdentityEnforcement(HttpClient http, ConfigurableApplicationContext app, UUID accountId,
            String token, SignedJWT signedToken) throws Exception {
        var server = ((WebServerApplicationContext) app).getWebServer();
        var base = URI.create("http://127.0.0.1:" + server.getPort());
        var jwks = http.send(HttpRequest.newBuilder(base.resolve("/.well-known/jwks.json")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        var publicKey = RSAKey.parse(json(jwks, 200).get("keys").get(0).toString());
        assertThat(publicKey.isPrivate()).isFalse();
        assertThat(publicKey.getKeyID()).isEqualTo(signedToken.getHeader().getKeyID());
        assertThat(signedToken.verify(new RSASSAVerifier(publicKey))).isTrue();

        var me = base.resolve("/users/me?userId=" + UUID.randomUUID());
        var authenticated = http.send(HttpRequest.newBuilder(me)
                .header("Authorization", "Bearer " + token).header("X-User-Id", UUID.randomUUID().toString())
                .GET().build(), HttpResponse.BodyHandlers.ofString());
        var profile = json(authenticated, 200);
        assertThat(profile.get("id").asText()).isEqualTo(accountId.toString());
        assertThat(authenticated.body()).doesNotContain("password", "refreshToken", PASSWORD);
        var anonymous = http.send(HttpRequest.newBuilder(me).GET().build(), HttpResponse.BodyHandlers.ofString());
        assertProblem(anonymous, 401, "UNAUTHENTICATED");
        var admin = http.send(HttpRequest.newBuilder(base.resolve("/users"))
                .header("Authorization", "Bearer " + token).GET().build(), HttpResponse.BodyHandlers.ofString());
        assertProblem(admin, 403, "FORBIDDEN");
    }

    private UUID registerCitizen(HttpClient http, ConfigurableApplicationContext app) throws Exception {
        var registration = post(http, app, "/auth/register", Map.of(
                "email", "  Citizen@EXAMPLE.TEST ", "password", PASSWORD,
                "firstName", "Test", "lastName", "Citizen", "phone", "+212 600001234"));
        var user = json(registration, 201);
        UUID id = UUID.fromString(user.get("id").asText());
        assertThat(registration.headers().firstValue("Location")).contains("/api/users/" + id);
        assertThat(user.get("email").asText()).isEqualTo(EMAIL);
        assertThat(user.get("enabled").asBoolean()).isTrue();
        assertThat(user.get("phone").asText()).isEqualTo("+212 600001234");
        assertThat(user.get("roles").size()).isEqualTo(1);
        assertThat(user.get("roles").get(0).asText()).isEqualTo("CITIZEN");

        var account = app.getBean(AccountRepository.class).findById(id).orElseThrow();
        assertThat(account.getPasswordHash()).startsWith("$2").isNotEqualTo(PASSWORD);
        assertThat(app.getBean(PasswordEncoder.class).matches(PASSWORD, account.getPasswordHash())).isTrue();
        assertThat(registration.body()).doesNotContain(account.getPasswordHash(), PASSWORD, "password");
        return id;
    }

    private void assertInvalidRegistration(HttpClient http, ConfigurableApplicationContext app) throws Exception {
        assertProblem(post(http, app, "/auth/register", Map.of(
                "email", "forged@example.test", "password", PASSWORD, "firstName", "Test",
                "lastName", "Citizen", "roles", List.of("ADMIN"))), 400, "INVALID_BODY");
        assertProblem(post(http, app, "/auth/register", Map.of(
                "email", "forged@example.test", "password", PASSWORD, "firstName", "Test",
                "lastName", "Citizen", "enabled", false)), 400, "INVALID_BODY");
        assertThat(app.getBean(AccountRepository.class).findByNormalizedEmail("forged@example.test")).isEmpty();
        assertProblem(post(http, app, "/auth/register", registration("bad-email", PASSWORD)), 400, "VALIDATION_ERROR");
        assertProblem(post(http, app, "/auth/register", registration("bad-password@example.test", "é".repeat(40))),
                400, "VALIDATION_ERROR");
    }

    private void assertConcurrentDuplicate(HttpClient http, ConfigurableApplicationContext app) throws Exception {
        var first = request(app, "/auth/register", registration("Race@Example.test", PASSWORD)).build();
        var second = request(app, "/auth/register", registration(" race@example.TEST ", PASSWORD)).build();
        var a = http.sendAsync(first, HttpResponse.BodyHandlers.ofString());
        var b = http.sendAsync(second, HttpResponse.BodyHandlers.ofString());
        var responses = List.of(a.get(), b.get());
        assertThat(responses).extracting(HttpResponse::statusCode).containsExactlyInAnyOrder(201, 409);
        assertProblem(responses.stream().filter(response -> response.statusCode() == 409).findFirst().orElseThrow(),
                409, "EMAIL_ALREADY_REGISTERED");
        var db = app.getBean(JdbcTemplate.class);
        assertThat(db.queryForObject("SELECT count(*) FROM users WHERE normalized_email = ?", Integer.class,
                "race@example.test")).isEqualTo(1);
    }

    private void assertGenericFailures(HttpClient http, ConfigurableApplicationContext app, UUID id) throws Exception {
        var wrong = post(http, app, "/auth/login", credentials(EMAIL, "wrong-password"));
        var unknown = post(http, app, "/auth/login", credentials("unknown@example.test", PASSWORD));
        var db = app.getBean(JdbcTemplate.class);
        db.update("UPDATE users SET enabled = false WHERE id = ?", id);
        var disabled = post(http, app, "/auth/login", credentials(EMAIL, PASSWORD));
        var expected = assertProblem(wrong, 401, "INVALID_CREDENTIALS");
        for (var failure : List.of(unknown, disabled)) {
            var problem = assertProblem(failure, 401, "INVALID_CREDENTIALS");
            for (String field : List.of("type", "title", "status", "detail", "instance", "code")) {
                assertThat(problem.get(field)).isEqualTo(expected.get(field));
            }
            assertThat(failure.headers().firstValue("Set-Cookie")).isEmpty();
        }
        assertThat(db.queryForObject("SELECT count(*) FROM refresh_tokens WHERE user_id = ?", Integer.class, id)).isEqualTo(1);
        db.update("UPDATE users SET enabled = true WHERE id = ?", id);
    }

    private String assertSession(HttpResponse<String> response, UUID id, AuthTestSupport.TestSigningKey key) throws Exception {
        var body = json(response, 200);
        assertThat(body.get("tokenType").asText()).isEqualTo("Bearer");
        assertThat(body.get("expiresIn").asInt()).isEqualTo(900);
        assertThat(body.size()).isEqualTo(3);
        assertThat(response.body()).doesNotContain(PASSWORD, "password", "refreshToken");
        assertThat(response.headers().firstValue("Cache-Control")).contains("no-store");
        String token = body.get("accessToken").asText();
        assertAccessToken(token, id, key);
        return token;
    }

    private SignedJWT assertAccessToken(String value, UUID id, AuthTestSupport.TestSigningKey key) throws Exception {
        var publicKey = (RSAPublicKey) key.pair().getPublic();
        var token = SignedJWT.parse(value);
        assertThat(token.getHeader().getAlgorithm()).isEqualTo(JWSAlgorithm.RS256);
        assertThat(token.getHeader().getKeyID())
                .isEqualTo(new RSAKey.Builder(publicKey).build().computeThumbprint().toString());
        assertThat(token.verify(new RSASSAVerifier(publicKey))).isTrue();
        var claims = token.getJWTClaimsSet();
        assertThat(claims.getIssuer()).isEqualTo("https://auth.example.test");
        assertThat(claims.getAudience()).containsExactly("test-civicsignal-api");
        assertThat(claims.getSubject()).isEqualTo(id.toString());
        assertThat(claims.getStringListClaim("roles")).containsExactly("CITIZEN");
        assertThat(UUID.fromString(claims.getJWTID())).isNotNull();
        assertThat(claims.getIssueTime().toInstant()).isBeforeOrEqualTo(Instant.now());
        assertThat(claims.getExpirationTime().toInstant()).isAfter(Instant.now());
        assertThat(Duration.between(claims.getIssueTime().toInstant(), claims.getExpirationTime().toInstant()))
                .isEqualTo(Duration.ofMinutes(15));
        return token;
    }

    private void assertRefreshSession(ConfigurableApplicationContext app, HttpResponse<String> login, UUID id)
            throws Exception {
        String cookie = login.headers().firstValue("Set-Cookie").orElseThrow();
        assertThat(cookie).contains("HttpOnly", "Secure", "SameSite=Lax", "Path=/api/auth", "Max-Age=604800");
        assertThat(cookie).startsWith("civicsignal_refresh=");
        String opaque = cookie.split(";", 2)[0].substring("civicsignal_refresh=".length());
        String digest = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(opaque.getBytes(StandardCharsets.US_ASCII)));
        assertThat(login.body()).doesNotContain(opaque, digest);
        var db = app.getBean(JdbcTemplate.class);
        assertThat(db.queryForList("SELECT token_hash FROM refresh_tokens WHERE user_id = ?", String.class, id))
                .containsExactly(digest);
        assertThat(db.queryForObject("""
                SELECT extract(epoch FROM expires_at - created_at)::bigint FROM refresh_tokens WHERE user_id = ?
                """, Long.class, id)).isEqualTo(604800L);
    }

    private JsonNode assertProblem(HttpResponse<String> response, int status, String code) {
        var body = json(response, status);
        assertThat(response.headers().firstValue("Content-Type").orElseThrow()).startsWith("application/problem+json");
        assertThat(body.get("code").asText()).isEqualTo(code);
        assertThat(body.get("traceId").asText()).isNotBlank();
        assertThat(response.body()).doesNotContain(PASSWORD);
        return body;
    }

    private JsonNode json(HttpResponse<String> response, int status) {
        assertThat(response.statusCode()).isEqualTo(status);
        return JSON.readTree(response.body());
    }

    private Map<String, String> credentials(String email, String password) {
        return Map.of("email", email, "password", password);
    }

    private Map<String, String> registration(String email, String password) {
        return Map.of("email", email, "password", password, "firstName", "Test", "lastName", "Citizen");
    }

    private HttpResponse<String> post(HttpClient client, ConfigurableApplicationContext app, String path, Object body)
            throws Exception {
        return client.send(request(app, path, body).build(), HttpResponse.BodyHandlers.ofString());
    }

    private HttpRequest.Builder request(ConfigurableApplicationContext app, String path, Object body) {
        int port = ((WebServerApplicationContext) app).getWebServer().getPort();
        return HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(15))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body)));
    }
}

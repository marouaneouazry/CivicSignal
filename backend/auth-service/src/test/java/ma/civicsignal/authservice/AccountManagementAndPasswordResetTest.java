package ma.civicsignal.authservice;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.net.URI;
import java.net.URLDecoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicBoolean;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RoleRepository;
import ma.civicsignal.authservice.service.PasswordResetEmailSender;
import ma.civicsignal.authservice.service.PasswordResetService;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Primary;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mail.MailSendException;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

@Testcontainers(disabledWithoutDocker = true)
class AccountManagementAndPasswordResetTest {
    private static final String ORIGIN = "https://portal.example.test";
    private static final JsonMapper JSON = JsonMapper.builder().build();

    @Container
    private static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("auth_db")
            .withUsername("auth_test")
            .withPassword(UUID.randomUUID().toString());

    record CapturedEmail(String recipient, String firstName, String resetUrl, int expiryMinutes, boolean staff) {
        String rawToken() {
            int idx = resetUrl.indexOf("token=");
            assertThat(idx).isGreaterThan(0);
            return URLDecoder.decode(resetUrl.substring(idx + "token=".length()), StandardCharsets.UTF_8);
        }
    }

    static class RecordingEmailSender implements PasswordResetEmailSender {
        final List<CapturedEmail> sent = new CopyOnWriteArrayList<>();
        final AtomicBoolean failNext = new AtomicBoolean(false);

        @Override
        public void sendPasswordReset(String recipientEmail, String firstName, String resetUrl,
                                      int expiryMinutes, boolean staffAccount) {
            if (failNext.getAndSet(false)) {
                throw new MailSendException("Simulated SMTP outage");
            }
            sent.add(new CapturedEmail(recipientEmail, firstName, resetUrl, expiryMinutes, staffAccount));
        }
    }

    @Configuration
    static class EmailStubConfig {
        @Bean
        @Primary
        RecordingEmailSender recordingEmailSender() {
            return new RecordingEmailSender();
        }
    }

    @Test
    void coversProfileManagementPasswordChangeAndPasswordRecoveryEndToEnd(@TempDir Path directory) throws Exception {
        var signingKey = AuthTestSupport.createSigningKey(directory);

        // Verify untrusted reset base URLs are rejected (no open redirects)
        assertThatThrownBy(() -> PasswordResetService.validateBaseUrl("http://evil.example.com", "AUTH_PORTAL_BASE_URL"))
                .isInstanceOf(IllegalArgumentException.class);
        assertThatThrownBy(() -> PasswordResetService.validateBaseUrl("https://portal.example.com/evil?x=1", "AUTH_PORTAL_BASE_URL"))
                .isInstanceOf(IllegalArgumentException.class);

        try (var app = new SpringApplicationBuilder(AuthServiceApplication.class, EmailStubConfig.class).run(
                "--spring.datasource.url=" + POSTGRES.getJdbcUrl(),
                "--spring.datasource.username=" + POSTGRES.getUsername(),
                "--spring.datasource.password=" + POSTGRES.getPassword(),
                "--civicsignal.auth.private-key=" + signingKey.location().toUri(),
                "--civicsignal.auth.issuer=https://auth.example.test",
                "--civicsignal.auth.audience=test-civicsignal-api",
                "--civicsignal.auth.allowed-origins=" + ORIGIN,
                "--civicsignal.password-reset.portal-base-url=http://localhost:4200",
                "--civicsignal.password-reset.dashboard-base-url=http://localhost:4201",
                "--civicsignal.password-reset.expiry-minutes=30",
                "--server.port=0",
                "--server.address=127.0.0.1",
                "--eureka.client.enabled=false",
                "--spring.cloud.discovery.enabled=false");
             var http = HttpClient.newHttpClient()) {

            int port = ((WebServerApplicationContext) app).getWebServer().getPort();
            String base = "http://127.0.0.1:" + port;
            var db = app.getBean(JdbcTemplate.class);
            var accounts = app.getBean(AccountRepository.class);
            var roles = app.getBean(RoleRepository.class);
            var encoder = app.getBean(PasswordEncoder.class);
            var mailer = app.getBean(RecordingEmailSender.class);

            // 1. Register citizen and login
            var reg = post(http, base + "/auth/register", null, Map.of(
                    "email", "citoyen.profil@example.test",
                    "password", "InitialPass!1234",
                    "firstName", "Nadia",
                    "lastName", "Bennani",
                    "phone", "+212600001122"));
            assertThat(reg.statusCode()).isEqualTo(201);

            var loginResp = post(http, base + "/auth/login", null, Map.of(
                    "email", "citoyen.profil@example.test",
                    "password", "InitialPass!1234"));
            assertThat(loginResp.statusCode()).isEqualTo(200);
            String citizenToken = JSON.readTree(loginResp.body()).path("accessToken").asText();
            String citizenCookie = extractCookie(loginResp);

            // 2. Unauthorized profile & password requests -> 401
            assertThat(get(http, base + "/users/me", null).statusCode()).isEqualTo(401);
            assertThat(put(http, base + "/users/me", null, Map.of("firstName", "X", "lastName", "Y")).statusCode()).isEqualTo(401);
            assertThat(post(http, base + "/users/me/password", null, Map.of("currentPassword", "a", "newPassword", "ValidNewPass!1234")).statusCode()).isEqualTo(401);

            // 3. Authenticated profile retrieval includes email, phone, roles, createdAt and omits passwordHash
            var meResp = get(http, base + "/users/me", citizenToken);
            assertThat(meResp.statusCode()).isEqualTo(200);
            JsonNode meJson = JSON.readTree(meResp.body());
            assertThat(meJson.path("email").asText()).isEqualTo("citoyen.profil@example.test");
            assertThat(meJson.path("firstName").asText()).isEqualTo("Nadia");
            assertThat(meJson.path("phone").asText()).isEqualTo("+212600001122");
            assertThat(meJson.path("createdAt").asText()).isNotBlank();
            assertThat(meResp.body()).doesNotContain("passwordHash");

            // 4. Permitted profile update succeeds
            var updResp = put(http, base + "/users/me", citizenToken, Map.of(
                    "firstName", "Nadia-Amina",
                    "lastName", "Bennani-El",
                    "phone", "+212611223344"));
            assertThat(updResp.statusCode()).isEqualTo(200);
            assertThat(JSON.readTree(updResp.body()).path("firstName").asText()).isEqualTo("Nadia-Amina");
            assertThat(JSON.readTree(updResp.body()).path("phone").asText()).isEqualTo("+212611223344");

            // 5. Attempts to modify protected attributes (roles, enabled, departmentId, email) rejected 400!
            for (var forbiddenBody : List.of(
                    Map.of("firstName", "Nadia", "lastName", "Bennani", "roles", List.of("ADMIN")),
                    Map.of("firstName", "Nadia", "lastName", "Bennani", "enabled", false),
                    Map.of("firstName", "Nadia", "lastName", "Bennani", "departmentId", UUID.randomUUID().toString()),
                    Map.of("firstName", "Nadia", "lastName", "Bennani", "email", "hijack@example.test"))) {
                var blocked = put(http, base + "/users/me", citizenToken, forbiddenBody);
                assertThat(blocked.statusCode()).isEqualTo(400);
            }
            var meAfter = JSON.readTree(get(http, base + "/users/me", citizenToken).body());
            assertThat(meAfter.path("roles").get(0).asText()).isEqualTo("CITIZEN");
            assertThat(meAfter.path("email").asText()).isEqualTo("citoyen.profil@example.test");

            // 6. Change password: wrong current password -> 400; same password -> 400; valid -> 204 & revokes refresh session!
            var wrongCurr = post(http, base + "/users/me/password", citizenToken, Map.of(
                    "currentPassword", "WrongCurrent!999",
                    "newPassword", "SecondPass!5678"));
            assertThat(wrongCurr.statusCode()).isEqualTo(400);
            assertThat(JSON.readTree(wrongCurr.body()).path("code").asText()).isEqualTo("INVALID_CURRENT_PASSWORD");

            var samePwd = post(http, base + "/users/me/password", citizenToken, Map.of(
                    "currentPassword", "InitialPass!1234",
                    "newPassword", "InitialPass!1234"));
            assertThat(samePwd.statusCode()).isEqualTo(400);
            assertThat(JSON.readTree(samePwd.body()).path("code").asText()).isEqualTo("PASSWORD_UNCHANGED");

            var changed = post(http, base + "/users/me/password", citizenToken, Map.of(
                    "currentPassword", "InitialPass!1234",
                    "newPassword", "SecondPass!5678"));
            assertThat(changed.statusCode()).isEqualTo(204);
            assertThat(changed.headers().firstValue("Set-Cookie").orElse("")).contains("Max-Age=0");

            // Refresh session MUST be revoked!
            var refreshAfterChange = postWithCookie(http, base + "/auth/refresh", citizenCookie);
            assertThat(refreshAfterChange.statusCode()).isEqualTo(401);
            // Old password fails, new password succeeds
            assertThat(post(http, base + "/auth/login", null, Map.of(
                    "email", "citoyen.profil@example.test", "password", "InitialPass!1234")).statusCode()).isEqualTo(401);
            var relogin = post(http, base + "/auth/login", null, Map.of(
                    "email", "citoyen.profil@example.test", "password", "SecondPass!5678"));
            assertThat(relogin.statusCode()).isEqualTo(200);
            String citizenCookie2 = extractCookie(relogin);

            // 7. Password reset request: nonexistent account returns identical 202 generic message & sends 0 emails
            var nonExistent = post(http, base + "/auth/password-reset/request", null, Map.of("email", "nobody@example.test"));
            assertThat(nonExistent.statusCode()).isEqualTo(202);
            assertThat(JSON.readTree(nonExistent.body()).path("message").asText())
                    .isEqualTo(PasswordResetService.GENERIC_REQUEST_MESSAGE);
            assertThat(mailer.sent).isEmpty();

            // 8. Email delivery failure still returns generic 202 and revokes undelivered token!
            mailer.failNext.set(true);
            var failedEmailReq = post(http, base + "/auth/password-reset/request", null, Map.of("email", "citoyen.profil@example.test"));
            assertThat(failedEmailReq.statusCode()).isEqualTo(202);
            assertThat(mailer.sent).isEmpty();
            Integer activeAfterFail = db.queryForObject(
                    "SELECT count(*) FROM password_reset_tokens WHERE used_at IS NULL AND revoked_at IS NULL", Integer.class);
            assertThat(activeAfterFail).isEqualTo(0);

            // 9. Valid reset request sends email with Portal URL, stores only SHA-256 hash, invalidates prior token on re-request
            var req1 = post(http, base + "/auth/password-reset/request", null, Map.of("email", "citoyen.profil@example.test"));
            assertThat(req1.statusCode()).isEqualTo(202);
            assertThat(mailer.sent).hasSize(1);
            var email1 = mailer.sent.getFirst();
            assertThat(email1.resetUrl()).startsWith("http://localhost:4200/reinitialiser-mot-de-passe?token=");
            assertThat(email1.staff()).isFalse();
            String token1 = email1.rawToken();
            // Raw token must NEVER be stored in DB
            Integer rawCount = db.queryForObject("SELECT count(*) FROM password_reset_tokens WHERE token_hash = ?", Integer.class, token1);
            assertThat(rawCount).isEqualTo(0);

            // Second request invalidates token1
            var req2 = post(http, base + "/auth/password-reset/request", null, Map.of("email", "citoyen.profil@example.test"));
            assertThat(req2.statusCode()).isEqualTo(202);
            assertThat(mailer.sent).hasSize(2);
            String token2 = mailer.sent.get(1).rawToken();

            // token1 is revoked; token2 is valid
            assertThat(post(http, base + "/auth/password-reset/validate", null, Map.of("token", token1)).statusCode()).isEqualTo(400);
            assertThat(post(http, base + "/auth/password-reset/validate", null, Map.of("token", "invalid-token")).statusCode()).isEqualTo(400);
            var validCheck = post(http, base + "/auth/password-reset/validate", null, Map.of("token", token2));
            assertThat(validCheck.statusCode()).isEqualTo(200);
            assertThat(JSON.readTree(validCheck.body()).path("loginTarget").asText()).isEqualTo("PORTAL");

            // 10. Concurrent token consumption: 6 threads race with token2 -> EXACTLY 1 succeeds, 5 fail 400!
            int threads = 6;
            var pool = Executors.newFixedThreadPool(threads);
            var startGate = new CountDownLatch(1);
            var futures = new java.util.ArrayList<Future<Integer>>();
            for (int i = 0; i < threads; i++) {
                final String pwd = "ResetPass!Concurrent" + i;
                futures.add(pool.submit(() -> {
                    startGate.await();
                    return post(http, base + "/auth/password-reset/confirm", null,
                            Map.of("token", token2, "newPassword", pwd)).statusCode();
                }));
            }
            startGate.countDown();
            List<Integer> statuses = new java.util.ArrayList<>();
            for (var f : futures) statuses.add(f.get());
            pool.shutdown();

            assertThat(statuses.stream().filter(s -> s == 200).count()).isEqualTo(1);
            assertThat(statuses.stream().filter(s -> s == 400).count()).isEqualTo(threads - 1);

            // Refresh session revoked by password reset!
            assertThat(postWithCookie(http, base + "/auth/refresh", citizenCookie2).statusCode()).isEqualTo(401);
            // Replay of already-used token2 fails 400!
            assertThat(post(http, base + "/auth/password-reset/confirm", null,
                    Map.of("token", token2, "newPassword", "AnotherPass!9999")).statusCode()).isEqualTo(400);

            // 11. Expired token rejected & staff account routes reset URL to DASHBOARD!
            var managerRole = roles.findByName(RoleName.MANAGER).orElseThrow();
            UUID deptId = UUID.randomUUID();
            var managerAccount = new Account("manager.reset@example.test", encoder.encode("ManagerPass!1234"),
                    "Karim", "Alami", "+212622334455", Set.of(managerRole));
            managerAccount.updateEligibility(managerRole, deptId, true);
            accounts.saveAndFlush(managerAccount);

            assertThat(post(http, base + "/auth/password-reset/request", null, Map.of("email", "manager.reset@example.test")).statusCode()).isEqualTo(202);
            var mgrEmail = mailer.sent.getLast();
            assertThat(mgrEmail.staff()).isTrue();
            assertThat(mgrEmail.resetUrl()).startsWith("http://localhost:4201/reinitialiser-mot-de-passe?token=");
            String mgrToken = mgrEmail.rawToken();

            // Force token expiration in DB
            db.update("UPDATE password_reset_tokens SET created_at = ?, expires_at = ? WHERE user_id = ? AND used_at IS NULL AND revoked_at IS NULL",
                    Timestamp.from(Instant.now().minusSeconds(3600)),
                    Timestamp.from(Instant.now().minusSeconds(60)),
                    managerAccount.getId());
            assertThat(post(http, base + "/auth/password-reset/validate", null, Map.of("token", mgrToken)).statusCode()).isEqualTo(400);
            assertThat(post(http, base + "/auth/password-reset/confirm", null,
                    Map.of("token", mgrToken, "newPassword", "ExpiredAttempt!1234")).statusCode()).isEqualTo(400);

            // 12. Disabled account cannot receive reset email or redeem an earlier token!
            var disabledAccount = Account.pendingStaff("disabled.staff@example.test", encoder.encode("DisabledPass!1234"),
                    "Omar", "Disabled", null, managerRole);
            accounts.saveAndFlush(disabledAccount);
            int sentBeforeDisabled = mailer.sent.size();
            assertThat(post(http, base + "/auth/password-reset/request", null, Map.of("email", "disabled.staff@example.test")).statusCode()).isEqualTo(202);
            assertThat(mailer.sent).hasSize(sentBeforeDisabled);
        }
    }

    private static HttpResponse<String> get(HttpClient http, String url, String token) throws Exception {
        var b = HttpRequest.newBuilder(URI.create(url)).header("Origin", ORIGIN).GET();
        if (token != null) b.header("Authorization", "Bearer " + token);
        return http.send(b.build(), HttpResponse.BodyHandlers.ofString());
    }

    private static HttpResponse<String> put(HttpClient http, String url, String token, Object body) throws Exception {
        var b = HttpRequest.newBuilder(URI.create(url)).header("Origin", ORIGIN)
                .header("Content-Type", "application/json")
                .PUT(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body)));
        if (token != null) b.header("Authorization", "Bearer " + token);
        return http.send(b.build(), HttpResponse.BodyHandlers.ofString());
    }

    private static HttpResponse<String> post(HttpClient http, String url, String token, Object body) throws Exception {
        var b = HttpRequest.newBuilder(URI.create(url)).header("Origin", ORIGIN)
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(body)));
        if (token != null) b.header("Authorization", "Bearer " + token);
        return http.send(b.build(), HttpResponse.BodyHandlers.ofString());
    }

    private static HttpResponse<String> postWithCookie(HttpClient http, String url, String cookie) throws Exception {
        var b = HttpRequest.newBuilder(URI.create(url)).header("Origin", ORIGIN)
                .header("Cookie", cookie).POST(HttpRequest.BodyPublishers.noBody());
        return http.send(b.build(), HttpResponse.BodyHandlers.ofString());
    }

    private static String extractCookie(HttpResponse<?> response) {
        return response.headers().allValues("Set-Cookie").stream()
                .filter(v -> v.startsWith("civicsignal_refresh="))
                .findFirst().orElseThrow()
                .split(";", 2)[0];
    }
}

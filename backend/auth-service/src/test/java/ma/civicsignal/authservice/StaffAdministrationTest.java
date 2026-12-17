package ma.civicsignal.authservice;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.time.Instant;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import ma.civicsignal.authservice.dto.RegisterRequest;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RoleRepository;
import ma.civicsignal.authservice.service.AdminBootstrap;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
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

@Testcontainers
class StaffAdministrationTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final String ADMIN = "first-admin@example.test";
    private static final String PASSWORD = "staff-suite-fixture-passphrase";
    private static final String ORIGIN = "https://portal.example.test";

    @Container
    private static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("auth_db").withUsername("auth_staff_test")
            .withPassword(UUID.randomUUID().toString());

    private static ConfigurableApplicationContext app;
    private static JdbcTemplate db;
    private static HttpClient http;

    @BeforeAll
    static void start(@TempDir Path keys) throws Exception {
        assertThatThrownBy(() -> BootstrapAdminCommand.run(null)).isInstanceOf(IllegalStateException.class);
        var signingKey = AuthTestSupport.createSigningKey(keys);
        try (var command = BootstrapAdminCommand.start(
                "--spring.datasource.url=" + POSTGRES.getJdbcUrl(),
                "--spring.datasource.username=" + POSTGRES.getUsername(),
                "--spring.datasource.password=" + POSTGRES.getPassword(),
                "--civicsignal.auth.private-key=" + signingKey.location().toUri(),
                "--civicsignal.workflow-directory.enabled=true",
                "--civicsignal.notification-directory.enabled=true")) {
            assertThat(command).isNotInstanceOf(WebServerApplicationContext.class);
            var bootstrap = command.getBean(AdminBootstrap.class);
            var input = new RegisterRequest(ADMIN, PASSWORD, "First", "Admin", null);
            var first = CompletableFuture.supplyAsync(() -> tryBootstrap(bootstrap, input));
            var second = CompletableFuture.supplyAsync(() -> tryBootstrap(bootstrap, input));
            assertThat(List.of(first.join(), second.join())).containsExactlyInAnyOrder("CREATED", "ADMIN_ALREADY_EXISTS");
        }
        app = AuthTestSupport.startAuth(POSTGRES, signingKey);
        db = app.getBean(JdbcTemplate.class);
        http = HttpClient.newHttpClient();
    }

    @AfterAll
    static void stop() {
        if (http != null) {
            http.close();
        }
        if (app != null) {
            app.close();
        }
    }

    @Test
    void operatorProvisionIsAuditedAndCannotBeInvokedOverHttp() throws Exception {
        var session = login(ADMIN);
        var identity = send("GET", "/users/me", session.accessToken(), null);
        assertThat(identity.statusCode()).isEqualTo(200);
        assertThat(json(identity).path("roles").get(0).asString()).isEqualTo("ADMIN");
        assertThat(auditCount("ADMIN_BOOTSTRAPPED")).isEqualTo(1);
        assertThat(send("POST", "/auth/bootstrap-admin", null, Map.of()).statusCode()).isIn(401, 403, 404);
    }

    @Test
    void invitationsExpireRotateAndCanOnlyBeRedeemedOnce() throws Exception {
        String admin = login(ADMIN).accessToken();
        var issue = send("POST", "/users/invitations", admin, Map.of(
                "email", "  INVITED@EXAMPLE.TEST  ", "role", "AGENT"));
        assertThat(issue.statusCode()).isEqualTo(201);
        assertThat(issue.headers().firstValue("Cache-Control")).contains("no-store");
        var invitation = json(issue).path("invitation");
        var id = UUID.fromString(invitation.path("id").asString());
        String path = "/users/invitations/" + id;
        String first = json(issue).path("token").asString();
        assertThat(invitation.path("email").asString()).isEqualTo("invited@example.test");
        assertThat(Duration.between(instant(invitation, "issuedAt"), instant(invitation, "expiresAt")))
                .isEqualTo(Duration.ofHours(24));
        assertThat(db.queryForObject("SELECT token_digest FROM staff_invitations WHERE id=?", String.class, id))
                .isEqualTo(HexFormat.of().formatHex(
                        MessageDigest.getInstance("SHA-256").digest(first.getBytes(StandardCharsets.US_ASCII))));
        assertThat(send("POST", "/users/invitations", admin, Map.of(
                "email", "invited@example.test", "role", "AGENT")).statusCode()).isEqualTo(409);
        assertThat(send("POST", "/users/invitations", admin, Map.of(
                "email", "disallowed@example.test", "role", "ADMIN")).statusCode()).isEqualTo(400);
        assertThat(send("DELETE", path, admin, null).statusCode()).isEqualTo(204);
        assertThat(send("DELETE", path, admin, null).statusCode()).isEqualTo(204);
        var rejected = http.send(accept(first, ORIGIN), HttpResponse.BodyHandlers.ofString());
        assertThat(rejected.statusCode()).isEqualTo(400);
        assertThat(rejected.headers().firstValue("Content-Type")).hasValueSatisfying(
                value -> assertThat(value).startsWith("application/problem+json"));

        var renewed = send("POST", path + "/reissue", admin, null);
        assertThat(renewed.statusCode()).isEqualTo(200);
        String expired = json(renewed).path("token").asString();
        assertThat(expired).isNotEqualTo(first);
        assertInvalidInvitation(http.send(accept(first, ORIGIN), HttpResponse.BodyHandlers.ofString()), rejected);
        db.update("""
                UPDATE staff_invitations
                SET issued_at=now() - interval '25 hours', expires_at=now() - interval '1 hour' WHERE id=?
                """, id);
        assertInvalidInvitation(http.send(accept(expired, ORIGIN), HttpResponse.BodyHandlers.ofString()), rejected);
        var reissued = send("POST", path + "/reissue", admin, null);
        assertThat(reissued.statusCode()).isEqualTo(200);
        String current = json(reissued).path("token").asString();
        assertThat(http.send(accept(current, "https://untrusted.example.test"),
                HttpResponse.BodyHandlers.ofString()).statusCode()).isEqualTo(403);
        var request = accept(current, ORIGIN);
        var one = http.sendAsync(request, HttpResponse.BodyHandlers.ofString());
        var two = http.sendAsync(request, HttpResponse.BodyHandlers.ofString());
        var pair = List.of(one.get(), two.get());
        assertThat(pair).extracting(HttpResponse::statusCode).containsExactlyInAnyOrder(204, 400);
        assertInvalidInvitation(pair.stream().filter(result -> result.statusCode() == 400).findFirst().orElseThrow(),
                rejected);
        assertThat(pair).allSatisfy(result -> assertThat(result.headers().firstValue("Set-Cookie")).isEmpty());

        var hash = db.queryForObject("SELECT password_hash FROM users WHERE email=?", String.class, "invited@example.test");
        assertThat(hash).startsWith("$2").isNotEqualTo(PASSWORD);
        assertThat(app.getBean(PasswordEncoder.class).matches(PASSWORD, hash)).isTrue();
        var directory = send("GET", "/users?enabled=false&role=AGENT", admin, null);
        assertThat(directory.statusCode()).isEqualTo(200);
        var staff = json(directory).path("items").get(0);
        assertThat(staff.path("email").asString()).isEqualTo("invited@example.test");
        assertThat(staff.path("departmentId").isNull()).isTrue();
        assertThat(staff.path("enabled").asBoolean()).isFalse();
        assertThat(loginResponse("invited@example.test").statusCode()).isEqualTo(401);
        assertThat(db.queryForObject("SELECT count(*) FROM refresh_tokens WHERE user_id=?", Integer.class,
                UUID.fromString(staff.path("id").asString()))).isZero();
        var listed = send("GET", "/users/invitations", admin, null);
        assertThat(listed.statusCode()).isEqualTo(200);
        assertThat(json(listed).path("items").get(0).path("state").asString()).isEqualTo("ACCEPTED");
        assertThat(listed.body() + directory.body()).doesNotContain(first, expired, current, "tokenDigest", "password");
    }

    @Test
    void staffChangesRequireLiveAdminAndWorkflowAndSessionRevocationIsScoped() throws Exception {
        String admin = login(ADMIN).accessToken();
        UUID actor = account("fixture-admin@example.test", RoleName.ADMIN);
        UUID agent = account("fixture-agent@example.test", RoleName.AGENT);
        UUID citizen = account("fixture-citizen@example.test", RoleName.CITIZEN);
        String path = "/users/" + agent;
        var staleAdmin = login("fixture-admin@example.test");
        var first = login("fixture-agent@example.test");
        var second = login("fixture-agent@example.test");
        var unrelated = login("fixture-citizen@example.test");
        assertThat(send("GET", path, null, null).statusCode()).isEqualTo(401);
        assertThat(send("GET", path, first.accessToken(), null).statusCode()).isEqualTo(403);
        assertThat(send("GET", "/users/" + citizen, admin, null).statusCode()).isEqualTo(404);
        assertThat(send("DELETE", "/users/" + actor, admin, null).statusCode()).isEqualTo(404);

        var edited = send("PUT", path, admin, Map.of("firstName", "Updated", "lastName", "Agent", "enabled", true));
        assertThat(edited.statusCode()).isEqualTo(200);
        assertThat(json(edited).path("firstName").asString()).isEqualTo("Updated");
        assertWorkflowBlocked(send("PUT", path, admin,
                Map.of("firstName", "Uncommitted", "lastName", "Agent", "enabled", false)));
        assertWorkflowBlocked(send("DELETE", path, admin, null));
        assertWorkflowBlocked(send("PUT", path + "/roles", admin, Map.of("roles", List.of("MANAGER"))));
        assertWorkflowBlocked(send("PUT", path + "/department", admin, Map.of("departmentId", UUID.randomUUID())));
        assertThat(send("PUT", path + "/roles", admin, Map.of("roles", List.of("ADMIN"))).statusCode()).isEqualTo(400);
        var unchanged = json(send("GET", path, admin, null));
        assertThat(unchanged.path("firstName").asString()).isEqualTo("Updated");
        assertThat(unchanged.path("enabled").asBoolean()).isTrue();
        assertThat(unchanged.path("roles").get(0).asString()).isEqualTo("AGENT");
        assertThat(unchanged.path("departmentId").isNull()).isTrue();
        assertThat(db.queryForObject("SELECT count(*) FROM refresh_tokens WHERE user_id=? AND NOT revoked",
                Integer.class, agent)).isEqualTo(2);

        assertThat(send("POST", path + "/sessions/revoke", admin, null).statusCode()).isEqualTo(204);
        assertThat(send("POST", path + "/sessions/revoke", admin, null).statusCode()).isEqualTo(204);
        assertThat(refresh(first).statusCode()).isEqualTo(401);
        assertThat(refresh(second).statusCode()).isEqualTo(401);
        assertThat(refresh(unrelated).statusCode()).isEqualTo(200);
        assertThat(auditCount("PROFILE_UPDATED")).isEqualTo(1);
        assertThat(auditCount("SESSIONS_REVOKED")).isEqualTo(1);

        db.update("UPDATE users SET enabled=false WHERE id=?", actor);
        assertThat(send("GET", "/users", staleAdmin.accessToken(), null).statusCode()).isEqualTo(403);
        assertThat(send("POST", "/users/invitations", staleAdmin.accessToken(),
                Map.of("email", "stale-admin-action@example.test", "role", "AGENT")).statusCode()).isEqualTo(403);
    }

    private static String tryBootstrap(AdminBootstrap bootstrap, RegisterRequest input) {
        try {
            bootstrap.provision(input);
            return "CREATED";
        } catch (AuthFailure failure) {
            return failure.reason().name();
        }
    }

    private static UUID account(String email, RoleName role) {
        var accounts = app.getBean(AccountRepository.class);
        var roles = app.getBean(RoleRepository.class);
        var hash = app.getBean(PasswordEncoder.class).encode(PASSWORD);
        return accounts.saveAndFlush(new Account(email, hash, "Test", "Fixture", null,
                Set.of(roles.findByName(role).orElseThrow()))).getId();
    }

    private static int auditCount(String action) {
        return db.queryForObject("SELECT count(*) FROM staff_admin_audit WHERE action=?", Integer.class, action);
    }

    private static Instant instant(JsonNode node, String field) {
        return Instant.parse(node.path(field).asString());
    }

    private static void assertWorkflowBlocked(HttpResponse<String> response) {
        assertThat(response.statusCode()).isEqualTo(503);
        assertThat(json(response).path("code").asString()).isEqualTo("WORKFLOW_SAFEGUARD_UNAVAILABLE");
    }

    private static void assertInvalidInvitation(HttpResponse<String> actual, HttpResponse<String> baseline) {
        assertThat(actual.statusCode()).isEqualTo(400);
        assertThat(json(actual).path("code").asString()).isEqualTo("INVALID_INVITATION");
        assertThat(json(actual).path("detail")).isEqualTo(json(baseline).path("detail"));
    }

    private static Session login(String email) throws Exception {
        var response = loginResponse(email);
        assertThat(response.statusCode()).isEqualTo(200);
        var cookie = response.headers().firstValue("Set-Cookie").orElseThrow().split(";", 2)[0];
        return new Session(json(response).path("accessToken").asString(), cookie);
    }

    private static HttpResponse<String> loginResponse(String email) throws Exception {
        return send("POST", "/auth/login", null, Map.of("email", email, "password", PASSWORD));
    }

    private static HttpResponse<String> refresh(Session session) throws Exception {
        var request = request("/auth/refresh", ORIGIN).header("Cookie", session.cookie())
                .POST(HttpRequest.BodyPublishers.noBody()).build();
        return http.send(request, HttpResponse.BodyHandlers.ofString());
    }

    private static HttpRequest accept(String token, String origin) {
        return request("/auth/invitations/accept", origin).POST(body(Map.of(
                "token", token, "password", PASSWORD, "firstName", "Test", "lastName", "Invitee"))).build();
    }

    private static HttpResponse<String> send(String method, String path, String token, Map<String, ?> payload)
            throws Exception {
        var request = request(path, ORIGIN);
        if (token != null) {
            request.header("Authorization", "Bearer " + token);
        }
        return http.send(request.method(method, body(payload)).build(), HttpResponse.BodyHandlers.ofString());
    }

    private static HttpRequest.Builder request(String path, String origin) {
        int port = ((WebServerApplicationContext) app).getWebServer().getPort();
        return HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(20)).header("Origin", origin).header("Content-Type", "application/json");
    }

    private static HttpRequest.BodyPublisher body(Map<String, ?> payload) {
        return payload == null ? HttpRequest.BodyPublishers.noBody()
                : HttpRequest.BodyPublishers.ofString(JSON.writeValueAsString(payload));
    }

    private static JsonNode json(HttpResponse<String> response) {
        return JSON.readTree(response.body());
    }

    private record Session(String accessToken, String cookie) {
    }
}

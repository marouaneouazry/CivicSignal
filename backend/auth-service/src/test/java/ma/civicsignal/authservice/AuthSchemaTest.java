package ma.civicsignal.authservice;

import static org.assertj.core.api.Assertions.assertThat;
import static org.junit.jupiter.api.Assertions.assertThrows;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.sql.SQLException;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RefreshToken;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RefreshTokenRepository;
import ma.civicsignal.authservice.repository.RoleRepository;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.support.TransactionTemplate;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;
import org.testcontainers.postgresql.PostgreSQLContainer;

@Testcontainers(disabledWithoutDocker = true)
class AuthSchemaTest {
    private static final String BCRYPT_FIXTURE = "$2b$12$" + "a".repeat(53);
    private static final String DIGEST_FIXTURE = "b".repeat(64);

    @Container
    private static final PostgreSQLContainer POSTGRES = new PostgreSQLContainer("postgres:17.12")
            .withDatabaseName("auth_db")
            .withUsername("auth_test")
            .withPassword(UUID.randomUUID().toString());

    @Test
    void migratesEmptyPostgresAndPreservesAccountsAndSessionsOnRestart() throws Exception {
        UUID accountId;
        UUID refreshId;
        UUID familyId = UUID.randomUUID();
        Instant createdAt = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        Instant expiresAt = createdAt.plus(7, ChronoUnit.DAYS);
        try (var app = startAuth()) {
            var db = app.getBean(JdbcTemplate.class);
            assertMigrationsAndRoles(db);
            assertHealth(app);

            var accounts = app.getBean(AccountRepository.class);
            var citizen = app.getBean(RoleRepository.class).findByName(RoleName.CITIZEN).orElseThrow();
            var account = accounts.saveAndFlush(new Account(
                    "Citizen@Example.test", BCRYPT_FIXTURE, "Test", "Citizen", Set.of(citizen)));
            accountId = account.getId();
            assertThat(accounts.findByNormalizedEmail("  CITIZEN@example.TEST ").orElseThrow().getId())
                    .isEqualTo(accountId);
            assertThat(db.queryForObject("SELECT normalized_email FROM users WHERE id = ?", String.class, accountId))
                    .isEqualTo("citizen@example.test");

            var sessions = app.getBean(RefreshTokenRepository.class);
            var session = sessions.saveAndFlush(new RefreshToken(
                    account, familyId, DIGEST_FIXTURE, createdAt, expiresAt));
            refreshId = session.getId();

            assertSqlState("23505", () -> db.update("""
                    INSERT INTO users (id, email, password_hash, first_name, last_name)
                    VALUES (?, '  citizen@EXAMPLE.test ', ?, 'Second', 'Account')
                    """, UUID.randomUUID(), BCRYPT_FIXTURE));
            assertSqlState("23514", () -> db.update("""
                    INSERT INTO users (id, email, password_hash, first_name, last_name)
                    VALUES (?, 'second@example.test', 'invalid-format', 'Second', 'Account')
                    """, UUID.randomUUID()));
            assertSqlState("23505", () -> db.update("""
                    INSERT INTO user_roles (user_id, role_id)
                    SELECT ?, id FROM roles WHERE name = 'CITIZEN'
                    """, accountId));
            assertSqlState("23503", () -> db.update(
                    "INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)", accountId, UUID.randomUUID()));
            assertSqlState("23503", () -> db.update("""
                    UPDATE refresh_tokens SET user_id = ? WHERE id = ?
                    """, UUID.randomUUID(), refreshId));
            assertSqlState("23514", () -> db.update(
                    "UPDATE refresh_tokens SET token_hash = 'invalid-format' WHERE id = ?", refreshId));
            assertSqlState("23514", () -> db.update(
                    "UPDATE refresh_tokens SET expires_at = created_at WHERE id = ?", refreshId));
            assertSqlState("23514", () -> db.update(
                    "UPDATE refresh_tokens SET used_at = created_at WHERE id = ?", refreshId));
            assertSqlState("23505", () -> db.update("""
                    INSERT INTO refresh_tokens (id, user_id, family_id, token_hash, created_at, expires_at)
                    SELECT ?, user_id, family_id, token_hash, created_at, expires_at FROM refresh_tokens WHERE id = ?
                    """, UUID.randomUUID(), refreshId));

            db.update("UPDATE users SET enabled = false WHERE id = ?", accountId);
            db.update("""
                    UPDATE refresh_tokens SET revoked = true, revoked_at = created_at, used_at = created_at
                    WHERE id = ?
                    """, refreshId);
        }

        try (var app = startAuth()) {
            assertMigrationsAndRoles(app.getBean(JdbcTemplate.class));
            assertHealth(app);

            new TransactionTemplate(app.getBean(org.springframework.transaction.PlatformTransactionManager.class))
                    .executeWithoutResult(status -> {
                        var account = app.getBean(AccountRepository.class).findById(accountId).orElseThrow();
                        assertThat(account.getEmail()).isEqualTo("Citizen@Example.test");
                        assertThat(account.isEnabled()).isFalse();
                        assertThat(account.getRoles()).extracting(role -> role.getName())
                                .containsExactly(RoleName.CITIZEN);
                        var sessions = app.getBean(RefreshTokenRepository.class);
                        var token = sessions.findByTokenDigest(DIGEST_FIXTURE).orElseThrow();
                        assertThat(token.getId()).isEqualTo(refreshId);
                        assertThat(token.getFamilyId()).isEqualTo(familyId);
                        assertThat(token.getExpiresAt()).isEqualTo(expiresAt);
                        assertThat(token.isRevoked()).isTrue();
                        assertThat(sessions.findAllByAccountIdAndFamilyId(accountId, familyId))
                                .extracting(RefreshToken::getId).containsExactly(refreshId);
                    });
        }
    }

    private ConfigurableApplicationContext startAuth() {
        return new SpringApplicationBuilder(AuthServiceApplication.class).run(
                "--spring.config.location=classpath:/application.yml",
                "--spring.config.import=",
                "--spring.datasource.url=" + POSTGRES.getJdbcUrl(),
                "--spring.datasource.username=" + POSTGRES.getUsername(),
                "--spring.datasource.password=" + POSTGRES.getPassword(),
                "--server.port=0",
                "--server.address=127.0.0.1",
                "--eureka.client.enabled=false",
                "--spring.cloud.discovery.enabled=false");
    }

    private void assertMigrationsAndRoles(JdbcTemplate db) {
        assertThat(db.queryForObject("SELECT current_database()", String.class)).isEqualTo("auth_db");
        assertThat(db.queryForList("""
                SELECT version FROM flyway_schema_history WHERE success ORDER BY installed_rank
                """, String.class)).containsExactly("1", "2");
        assertThat(db.queryForList("SELECT name FROM roles", String.class))
                .containsExactlyInAnyOrder("CITIZEN", "MANAGER", "AGENT", "ADMIN");
    }

    private void assertHealth(ConfigurableApplicationContext app) throws Exception {
        int port = ((WebServerApplicationContext) app).getWebServer().getPort();
        var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/actuator/health"))
                .timeout(java.time.Duration.ofSeconds(5))
                .build();
        try (var client = HttpClient.newHttpClient()) {
            var response = client.send(request, HttpResponse.BodyHandlers.ofString());
            assertThat(response.statusCode()).isEqualTo(200);
            assertThat(response.body()).contains("\"status\":\"UP\"");
        }
    }

    private void assertSqlState(String expected, Runnable operation) {
        var error = assertThrows(DataAccessException.class, operation::run);
        assertThat(error.getMostSpecificCause()).isInstanceOfSatisfying(SQLException.class,
                cause -> assertThat(cause.getSQLState()).isEqualTo(expected));
    }
}

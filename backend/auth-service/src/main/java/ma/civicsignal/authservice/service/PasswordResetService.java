package ma.civicsignal.authservice.service;

import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.sql.Timestamp;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Locale;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.dto.AccountDtos.*;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RefreshTokenRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class PasswordResetService {
    private static final Logger LOG = LoggerFactory.getLogger(PasswordResetService.class);
    public static final String GENERIC_REQUEST_MESSAGE =
            "Si un compte correspond à cette adresse e-mail, vous recevrez un lien permettant de réinitialiser votre mot de passe.";
    public static final String TARGET_PORTAL = "PORTAL";
    public static final String TARGET_DASHBOARD = "DASHBOARD";

    private final AccountRepository accounts;
    private final RefreshTokenRepository refreshTokens;
    private final PasswordEncoder passwords;
    private final PasswordResetEmailSender emailSender;
    private final JdbcTemplate db;
    private final Clock clock;
    private final Duration tokenLifetime;
    private final String portalBaseUrl;
    private final String dashboardBaseUrl;

    public PasswordResetService(
            AccountRepository accounts,
            RefreshTokenRepository refreshTokens,
            PasswordEncoder passwords,
            PasswordResetEmailSender emailSender,
            JdbcTemplate db,
            Clock clock,
            @Value("${civicsignal.password-reset.expiry-minutes:30}") int expiryMinutes,
            @Value("${civicsignal.password-reset.portal-base-url:http://localhost:4200}") String portalBaseUrl,
            @Value("${civicsignal.password-reset.dashboard-base-url:http://localhost:4201}") String dashboardBaseUrl) {
        if (expiryMinutes < 5 || expiryMinutes > 1440) {
            throw new IllegalArgumentException("civicsignal.password-reset.expiry-minutes must be between 5 and 1440");
        }
        this.accounts = accounts;
        this.refreshTokens = refreshTokens;
        this.passwords = passwords;
        this.emailSender = emailSender;
        this.db = db;
        this.clock = clock;
        this.tokenLifetime = Duration.ofMinutes(expiryMinutes);
        this.portalBaseUrl = validateBaseUrl(portalBaseUrl, "AUTH_PORTAL_BASE_URL");
        this.dashboardBaseUrl = validateBaseUrl(dashboardBaseUrl, "AUTH_DASHBOARD_BASE_URL");
    }

    public static String validateBaseUrl(String raw, String settingName) {
        var invalid = new IllegalArgumentException(settingName + " must be an HTTPS origin or loopback HTTP origin");
        if (raw == null || raw.isBlank()) {
            throw invalid;
        }
        URI uri;
        try {
            uri = URI.create(raw.strip());
        } catch (IllegalArgumentException e) {
            throw invalid;
        }
        String scheme = uri.getScheme();
        String host = uri.getHost();
        boolean isHttps = "https".equalsIgnoreCase(scheme);
        boolean isLoopbackHttp = "http".equalsIgnoreCase(scheme) && host != null
                && Set.of("localhost", "127.0.0.1", "[::1]").contains(host.toLowerCase(Locale.ROOT));
        if (host == null || uri.getRawUserInfo() != null || uri.getRawQuery() != null
                || uri.getRawFragment() != null || !Set.of("", "/").contains(uri.getRawPath())
                || uri.getPort() == 0 || uri.getPort() > 65535 || !(isHttps || isLoopbackHttp)) {
            throw invalid;
        }
        String normalized = uri.toString();
        return normalized.endsWith("/") ? normalized.substring(0, normalized.length() - 1) : normalized;
    }

    @Transactional
    public PasswordResetRequestedResponse requestReset(PasswordResetRequest request) {
        Account account = accounts.findIdByNormalizedEmail(request.email())
                .flatMap(accounts::findLockedById)
                .orElse(null);

        if (account == null || !account.isEnabled()) {
            // Perform comparable token generation work without revealing account existence or disabled state.
            OpaqueToken.digest(OpaqueToken.generate());
            return new PasswordResetRequestedResponse(GENERIC_REQUEST_MESSAGE);
        }

        Instant now = now();
        // Invalidate any previous outstanding reset tokens for this account.
        db.update("""
                UPDATE password_reset_tokens
                SET revoked_at = GREATEST(created_at, ?)
                WHERE user_id = ? AND used_at IS NULL AND revoked_at IS NULL
                """, Timestamp.from(now), account.getId());

        UUID tokenId = UUID.randomUUID();
        String rawToken = OpaqueToken.generate();
        String tokenHash = OpaqueToken.digest(rawToken);
        Instant expiresAt = now.plus(tokenLifetime);

        db.update("""
                INSERT INTO password_reset_tokens (id, user_id, token_hash, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?)
                """, tokenId, account.getId(), tokenHash, Timestamp.from(now), Timestamp.from(expiresAt));

        boolean staffAccount = isStaffAccount(account);
        String baseUrl = staffAccount ? dashboardBaseUrl : portalBaseUrl;
        String resetUrl = baseUrl + "/reinitialiser-mot-de-passe?token="
                + URLEncoder.encode(rawToken, StandardCharsets.UTF_8);

        try {
            emailSender.sendPasswordReset(
                    account.getEmail(),
                    account.getFirstName(),
                    resetUrl,
                    (int) tokenLifetime.toMinutes(),
                    staffAccount);
        } catch (RuntimeException error) {
            // Revoke the undelivered token immediately and avoid leaking secrets, tokens, or account existence.
            db.update("UPDATE password_reset_tokens SET revoked_at = GREATEST(created_at, ?) WHERE id = ?",
                    Timestamp.from(now()), tokenId);
            LOG.warn("Password reset email delivery failed ({}); undelivered reset token revoked.",
                    error.getClass().getSimpleName());
        }

        return new PasswordResetRequestedResponse(GENERIC_REQUEST_MESSAGE);
    }

    @Transactional(readOnly = true)
    public PasswordResetValidationResponse validateToken(String rawToken) {
        if (!OpaqueToken.valid(rawToken)) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_RESET_TOKEN);
        }
        String tokenHash = OpaqueToken.digest(rawToken);
        Instant now = now();
        var userIds = db.queryForList("""
                SELECT t.user_id
                FROM password_reset_tokens t
                JOIN users u ON u.id = t.user_id
                WHERE t.token_hash = ?
                  AND t.used_at IS NULL
                  AND t.revoked_at IS NULL
                  AND t.expires_at > ?
                  AND u.enabled = true
                """, UUID.class, tokenHash, Timestamp.from(now));
        if (userIds.isEmpty()) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_RESET_TOKEN);
        }
        var account = accounts.findById(userIds.getFirst())
                .filter(Account::isEnabled)
                .orElseThrow(() -> new AuthFailure(AuthFailure.Reason.INVALID_RESET_TOKEN));
        return new PasswordResetValidationResponse(true, loginTargetFor(account));
    }

    @Transactional
    public PasswordResetConfirmedResponse confirmReset(PasswordResetConfirmRequest request) {
        if (!OpaqueToken.valid(request.token())) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_RESET_TOKEN);
        }
        String tokenHash = OpaqueToken.digest(request.token());
        Instant now = now();

        // Atomic single-use consumption prevents concurrent replay of the same token.
        var consumedUserIds = db.queryForList("""
                UPDATE password_reset_tokens
                SET used_at = GREATEST(created_at, ?)
                WHERE token_hash = ?
                  AND used_at IS NULL
                  AND revoked_at IS NULL
                  AND expires_at > ?
                RETURNING user_id
                """, UUID.class, Timestamp.from(now), tokenHash, Timestamp.from(now));

        if (consumedUserIds.isEmpty()) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_RESET_TOKEN);
        }

        UUID userId = consumedUserIds.getFirst();
        Account account = accounts.findLockedById(userId)
                .orElseThrow(() -> new AuthFailure(AuthFailure.Reason.INVALID_RESET_TOKEN));
        if (!account.isEnabled()) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_RESET_TOKEN);
        }

        account.updatePasswordHash(passwords.encode(request.newPassword()));
        accounts.saveAndFlush(account);

        // Revoke all active refresh sessions and any other outstanding reset tokens for this account.
        refreshTokens.revokeAllSessions(account.getId(), now);
        db.update("""
                UPDATE password_reset_tokens
                SET revoked_at = GREATEST(created_at, ?)
                WHERE user_id = ? AND used_at IS NULL AND revoked_at IS NULL
                """, Timestamp.from(now), account.getId());

        return new PasswordResetConfirmedResponse(loginTargetFor(account));
    }

    static boolean isStaffAccount(Account account) {
        return account.getRoles().stream()
                .map(role -> role.getName())
                .anyMatch(name -> name == RoleName.ADMIN || name == RoleName.MANAGER || name == RoleName.AGENT);
    }

    static String loginTargetFor(Account account) {
        return isStaffAccount(account) ? TARGET_DASHBOARD : TARGET_PORTAL;
    }

    private Instant now() {
        return clock.instant().truncatedTo(ChronoUnit.SECONDS);
    }
}

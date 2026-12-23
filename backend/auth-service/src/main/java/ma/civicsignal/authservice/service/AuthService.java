package ma.civicsignal.authservice.service;

import java.sql.Timestamp;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import ma.civicsignal.authservice.config.AuthProperties;
import ma.civicsignal.authservice.dto.AccountDtos;
import ma.civicsignal.authservice.dto.Credentials;
import ma.civicsignal.authservice.dto.RegisterRequest;
import ma.civicsignal.authservice.dto.SessionResponse;
import ma.civicsignal.authservice.dto.UserResponse;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.entity.RefreshToken;
import ma.civicsignal.authservice.entity.Role;
import ma.civicsignal.authservice.entity.RoleName;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.AccountRepository;
import ma.civicsignal.authservice.repository.RefreshTokenRepository;
import ma.civicsignal.authservice.repository.RoleRepository;
import ma.civicsignal.authservice.security.AccessTokenIssuer;
import org.hibernate.exception.ConstraintViolationException;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.http.ResponseCookie;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AuthService {
    public static final String REFRESH_COOKIE_NAME = "civicsignal_refresh";
    private static final Duration REFRESH_LIFETIME = Duration.ofDays(7);

    private final AccountRepository accounts;
    private final RoleRepository roles;
    private final RefreshTokenRepository refreshTokens;
    private final PasswordEncoder passwords;
    private final AccessTokenIssuer accessTokens;
    private final AuthProperties properties;
    private final JdbcTemplate db;
    private final Clock clock;
    private final String missingAccountHash;

    public AuthService(AccountRepository accounts, RoleRepository roles, RefreshTokenRepository refreshTokens,
                       PasswordEncoder passwords, AccessTokenIssuer accessTokens, AuthProperties properties,
                       JdbcTemplate db, Clock clock) {
        this.accounts = accounts;
        this.roles = roles;
        this.refreshTokens = refreshTokens;
        this.passwords = passwords;
        this.accessTokens = accessTokens;
        this.properties = properties;
        this.db = db;
        this.clock = clock;
        this.missingAccountHash = passwords.encode(OpaqueToken.generate());
    }

    @Transactional
    public UserResponse register(RegisterRequest request) {
        Role citizen = roles.findByName(RoleName.CITIZEN)
                .orElseThrow(() -> new IllegalStateException("The CITIZEN role has not been migrated"));
        var account = new Account(request.email(), passwords.encode(request.password()),
                request.firstName(), request.lastName(), request.phone(), Set.of(citizen));

        try {
            accounts.saveAndFlush(account);
        } catch (DataIntegrityViolationException error) {
            if (emailConflict(error)) {
                throw new AuthFailure(AuthFailure.Reason.EMAIL_ALREADY_REGISTERED);
            }
            throw error;
        }

        return userResponse(account);
    }

    @Transactional(readOnly = true)
    public UserResponse currentUser(UUID accountId) {
        var account = accounts.findById(accountId)
                .orElseThrow(() -> new AuthFailure(AuthFailure.Reason.ACCOUNT_NOT_FOUND));
        return userResponse(account);
    }

    @Transactional
    public UserResponse updateProfile(UUID accountId, AccountDtos.ProfileUpdateRequest request) {
        var account = accounts.findLockedById(accountId)
                .orElseThrow(() -> new AuthFailure(AuthFailure.Reason.ACCOUNT_NOT_FOUND));
        if (!account.isEnabled()) {
            throw new AuthFailure(AuthFailure.Reason.FORBIDDEN);
        }
        account.updateProfile(request.firstName(), request.lastName(), request.phone());
        accounts.saveAndFlush(account);
        return userResponse(account);
    }

    @Transactional
    public void changePassword(UUID accountId, AccountDtos.ChangePasswordRequest request) {
        var account = accounts.findLockedById(accountId)
                .orElseThrow(() -> new AuthFailure(AuthFailure.Reason.ACCOUNT_NOT_FOUND));
        if (!account.isEnabled()) {
            throw new AuthFailure(AuthFailure.Reason.FORBIDDEN);
        }
        if (!passwords.matches(request.currentPassword(), account.getPasswordHash())) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_CURRENT_PASSWORD);
        }
        if (passwords.matches(request.newPassword(), account.getPasswordHash())) {
            throw new AuthFailure(AuthFailure.Reason.PASSWORD_UNCHANGED);
        }
        Instant now = now();
        account.updatePasswordHash(passwords.encode(request.newPassword()));
        accounts.saveAndFlush(account);
        refreshTokens.revokeAllSessions(account.getId(), now);
        db.update("""
                UPDATE password_reset_tokens
                SET revoked_at = GREATEST(created_at, ?)
                WHERE user_id = ? AND used_at IS NULL AND revoked_at IS NULL
                """, Timestamp.from(now), account.getId());
    }

    private UserResponse userResponse(Account account) {
        List<RoleName> assigned = account.getRoles().stream().map(Role::getName).sorted().toList();
        return new UserResponse(account.getId(), account.getEmail(), account.getFirstName(), account.getLastName(),
                account.getPhone(), account.isEnabled(), assigned, account.getDepartmentId(), account.getCreatedAt());
    }

    @Transactional
    public SessionResult login(Credentials request) {
        Account account = accounts.findIdByNormalizedEmail(request.email()).flatMap(accounts::findLockedById).orElse(null);
        String hash = account == null ? missingAccountHash : account.getPasswordHash();
        boolean passwordMatches = passwords.matches(request.password(), hash);
        if (account == null || !passwordMatches || !account.isEnabled()) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_CREDENTIALS);
        }

        var issuedAt = now();
        return issueSession(account, UUID.randomUUID(), issuedAt, issuedAt.plus(REFRESH_LIFETIME));
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public Optional<SessionResult> refresh(String refreshValue) {
        var found = lockSession(refreshValue);
        if (found.isEmpty()) {
            return Optional.empty();
        }

        var session = found.get();
        var token = session.token();
        Instant issuedAt = now();
        if (token.wasUsed()) {
            refreshTokens.revokeFamily(session.account().getId(), token.getFamilyId(), issuedAt);
            // Let the transaction commit before the controller turns rejection into a 401.
            return Optional.empty();
        }
        if (token.isRevoked() || !token.getExpiresAt().isAfter(issuedAt) || !session.account().isEnabled()) {
            return Optional.empty();
        }

        token.markUsed(issuedAt);
        return Optional.of(issueSession(session.account(), token.getFamilyId(), issuedAt, token.getExpiresAt()));
    }

    @Transactional(isolation = Isolation.READ_COMMITTED)
    public void logout(String refreshValue) {
        lockSession(refreshValue).ifPresent(session ->
                refreshTokens.revokeFamily(session.account().getId(), session.token().getFamilyId(), now()));
    }

    public ResponseCookie expiredRefreshCookie() {
        return refreshCookie("", Duration.ZERO);
    }

    private Optional<LockedSession> lockSession(String refreshValue) {
        if (!OpaqueToken.valid(refreshValue)) {
            return Optional.empty();
        }
        String tokenDigest = OpaqueToken.digest(refreshValue);
        // Read only the ID before locking so the token entity is loaded after any competing transaction commits.
        return refreshTokens.findAccountIdByDigest(tokenDigest)
                .flatMap(accounts::findLockedById)
                .flatMap(account -> refreshTokens.findByTokenDigest(tokenDigest)
                        .map(token -> new LockedSession(account, token)));
    }

    private Instant now() {
        return clock.instant().truncatedTo(ChronoUnit.SECONDS);
    }

    private SessionResult issueSession(Account account, UUID familyId, Instant issuedAt, Instant expiresAt) {
        String refreshValue = OpaqueToken.generate();
        refreshTokens.save(new RefreshToken(account, familyId, OpaqueToken.digest(refreshValue), issuedAt, expiresAt));
        return new SessionResult(accessTokens.issue(account, issuedAt),
                refreshCookie(refreshValue, Duration.between(issuedAt, expiresAt)));
    }

    private ResponseCookie refreshCookie(String refreshValue, Duration maxAge) {
        return ResponseCookie.from(REFRESH_COOKIE_NAME, refreshValue)
                .httpOnly(true)
                .secure(properties.secureCookie())
                .sameSite("Lax")
                .path("/api/auth")
                .maxAge(maxAge)
                .build();
    }

    static boolean emailConflict(DataIntegrityViolationException error) {
        return error.getCause() instanceof ConstraintViolationException violation
                && "users_normalized_email_key".equals(violation.getConstraintName());
    }

    private record LockedSession(Account account, RefreshToken token) {
    }

    public record SessionResult(SessionResponse session, ResponseCookie refreshCookie) {
        @Override
        public String toString() {
            return "SessionResult[redacted]";
        }
    }
}

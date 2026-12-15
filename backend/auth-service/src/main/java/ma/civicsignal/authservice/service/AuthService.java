package ma.civicsignal.authservice.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Base64;
import java.util.HexFormat;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;
import ma.civicsignal.authservice.config.AuthProperties;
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
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AuthService {
    public static final String REFRESH_COOKIE_NAME = "civicsignal_refresh";
    private static final Duration REFRESH_LIFETIME = Duration.ofDays(7);
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final Pattern REFRESH_TOKEN_FORMAT = Pattern.compile("[A-Za-z0-9_-]{43}");

    private final AccountRepository accounts;
    private final RoleRepository roles;
    private final RefreshTokenRepository refreshTokens;
    private final PasswordEncoder passwords;
    private final AccessTokenIssuer accessTokens;
    private final AuthProperties properties;
    private final Clock clock;
    private final String missingAccountHash;

    public AuthService(AccountRepository accounts, RoleRepository roles, RefreshTokenRepository refreshTokens,
                       PasswordEncoder passwords, AccessTokenIssuer accessTokens, AuthProperties properties, Clock clock) {
        this.accounts = accounts;
        this.roles = roles;
        this.refreshTokens = refreshTokens;
        this.passwords = passwords;
        this.accessTokens = accessTokens;
        this.properties = properties;
        this.clock = clock;
        this.missingAccountHash = passwords.encode(randomToken());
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
            if (error.getCause() instanceof ConstraintViolationException violation
                    && "users_normalized_email_key".equals(violation.getConstraintName())) {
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

    private UserResponse userResponse(Account account) {
        List<RoleName> assigned = account.getRoles().stream().map(Role::getName).sorted().toList();
        return new UserResponse(account.getId(), account.getEmail(), account.getFirstName(), account.getLastName(),
                account.getPhone(), account.isEnabled(), assigned);
    }

    @Transactional
    public SessionResult login(Credentials request) {
        Account account = accounts.findByNormalizedEmail(request.email()).orElse(null);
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
        if (refreshValue == null || !REFRESH_TOKEN_FORMAT.matcher(refreshValue).matches()) {
            return Optional.empty();
        }
        String tokenDigest = digest(refreshValue);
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
        String refreshValue = randomToken();
        refreshTokens.save(new RefreshToken(account, familyId, digest(refreshValue), issuedAt, expiresAt));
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

    private static String randomToken() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
    }

    private static String digest(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.US_ASCII));
            return HexFormat.of().formatHex(digest);
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException("SHA-256 is unavailable", error);
        }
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

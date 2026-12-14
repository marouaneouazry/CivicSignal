package ma.civicsignal.authservice.service;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Clock;
import java.time.Duration;
import java.time.temporal.ChronoUnit;
import java.util.Base64;
import java.util.HexFormat;
import java.util.List;
import java.util.Set;
import java.util.UUID;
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
import org.springframework.transaction.annotation.Transactional;

@Service
public class AuthService {
    private static final Duration REFRESH_LIFETIME = Duration.ofDays(7);
    private static final SecureRandom RANDOM = new SecureRandom();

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

        return new UserResponse(account.getId(), account.getEmail(), account.getFirstName(), account.getLastName(),
                account.getPhone(), account.isEnabled(), List.of(RoleName.CITIZEN));
    }

    @Transactional
    public LoginResult login(Credentials request) {
        Account account = accounts.findByNormalizedEmail(request.email()).orElse(null);
        String hash = account == null ? missingAccountHash : account.getPasswordHash();
        boolean passwordMatches = passwords.matches(request.password(), hash);
        if (account == null || !passwordMatches || !account.isEnabled()) {
            throw new AuthFailure(AuthFailure.Reason.INVALID_CREDENTIALS);
        }

        var issuedAt = clock.instant().truncatedTo(ChronoUnit.SECONDS);
        String refreshValue = randomToken();
        refreshTokens.save(new RefreshToken(account, UUID.randomUUID(), digest(refreshValue),
                issuedAt, issuedAt.plus(REFRESH_LIFETIME)));

        var refreshCookie = ResponseCookie.from("civicsignal_refresh", refreshValue)
                .httpOnly(true)
                .secure(properties.secureCookie())
                .sameSite("Lax")
                .path("/api/auth")
                .maxAge(REFRESH_LIFETIME)
                .build();
        return new LoginResult(accessTokens.issue(account, issuedAt), refreshCookie);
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

    public record LoginResult(SessionResponse session, ResponseCookie refreshCookie) {
        @Override
        public String toString() {
            return "LoginResult[redacted]";
        }
    }
}

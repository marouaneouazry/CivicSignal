package ma.civicsignal.authservice.controller;

import com.nimbusds.jose.jwk.JWKSet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.util.Map;
import java.util.UUID;
import ma.civicsignal.authservice.config.AuthRequestGuard;
import ma.civicsignal.authservice.dto.AccountDtos;
import ma.civicsignal.authservice.dto.UserResponse;
import ma.civicsignal.authservice.service.AuthService;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class UserIdentityController {
    private final AuthService auth;
    private final AuthRequestGuard guard;
    private final JWKSet authVerificationKeys;

    public UserIdentityController(AuthService auth, AuthRequestGuard guard, JWKSet authVerificationKeys) {
        this.auth = auth;
        this.guard = guard;
        this.authVerificationKeys = authVerificationKeys;
    }

    @GetMapping("/.well-known/jwks.json")
    public Map<String, Object> verificationKeys() {
        return authVerificationKeys.toJSONObject();
    }

    @GetMapping("/users/me")
    public ResponseEntity<UserResponse> currentUser(@AuthenticationPrincipal Jwt token) {
        var user = auth.currentUser(UUID.fromString(token.getSubject()));
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(user);
    }

    @PutMapping(path = "/users/me", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<UserResponse> updateProfile(
            @AuthenticationPrincipal Jwt token,
            @Valid @RequestBody AccountDtos.ProfileUpdateRequest body,
            HttpServletRequest request) {
        guard.checkOrigin(request.getHeader(HttpHeaders.ORIGIN), false);
        var user = auth.updateProfile(UUID.fromString(token.getSubject()), body);
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(user);
    }

    @PostMapping(path = "/users/me/password", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<Void> changePassword(
            @AuthenticationPrincipal Jwt token,
            @Valid @RequestBody AccountDtos.ChangePasswordRequest body,
            HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.PASSWORD_CHANGE, token.getSubject(),
                request.getHeader(HttpHeaders.ORIGIN));
        auth.changePassword(UUID.fromString(token.getSubject()), body);
        return ResponseEntity.noContent()
                .cacheControl(CacheControl.noStore())
                .header(HttpHeaders.SET_COOKIE, auth.expiredRefreshCookie().toString())
                .build();
    }
}

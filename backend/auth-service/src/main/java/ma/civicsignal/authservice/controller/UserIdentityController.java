package ma.civicsignal.authservice.controller;

import com.nimbusds.jose.jwk.JWKSet;
import java.util.Map;
import java.util.UUID;
import ma.civicsignal.authservice.dto.UserResponse;
import ma.civicsignal.authservice.service.AuthService;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class UserIdentityController {
    private final AuthService auth;
    private final JWKSet authVerificationKeys;

    public UserIdentityController(AuthService auth, JWKSet authVerificationKeys) {
        this.auth = auth;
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
}

package ma.civicsignal.authservice.controller;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.net.URI;
import ma.civicsignal.authservice.config.AuthRequestGuard;
import ma.civicsignal.authservice.dto.Credentials;
import ma.civicsignal.authservice.dto.RegisterRequest;
import ma.civicsignal.authservice.dto.SessionResponse;
import ma.civicsignal.authservice.dto.UserResponse;
import ma.civicsignal.authservice.service.AuthService;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping(path = "/auth", consumes = MediaType.APPLICATION_JSON_VALUE)
public class AuthController {
    private final AuthService auth;
    private final AuthRequestGuard guard;

    public AuthController(AuthService auth, AuthRequestGuard guard) {
        this.auth = auth;
        this.guard = guard;
    }

    @PostMapping("/register")
    public ResponseEntity<UserResponse> register(@Valid @RequestBody RegisterRequest body, HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.REGISTER, request.getRemoteAddr(), request.getHeader(HttpHeaders.ORIGIN));
        var user = auth.register(body);
        return ResponseEntity.created(URI.create("/api/users/" + user.id())).cacheControl(CacheControl.noStore()).body(user);
    }

    @PostMapping("/login")
    public ResponseEntity<SessionResponse> login(@Valid @RequestBody Credentials body, HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.LOGIN, request.getRemoteAddr(), request.getHeader(HttpHeaders.ORIGIN));
        var result = auth.login(body);
        return ResponseEntity.ok()
                .cacheControl(CacheControl.noStore())
                .header(HttpHeaders.SET_COOKIE, result.refreshCookie().toString())
                .body(result.session());
    }
}

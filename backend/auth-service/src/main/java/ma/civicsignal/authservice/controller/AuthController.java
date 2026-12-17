package ma.civicsignal.authservice.controller;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.net.URI;
import ma.civicsignal.authservice.config.AuthRequestGuard;
import ma.civicsignal.authservice.dto.Credentials;
import ma.civicsignal.authservice.dto.RegisterRequest;
import ma.civicsignal.authservice.dto.SessionResponse;
import ma.civicsignal.authservice.dto.StaffDirectory;
import ma.civicsignal.authservice.dto.UserResponse;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.service.AuthService;
import ma.civicsignal.authservice.service.StaffInvitations;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.CookieValue;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/auth")
public class AuthController {
    private final AuthService auth;
    private final AuthRequestGuard guard;
    private final StaffInvitations invitations;

    public AuthController(AuthService auth, AuthRequestGuard guard, StaffInvitations invitations) {
        this.auth = auth;
        this.guard = guard;
        this.invitations = invitations;
    }

    @PostMapping(path = "/invitations/accept", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<Void> acceptInvitation(@Valid @RequestBody StaffDirectory.Accept body, HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.ACCEPT_INVITATION, request.getRemoteAddr(), request.getHeader(HttpHeaders.ORIGIN));
        invitations.accept(body);
        return ResponseEntity.noContent().cacheControl(CacheControl.noStore()).build();
    }

    @PostMapping(path = "/register", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<UserResponse> register(@Valid @RequestBody RegisterRequest body, HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.REGISTER, request.getRemoteAddr(), request.getHeader(HttpHeaders.ORIGIN));
        var user = auth.register(body);
        return ResponseEntity.created(URI.create("/api/users/" + user.id())).cacheControl(CacheControl.noStore()).body(user);
    }

    @PostMapping(path = "/login", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<SessionResponse> login(@Valid @RequestBody Credentials body, HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.LOGIN, request.getRemoteAddr(), request.getHeader(HttpHeaders.ORIGIN));
        return sessionResponse(auth.login(body));
    }

    @PostMapping("/refresh")
    public ResponseEntity<SessionResponse> refresh(
            @CookieValue(name = AuthService.REFRESH_COOKIE_NAME, required = false) String refreshValue,
            HttpServletRequest request) {
        guard.checkOrigin(request.getHeader(HttpHeaders.ORIGIN), refreshValue != null);
        var result = auth.refresh(refreshValue)
                .orElseThrow(() -> new AuthFailure(AuthFailure.Reason.INVALID_REFRESH_TOKEN));
        return sessionResponse(result);
    }

    @PostMapping("/logout")
    public ResponseEntity<Void> logout(
            @CookieValue(name = AuthService.REFRESH_COOKIE_NAME, required = false) String refreshValue,
            HttpServletRequest request) {
        guard.checkOrigin(request.getHeader(HttpHeaders.ORIGIN), refreshValue != null);
        auth.logout(refreshValue);
        return ResponseEntity.noContent()
                .cacheControl(CacheControl.noStore())
                .header(HttpHeaders.SET_COOKIE, auth.expiredRefreshCookie().toString())
                .build();
    }

    private ResponseEntity<SessionResponse> sessionResponse(AuthService.SessionResult result) {
        return ResponseEntity.ok()
                .cacheControl(CacheControl.noStore())
                .header(HttpHeaders.SET_COOKIE, result.refreshCookie().toString())
                .body(result.session());
    }
}

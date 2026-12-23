package ma.civicsignal.authservice.controller;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import java.net.URI;
import ma.civicsignal.authservice.config.AuthRequestGuard;
import ma.civicsignal.authservice.dto.AccountDtos;
import ma.civicsignal.authservice.dto.Credentials;
import ma.civicsignal.authservice.dto.RegisterRequest;
import ma.civicsignal.authservice.dto.SessionResponse;
import ma.civicsignal.authservice.dto.StaffDirectory;
import ma.civicsignal.authservice.dto.UserResponse;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.service.AuthService;
import ma.civicsignal.authservice.service.PasswordResetService;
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
    private final PasswordResetService passwordReset;

    public AuthController(AuthService auth, AuthRequestGuard guard, StaffInvitations invitations,
                          PasswordResetService passwordReset) {
        this.auth = auth;
        this.guard = guard;
        this.invitations = invitations;
        this.passwordReset = passwordReset;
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

    @PostMapping(path = "/password-reset/request", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<AccountDtos.PasswordResetRequestedResponse> requestPasswordReset(
            @Valid @RequestBody AccountDtos.PasswordResetRequest body, HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.PASSWORD_RESET_REQUEST, request.getRemoteAddr(),
                request.getHeader(HttpHeaders.ORIGIN));
        guard.checkKey(AuthRequestGuard.Operation.PASSWORD_RESET_EMAIL, "email:" + body.email());
        return ResponseEntity.accepted()
                .cacheControl(CacheControl.noStore())
                .body(passwordReset.requestReset(body));
    }

    @PostMapping(path = "/password-reset/validate", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<AccountDtos.PasswordResetValidationResponse> validatePasswordReset(
            @Valid @RequestBody AccountDtos.PasswordResetValidateRequest body, HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.PASSWORD_RESET_VALIDATE, request.getRemoteAddr(),
                request.getHeader(HttpHeaders.ORIGIN));
        return ResponseEntity.ok()
                .cacheControl(CacheControl.noStore())
                .body(passwordReset.validateToken(body.token()));
    }

    @PostMapping(path = "/password-reset/confirm", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<AccountDtos.PasswordResetConfirmedResponse> confirmPasswordReset(
            @Valid @RequestBody AccountDtos.PasswordResetConfirmRequest body, HttpServletRequest request) {
        guard.check(AuthRequestGuard.Operation.PASSWORD_RESET_CONFIRM, request.getRemoteAddr(),
                request.getHeader(HttpHeaders.ORIGIN));
        var response = passwordReset.confirmReset(body);
        return ResponseEntity.ok()
                .cacheControl(CacheControl.noStore())
                .header(HttpHeaders.SET_COOKIE, auth.expiredRefreshCookie().toString())
                .body(response);
    }

    private ResponseEntity<SessionResponse> sessionResponse(AuthService.SessionResult result) {
        return ResponseEntity.ok()
                .cacheControl(CacheControl.noStore())
                .header(HttpHeaders.SET_COOKIE, result.refreshCookie().toString())
                .body(result.session());
    }
}

package ma.civicsignal.authservice.exception;

import org.springframework.http.HttpStatus;

public final class AuthFailure extends RuntimeException {
    public enum Reason {
        INVALID_CREDENTIALS(HttpStatus.UNAUTHORIZED, "Invalid email or password"),
        INVALID_REFRESH_TOKEN(HttpStatus.UNAUTHORIZED, "Refresh session is invalid"),
        ACCOUNT_NOT_FOUND(HttpStatus.NOT_FOUND, "Account was not found"),
        EMAIL_ALREADY_REGISTERED(HttpStatus.CONFLICT, "An account already uses this email"),
        ORIGIN_FORBIDDEN(HttpStatus.FORBIDDEN, "Origin is not allowed"),
        RATE_LIMITED(HttpStatus.TOO_MANY_REQUESTS, "Too many authentication requests");

        private final HttpStatus status;
        private final String detail;

        Reason(HttpStatus status, String detail) {
            this.status = status;
            this.detail = detail;
        }

        public HttpStatus status() {
            return status;
        }
    }

    private final Reason reason;

    public AuthFailure(Reason reason) {
        super(reason.detail);
        this.reason = reason;
    }

    public Reason reason() {
        return reason;
    }
}

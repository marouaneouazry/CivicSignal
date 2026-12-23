package ma.civicsignal.authservice.exception;

import org.springframework.http.HttpStatus;

public final class AuthFailure extends RuntimeException {
    public enum Reason {
        INVALID_CREDENTIALS(HttpStatus.UNAUTHORIZED, "Invalid email or password"),
        INVALID_CURRENT_PASSWORD(HttpStatus.BAD_REQUEST, "Current password is incorrect"),
        PASSWORD_UNCHANGED(HttpStatus.BAD_REQUEST, "New password must differ from current password"),
        INVALID_RESET_TOKEN(HttpStatus.BAD_REQUEST, "Password reset link is invalid or has expired"),
        INVALID_REFRESH_TOKEN(HttpStatus.UNAUTHORIZED, "Refresh session is invalid"),
        ACCOUNT_NOT_FOUND(HttpStatus.NOT_FOUND, "Account was not found"),
        EMAIL_ALREADY_REGISTERED(HttpStatus.CONFLICT, "An account already uses this email"),
        FORBIDDEN(HttpStatus.FORBIDDEN, "Access is forbidden"),
        STAFF_NOT_FOUND(HttpStatus.NOT_FOUND, "Municipal staff account was not found"),
        INVALID_STAFF_ROLE(HttpStatus.BAD_REQUEST, "Choose a manager or agent role"),
        INVALID_QUERY(HttpStatus.BAD_REQUEST, "The pagination parameters are invalid"),
        INVALID_INVITATION(HttpStatus.BAD_REQUEST, "The invitation is invalid or no longer available"),
        INVITATION_NOT_FOUND(HttpStatus.NOT_FOUND, "Staff invitation was not found"),
        INVITATION_CONFLICT(HttpStatus.CONFLICT, "This invitation cannot be issued or changed"),
        WORKFLOW_SAFEGUARD_UNAVAILABLE(HttpStatus.SERVICE_UNAVAILABLE, "Workflow must verify assignment safety before this change"),
        DEPARTMENT_INACTIVE(HttpStatus.CONFLICT, "An active department is required"),
        UNRESOLVED_ASSIGNMENTS(HttpStatus.CONFLICT, "Staff has unresolved assignments"),
        ELIGIBILITY_CONFLICT(HttpStatus.CONFLICT, "Staff eligibility changed or a change is pending"),
        ADMIN_ALREADY_EXISTS(HttpStatus.CONFLICT, "Administrator provisioning has already been completed"),
        INVALID_BOOTSTRAP_INPUT(HttpStatus.BAD_REQUEST, "Administrator provisioning input is invalid"),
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

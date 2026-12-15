package ma.civicsignal.reportservice.exception;

import org.springframework.http.HttpStatus;

public final class ReportFailure extends RuntimeException {
    public enum Reason {
        INVALID_CATEGORY(HttpStatus.BAD_REQUEST, "Choose an active report category"),
        INVALID_MULTIPART(HttpStatus.BAD_REQUEST, "Send one JSON report part and one to five photos parts"),
        INVALID_QUERY(HttpStatus.BAD_REQUEST, "The pagination or sort parameters are invalid"),
        REPORT_NOT_FOUND(HttpStatus.NOT_FOUND, "Report was not found"),
        FORBIDDEN(HttpStatus.FORBIDDEN, "Access is forbidden"),
        WORKFLOW_UNAVAILABLE(HttpStatus.SERVICE_UNAVAILABLE, "Report access could not be verified"),
        STORAGE_UNAVAILABLE(HttpStatus.SERVICE_UNAVAILABLE, "Report photo storage is temporarily unavailable");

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

    public ReportFailure(Reason reason) {
        super(reason.detail);
        this.reason = reason;
    }

    public Reason reason() {
        return reason;
    }
}

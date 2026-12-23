package ma.civicsignal.reportservice.exception;

import org.springframework.http.HttpStatus;

public final class ReportFailure extends RuntimeException {
    public enum Reason {
        INVALID_CATEGORY(HttpStatus.BAD_REQUEST, "Choose an active report category"),
        CATEGORY_NOT_FOUND(HttpStatus.NOT_FOUND, "Category was not found"),
        CATEGORY_CODE_CONFLICT(HttpStatus.CONFLICT, "Category code already exists"),
        CATEGORY_CODE_IMMUTABLE(HttpStatus.CONFLICT, "Category code cannot be changed"),
        AUTH_UNAVAILABLE(HttpStatus.SERVICE_UNAVAILABLE, "Administrator access could not be verified"),
        INVALID_MULTIPART(HttpStatus.BAD_REQUEST, "Send one JSON report part and one to five photos parts"),
        INVALID_QUERY(HttpStatus.BAD_REQUEST, "The pagination or sort parameters are invalid"),
        INVALID_MAP_QUERY(HttpStatus.BAD_REQUEST, "Use valid map bounds, category and dates"),
        MAP_VIEW_TOO_WIDE(HttpStatus.BAD_REQUEST, "Zoom in or narrow the map date range"),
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

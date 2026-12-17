package ma.civicsignal.reportservice.exception;

import java.net.URI;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import ma.civicsignal.reportservice.storage.PhotoStorageException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.dao.DataAccessException;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.transaction.TransactionException;
import org.springframework.web.HttpMediaTypeNotSupportedException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.multipart.MaxUploadSizeExceededException;
import org.springframework.web.multipart.MultipartException;
import org.springframework.web.multipart.support.MissingServletRequestPartException;

@Order(Ordered.HIGHEST_PRECEDENCE)
@RestControllerAdvice
public class ReportProblemHandler {
    private static final Logger LOG = LoggerFactory.getLogger(ReportProblemHandler.class);

    @ExceptionHandler(ReportFailure.class)
    ResponseEntity<ProblemDetail> reportFailure(ReportFailure failure) {
        return response(problem(failure.reason().status(), failure.reason().name(), failure.getMessage()));
    }

    @ExceptionHandler(PhotoStorageException.class)
    ResponseEntity<ProblemDetail> photoFailure(PhotoStorageException failure) {
        HttpStatus status = switch (failure.getReason()) {
            case INVALID_IMAGE, INVALID_FILENAME, INVALID_PHOTO_COUNT -> HttpStatus.BAD_REQUEST;
            case UNSUPPORTED_IMAGE -> HttpStatus.UNSUPPORTED_MEDIA_TYPE;
            case IMAGE_TOO_LARGE -> HttpStatus.CONTENT_TOO_LARGE;
            case AUTHENTICATION_REQUIRED -> HttpStatus.UNAUTHORIZED;
            case FORBIDDEN -> HttpStatus.FORBIDDEN;
            case ATTACHMENT_NOT_FOUND -> HttpStatus.NOT_FOUND;
            case STORAGE_UNAVAILABLE -> HttpStatus.SERVICE_UNAVAILABLE;
        };
        return response(problem(status, failure.getReason().name(), failure.getMessage()));
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    ResponseEntity<ProblemDetail> invalidFields(MethodArgumentNotValidException failure) {
        var problem = problem(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "Request fields are invalid");
        problem.setProperty("violations", failure.getBindingResult().getFieldErrors().stream()
                .map(error -> new Violation(error.getField(), "INVALID_FIELD", error.getDefaultMessage()))
                .toList());
        return response(problem);
    }

    @ExceptionHandler(HttpMessageNotReadableException.class)
    ResponseEntity<ProblemDetail> invalidBody() {
        return response(problem(HttpStatus.BAD_REQUEST, "INVALID_BODY", "The request JSON is invalid"));
    }

    @ExceptionHandler({MultipartException.class, MissingServletRequestPartException.class})
    ResponseEntity<ProblemDetail> invalidMultipart() {
        return response(problem(HttpStatus.BAD_REQUEST, "INVALID_MULTIPART", "Send one JSON report part and photo parts"));
    }

    @ExceptionHandler(MaxUploadSizeExceededException.class)
    ResponseEntity<ProblemDetail> oversized() {
        return response(problem(HttpStatus.CONTENT_TOO_LARGE, "PAYLOAD_TOO_LARGE",
                "Each photo must be at most 5 MiB and the multipart request at most 26 MiB"));
    }

    @ExceptionHandler(HttpMediaTypeNotSupportedException.class)
    ResponseEntity<ProblemDetail> unsupportedMediaType() {
        return response(problem(HttpStatus.UNSUPPORTED_MEDIA_TYPE, "UNSUPPORTED_MEDIA_TYPE",
                "Use multipart/form-data with an application/json report part"));
    }

    @ExceptionHandler(MethodArgumentTypeMismatchException.class)
    ResponseEntity<ProblemDetail> invalidParameter(MethodArgumentTypeMismatchException failure) {
        var problem = problem(HttpStatus.BAD_REQUEST, "INVALID_QUERY", "A request parameter is invalid");
        problem.setProperty("violations", List.of(
                new Violation(failure.getName(), "INVALID_FIELD", "Invalid value")));
        return response(problem);
    }

    @ExceptionHandler({DataAccessException.class, TransactionException.class})
    ResponseEntity<ProblemDetail> persistenceFailure(RuntimeException failure) {
        var problem = problem(HttpStatus.INTERNAL_SERVER_ERROR, "PERSISTENCE_ERROR", "The report operation could not be completed");
        LOG.warn("Report persistence failure {} ({})", problem.getProperties().get("traceId"),
                failure.getClass().getSimpleName());
        return response(problem);
    }

    private ProblemDetail problem(HttpStatus status, String code, String detail) {
        var body = ProblemDetail.forStatusAndDetail(status, detail);
        body.setType(URI.create("urn:civicsignal:problem:" + code.toLowerCase(Locale.ROOT)));
        body.setProperty("code", code);
        String traceId = MDC.get("traceId");
        body.setProperty("traceId", traceId == null ? UUID.randomUUID().toString() : traceId);
        return body;
    }

    private ResponseEntity<ProblemDetail> response(ProblemDetail body) {
        var response = ResponseEntity.status(body.getStatus()).contentType(MediaType.APPLICATION_PROBLEM_JSON)
                .cacheControl(CacheControl.noStore());
        if (body.getStatus() == HttpStatus.UNAUTHORIZED.value()) {
            response.header(HttpHeaders.WWW_AUTHENTICATE, "Bearer");
        }
        return response.body(body);
    }

    private record Violation(String field, String code, String message) {
    }
}

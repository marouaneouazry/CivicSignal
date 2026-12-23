package ma.civicsignal.authservice.exception;

import java.net.URI;
import java.util.Locale;
import java.util.UUID;
import ma.civicsignal.authservice.controller.AuthController;
import ma.civicsignal.authservice.controller.StaffAdministrationController;
import ma.civicsignal.authservice.controller.UserIdentityController;
import org.slf4j.MDC;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;

@Order(Ordered.HIGHEST_PRECEDENCE)
@RestControllerAdvice(assignableTypes = {AuthController.class, UserIdentityController.class,
        StaffAdministrationController.class})
public class AuthProblemHandler {
    @ExceptionHandler(AuthFailure.class)
    ResponseEntity<ProblemDetail> authFailure(AuthFailure error) {
        return response(problem(error.reason().status(), error.reason().name(), error.getMessage()));
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    ResponseEntity<ProblemDetail> invalidFields(MethodArgumentNotValidException error) {
        var body = problem(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", "Request fields are invalid");
        body.setProperty("violations", error.getBindingResult().getFieldErrors().stream()
                .map(issue -> new Violation(normalizeField(issue.getField()),
                        "INVALID_FIELD", issue.getDefaultMessage()))
                .toList());
        return response(body);
    }

    private static String normalizeField(String field) {
        if ("passwordLengthValid".equals(field)) {
            return "password";
        }
        if ("newPasswordLengthValid".equals(field)) {
            return "newPassword";
        }
        return field;
    }

    @ExceptionHandler(HttpMessageNotReadableException.class)
    ResponseEntity<ProblemDetail> invalidBody() {
        return response(problem(HttpStatus.BAD_REQUEST, "INVALID_BODY", "Request body is invalid"));
    }

    @ExceptionHandler(MethodArgumentTypeMismatchException.class)
    ResponseEntity<ProblemDetail> invalidParameter() {
        return response(problem(HttpStatus.BAD_REQUEST, "INVALID_QUERY", "A request parameter is invalid"));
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
        var builder = ResponseEntity.status(body.getStatus())
                .contentType(MediaType.APPLICATION_PROBLEM_JSON)
                .cacheControl(CacheControl.noStore());
        if (body.getStatus() == HttpStatus.TOO_MANY_REQUESTS.value()) {
            builder.header(HttpHeaders.RETRY_AFTER, "60");
        }
        return builder.body(body);
    }

    public record Violation(String field, String code, String message) {
    }
}

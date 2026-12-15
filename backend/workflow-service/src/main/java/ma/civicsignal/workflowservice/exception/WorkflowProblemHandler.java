package ma.civicsignal.workflowservice.exception;

import java.net.URI;
import java.util.UUID;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.dao.DataAccessException;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.MissingServletRequestParameterException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.method.annotation.MethodArgumentTypeMismatchException;
import org.springframework.web.server.ResponseStatusException;

@RestControllerAdvice
public class WorkflowProblemHandler {
    @ExceptionHandler(ResponseStatusException.class)
    ResponseEntity<ProblemDetail> status(ResponseStatusException error, HttpServletRequest request) {
        var status = HttpStatus.valueOf(error.getStatusCode().value());
        String code = String.valueOf(error.getBody().getProperties() == null ? status.name()
                : error.getBody().getProperties().getOrDefault("code",status.name()));
        return response(status,code,error.getReason() == null ? status.getReasonPhrase() : error.getReason(),request);
    }
    @ExceptionHandler({HttpMessageNotReadableException.class,MethodArgumentTypeMismatchException.class,MissingServletRequestParameterException.class})
    ResponseEntity<ProblemDetail> invalid(Exception error,HttpServletRequest request) {
        return response(HttpStatus.BAD_REQUEST,"VALIDATION_ERROR","Invalid request body or parameter",request);
    }
    @ExceptionHandler(DataAccessException.class)
    ResponseEntity<ProblemDetail> database(DataAccessException error,HttpServletRequest request) {
        return response(HttpStatus.INTERNAL_SERVER_ERROR,"PERSISTENCE_ERROR","Unable to persist or retrieve workflow data",request);
    }
    private ResponseEntity<ProblemDetail> response(HttpStatus status,String code,String detail,HttpServletRequest request) {
        var body = ProblemDetail.forStatusAndDetail(status,detail);
        body.setTitle(status.getReasonPhrase());
        body.setType(URI.create("urn:civicsignal:problem:"+code.toLowerCase(java.util.Locale.ROOT)));
        body.setInstance(URI.create(request.getRequestURI()));
        body.setProperty("code",code);body.setProperty("traceId",UUID.randomUUID().toString());
        return ResponseEntity.status(status).contentType(MediaType.APPLICATION_PROBLEM_JSON).body(body);
    }
}

package ma.civicsignal.workflowservice.service;

import org.springframework.http.HttpStatus;
import org.springframework.web.server.ResponseStatusException;

public final class WorkflowProblem {
    private WorkflowProblem() {}
    public static ResponseStatusException problem(HttpStatus status, String code, String detail) {
        var ex = new ResponseStatusException(status, detail);
        ex.getBody().setProperty("code", code);
        return ex;
    }
    public static ResponseStatusException invalid(String detail) { return problem(HttpStatus.BAD_REQUEST, "VALIDATION_ERROR", detail); }
    public static ResponseStatusException denied() { return problem(HttpStatus.FORBIDDEN, "FORBIDDEN", "Access is forbidden"); }
    public static ResponseStatusException missing() { return problem(HttpStatus.NOT_FOUND, "CASE_NOT_FOUND", "Workflow case not found"); }
    public static ResponseStatusException conflict(String detail) { return problem(HttpStatus.CONFLICT, "ILLEGAL_WORKFLOW_TRANSITION", detail); }
    public static ResponseStatusException unavailable() { return problem(HttpStatus.SERVICE_UNAVAILABLE, "DIRECTORY_UNAVAILABLE", "Required service directory unavailable"); }
}

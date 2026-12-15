package ma.civicsignal.workflowservice.service;

import static ma.civicsignal.workflowservice.dto.WorkflowDtos.*;

public final class PriorityPolicy {
    private PriorityPolicy() {}
    public static Priority baseline(Severity severity, Priority configured) {
        if (configured != null) return configured;
        return switch (severity) {
            case LOW -> Priority.P4;
            case MEDIUM -> Priority.P3;
            case HIGH -> Priority.P2;
            case CRITICAL -> Priority.P1;
        };
    }
    public static Priority resolve(Priority baseline, Priority override, String reason) {
        if (override == null || override == baseline) return baseline;
        if (reason == null || reason.isBlank()) throw WorkflowProblem.invalid("Priority override requires a reason");
        return override;
    }
}

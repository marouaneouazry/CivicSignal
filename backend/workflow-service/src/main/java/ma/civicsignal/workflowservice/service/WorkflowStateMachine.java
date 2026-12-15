package ma.civicsignal.workflowservice.service;

import java.util.Objects;
import java.util.UUID;

/** Pure lifecycle rules from architecture v2.1 section 6.3. */
public final class WorkflowStateMachine {
    private WorkflowStateMachine() {}

    public enum Status { SUBMITTED, UNDER_ANALYSIS, AWAITING_VALIDATION, ASSIGNED, IN_PROGRESS, RESOLVED, REJECTED }
    public enum Role { SYSTEM, MANAGER, ADMIN, AGENT, CITIZEN }
    public enum Trigger {
        REPORT_CREATED, ANALYSIS_COMPLETED, ANALYSIS_FAILED, ANALYSIS_TIMED_OUT,
        ASSIGN, REJECT, CORRECT, REASSIGN, START, RESOLVE
    }
    public record Actor(Role role, UUID id) {
        public Actor {
            Objects.requireNonNull(role);
            if ((role == Role.SYSTEM) != (id == null)) {
                throw new IllegalArgumentException("System actors have no user ID; staff actors require one");
            }
        }
        public static Actor system() { return new Actor(Role.SYSTEM, null); }
        public boolean reviewer() { return role == Role.MANAGER || role == Role.ADMIN; }
    }
    public record Command(Trigger trigger, Actor actor, UUID targetAgent, String comment) {
        public Command {
            Objects.requireNonNull(trigger);
            Objects.requireNonNull(actor);
        }
    }
    public static final class Conflict extends RuntimeException {
        public Conflict(String message) { super(message); }
    }

    public static Status next(Status current, boolean validated, UUID assignedAgent, Command command) {
        Objects.requireNonNull(current);
        var actor = command.actor();
        var trigger = command.trigger();
        boolean system = actor.role() == Role.SYSTEM;
        boolean assigned = actor.role() == Role.AGENT && actor.id().equals(assignedAgent);
        boolean assignment = trigger == Trigger.ASSIGN || trigger == Trigger.REASSIGN;
        if (assignment != (command.targetAgent() != null)) {
            throw new Conflict("Assignment requires a target agent; other transitions forbid one");
        }
        Status next = switch (trigger) {
            case REPORT_CREATED -> current == Status.SUBMITTED && system ? Status.UNDER_ANALYSIS : null;
            case ANALYSIS_COMPLETED, ANALYSIS_FAILED, ANALYSIS_TIMED_OUT ->
                    current == Status.UNDER_ANALYSIS && system ? Status.AWAITING_VALIDATION : null;
            case ASSIGN -> current == Status.AWAITING_VALIDATION && validated && actor.reviewer() ? Status.ASSIGNED : null;
            case REJECT -> current == Status.AWAITING_VALIDATION && actor.reviewer()
                    && command.comment() != null && !command.comment().isBlank() ? Status.REJECTED : null;
            case CORRECT -> current == Status.AWAITING_VALIDATION && actor.reviewer() ? current : null;
            case REASSIGN -> current == Status.ASSIGNED && actor.reviewer() ? current : null;
            case START -> current == Status.ASSIGNED && assigned ? Status.IN_PROGRESS : null;
            case RESOLVE -> current == Status.IN_PROGRESS && assigned ? Status.RESOLVED : null;
        };
        if (next == null) throw new Conflict("Transition not permitted");
        return next;
    }
}

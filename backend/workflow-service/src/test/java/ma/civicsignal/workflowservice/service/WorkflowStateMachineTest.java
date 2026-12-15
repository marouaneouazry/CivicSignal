package ma.civicsignal.workflowservice.service;

import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.*;
import static org.junit.jupiter.api.Assertions.*;

import java.util.UUID;
import org.junit.jupiter.api.Test;

class WorkflowStateMachineTest {
    private final UUID assigned = UUID.randomUUID();
    private final UUID other = UUID.randomUUID();

    @Test
    void exhaustiveStateTriggerRoleMatrix() {
        // Independent table of the allowed rows in v2.1 section 6.3.
        for (Status status : Status.values()) {
            for (Trigger trigger : Trigger.values()) {
                for (Role role : Role.values()) {
                    for (boolean validated : new boolean[]{false, true}) {
                        for (boolean isAssigned : new boolean[]{false, true}) {
                            var actor = new Actor(role, role == Role.SYSTEM ? null : isAssigned ? assigned : other);
                            UUID target = trigger == Trigger.ASSIGN || trigger == Trigger.REASSIGN ? other : null;
                            var command = new Command(trigger, actor, target, "reason");
                            boolean manager = role == Role.ADMIN || role == Role.MANAGER;
                            Status expected = null;
                            if (status == Status.SUBMITTED && role == Role.SYSTEM && trigger == Trigger.REPORT_CREATED)
                                expected = Status.UNDER_ANALYSIS;
                            if (status == Status.UNDER_ANALYSIS && role == Role.SYSTEM &&
                                    (trigger == Trigger.ANALYSIS_COMPLETED || trigger == Trigger.ANALYSIS_FAILED ||
                                            trigger == Trigger.ANALYSIS_TIMED_OUT)) expected = Status.AWAITING_VALIDATION;
                            if (status == Status.AWAITING_VALIDATION && manager) {
                                if (trigger == Trigger.ASSIGN && validated) expected = Status.ASSIGNED;
                                if (trigger == Trigger.REJECT) expected = Status.REJECTED;
                                if (trigger == Trigger.CORRECT) expected = status;
                            }
                            if (status == Status.ASSIGNED && manager && trigger == Trigger.REASSIGN) expected = status;
                            if (status == Status.ASSIGNED && role == Role.AGENT && isAssigned && trigger == Trigger.START)
                                expected = Status.IN_PROGRESS;
                            if (status == Status.IN_PROGRESS && role == Role.AGENT && isAssigned && trigger == Trigger.RESOLVE)
                                expected = Status.RESOLVED;
                            String description = status + "/" + trigger + "/" + role + "/" + validated + "/" + isAssigned;
                            if (expected == null) assertThrows(Conflict.class,
                                    () -> next(status, validated, assigned, command), description);
                            else assertEquals(expected, next(status, validated, assigned, command), description);
                        }
                    }
                }
            }
        }
    }

    @Test
    void additionalGuards() {
        var manager = new Actor(Role.MANAGER, other);
        for (String reason : new String[]{null, "", "  "}) {
            assertThrows(Conflict.class, () -> next(Status.AWAITING_VALIDATION, false, null,
                    new Command(Trigger.REJECT, manager, null, reason)));
        }
        assertThrows(Conflict.class, () -> next(Status.AWAITING_VALIDATION, true, null,
                new Command(Trigger.ASSIGN, manager, null, null)));
        assertThrows(Conflict.class, () -> next(Status.ASSIGNED, true, assigned,
                new Command(Trigger.START, new Actor(Role.AGENT, assigned), other, null)));
        assertThrows(IllegalArgumentException.class, () -> new Actor(Role.SYSTEM, other));
        assertThrows(IllegalArgumentException.class, () -> new Actor(Role.AGENT, null));
    }
}

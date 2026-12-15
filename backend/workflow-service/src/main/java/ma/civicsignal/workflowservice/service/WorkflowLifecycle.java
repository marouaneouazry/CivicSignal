package ma.civicsignal.workflowservice.service;

import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.*;

import java.time.OffsetDateTime;
import java.util.Objects;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

/**
 * Transactional internal boundary, not a REST controller or RabbitMQ consumer.
 * Callers must supply verified identities and enforce department/resource scope.
 */
@Service
public class WorkflowLifecycle {
    public static final String CONSUMER = "workflow";
    private final JdbcTemplate db;

    public WorkflowLifecycle(JdbcTemplate db) { this.db = db; }

    public enum EventResult { APPLIED, REPLAYED }
    public record CaseState(UUID id, UUID reportId, Status status, long revision,
                            UUID validatedBy, UUID assignedAgent) {}

    /** Only these three broker events currently affect the lifecycle. */
    @Transactional
    public EventResult applyEvent(UUID eventId, UUID reportId, Trigger trigger) {
        Objects.requireNonNull(eventId);
        Objects.requireNonNull(reportId);
        if (trigger != Trigger.REPORT_CREATED && trigger != Trigger.ANALYSIS_COMPLETED
                && trigger != Trigger.ANALYSIS_FAILED) {
            throw new IllegalArgumentException("Not an inbound lifecycle event");
        }
        if (db.update("""
                INSERT INTO workflow.processed_events (consumer, event_id) VALUES (?, ?)
                ON CONFLICT DO NOTHING
                """, CONSUMER, eventId) == 0) return EventResult.REPLAYED;

        if (trigger == Trigger.REPORT_CREATED) {
            db.update("""
                    INSERT INTO workflow.workflow_cases (id, report_id, status) VALUES (?, ?, 'SUBMITTED')
                    ON CONFLICT (report_id) DO NOTHING
                    """, UUID.randomUUID(), reportId);
        }
        apply(lock(reportId), new Command(trigger, Actor.system(), null, null));
        return EventResult.APPLIED;
    }

    /** Staff/timeout commands; system broker commands require applyEvent. */
    @Transactional
    public CaseState transition(UUID reportId, Command command) {
        if (command.trigger() == Trigger.REPORT_CREATED || command.trigger() == Trigger.ANALYSIS_COMPLETED
                || command.trigger() == Trigger.ANALYSIS_FAILED) {
            throw new IllegalArgumentException("Inbound event requires event ID");
        }
        return apply(lock(reportId), command);
    }

    /** Record approval before assignment. Does not change the status or emit an event. */
    @Transactional
    public CaseState recordValidation(UUID reportId, Actor actor) {
        var state = lock(reportId);
        if (!actor.reviewer() || state.status() != Status.AWAITING_VALIDATION) {
            throw conflict("Validation not permitted");
        }
        db.update("""
                UPDATE workflow.workflow_cases SET validated_by = ?, validated_at = now(), updated_at = now()
                WHERE id = ?
                """, actor.id(), state.id());
        return new CaseState(state.id(), reportId, state.status(), state.revision(), actor.id(), state.assignedAgent());
    }

    private CaseState lock(UUID reportId) {
        var cases = db.query("""
                SELECT id, report_id, status, workflow_revision, validated_by, assigned_agent_id
                FROM workflow.workflow_cases WHERE report_id = ? FOR UPDATE
                """, (rs, n) -> new CaseState(rs.getObject("id", UUID.class),
                rs.getObject("report_id", UUID.class), Status.valueOf(rs.getString("status")),
                rs.getLong("workflow_revision"), rs.getObject("validated_by", UUID.class),
                rs.getObject("assigned_agent_id", UUID.class)), Objects.requireNonNull(reportId));
        if (cases.isEmpty()) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "Workflow case not found");
        return cases.getFirst();
    }

    private CaseState apply(CaseState current, Command command) {
        Status next;
        try {
            next = WorkflowStateMachine.next(current.status(), current.validatedBy() != null, current.assignedAgent(), command);
        } catch (WorkflowStateMachine.Conflict ex) {
            throw conflict(ex.getMessage());
        }
        UUID agent = command.targetAgent() == null ? current.assignedAgent() : command.targetAgent();
        // A correction/rejection invalidates the prior approval; approval is needed again before assignment.
        boolean invalidate = command.trigger() == Trigger.CORRECT || command.trigger() == Trigger.REJECT;
        long revision = Math.addExact(current.revision(), 1);
        var now = OffsetDateTime.now(java.time.ZoneOffset.UTC);
        db.update("""
                UPDATE workflow.workflow_cases SET status = ?, assigned_agent_id = ?, workflow_revision = ?,
                    validated_by = CASE WHEN ? THEN NULL ELSE validated_by END,
                    validated_at = CASE WHEN ? THEN NULL ELSE validated_at END, updated_at = ?
                WHERE id = ?
                """, next.name(), agent, revision, invalidate, invalidate, now, current.id());
        db.update("""
                INSERT INTO workflow.status_history
                    (id, case_id, revision, old_status, new_status, trigger, actor_role, changed_by, comment, changed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, UUID.randomUUID(), current.id(), revision, current.status().name(), next.name(),
                command.trigger().name(), command.actor().role().name(), command.actor().id(), command.comment(), now);
        return new CaseState(current.id(), current.reportId(), next, revision,
                invalidate ? null : current.validatedBy(), agent);
    }

    private static ResponseStatusException conflict(String detail) {
        var error = new ResponseStatusException(HttpStatus.CONFLICT, detail);
        error.getBody().setProperty("code", "ILLEGAL_WORKFLOW_TRANSITION");
        return error;
    }
}

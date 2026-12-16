package ma.civicsignal.workflowservice.service;

import static ma.civicsignal.workflowservice.service.WorkflowStateMachine.*;

import java.time.OffsetDateTime;
import java.util.Objects;
import java.util.LinkedHashMap;
import java.util.Map;
import tools.jackson.databind.json.JsonMapper;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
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
    private final JsonMapper json;
    private final long analysisTimeoutSeconds;

    public WorkflowLifecycle(JdbcTemplate db, JsonMapper json,
            @Value("${WORKFLOW_ANALYSIS_TIMEOUT_SECONDS:60}") long analysisTimeoutSeconds) {
        if (analysisTimeoutSeconds < 1) throw new IllegalArgumentException("Analysis timeout must be positive");
        this.db = db;
        this.json = json;
        this.analysisTimeoutSeconds = analysisTimeoutSeconds;
    }

    public enum EventResult { APPLIED, REPLAYED, IGNORED_AFTER_MANUAL_REVIEW }
    public record CaseState(UUID id, UUID reportId, Status status, long revision,
                            UUID validatedBy, UUID assignedAgent) {}

    /** Only these three broker events currently affect the lifecycle. */
    @Transactional
    public EventResult applyEvent(UUID eventId, UUID reportId, Trigger trigger) {
        return applyEvent(eventId, reportId, trigger, reportId);
    }

    @Transactional
    public EventResult applyEvent(UUID eventId, UUID reportId, Trigger trigger, UUID correlationId) {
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
        var current = lock(reportId);
        if (trigger != Trigger.REPORT_CREATED && current.status() != Status.UNDER_ANALYSIS
                && Boolean.TRUE.equals(db.queryForObject("""
                    SELECT EXISTS(SELECT 1 FROM workflow.status_history WHERE case_id = ?
                                  AND trigger = 'ANALYSIS_TIMED_OUT' AND requested_by IS NOT NULL)
                    """, Boolean.class, current.id()))) {
            return EventResult.IGNORED_AFTER_MANUAL_REVIEW;
        }
        apply(current, new Command(trigger, Actor.system(), null, null), correlationId, eventId, null);
        return EventResult.APPLIED;
    }

    @Transactional
    public CaseState requestManualReview(UUID reportId, Actor requester) {
        if (!requester.reviewer()) throw WorkflowProblem.denied();
        var current = lock(reportId);
        if (current.status() != Status.UNDER_ANALYSIS) throw conflict("Case is not under analysis");
        boolean expired = Boolean.TRUE.equals(db.queryForObject("""
                SELECT EXISTS(SELECT 1 FROM workflow.status_history WHERE case_id = ?
                              AND trigger = 'REPORT_CREATED' AND new_status = 'UNDER_ANALYSIS'
                              AND changed_at <= clock_timestamp() - (? * INTERVAL '1 second'))
                """, Boolean.class, current.id(), analysisTimeoutSeconds));
        if (!expired) throw WorkflowProblem.problem(HttpStatus.CONFLICT, "ANALYSIS_TIMEOUT_NOT_ELAPSED",
                "The analysis deadline has not elapsed");
        return apply(current, new Command(Trigger.ANALYSIS_TIMED_OUT, Actor.system(), null, null),
                reportId, null, requester.id());
    }

    /** Staff/timeout commands; system broker commands require applyEvent. */
    @Transactional
    public CaseState transition(UUID reportId, Command command) {
        if (command.trigger() == Trigger.REPORT_CREATED || command.trigger() == Trigger.ANALYSIS_COMPLETED
                || command.trigger() == Trigger.ANALYSIS_FAILED) {
            throw new IllegalArgumentException("Inbound event requires event ID");
        }
        return apply(lock(reportId), command, reportId, null, null);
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

    private CaseState apply(CaseState current, Command command, UUID correlationId, UUID causationId, UUID requestedBy) {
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
                    (id, case_id, revision, old_status, new_status, trigger, actor_role, changed_by, comment, changed_at, requested_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, UUID.randomUUID(), current.id(), revision, current.status().name(), next.name(),
                command.trigger().name(), command.actor().role().name(), command.actor().id(), command.comment(), now,
                requestedBy);
        if (next != current.status()) {
            UUID outgoing = UUID.randomUUID();
            Map<String, Object> data = new LinkedHashMap<>();
            data.put("reportId", current.reportId().toString());
            data.put("oldStatus", current.status().name());
            data.put("newStatus", next.name());
            data.put("changedBy", command.actor().id() == null ? null : command.actor().id().toString());
            data.put("comment", command.comment());
            // Status notes from the agent status form are explicitly citizen-visible.
            // Review reasons and internal comments are not public notes.
            if ((command.trigger() == Trigger.START || command.trigger() == Trigger.RESOLVE)
                    && command.comment() != null && !command.comment().isBlank()) {
                data.put("publicComment", command.comment());
            }
            data.put("workflowRevision", revision);
            Map<String, Object> envelope = new LinkedHashMap<>();
            envelope.put("eventId", outgoing.toString());
            envelope.put("eventType", "ReportStatusChanged");
            envelope.put("schemaVersion", 1);
            envelope.put("occurredAt", now.toInstant().toString());
            envelope.put("producer", "workflow-service");
            envelope.put("correlationId", correlationId.toString());
            if (causationId != null) envelope.put("causationId", causationId.toString());
            envelope.put("data", data);
            db.update("""
                    INSERT INTO workflow.event_outbox(event_id, case_id, revision, routing_key, body)
                    VALUES (?, ?, ?, 'workflow.status.changed', ?)
                    """, outgoing, current.id(), revision, json.writeValueAsString(envelope));
        }
        return new CaseState(current.id(), current.reportId(), next, revision,
                invalidate ? null : current.validatedBy(), agent);
    }

    private static ResponseStatusException conflict(String detail) {
        var error = new ResponseStatusException(HttpStatus.CONFLICT, detail);
        error.getBody().setProperty("code", "ILLEGAL_WORKFLOW_TRANSITION");
        return error;
    }
}

package ma.civicsignal.workflowservice.service;

import java.util.List;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.json.JsonMapper;

@Service
public class EligibilityReservations {
    private static final long ELIGIBILITY_LOCK = 721386024215L;
    private final JdbcTemplate db;
    private final JsonMapper json;

    public EligibilityReservations(JdbcTemplate db, JsonMapper json) {
        this.db = db;
        this.json = json;
    }

    public record Eligibility(String role, boolean enabled, UUID departmentId) {
        boolean valid() {
            return ("MANAGER".equals(role) || "AGENT".equals(role)) && (!enabled || departmentId != null);
        }
    }

    public record Change(UUID staffId, Eligibility current, Eligibility requested) {
        boolean valid() {
            return staffId != null && current != null && requested != null && requested.valid()
                    && ("MANAGER".equals(current.role()) || "AGENT".equals(current.role()))
                    && !current.equals(requested);
        }
    }

    public enum State { RESERVED, COMMITTED, ABORTED }
    public record Completion(Change change, State outcome) {}
    public record Result(State state) {}

    // Staff-authorized case writes and department lifecycle writes take this lock before row locks or directory reads.
    public void lock() {
        db.query("SELECT pg_advisory_xact_lock(?)", rows -> { }, ELIGIBILITY_LOCK);
    }

    @Transactional
    public Result reserve(UUID id, Change change) {
        validate(change);
        lock();
        String body = json.writeValueAsString(change);
        var previous = existing(id, body);
        if (previous != null) return previous;
        if (change.requested().departmentId() != null
                && (change.requested().enabled() || !java.util.Objects.equals(
                        change.current().departmentId(), change.requested().departmentId()))
                && !activeDepartment(change.requested().departmentId())) {
            throw WorkflowProblem.problem(HttpStatus.CONFLICT, "DEPARTMENT_INACTIVE", "An active department is required");
        }
        assertStaffAvailable(change.staffId());
        if (unresolved("a.agent_id", change.staffId())) {
            throw WorkflowProblem.problem(HttpStatus.CONFLICT, "UNRESOLVED_ASSIGNMENTS", "Staff has unresolved assignments");
        }
        insert(id, change, body, State.RESERVED);
        return new Result(State.RESERVED);
    }

    @Transactional
    public Result finish(UUID id, Completion completion) {
        if (completion == null || completion.outcome() == null || completion.outcome() == State.RESERVED) {
            throw WorkflowProblem.invalid("A final outcome is required");
        }
        var change = completion.change();
        validate(change);
        lock();
        String body = json.writeValueAsString(change);
        var previous = existing(id, body);
        if (previous == null) {
            if (completion.outcome() != State.ABORTED) throw mismatch();
            // A reserve request may still be in flight. Keep an aborted tombstone for that operation ID.
            insert(id, change, body, State.ABORTED);
        } else if (previous.state() == State.RESERVED) {
            db.update("UPDATE workflow.eligibility_operations SET state=?, completed_at=now() WHERE id=?",
                    completion.outcome().name(), id);
        } else if (previous.state() != completion.outcome()) {
            throw mismatch();
        }
        return new Result(completion.outcome());
    }

    @Transactional(readOnly = true)
    public Result inspect(UUID id) {
        return db.query("SELECT state FROM workflow.eligibility_operations WHERE id=?",
                (rows, index) -> new Result(State.valueOf(rows.getString(1))), id).stream().findFirst()
                .orElseThrow(() -> WorkflowProblem.problem(HttpStatus.NOT_FOUND, "OPERATION_NOT_FOUND", "Operation not found"));
    }

    public boolean activeDepartment(UUID id) {
        return id != null && Boolean.TRUE.equals(db.queryForObject(
                "SELECT EXISTS(SELECT 1 FROM workflow.departments WHERE id=? AND active)", Boolean.class, id));
    }

    public void assertStaffAvailable(UUID id) {
        if (Boolean.TRUE.equals(db.queryForObject("""
                SELECT EXISTS(SELECT 1 FROM workflow.eligibility_operations WHERE staff_id=? AND state='RESERVED')
                """, Boolean.class, id))) {
            throw WorkflowProblem.problem(HttpStatus.CONFLICT, "ELIGIBILITY_CHANGE_PENDING", "Staff eligibility is being changed");
        }
    }

    public void assertDepartmentCanDeactivate(UUID id) {
        if (unresolved("a.department_id", id)) {
            throw WorkflowProblem.problem(HttpStatus.CONFLICT, "UNRESOLVED_ASSIGNMENTS", "Department has unresolved assignments");
        }
        if (Boolean.TRUE.equals(db.queryForObject("""
                SELECT EXISTS(SELECT 1 FROM workflow.eligibility_operations
                WHERE state='RESERVED' AND (source_department_id=? OR target_department_id=?))
                """, Boolean.class, id, id))) {
            throw WorkflowProblem.problem(HttpStatus.CONFLICT, "ELIGIBILITY_CHANGE_PENDING", "Department eligibility is reserved");
        }
    }

    public List<UUID> reservedStaff() {
        var ids = db.queryForList("""
                SELECT staff_id FROM workflow.eligibility_operations WHERE state='RESERVED' LIMIT 1001
                """, UUID.class);
        if (ids.size() > 1000) throw WorkflowProblem.unavailable();
        return ids;
    }

    private boolean unresolved(String column, UUID id) {
        return Boolean.TRUE.equals(db.queryForObject("""
                SELECT EXISTS(SELECT 1 FROM workflow.assignments a
                 JOIN workflow.workflow_cases c ON c.id=a.case_id
                 WHERE a.ended_at IS NULL AND c.status IN ('ASSIGNED','IN_PROGRESS') AND
                """ + column + " = ?)", Boolean.class, id));
    }

    private Result existing(UUID id, String body) {
        return db.query("SELECT state, request=CAST(? AS jsonb) FROM workflow.eligibility_operations WHERE id=?",
                (rows, index) -> {
                    if (!rows.getBoolean(2)) throw mismatch();
                    return new Result(State.valueOf(rows.getString(1)));
                }, body, id).stream().findFirst().orElse(null);
    }

    private void insert(UUID id, Change change, String body, State state) {
        db.update("""
                INSERT INTO workflow.eligibility_operations
                 (id,staff_id,source_department_id,target_department_id,request,state,completed_at)
                 VALUES (?,?,?,?,CAST(? AS jsonb),?,CASE WHEN ?='RESERVED' THEN NULL ELSE now() END)
                """, id, change.staffId(), change.current().departmentId(), change.requested().departmentId(),
                body, state.name(), state.name());
    }

    private static void validate(Change change) {
        if (change == null || !change.valid()) throw WorkflowProblem.invalid("Invalid staff eligibility change");
    }

    private static RuntimeException mismatch() {
        return WorkflowProblem.problem(HttpStatus.CONFLICT, "OPERATION_CONFLICT", "Operation does not match its recorded request or outcome");
    }
}

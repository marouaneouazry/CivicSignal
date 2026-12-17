package ma.civicsignal.authservice.service;

import java.time.Clock;
import java.util.UUID;
import java.util.function.UnaryOperator;
import ma.civicsignal.authservice.dto.StaffDirectory.Profile;
import ma.civicsignal.authservice.dto.StaffDirectory.Staff;
import ma.civicsignal.authservice.entity.Account;
import ma.civicsignal.authservice.exception.AuthFailure;
import ma.civicsignal.authservice.repository.RefreshTokenRepository;
import ma.civicsignal.authservice.repository.RoleRepository;
import ma.civicsignal.authservice.service.WorkflowEligibilityClient.Change;
import ma.civicsignal.authservice.service.WorkflowEligibilityClient.Eligibility;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.json.JsonMapper;

@Service
public class StaffEligibilityOperations {
    private final TransactionTemplate transactions;
    private final JdbcTemplate db;
    private final JsonMapper json;
    private final WorkflowEligibilityClient workflow;
    private final StaffAdminAuthorization authorization;
    private final RefreshTokenRepository sessions;
    private final RoleRepository roles;
    private final StaffAudit audit;
    private final Clock clock;

    public StaffEligibilityOperations(PlatformTransactionManager manager, JdbcTemplate db, JsonMapper json,
            WorkflowEligibilityClient workflow, StaffAdminAuthorization authorization, RefreshTokenRepository sessions,
            RoleRepository roles, StaffAudit audit, Clock clock) {
        this.transactions = new TransactionTemplate(manager);
        this.db = db;
        this.json = json;
        this.workflow = workflow;
        this.authorization = authorization;
        this.sessions = sessions;
        this.roles = roles;
        this.audit = audit;
        this.clock = clock;
    }

    Staff execute(JwtAuthenticationToken caller, UUID staffId, UnaryOperator<Eligibility> proposed, Profile profile,
                  boolean revokeOnNoop) {
        var prepared = transactions.execute(tx -> {
            UUID actor = authorization.requireAdmin(caller);
            var account = authorization.staff(staffId);
            requireNoPending(staffId);
            var current = eligibility(account);
            var requested = proposed.apply(current);
            if (current.equals(requested)) {
                updateProfile(actor, account, profile);
                if (revokeOnNoop && sessions.revokeAllSessions(staffId, clock.instant()) > 0) {
                    audit.record(actor, staffId, null, StaffAudit.Action.SESSIONS_REVOKED);
                }
                return new Prepared(null, null, Staff.from(account));
            }
            if (!workflow.configured()) throw new AuthFailure(AuthFailure.Reason.WORKFLOW_SAFEGUARD_UNAVAILABLE);
            if (requested.enabled() && requested.departmentId() == null) {
                throw new AuthFailure(AuthFailure.Reason.DEPARTMENT_INACTIVE);
            }
            var id = UUID.randomUUID();
            var change = new Change(staffId, current, requested);
            int inserted = db.update("""
                    INSERT INTO staff_eligibility_operations(id,staff_id,request,state) VALUES (?,?,CAST(? AS jsonb),'PENDING')
                    ON CONFLICT (staff_id) WHERE state='PENDING' DO NOTHING
                    """, id, staffId, json.writeValueAsString(change));
            if (inserted != 1) throw new AuthFailure(AuthFailure.Reason.ELIGIBILITY_CONFLICT);
            return new Prepared(id, change, null);
        });
        if (prepared.id() == null) return prepared.result();
        Staff result;
        try {
            workflow.reserve(prepared.id(), prepared.change());
            result = transactions.execute(tx -> apply(caller, prepared, profile));
        } catch (RuntimeException failure) {
            // Commit failures can be ambiguous. Update only a proven PENDING row and deliver the durable outcome.
            abort(prepared.id());
            deliver(prepared.id());
            throw failure;
        }
        deliver(prepared.id());
        return result;
    }

    private Staff apply(JwtAuthenticationToken caller, Prepared prepared, Profile profile) {
        // Every staff writer acquires actor, target, then operation. Recovery only locks operation rows.
        UUID actor = authorization.requireAdmin(caller);
        var change = prepared.change();
        var staff = authorization.staff(change.staffId());
        var state = db.queryForObject("SELECT state FROM staff_eligibility_operations WHERE id=? FOR UPDATE",
                String.class, prepared.id());
        if (!"PENDING".equals(state)) throw new AuthFailure(AuthFailure.Reason.ELIGIBILITY_CONFLICT);
        if (!eligibility(staff).equals(change.current())) throw new AuthFailure(AuthFailure.Reason.ELIGIBILITY_CONFLICT);
        var target = change.requested();
        staff.updateEligibility(roles.findByName(target.role()).orElseThrow(), target.departmentId(), target.enabled());
        updateProfile(actor, staff, profile);
        sessions.revokeAllSessions(staff.getId(), clock.instant());
        audit.recordEligibility(actor, staff.getId(), prepared.id());
        db.update("UPDATE staff_eligibility_operations SET state='COMMITTED' WHERE id=?", prepared.id());
        return Staff.from(staff);
    }

    // The caller must already hold the target account lock.
    void requireNoPending(UUID staffId) {
        if (Boolean.TRUE.equals(db.queryForObject("""
                SELECT EXISTS(SELECT 1 FROM staff_eligibility_operations WHERE staff_id=? AND state='PENDING')
                """, Boolean.class, staffId))) {
            throw new AuthFailure(AuthFailure.Reason.ELIGIBILITY_CONFLICT);
        }
    }

    public void recover() {
        if (!workflow.configured()) return;
        db.update("""
                UPDATE staff_eligibility_operations SET state='ABORTED'
                WHERE state='PENDING' AND created_at < now() - interval '60 seconds'
                """);
        db.queryForList("""
                SELECT id FROM staff_eligibility_operations WHERE state <> 'PENDING' AND delivered_at IS NULL
                AND next_attempt_at <= now() ORDER BY next_attempt_at,id LIMIT 20
                """, UUID.class).forEach(this::deliver);
    }

    private void abort(UUID id) {
        db.update("UPDATE staff_eligibility_operations SET state='ABORTED' WHERE id=? AND state='PENDING'", id);
    }

    private void deliver(UUID id) {
        var outcomes = db.query("""
                SELECT request,state FROM staff_eligibility_operations WHERE id=? AND delivered_at IS NULL
                AND state <> 'PENDING'
                """, (rows, index) -> new Outcome(json.readValue(rows.getString(1), Change.class), rows.getString(2)), id);
        if (outcomes.isEmpty()) return;
        var outcome = outcomes.getFirst();
        try {
            workflow.complete(id, outcome.change(), outcome.state());
        } catch (RuntimeException failure) {
            db.update("""
                    UPDATE staff_eligibility_operations SET next_attempt_at=now() + interval '30 seconds'
                    WHERE id=? AND delivered_at IS NULL
                    """, id);
            return;
        }
        db.update("UPDATE staff_eligibility_operations SET delivered_at=now() WHERE id=? AND delivered_at IS NULL", id);
    }

    private void updateProfile(UUID actor, Account account, Profile profile) {
        if (profile != null && account.updateProfile(profile.firstName(), profile.lastName(), profile.phone())) {
            audit.record(actor, account.getId(), null, StaffAudit.Action.PROFILE_UPDATED);
        }
    }

    private static Eligibility eligibility(Account account) {
        return new Eligibility(account.getRoles().iterator().next().getName(), account.isEnabled(), account.getDepartmentId());
    }

    private record Prepared(UUID id, Change change, Staff result) {}
    private record Outcome(Change change, String state) {}
}

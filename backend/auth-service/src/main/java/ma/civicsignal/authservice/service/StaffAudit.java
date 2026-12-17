package ma.civicsignal.authservice.service;

import java.util.UUID;
import org.jspecify.annotations.Nullable;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

@Component
class StaffAudit {
    enum Action {
        ADMIN_BOOTSTRAPPED, INVITATION_ISSUED, INVITATION_REISSUED, INVITATION_REVOKED,
        INVITATION_ACCEPTED, PROFILE_UPDATED, SESSIONS_REVOKED
    }

    private final JdbcTemplate db;

    StaffAudit(JdbcTemplate db) {
        this.db = db;
    }

    void record(@Nullable UUID actor, @Nullable UUID account, @Nullable UUID invitation, Action action) {
        db.update("INSERT INTO staff_admin_audit(actor_id, account_id, invitation_id, action) VALUES (?, ?, ?, ?)",
                actor, account, invitation, action.name());
    }

    void recordEligibility(UUID actor, UUID account, UUID operation) {
        db.update("""
                INSERT INTO staff_admin_audit(actor_id,account_id,operation_id,action)
                VALUES (?,?,?,'ELIGIBILITY_CHANGED')
                """, actor, account, operation);
    }
}

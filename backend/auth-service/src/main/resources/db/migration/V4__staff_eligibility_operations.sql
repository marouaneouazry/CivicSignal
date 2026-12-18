CREATE TABLE staff_eligibility_operations (
    id uuid PRIMARY KEY,
    staff_id uuid NOT NULL REFERENCES users(id),
    request jsonb NOT NULL,
    state varchar(12) NOT NULL CHECK (state IN ('PENDING', 'COMMITTED', 'ABORTED')),
    created_at timestamptz NOT NULL DEFAULT now(),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    delivered_at timestamptz
);
CREATE INDEX staff_eligibility_pending_delivery
    ON staff_eligibility_operations(next_attempt_at, id) WHERE delivered_at IS NULL;

ALTER TABLE staff_admin_audit DROP CONSTRAINT staff_admin_audit_action_check;
ALTER TABLE staff_admin_audit ADD CHECK (action IN (
    'ADMIN_BOOTSTRAPPED', 'INVITATION_ISSUED', 'INVITATION_REISSUED', 'INVITATION_REVOKED',
    'INVITATION_ACCEPTED', 'PROFILE_UPDATED', 'SESSIONS_REVOKED', 'ELIGIBILITY_CHANGED'));
ALTER TABLE staff_admin_audit ADD COLUMN operation_id uuid UNIQUE REFERENCES staff_eligibility_operations(id);

CREATE TABLE staff_invitations (
    id uuid PRIMARY KEY,
    email varchar(254) NOT NULL UNIQUE CHECK (email <> '' AND email = lower(btrim(email))),
    intended_role varchar(16) NOT NULL CHECK (intended_role IN ('MANAGER', 'AGENT')),
    token_digest varchar(64) NOT NULL UNIQUE CHECK (token_digest ~ '^[0-9a-f]{64}$'),
    issued_by uuid NOT NULL REFERENCES users(id),
    issued_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL CHECK (expires_at > issued_at),
    revoked_at timestamptz CHECK (revoked_at >= issued_at),
    accepted_at timestamptz CHECK (accepted_at >= issued_at AND accepted_at < expires_at),
    accepted_account_id uuid UNIQUE REFERENCES users(id),
    CHECK ((accepted_at IS NULL) = (accepted_account_id IS NULL)),
    CHECK (revoked_at IS NULL OR accepted_at IS NULL)
);

CREATE INDEX staff_invitations_issued_idx ON staff_invitations(issued_at DESC, id);

CREATE TABLE staff_admin_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id uuid REFERENCES users(id),
    account_id uuid REFERENCES users(id),
    invitation_id uuid REFERENCES staff_invitations(id),
    action varchar(32) NOT NULL CHECK (action IN (
        'ADMIN_BOOTSTRAPPED', 'INVITATION_ISSUED', 'INVITATION_REISSUED',
        'INVITATION_REVOKED', 'INVITATION_ACCEPTED', 'PROFILE_UPDATED', 'SESSIONS_REVOKED')),
    occurred_at timestamptz NOT NULL DEFAULT now(),
    CHECK (account_id IS NOT NULL OR invitation_id IS NOT NULL),
    CHECK ((actor_id IS NULL) = (action = 'ADMIN_BOOTSTRAPPED'))
);

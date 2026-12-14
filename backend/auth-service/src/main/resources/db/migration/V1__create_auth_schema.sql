CREATE TABLE users (
    id uuid PRIMARY KEY,
    email varchar(254) NOT NULL,
    normalized_email varchar(254) GENERATED ALWAYS AS (lower(btrim(email))) STORED,
    password_hash varchar(60) NOT NULL,
    first_name varchar(100) NOT NULL,
    last_name varchar(100) NOT NULL,
    phone varchar(32),
    enabled boolean NOT NULL DEFAULT true,
    department_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT users_normalized_email_key UNIQUE (normalized_email),
    CONSTRAINT users_email_not_blank CHECK (btrim(email) <> ''),
    CONSTRAINT users_bcrypt_hash CHECK (password_hash ~ '^\$2[aby]\$(0[4-9]|[12][0-9]|3[01])\$[./A-Za-z0-9]{53}$')
);

CREATE TABLE roles (
    id uuid PRIMARY KEY,
    name varchar(16) NOT NULL UNIQUE,
    CONSTRAINT roles_known_name CHECK (name IN ('CITIZEN', 'MANAGER', 'AGENT', 'ADMIN'))
);

CREATE TABLE user_roles (
    user_id uuid NOT NULL REFERENCES users (id),
    role_id uuid NOT NULL REFERENCES roles (id),
    PRIMARY KEY (user_id, role_id)
);

CREATE INDEX user_roles_role_idx ON user_roles (role_id);

CREATE TABLE refresh_tokens (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users (id),
    family_id uuid NOT NULL,
    token_hash varchar(64) NOT NULL UNIQUE,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    revoked boolean NOT NULL DEFAULT false,
    revoked_at timestamptz,
    CONSTRAINT refresh_tokens_sha256_hex CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    CONSTRAINT refresh_tokens_expiry CHECK (expires_at > created_at),
    CONSTRAINT refresh_tokens_revocation CHECK (
        revoked = (revoked_at IS NOT NULL) AND (revoked_at IS NULL OR revoked_at >= created_at)
    ),
    CONSTRAINT refresh_tokens_rotation CHECK (
        used_at IS NULL OR (revoked AND used_at = revoked_at AND used_at < expires_at)
    )
);

CREATE INDEX refresh_tokens_user_family_idx ON refresh_tokens (user_id, family_id);
CREATE INDEX refresh_tokens_expiry_idx ON refresh_tokens (expires_at);

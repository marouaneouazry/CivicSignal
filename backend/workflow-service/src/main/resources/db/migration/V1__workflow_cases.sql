CREATE TABLE workflow.workflow_cases (
    id uuid PRIMARY KEY,
    report_id uuid NOT NULL UNIQUE,
    category varchar(100),
    severity varchar(16) CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    priority varchar(2) CHECK (priority IN ('P1', 'P2', 'P3', 'P4')),
    status varchar(24) NOT NULL CHECK (status IN ('SUBMITTED', 'UNDER_ANALYSIS',
        'AWAITING_VALIDATION', 'ASSIGNED', 'IN_PROGRESS', 'RESOLVED', 'REJECTED')),
    validated_by uuid,
    validated_at timestamptz,
    assigned_agent_id uuid,
    workflow_revision bigint NOT NULL DEFAULT 0 CHECK (workflow_revision >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((validated_by IS NULL) = (validated_at IS NULL)),
    CHECK ((status IN ('ASSIGNED', 'IN_PROGRESS', 'RESOLVED')) = (assigned_agent_id IS NOT NULL)),
    CHECK (assigned_agent_id IS NULL OR validated_by IS NOT NULL)
);
CREATE INDEX workflow_cases_status_idx ON workflow.workflow_cases(status);
CREATE INDEX workflow_cases_priority_idx ON workflow.workflow_cases(priority);

CREATE TABLE workflow.status_history (
    id uuid PRIMARY KEY,
    case_id uuid NOT NULL REFERENCES workflow.workflow_cases(id),
    revision bigint NOT NULL CHECK (revision > 0),
    old_status varchar(24) NOT NULL CHECK (old_status IN ('SUBMITTED', 'UNDER_ANALYSIS',
        'AWAITING_VALIDATION', 'ASSIGNED', 'IN_PROGRESS', 'RESOLVED', 'REJECTED')),
    new_status varchar(24) NOT NULL CHECK (new_status IN ('SUBMITTED', 'UNDER_ANALYSIS',
        'AWAITING_VALIDATION', 'ASSIGNED', 'IN_PROGRESS', 'RESOLVED', 'REJECTED')),
    trigger varchar(32) NOT NULL,
    actor_role varchar(16) NOT NULL CHECK (actor_role IN ('SYSTEM', 'MANAGER', 'ADMIN', 'AGENT')),
    changed_by uuid,
    comment text,
    changed_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((actor_role = 'SYSTEM') = (changed_by IS NULL)),
    UNIQUE (case_id, revision)
);

CREATE TABLE workflow.processed_events (
    consumer varchar(100) NOT NULL,
    event_id uuid NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer, event_id)
);

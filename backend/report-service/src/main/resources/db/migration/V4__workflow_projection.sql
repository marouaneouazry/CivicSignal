ALTER TABLE report.reports
    ADD COLUMN workflow_status_revision bigint NOT NULL DEFAULT 0 CHECK (workflow_status_revision >= 0),
    ADD COLUMN workflow_validation_revision bigint NOT NULL DEFAULT 0 CHECK (workflow_validation_revision >= 0),
    ADD COLUMN workflow_assignment_revision bigint NOT NULL DEFAULT 0 CHECK (workflow_assignment_revision >= 0),
    ADD COLUMN workflow_department_id uuid,
    ADD COLUMN workflow_agent_id uuid,
    ADD COLUMN workflow_due_date date;

CREATE TABLE report.projection_events (
    event_id uuid PRIMARY KEY,
    report_id uuid NOT NULL REFERENCES report.reports(id),
    facet varchar(16) NOT NULL CHECK (facet IN ('STATUS', 'VALIDATION', 'ASSIGNMENT')),
    revision bigint NOT NULL CHECK (revision > 0),
    UNIQUE (report_id, facet, revision)
);

CREATE TABLE report.public_status_history (
    report_id uuid NOT NULL REFERENCES report.reports(id),
    revision bigint NOT NULL CHECK (revision > 0),
    old_status varchar(24) NOT NULL,
    new_status varchar(24) NOT NULL CHECK (old_status <> new_status),
    changed_at timestamptz NOT NULL,
    public_comment varchar(1000),
    PRIMARY KEY (report_id, revision)
);

CREATE TABLE report.projection_attempts (
    event_id uuid PRIMARY KEY,
    body_hash varchar(64) NOT NULL,
    attempt integer NOT NULL CHECK (attempt BETWEEN 1 AND 3),
    disposition varchar(8) NOT NULL CHECK (disposition IN ('RUNNING', 'RETRY', 'DONE', 'DEAD')),
    updated_at timestamptz NOT NULL DEFAULT now()
);

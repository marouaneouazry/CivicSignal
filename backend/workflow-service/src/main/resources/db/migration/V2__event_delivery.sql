CREATE TABLE workflow.delivery_attempts (
    event_id uuid PRIMARY KEY,
    body_hash varchar(64) NOT NULL,
    attempt integer NOT NULL CHECK (attempt BETWEEN 1 AND 3),
    disposition varchar(16) NOT NULL CHECK (disposition IN ('RUNNING','RETRY','DONE','DEAD')),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Preserve the AI result for future analysis/review mapping; do not discard it on acknowledgment.
CREATE TABLE workflow.analysis_inbox (
    event_id uuid PRIMARY KEY,
    report_id uuid NOT NULL,
    body text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE workflow.event_outbox (
    event_id uuid PRIMARY KEY,
    case_id uuid NOT NULL REFERENCES workflow.workflow_cases(id),
    revision bigint NOT NULL CHECK (revision > 0),
    routing_key varchar(100) NOT NULL,
    body text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    UNIQUE(case_id, revision, routing_key)
);
CREATE INDEX workflow_event_outbox_pending_idx ON workflow.event_outbox(created_at, event_id)
    WHERE published_at IS NULL;

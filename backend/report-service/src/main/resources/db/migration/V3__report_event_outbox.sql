CREATE TABLE report.event_outbox (
    event_id uuid PRIMARY KEY,
    report_id uuid NOT NULL UNIQUE REFERENCES report.reports(id),
    routing_key varchar(100) NOT NULL CHECK (routing_key = 'report.created'),
    body text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz
);
CREATE INDEX event_outbox_pending_idx ON report.event_outbox(created_at, event_id)
    WHERE published_at IS NULL;

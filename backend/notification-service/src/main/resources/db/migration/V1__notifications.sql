CREATE TABLE notification.preferences (
 recipient_id uuid PRIMARY KEY, in_app_enabled boolean NOT NULL DEFAULT true, email_enabled boolean NOT NULL DEFAULT false
);
CREATE TABLE notification.processed_events (event_id uuid PRIMARY KEY, processed_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE notification.delivery_attempts (
 event_id uuid PRIMARY KEY, body_hash varchar(64) NOT NULL, attempt integer NOT NULL CHECK(attempt BETWEEN 1 AND 3),
 disposition varchar(10) NOT NULL CHECK(disposition IN ('RUNNING','RETRY','DONE','DEAD')), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE notification.notifications (
 id uuid PRIMARY KEY, sequence bigint GENERATED ALWAYS AS IDENTITY UNIQUE, event_id uuid NOT NULL REFERENCES notification.processed_events(event_id),
 recipient_id uuid NOT NULL, report_id uuid NOT NULL, type varchar(60) NOT NULL, title varchar(150) NOT NULL, message varchar(1000) NOT NULL,
 channel varchar(10) NOT NULL CHECK(channel IN ('IN_APP','EMAIL')), read boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(event_id,recipient_id,channel)
);
CREATE INDEX notification_recipient_idx ON notification.notifications(recipient_id,sequence DESC);
CREATE TABLE notification.email_delivery (
 notification_id uuid PRIMARY KEY REFERENCES notification.notifications(id),
 attempts integer NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 3),
 state varchar(16) NOT NULL DEFAULT 'PENDING' CHECK(state IN ('PENDING','SENDING','SENT','AMBIGUOUS','DEAD','CANCELLED')),
 next_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE workflow.status_history ADD COLUMN requested_by uuid;

ALTER TABLE workflow.status_history ADD CONSTRAINT status_history_manual_review_requester
    CHECK (requested_by IS NULL OR (trigger = 'ANALYSIS_TIMED_OUT' AND actor_role = 'SYSTEM'));

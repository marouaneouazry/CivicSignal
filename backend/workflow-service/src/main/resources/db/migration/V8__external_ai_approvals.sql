-- Additive migration for operator-controlled external Gemini approval and content-hash binding.
-- Preserves all existing workflow cases, review decisions, duplicate links, and resolved history.

CREATE TABLE workflow.report_event_snapshots (
    report_id UUID PRIMARY KEY,
    user_id UUID NOT NULL,
    image_keys JSONB NOT NULL,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    description TEXT NOT NULL,
    citizen_category_code VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE workflow.external_ai_approvals (
    id UUID PRIMARY KEY,
    case_id UUID NOT NULL REFERENCES workflow.workflow_cases(id) ON DELETE CASCADE,
    report_id UUID NOT NULL,
    approval_basis VARCHAR(48) NOT NULL
        CHECK (approval_basis IN ('MANUALLY_REVIEWED_NON_SENSITIVE', 'SYNTHETIC_FIXTURE')),
    approved_photo_sha256s JSONB NOT NULL,
    approved_description_sha256 CHAR(64) NOT NULL,
    approved_by UUID NOT NULL,
    approved_by_role VARCHAR(16) NOT NULL,
    approval_reason TEXT,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    status VARCHAR(36) NOT NULL
        CHECK (status IN ('APPROVED', 'REQUESTED', 'COMPLETED', 'FAILED', 'INVALIDATED_CONTENT_CHANGED')),
    request_event_id UUID,
    requested_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    last_outcome_status VARCHAR(64),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_external_ai_approvals_case ON workflow.external_ai_approvals (case_id, approved_at DESC);
CREATE INDEX idx_external_ai_approvals_report ON workflow.external_ai_approvals (report_id, approved_at DESC);
CREATE INDEX idx_external_ai_approvals_status ON workflow.external_ai_approvals (status, requested_at);

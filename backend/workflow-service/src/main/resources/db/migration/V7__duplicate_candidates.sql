CREATE TABLE workflow.duplicate_candidates (
    id uuid PRIMARY KEY,
    source_report_id uuid NOT NULL,
    candidate_report_id uuid NOT NULL,
    pair_report_a uuid GENERATED ALWAYS AS (LEAST(source_report_id, candidate_report_id)) STORED NOT NULL,
    pair_report_b uuid GENERATED ALWAYS AS (GREATEST(source_report_id, candidate_report_id)) STORED NOT NULL,
    distance_meters double precision NOT NULL CHECK (distance_meters >= 0),
    time_difference_seconds bigint NOT NULL DEFAULT 0 CHECK (time_difference_seconds >= 0),
    category_comparison jsonb,
    exact_image_match boolean NOT NULL DEFAULT false,
    matched_hash_count integer NOT NULL DEFAULT 0 CHECK (matched_hash_count >= 0),
    exact_image_evidence jsonb,
    gemini_assessment varchar(32) CHECK (gemini_assessment IS NULL OR gemini_assessment IN (
        'LIKELY_DUPLICATE', 'POSSIBLE_DUPLICATE', 'DIFFERENT_INCIDENT', 'INSUFFICIENT_EVIDENCE'
    )),
    gemini_status varchar(48),
    gemini_evidence jsonb,
    model_version varchar(128),
    detected_at timestamptz NOT NULL DEFAULT now(),
    review_status varchar(24) NOT NULL DEFAULT 'PENDING_REVIEW' CHECK (review_status IN (
        'PENDING_REVIEW', 'CONFIRMED_DUPLICATE', 'DISMISSED'
    )),
    canonical_report_id uuid,
    reviewed_by uuid,
    reviewed_at timestamptz,
    review_reason varchar(1000),
    CHECK (source_report_id <> candidate_report_id),
    CHECK ((reviewed_by IS NULL) = (reviewed_at IS NULL)),
    CHECK (canonical_report_id IS NULL OR canonical_report_id IN (source_report_id, candidate_report_id)),
    UNIQUE (pair_report_a, pair_report_b)
);

CREATE INDEX duplicate_candidates_source_idx ON workflow.duplicate_candidates (source_report_id, detected_at DESC);
CREATE INDEX duplicate_candidates_candidate_idx ON workflow.duplicate_candidates (candidate_report_id, detected_at DESC);
CREATE INDEX duplicate_candidates_status_idx ON workflow.duplicate_candidates (review_status);

CREATE TABLE workflow.duplicate_links (
    merged_report_id uuid PRIMARY KEY,
    canonical_report_id uuid NOT NULL,
    duplicate_candidate_id uuid NOT NULL REFERENCES workflow.duplicate_candidates (id),
    linked_by uuid NOT NULL,
    linked_at timestamptz NOT NULL DEFAULT now(),
    reason varchar(1000),
    CHECK (merged_report_id <> canonical_report_id)
);

CREATE INDEX duplicate_links_canonical_idx ON workflow.duplicate_links (canonical_report_id);

CREATE TABLE workflow.duplicate_review_audit (
    id uuid PRIMARY KEY,
    duplicate_candidate_id uuid NOT NULL REFERENCES workflow.duplicate_candidates (id),
    decision varchar(24) NOT NULL CHECK (decision IN ('CONFIRMED_DUPLICATE', 'DISMISSED')),
    canonical_report_id uuid,
    merged_report_id uuid,
    reviewer_id uuid NOT NULL,
    reason varchar(1000),
    reviewed_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX duplicate_review_audit_candidate_idx ON workflow.duplicate_review_audit (duplicate_candidate_id, reviewed_at ASC, id ASC);

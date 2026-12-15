CREATE TABLE workflow.departments (
    id uuid PRIMARY KEY,
    name varchar(150) NOT NULL,
    description varchar(1000),
    active boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX departments_name_idx ON workflow.departments(lower(name));

CREATE TABLE workflow.assignments (
    id uuid PRIMARY KEY,
    case_id uuid NOT NULL REFERENCES workflow.workflow_cases(id),
    department_id uuid NOT NULL REFERENCES workflow.departments(id),
    agent_id uuid NOT NULL,
    assigned_by uuid NOT NULL,
    assigned_at timestamptz NOT NULL DEFAULT now(),
    due_date date,
    ended_at timestamptz
);
CREATE UNIQUE INDEX assignments_current_case_idx ON workflow.assignments(case_id) WHERE ended_at IS NULL;
CREATE INDEX assignments_agent_idx ON workflow.assignments(agent_id, assigned_at DESC) WHERE ended_at IS NULL;

CREATE TABLE workflow.priority_rules (
    category_code varchar(100) NOT NULL,
    severity varchar(16) NOT NULL CHECK (severity IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    base_priority varchar(2) NOT NULL CHECK (base_priority IN ('P1','P2','P3','P4')),
    PRIMARY KEY (category_code, severity)
);

CREATE TABLE workflow.review_history (
    id uuid PRIMARY KEY,
    case_id uuid NOT NULL REFERENCES workflow.workflow_cases(id),
    revision bigint NOT NULL CHECK (revision > 0),
    decision varchar(16) NOT NULL CHECK (decision IN ('APPROVE','CORRECT','REJECT')),
    category_code varchar(100),
    severity varchar(16),
    priority varchar(2),
    reason varchar(1000),
    reviewer_id uuid NOT NULL,
    reviewed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (case_id, revision)
);

CREATE TABLE workflow.comments (
    id uuid PRIMARY KEY,
    case_id uuid NOT NULL REFERENCES workflow.workflow_cases(id),
    author_id uuid NOT NULL,
    message varchar(1000) NOT NULL CHECK (length(trim(message)) > 0),
    created_at timestamptz NOT NULL DEFAULT now()
);

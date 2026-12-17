CREATE TABLE workflow.department_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    department_id uuid NOT NULL REFERENCES workflow.departments(id),
    actor_id uuid NOT NULL,
    previous_state jsonb,
    new_state jsonb NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE workflow.eligibility_operations (
    id uuid PRIMARY KEY,
    staff_id uuid NOT NULL,
    source_department_id uuid,
    target_department_id uuid,
    request jsonb NOT NULL,
    state varchar(12) NOT NULL CHECK (state IN ('RESERVED', 'COMMITTED', 'ABORTED')),
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);
CREATE UNIQUE INDEX eligibility_one_reservation_per_staff
    ON workflow.eligibility_operations(staff_id) WHERE state = 'RESERVED';
CREATE INDEX eligibility_reserved_departments
    ON workflow.eligibility_operations(source_department_id, target_department_id) WHERE state = 'RESERVED';
CREATE INDEX assignments_current_department_idx
    ON workflow.assignments(department_id) WHERE ended_at IS NULL;

CREATE TABLE report.category_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    category_id uuid NOT NULL REFERENCES report.categories(id),
    actor_id uuid NOT NULL,
    operation varchar(12) NOT NULL CHECK (operation IN ('CREATE', 'UPDATE', 'IMPORT')),
    previous_label varchar(150),
    previous_active boolean,
    label varchar(150) NOT NULL,
    active boolean NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((previous_label IS NOT NULL) = (operation = 'UPDATE')),
    CHECK ((previous_active IS NOT NULL) = (operation = 'UPDATE'))
);

CREATE INDEX category_audit_history_idx ON report.category_audit(category_id, id);

ALTER TABLE report.reports
    ADD COLUMN citizen_category_code varchar(64) REFERENCES report.categories (code),
    ADD COLUMN citizen_category_provenance varchar(32) NOT NULL DEFAULT 'UNKNOWN_HISTORICAL',
    ADD CONSTRAINT reports_citizen_category_provenance_values CHECK (
        citizen_category_provenance IN (
            'CITIZEN_SUBMITTED',
            'CITIZEN_UNSELECTED',
            'RECOVERED_FROM_OUTBOX',
            'RECOVERED_UNVALIDATED_ROW',
            'UNKNOWN_HISTORICAL'
        )
    );

-- 1. Recover original citizen selection from authoritative ReportCreated outbox payloads when available.
UPDATE report.reports r
SET citizen_category_code = o.recovered_code,
    citizen_category_provenance = 'RECOVERED_FROM_OUTBOX'
FROM (
    SELECT eo.report_id,
           NULLIF(BTRIM(eo.body::jsonb -> 'data' ->> 'citizenCategoryCode'), '') AS recovered_code
    FROM report.event_outbox eo
    WHERE eo.routing_key = 'report.created'
      AND eo.body IS JSON OBJECT
) o
JOIN report.categories c ON c.code = o.recovered_code
WHERE r.id = o.report_id
  AND r.citizen_category_code IS NULL
  AND o.recovered_code IS NOT NULL;

-- 2. Recover original citizen selection for unvalidated historical reports that have never undergone staff validation.
-- Previously validated reports (workflow_validation_revision > 0, VALIDATION projection event, severity/priority set,
-- or post-validation status) may carry a staff-corrected category_code and must NOT be backfilled into
-- citizen_category_code; they remain NULL with citizen_category_provenance = 'UNKNOWN_HISTORICAL'.
UPDATE report.reports r
SET citizen_category_code = r.category_code,
    citizen_category_provenance = CASE
        WHEN r.category_code IS NOT NULL THEN 'RECOVERED_UNVALIDATED_ROW'
        ELSE 'CITIZEN_UNSELECTED'
    END
WHERE r.citizen_category_provenance = 'UNKNOWN_HISTORICAL'
  AND r.citizen_category_code IS NULL
  AND r.workflow_validation_revision = 0
  AND r.severity IS NULL
  AND r.priority IS NULL
  AND r.status IN ('SUBMITTED', 'UNDER_ANALYSIS', 'AWAITING_VALIDATION')
  AND NOT EXISTS (
      SELECT 1
      FROM report.projection_events pe
      WHERE pe.report_id = r.id
        AND pe.facet = 'VALIDATION'
  );

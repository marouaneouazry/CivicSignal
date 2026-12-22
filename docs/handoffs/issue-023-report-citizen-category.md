# Issue 023 / Hybrid AI (Part 2) — Immutable Citizen-Selected Category Preservation in Report Service

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/23 (citizen-selected category preservation for hybrid AI disagreement detection)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/69
- Responsible developer / reviewer: Marouane (`@marouaneouazry`, Report & Portal owner) / Yazid (`@yazidixon`, reviewer)
- Branch and base develop SHA: `feature/report-citizen-category-preservation` from `origin/develop` (`a62b928`)
- Status and date (verify live): Ready for review — 2026-12-22

## Implementation and decisions

Preserves the citizen's selected municipal category immutably and separately from staff validation and AI prediction, maintaining full compatibility with historical reports:

- **Portal verification:** Confirmed `frontend/projects/portal/src/app/submission.ts` already fetches active `/categories` and lets citizens choose an active category when submitting reports; added optional `citizenCategoryCode?: string` on `ReportSummary` in `portal-reports-api.ts`.
- **Flyway V6 migration (`V6__citizen_category_preservation.sql`):** Adds nullable `citizen_category_code varchar(64) REFERENCES report.categories (code)` and `citizen_category_provenance varchar(32) NOT NULL DEFAULT 'UNKNOWN_HISTORICAL'` to `report.reports`. Rather than blindly copying `category_code` across all rows (which would misattribute staff-corrected categories on already-validated reports as citizen selections), V6 recovers `citizen_category_code` **only** when authoritative evidence exists:
  1. `RECOVERED_FROM_OUTBOX` when a `report.created` row in `report.event_outbox` explicitly contains `data.citizenCategoryCode`.
  2. `RECOVERED_UNVALIDATED_ROW` (or `CITIZEN_UNSELECTED` if NULL) when the row has never undergone staff validation (`workflow_validation_revision = 0`, no `VALIDATION` row in `report.projection_events`, `severity IS NULL`, `priority IS NULL`, `status IN ('SUBMITTED', 'UNDER_ANALYSIS', 'AWAITING_VALIDATION')`).
  3. Previously validated or post-validation historical rows without outbox evidence keep `citizen_category_code = NULL` and `citizen_category_provenance = 'UNKNOWN_HISTORICAL'`.
  Foreign key ensures model-only `OTHER` can never be stored.
- **Immutable preservation (`Report.java`, `ReportProjection.java`):** `Report.citizenCategoryCode` and `Report.citizenCategoryProvenance` are marked `updatable = false` (`CITIZEN_SUBMITTED` or `CITIZEN_UNSELECTED` for new submissions). When `ReportValidated` arrives, `ReportProjection` updates only `category_code` (staff-validated category), never overwriting `citizen_category_code` or `citizen_category_provenance`.
- **Additive DTOs & Outbox (`CitizenReportResponses.java`, `CitizenReportService.java`, `ReportOutbox.java`):** Exposes optional `citizenCategoryCode` and `citizenCategoryProvenance` on `Summary` and `Detail` (`@JsonInclude(NON_NULL)`), and emits optional `citizenCategoryCode` on `ReportCreated.data` (fully backwards-compatible with `infrastructure/rabbitmq/schemas/v1/event.schema.json` `additionalProperties: true` and existing consumers).

## Affected files, contracts and migrations

- `backend/report-service/src/main/resources/db/migration/V6__citizen_category_preservation.sql` (additive nullable column + historical backfill; zero breaking changes)
- `backend/report-service/src/main/java/ma/civicsignal/reportservice/entity/Report.java`
- `backend/report-service/src/main/java/ma/civicsignal/reportservice/dto/CitizenReportResponses.java`
- `backend/report-service/src/main/java/ma/civicsignal/reportservice/service/CitizenReportService.java`
- `backend/report-service/src/main/java/ma/civicsignal/reportservice/messaging/ReportOutbox.java`
- `backend/report-service/src/test/java/ma/civicsignal/reportservice/CitizenCategoryPreservationTest.java`
- `backend/report-service/src/test/java/ma/civicsignal/reportservice/messaging/CitizenCategoryMigrationTest.java`
- `frontend/projects/portal/src/app/portal-reports-api.ts`
- `docs/handoffs/issue-023-report-citizen-category.md`

## Tests and CI

- Local Testcontainers Maven migration & schema checks: `mvnw.cmd test "-Dtest=CitizenCategoryMigrationTest,CitizenCategoryPreservationTest,ReportSchemaTest"` -> **PASS (4/4)** against real disposable PostGIS 17, explicitly verifying V5 -> V6 migration preserves `citizen_category_code = NULL` / `UNKNOWN_HISTORICAL` for previously validated staff-corrected reports, recovers authoritative outbox & unvalidated rows, and preserves `citizen_category_code` across subsequent `ReportProjection` validations.
- Full hosted CI (`Maven / report-service`, `Angular build and unit tests`, `FastAPI`, `contracts-and-broker`, `GitGuardian`): verified on PR #69.

## Security and privacy

- Active category FK constraint (`report.categories`) prevents inserting `OTHER` or inactive categories.
- No citizen PII added to public responses or event headers beyond existing contract fields.

## Blockers and integration

- Backwards-compatible rollout: can merge independently before or after PR #68 (AI service) and PR C (Workflow/Dashboard).

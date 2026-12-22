# Issue 023 / Hybrid AI (Part 2) — Immutable Citizen-Selected Category Preservation in Report Service

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/23 (citizen-selected category preservation for hybrid AI disagreement detection)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/compare/develop...feature/report-citizen-category-preservation
- Responsible developer / reviewer: Marouane (`@marouaneouazry`, Report & Portal owner) / Yazid (`@yazidixon`, reviewer)
- Branch and base develop SHA: `feature/report-citizen-category-preservation` from `origin/develop` (`a62b928`)
- Status and date (verify live): Ready for review — 2026-12-22

## Implementation and decisions

Preserves the citizen's selected municipal category immutably and separately from staff validation and AI prediction, maintaining full compatibility with historical reports:

- **Portal verification:** Confirmed `frontend/projects/portal/src/app/submission.ts` already fetches active `/categories` and lets citizens choose an active category when submitting reports; added optional `citizenCategoryCode?: string` on `ReportSummary` in `portal-reports-api.ts`.
- **Flyway V6 migration (`V6__citizen_category_preservation.sql`):** Adds nullable `citizen_category_code varchar(64) REFERENCES report.categories (code)` to `report.reports` and backfills `citizen_category_code = category_code` for existing historical reports. Foreign key ensures model-only `OTHER` can never be stored.
- **Immutable preservation (`Report.java`, `ReportProjection.java`):** `Report.citizenCategoryCode` is marked `updatable = false` and populated from the citizen's submitted active category. When `ReportValidated` arrives, `ReportProjection` updates only `category_code` (staff-validated category), never overwriting `citizen_category_code`.
- **Additive DTOs & Outbox (`CitizenReportResponses.java`, `CitizenReportService.java`, `ReportOutbox.java`):** Exposes optional `citizenCategoryCode` on `Summary` and `Detail` (`@JsonInclude(NON_NULL)`), and emits optional `citizenCategoryCode` on `ReportCreated.data` (fully backwards-compatible with `infrastructure/rabbitmq/schemas/v1/event.schema.json` `additionalProperties: true` and existing consumers).

## Affected files, contracts and migrations

- `backend/report-service/src/main/resources/db/migration/V6__citizen_category_preservation.sql` (additive nullable column + historical backfill; zero breaking changes)
- `backend/report-service/src/main/java/ma/civicsignal/reportservice/entity/Report.java`
- `backend/report-service/src/main/java/ma/civicsignal/reportservice/dto/CitizenReportResponses.java`
- `backend/report-service/src/main/java/ma/civicsignal/reportservice/service/CitizenReportService.java`
- `backend/report-service/src/main/java/ma/civicsignal/reportservice/messaging/ReportOutbox.java`
- `backend/report-service/src/test/java/ma/civicsignal/reportservice/CitizenCategoryPreservationTest.java`
- `frontend/projects/portal/src/app/portal-reports-api.ts`
- `docs/handoffs/issue-023-report-citizen-category.md`

## Tests and CI

- Local standalone Maven test: `mvnw.cmd -B -ntp test -Dtest=CitizenCategoryPreservationTest` -> PASS (2/2)
- Local Angular portal build/test: verified in hosted Angular CI (and local check if Node available).
- Full PostGIS + MinIO integration tests (`ReportSchemaTest`, `ReportApiTest`, `ReportPhotoStorageTest`) run in hosted GitHub Actions `Maven / report-service` job (Docker not started locally).

## Security and privacy

- Active category FK constraint (`report.categories`) prevents inserting `OTHER` or inactive categories.
- No citizen PII added to public responses or event headers beyond existing contract fields.

## Blockers and integration

- Backwards-compatible rollout: can merge independently before or after PR #68 (AI service) and PR C (Workflow/Dashboard).

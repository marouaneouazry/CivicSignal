# Issue 007 — Report schema and PostGIS indexes

- Issue [#7](https://github.com/marouaneouazry/CivicSignal/issues/7).
- PR [compare feature/report-schema](https://github.com/marouaneouazry/CivicSignal/compare/develop...feature/report-schema).
- Responsible developer Marouane (@marouaneouazry). Reviewer Yazid (@yazidixon).
- Branch `feature/report-schema` from develop `348601e2283def79b2f25122371d9bdee6b94c96`.
- December 15, 2026. The approved contract from PR #28 is in develop. PR #33 was merged into develop and Yazid's review had been requested. GitHub has no submitted review. Marouane acknowledged the process exception and authorized Issue #7.

## Implementation and decisions

Report's Flyway history lives in the `report` schema of `report_db`. V1 enables or verifies PostGIS in `public`, where the existing Compose bootstrap provisions it. V2 creates categories, reports, attachments and indexes. Hibernate validates the mapped schema on startup. This follows v2.1 D5–D7, EF04 and §4 and the approved [API contracts](../API-CONTRACTS.md).

Validated numeric coordinates generate a stored WGS84 `geography(Point,4326)` with longitude as X and latitude as Y. One GiST index supports meter-based radius search and a geometry expression GiST index supports exact, inclusive longitude/latitude bounds. Nearby queries have a bounded result size, deterministic ordering, a half-open time window and optional self-exclusion. Categories use their stable code as primary key and carry a unique UUID for the API DTO.

## Affected files, contracts and migrations

- `backend/report-service` Maven and datasource configuration, V1–V2 SQL, three JPA entities and repositories, the PostGIS integration test and the Report setup guide.
- `.github/workflows/java.yml` now requires the Report Surefire result and preserves the Auth test requirement.
- The schema uses a UUID owner reference without a cross-service foreign key. Category and attachment foreign keys stay in Report. Severity, priority and status are Report projections of Workflow state. Existing route authorization and approved REST/event contracts continue to apply.

## Tests and CI

- Local `mvnw.cmd -B -ntp -o clean verify` with the workspace Maven cache passed with one integration test and zero skips. The suite uses the pinned Compose PostgreSQL 17/PostGIS 3.7 image in a disposable container. It exercises initial Flyway migration with a dedicated non-superuser, Hibernate validation, migration checksums, data persistence after restart, health, database constraints, WGS84 coordinates, known radius and bounds results, and both spatial index plans.
- Actionlint passed. The CI report guard accepted real Report and Auth reports and rejected both a missing Report report and a synthetic skipped report.
- Hosted Java, Angular, FastAPI and security check evidence will be recorded after PR runs.

## Security and privacy

Report uses its dedicated datasource credentials and keeps Auth IDs opaque. Attachment records hold object keys and metadata. The schema caps image metadata to the three approved media types and 5 MiB. The suite uses synthetic reports and a temporary database password.

## Blockers and integration

- The database administrator must provision PostGIS in `public` if using a deployment outside Compose. See the [Report setup guide](../../backend/report-service/README.md).
- #8 owns MinIO, #9 owns submission and one-to-five photo validation, and #11 owns reliable event publication. Future endpoints must validate spatial parameters and apply ownership and assignment scope before returning or limiting results. Workflow remains authoritative for status. Provisioning the category catalog and applying Workflow projections belong to subsequent work.

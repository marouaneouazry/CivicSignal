# Issue 009 — Persistent citizen report API

- Issue [#9](https://github.com/marouaneouazry/CivicSignal/issues/9).
- PR [#37](https://github.com/marouaneouazry/CivicSignal/pull/37) is open against `develop` with Yazid's review requested.
- Responsible developer Marouane (@marouaneouazry). Reviewer Yazid (@yazidixon).
- Branch `feature/report-api` from develop `d8d6b7f9d57dafa15ea8def46b7b5297edf04db6`.
- December 15, 2026. Authorization, Report schema, private photo storage and event contracts are integrated through PRs #33–#36.

## Implementation and decisions

The citizen routes implement architecture v2.1 EF02–04, EF12 and CU-02–03 with the [approved API contracts](../API-CONTRACTS.md). Submission validates strict JSON metadata and a batch of one to five photos, derives ownership from the authenticated citizen JWT and returns a persisted detail with a Gateway-relative `Location`. Listing is owner-scoped with a status filter, page metadata and a stable ID tie-breaker. Detail is owner-scoped and issues fresh private attachment links. A different citizen and a missing report receive the same 404 shape. Staff detail is deferred until assignment and department scope can be checked.

Report and attachment rows share a transaction. When MinIO staging succeeds, confirmed transaction rollback discards the staged batch. Unknown commit outcomes retain objects for reconciliation against committed metadata. The Gateway checks both declared-size and unknown-length bodies against 26 MiB. Report imposes the same request limit plus 5 MiB for any file.

## Affected files, contracts and migrations

- `backend/report-service` controller, DTOs, validation and Problem Details, submission transaction, read queries, configuration, docs and disposable PostGIS/MinIO HTTP tests.
- `backend/api-gateway` submission size filter and a real Gateway HTTP test for known-size and chunked uploads.
- `.github/workflows/java.yml` requires the Report API, the existing Report schema and storage suites, and the Gateway HTTP report. Existing Auth assertions are preserved.
- Existing Flyway migrations, spatial indexes, authorization config, RabbitMQ schemas and topology are outside this change.

## Tests and CI

- Local Windows `mvnw.cmd -B -ntp -o clean verify` with the workspace Maven cache passed in Report and Gateway. Report ran eight tests with no skips, including three HTTP cases with signed JWTs, disposable PostGIS and MinIO, and dedicated service credentials. The API suite exercises photo retrieval, application restart, persisted status filtering, scope denial, invalid input and a forced database rollback after upload with MinIO cleanup.
- The Gateway HTTP test passed with zero skips. It covers 413 Problem Details for declared and chunked oversized bodies, forwarding under the limit, and existing JWT and CORS behavior.
- Actionlint passed. The CI guard accepted the local Gateway, Auth and Report reports and rejected missing and skipped Report API reports.
- All ten hosted checks passed on implementation commit `a4ada27`. The [Report job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49603703867/job/152753684418) verified eight tests across three suites with zero skips. The [Gateway job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49603703867/job/152753684903) verified its single mandatory HTTP test. [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49603703867), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49603703997), [FastAPI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49603703800), [RabbitMQ](https://github.com/marouaneouazry/CivicSignal/actions/runs/49603703786) and GitGuardian passed. The [PR checks](https://github.com/marouaneouazry/CivicSignal/pull/37/checks) track the current head.

## Security and privacy

Owner lookup derives from the verified subject and never trusts uploaded identifiers or identity headers. Responses containing signed photo links use no-store. Citizen DTOs omit object keys, internal Workflow data and staff identifiers. A [reconciliation procedure](../../backend/report-service/README.md#reconciling-staged-objects) covers storage outages and unknown database outcomes.

## Blockers and integration

- Enable private Report MinIO storage as documented in the [setup guide](../../backend/report-service/README.md#private-photo-storage). The category is optional and a supplied code must be active.
- Tracking reads the stored status value. `statusHistory` is empty until Workflow supplies a projection. Staff detail needs authoritative resource scopes. Frontend integration remains separate.
- The [Issue #11 coordination note](https://github.com/marouaneouazry/CivicSignal/issues/11#issuecomment-7743920541) records the durable `ReportCreated` handoff with Yazid. Its outbox write belongs in the Report transaction beside successful persistence. Use the same committed report ID, owner ID, coordinates, description, creation timestamp and attachment object keys, excluding signed links.

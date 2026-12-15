# Issue 016 — Staff report detail and private photos

- Issue [#16](https://github.com/marouaneouazry/CivicSignal/issues/16).
- PR [compare feature/staff-report-detail](https://github.com/marouaneouazry/CivicSignal/compare/develop...feature/staff-report-detail).
- Responsible developer Marouane. Reviewer Yazid (@yazidixon).
- Branch `feature/staff-report-detail` from `8f16104de14019ec187daaa300cddad636acfea8`. PR #42 and the Issue #9, #15, and #16 dependencies are on develop.

## Implementation and decisions

Report uses the existing Workflow case-by-report lookup for every staff detail request. It delegates with the already verified staff JWT over a configured direct Workflow origin. Workflow independently checks the current Auth role and department and its assignment records according to the [approved contracts](../API-CONTRACTS.md) and v2.1 §3.5 and CU-04. This reuses the dashboard and Workflow scope behavior from PRs #40 and #41. Report never authorizes from its local projection.

Report verifies that a successful response identifies the requested report before reading its detail and signing photos. Workflow denial maps to 403, a missing case maps to 404, and an unavailable or invalid authorization response maps to 503. Owners continue through the existing citizen ownership path, including accounts with both citizen and staff roles when reading their own report.

## Affected files, contracts and migrations

Report detail service, Workflow client, storage signing, Problem Details codes, README, and Report HTTP integration tests. The existing Workflow HTTP test has additional live revocation and department-change assertions. The public detail DTO, routes, migrations, and event contracts are preserved. This branch requires the existing Workflow/Auth directory configuration from PR #40.

## Tests and CI

Local `mvnw.cmd -B -ntp -o verify` passed with 10 Report tests and five Workflow tests, zero skips. Report exercises real PostGIS and MinIO via HTTP with signed staff and citizen JWTs and a controlled Workflow HTTP peer. The Workflow suite exercises the real lookup and database with synthetic Auth directory responses. Starting Docker Desktop resolved the initial unavailable-engine error. The staged audit found no exposed secrets and verified both original PDF hashes. Hosted results follow PR creation.

## Security and privacy

The Workflow client uses the configured origin, refuses redirects and requires HTTPS outside loopback. No access decisions are cached. A successful lookup permits the current request to sign one-minute GET links for objects under that report's prefix. Citizen links retain their five-minute TTL. Previously issued links remain usable until expiry even if authorization changes afterward.

## Blockers and integration

Set `REPORT_WORKFLOW_URL` to the trusted direct Workflow origin. The local default is `http://127.0.0.1:8083`. Staff detail requires an authoritative Workflow case and a working Auth directory. The tests exercise both sides of the service boundary separately. See the [Report setup guide](../../backend/report-service/README.md#staff-report-detail).

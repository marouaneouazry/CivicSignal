# Report category administration

- Related to the [API contract issue](https://github.com/marouaneouazry/CivicSignal/issues/2) and [municipal administration coordination](https://github.com/marouaneouazry/CivicSignal/issues/15#issuecomment-7810743720).
- Branch `codex/feature/report-category-administration` starts at `ca5ac15` on `origin/develop`. Marouane owns Report and Gateway. Yazid reviews the contract for dashboard and Workflow consumers.
- Marouane approved the category codes and labels, explicit opt-in import, immutable codes and administrator mutations on December 17, 2026.

## Implementation

Gateway routes the active catalog as before. Report exposes an administrator-only paged catalog, creation, editing, activation, deactivation and starter import. Each administration call requires a signed admin token and a live Auth identity with the same subject, enabled state and admin role. The configured `REPORT_AUTH_URL` accepts HTTPS or loopback HTTP. Auth denials and failed Auth verification stop the operation and return 403 or 503. Report does not cache the authorization result.

Codes and UUIDs remain stable for historical reports, events and Workflow rule keys. Retiring a category removes it from new selection and keeps its prior references. Report V5 adds an audit table with the actor, operation, previous values, new values and time. A concurrent duplicate is rejected using PostgreSQL uniqueness. Updates serialize on the category row, and an identical update adds no audit entry. The approved starter import inserts missing codes only, is safe to repeat, and preserves existing labels and inactive categories.

## Verification and rollout

- Local `mvnw.cmd -B -ntp -o test` passed all 13 Report tests and the Gateway authorization test with zero skips. Report used disposable PostGIS, RabbitMQ and MinIO and a loopback Auth response fixture. It verified live access checks, error codes, history retention, the audit record, concurrent import and migrations. A targeted Report rerun passed after adding the pagination overflow guard. Hosted tests and packaging follow the existing [PR check matrix](https://github.com/marouaneouazry/CivicSignal/compare/develop...codex/feature/report-category-administration?expand=1).
- Review [API-CONTRACTS.md](../API-CONTRACTS.md) and the [Report operations guide](../../backend/report-service/README.md). Deploy Report V5 and configure the direct Auth origin before exposing the new Gateway routes. The starter catalog requires an explicit authorized call.
- The administration dashboard can consume these endpoints in its owner-reviewed UI slice. Auth staff onboarding and the cross-service assignment guard are a separate preparation task.
- No persistent catalog import, schema migration, broker operation or projection activation was performed.

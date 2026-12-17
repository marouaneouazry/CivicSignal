# Issue 15 — Workflow department and staff eligibility

- [Issue #15](https://github.com/marouaneouazry/CivicSignal/issues/15) and [temporary ownership record](https://github.com/marouaneouazry/CivicSignal/issues/15#issuecomment-7811862898)
- Implementation temporarily handled for Marouane while Yazid is unavailable. Yazid retains Workflow ownership and remains the requested reviewer.
- Branch `codex/feature/workflow-staff-eligibility`, stacked on [PR #57](https://github.com/marouaneouazry/CivicSignal/pull/57) at `0a824a4`. Develop baseline `ca5ac15`.
- [Dependent branch review](https://github.com/marouaneouazry/CivicSignal/compare/develop...codex/feature/workflow-staff-eligibility) and [hosted CI](https://github.com/marouaneouazry/CivicSignal/actions?query=branch%3Acodex%2Ffeature%2Fworkflow-staff-eligibility).

## Behavior and ownership

Workflow owns department metadata, active state, audit entries, assignments and eligibility reservations. Auth owns staff membership, role, enabled state and sessions. Department updates and assignment use the same transaction-scoped Workflow PostgreSQL advisory lock as reservations. The lock is taken before directory reads or case row locks. Current assignments on ASSIGNED or IN_PROGRESS cases block routine deactivation and staff eligibility changes. Resolved cases and historical assignment rows are preserved. No status transition, routing key or payload changes.

On the browser API a live ADMIN can edit departments. A live ADMIN or scoped MANAGER can page eligible agents in an active department. The list exposes the staff UUID and display names. Workflow supplies currently reserved IDs to the workload-only Auth directory query so pagination and totals exclude them. Auth checks enabled state, exact AGENT role and membership. Workflow repeats the eligibility check on assignment. See [public DTOs and error codes](../API-CONTRACTS.md).

## Internal contract and recovery

Auth generates an operation UUID and stores the full eligibility change and PENDING outcome in Auth V4 before calling Workflow. The verified Auth workload sends `PUT /internal/auth/eligibility/{id}` with `{staffId,current,requested}`, where each eligibility object contains `role,enabled,departmentId`. Workflow V6 records the reservation and returns `{state:"RESERVED"}`. The destination must be active when membership is added or changed, or when the resulting staff account is enabled. Workflow excludes concurrent reservations for the same staff member and blocks deactivation of a department covered by a reservation.

Auth rechecks the live administrator and expected target state under row locks, applies the change and revokes refresh sessions with the audit and COMMITTED outcome in one transaction. It sends `PUT /internal/auth/eligibility/{id}/outcome` with `{change,outcome}`, where outcome is COMMITTED or ABORTED. `GET /internal/auth/eligibility/{id}` inspects Workflow's durable state. Attempts using the same ID and identical content are idempotent. A different payload or contradictory final outcome returns 409. A final ABORTED message that arrives before a delayed reserve leaves a tombstone. This prevents the delayed request from opening a reservation.

Workflow releases a reservation only on a final outcome from Auth. A reservation has no expiry. Auth marks PENDING records older than 60 seconds as ABORTED while checking state under PostgreSQL row locks. A late write must still find PENDING before it can change eligibility. Committed and aborted outcomes remain durable until Workflow acknowledges them. The web process retries undispatched outcomes in batches and backs off failed deliveries for 30 seconds. Persistent failures require restoring connectivity or the workload credentials and checking the original operation ID in both services. Leave the reservation in place while the outcome is uncertain. Do not synthesize a final record or manually clear a reservation.

## Merge and deployment order

1. Review and merge PR #57 first. Then merge current `develop` into this feature branch, resolve any shared-file conflicts and rerun hosted CI against the resulting head before reviewing this PR for merge. Both merges are human decisions.
2. On an approved deployment, apply Auth V4 and Workflow V6 through their owning services. Stop or drain older Workflow writers before enabling eligibility calls so all assignment paths share the lock. Bring up the new Workflow version before configuring Auth to call it. Keep Auth's workload key unset until the new Workflow verifier is available.
3. Use a separate RSA keypair with at least 2048 bits and matching nonempty `kid`. Mount the private JWK with restricted permissions only on Auth under `AUTH_ELIGIBILITY_PRIVATE_JWK_FILE`. Mount the public JWK only on Workflow under `AUTH_ELIGIBILITY_PUBLIC_JWK_FILE` and set `WORKFLOW_ELIGIBILITY_ENABLED=true`. Set `AUTH_WORKFLOW_URL` to the direct, trusted Workflow base. In shared deployments use TLS. The Auth workload JWT has a distinct issuer, subject, audience and scope, RS256, and a maximum 60-second lifetime. Keep the existing Workflow-to-Auth directory keypair configured separately.
4. Before rolling back, stop new lifecycle changes and keep both versions running with valid keys until pending outcomes are acknowledged and Workflow reservations are clear. Keep the operation records, tombstones and audit history. Treat an unresolved reservation as a rollback blocker for any Workflow binary that lacks the guard.

The shared lock serializes municipal assignment and lifecycle writes across Workflow instances on the same database. A slow Auth directory call may delay those operations. No dashboard picker UI or production rollout is part of this PR. Report projection remains disabled and persistent business data is outside verification.

## Verification

- Auth `mvnw.cmd -B -ntp -o test` passed 9 tests with zero skips. Disposable PostgreSQL and an isolated HTTP Workflow fixture verified authorization, active-department conflict, eligibility updates, refresh revocation, ambiguous reserve and completion responses, and retries of both durable outcomes.
- Workflow `mvnw.cmd -B -ntp -o test` passed 8 tests with zero skips. Disposable PostgreSQL and RabbitMQ covered migration, existing event delivery, live staff scope, department audit, assignment protection and authenticated reservation idempotency. The staff directory used a loopback HTTP fixture.
- Gateway `mvnw.cmd -B -ntp -o test` passed 1 test with zero skips, including public route authorization and denial of the internal path. Hosted Java CI requires both the Auth eligibility and directory PostgreSQL suites. No persistent broker or database was a test target.

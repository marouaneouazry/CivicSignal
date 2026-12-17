# Issue 15 — Workflow department and staff eligibility

- [Issue #15](https://github.com/marouaneouazry/CivicSignal/issues/15) and [temporary ownership record](https://github.com/marouaneouazry/CivicSignal/issues/15#issuecomment-7811862898)
- Implementation temporarily handled for Marouane while Yazid is unavailable. Yazid retains Workflow ownership and remains the requested reviewer.
- Branch `codex/feature/workflow-staff-eligibility` now includes `develop` at `b89137c`, including squash merges [#56](https://github.com/marouaneouazry/CivicSignal/pull/56) and [#57](https://github.com/marouaneouazry/CivicSignal/pull/57).
- [Draft PR #58](https://github.com/marouaneouazry/CivicSignal/pull/58) and [hosted CI](https://github.com/marouaneouazry/CivicSignal/pull/58/checks).

## Behavior and ownership

Workflow owns department metadata, active state, audit entries, assignments and eligibility reservations. Auth owns staff membership, role, enabled state and sessions. Department updates, assignment, manual review, validation, intervention status changes and comment creation use the same transaction-scoped Workflow PostgreSQL advisory lock as reservations. Staff case writes take the advisory lock, authorize against the live directory, check the actor’s reservation, then take the case row lock. A reserved, otherwise authorized actor receives 409 `ELIGIBILITY_CHANGE_PENDING`. Broker lifecycle handlers take case locks without acquiring the eligibility lock. Current assignments on ASSIGNED or IN_PROGRESS cases block routine deactivation and staff eligibility changes. Resolved cases and historical assignment rows are preserved. No status transition, routing key or payload changes.

On the browser API a live ADMIN can edit departments. A live ADMIN or scoped MANAGER can page eligible agents in an active department. The list exposes the staff UUID and display names. Workflow supplies currently reserved IDs to the workload-only Auth directory query so pagination and totals exclude them. Auth checks enabled state, exact AGENT role and membership. Workflow repeats the eligibility check on assignment. See [public DTOs and error codes](../API-CONTRACTS.md).

## Internal contract and recovery

Auth generates an operation UUID and stores the full eligibility change and PENDING outcome in Auth V4 before calling Workflow. The verified Auth workload sends `PUT /internal/auth/eligibility/{id}` with `{staffId,current,requested}`, where each eligibility object contains `role,enabled,departmentId`. Workflow V6 records the reservation and returns `{state:"RESERVED"}`. The destination must be active when membership is added or changed, or when the resulting staff account is enabled. Workflow excludes concurrent reservations for the same staff member and blocks deactivation of a department covered by a reservation.

Auth rechecks the live administrator and expected target state under row locks, applies the change and revokes refresh sessions with the audit and COMMITTED outcome in one transaction. It sends `PUT /internal/auth/eligibility/{id}/outcome` with `{change,outcome}`, where outcome is COMMITTED or ABORTED. `GET /internal/auth/eligibility/{id}` inspects Workflow's durable state. Attempts using the same ID and identical content are idempotent. A different payload or contradictory final outcome returns 409. A final ABORTED message that arrives before a delayed reserve leaves a tombstone. This prevents the delayed request from opening a reservation.

Auth V5 enforces one PENDING operation per staff account. Staff mutations lock the live administrator first and the target staff account second. The apply transaction then locks the operation row. Concurrent profile, role, department, activation or explicit session writes receive 409 `ELIGIBILITY_CONFLICT` while the account's operation is PENDING. Auth holds no account locks during HTTP requests. Recovery locks only operation rows, and the apply transaction checks both the actor and the operation after Workflow replies.

Workflow releases a reservation only on a final outcome from Auth. A reservation has no expiry. Auth marks PENDING records older than 60 seconds as ABORTED while checking state under PostgreSQL row locks. A late write must still find PENDING before it can change eligibility. Committed and aborted outcomes remain durable until Workflow acknowledges them. The web process retries undispatched outcomes in batches and backs off failed deliveries for 30 seconds. Persistent failures require restoring connectivity or the workload credentials and checking the original operation ID in both services. Leave the reservation in place while the outcome is uncertain. Do not synthesize a final record or manually clear a reservation.

## Merge and deployment order

1. PRs #56 and #57 are integrated. PR #58 is the next dependency for [dashboard PR #59](https://github.com/marouaneouazry/CivicSignal/pull/59). After #58 merges, synchronize #59 and rerun its disposable browser rehearsal.
2. On an approved deployment, apply Auth V4–V5 and Workflow V6 through their owning services. Stop or drain older Workflow writers before enabling eligibility calls so all assignment paths share the lock. Bring up the new Workflow version before configuring Auth to call it. Keep Auth's workload key unset until the new Workflow verifier is available.
3. Use a separate RSA keypair with at least 2048 bits and matching nonempty `kid`. Mount the private JWK with restricted permissions only on Auth under `AUTH_ELIGIBILITY_PRIVATE_JWK_FILE`. Mount the public JWK only on Workflow under `AUTH_ELIGIBILITY_PUBLIC_JWK_FILE` and set `WORKFLOW_ELIGIBILITY_ENABLED=true`. `AUTH_WORKFLOW_URL` must be an HTTPS origin except for local HTTP at `localhost`, `127.0.0.1` or `[::1]`. Auth pins HTTP `localhost` to IPv4 loopback and sends workload requests directly without following redirects. The Auth workload JWT has a distinct issuer, subject, audience and scope, RS256, and a maximum 60-second lifetime. Keep the existing Workflow-to-Auth directory keypair configured separately.
4. Before rolling back, stop new lifecycle changes and keep both versions running with valid keys until pending outcomes are acknowledged and Workflow reservations are clear. Keep the operation records, tombstones and audit history. Treat an unresolved reservation as a rollback blocker for any Workflow binary that lacks the guard.

The shared lock serializes municipal assignment and lifecycle writes across Workflow instances on the same database. A slow Auth directory call may delay those operations. No dashboard picker UI or production rollout is part of this PR. Report projection remains disabled and persistent business data is outside verification.

## Verification

- Auth `mvnw.cmd -B -ntp -o test` passed 9 tests with zero skips. Disposable PostgreSQL and an isolated HTTP Workflow fixture verified authorization, active-department conflict, eligibility updates, refresh revocation, ambiguous reserve and completion responses, and retries of both durable outcomes.
- Workflow `mvnw.cmd -B -ntp -o test` passed 8 tests with zero skips. Disposable PostgreSQL and RabbitMQ covered migration, existing event delivery, live staff scope, department audit, assignment protection and authenticated reservation idempotency. The staff directory used a loopback HTTP fixture.
- Gateway `mvnw.cmd -B -ntp -o test` passed 1 test with zero skips, including public route authorization and denial of the internal path. Hosted Java CI requires both the Auth eligibility and directory PostgreSQL suites. No persistent broker or database was a test target.

### Review follow-up on merged develop

- Auth `mvnw.cmd -B -ntp -o test` passed 10 tests with zero skips on disposable PostgreSQL. Regression coverage rejects invalid origins and non-loopback HTTP, accepts configured HTTPS and loopback origins, fails closed on redirects, blocks competing writes during a paused reservation, and aborts when the initiating ADMIN loses access before apply.
- Workflow `mvnw.cmd -B -ntp -o test` passed 8 tests with zero skips using disposable PostgreSQL and RabbitMQ. Gateway passed its integration test with zero skips and retained all category, invitation and Workflow route checks. The Report category tests match the merged develop versions.

### Workflow staff mutation follow-up

- The disposable Workflow regression pauses a manager’s live directory lookup during comment creation and observes the same manager’s reservation waiting in PostgreSQL. The authorized comment commits before the reservation. While reservations are active, manual review, validation, intervention status changes and comment creation return 409 for the reserved actor without writing case data. After the manager is disabled and the reservation completes, the previous token receives 403.
- `mvnw.cmd -B -ntp -o test` passed 8 Workflow tests and 1 Gateway test with zero skips. Workflow used disposable PostgreSQL and RabbitMQ. Gateway used a loopback upstream. See the [PR head checks](https://github.com/marouaneouazry/CivicSignal/pull/58/checks).

# Issue 015 — Workflow review, prioritization and assignment

- Issue: https://github.com/marouaneouazry/CivicSignal/issues/15
- PR: https://github.com/marouaneouazry/CivicSignal/pull/40
- Yazid / reviewer Marouane
- Branch `feature/workflow-review`, base develop `83ce6066794bf0a125b5a74e82cbb5634dcf9c26`
- 2026-12-15: implemented, pending review; dependencies #14, #6, #11 merged.

## Implementation and decisions

V2.1 EF08–11, CU-04/06/07, §6.3 and the approved API contract control. Adds authenticated Workflow pending review, case lookup, validation, assignment/reassignment, assigned-agent status, comments, departments and priority rules endpoints. Explicit wire decision values APPROVE/CORRECT/REJECT; correction records changed values and invalidates prior approval; approval requires active category/severity (saved/AI suggestion allowed), computes priority from configured category/severity rule or severity default; override and rejection require reason. Audit decision and override reason. Repeated identical approval/assignment does not publish duplicate events. Assignment history retains old rows; case row locking serializes updates, current assignment index prevents double-current rows. Assigned agent alone advances IN_PROGRESS→RESOLVED with current role/department verified. ReportValidated/Assigned and existing status events are committed in outbox with revision and state; same revision may apply to separate projections.

Auth lacks a target lookup and JWT has no department claim; Report lacks active category GET handler. [Coordination note](https://github.com/marouaneouazry/CivicSignal/issues/15#issuecomment-7744901940) sent to Marouane before scoped changes. Proposed internal Auth read-only directory uses dedicated short-lived signed workload token (separate key/issuer/audience/scope), no browser Gateway route. Report implements already-approved GET /categories. The Workflow directory client verifies actual enabled staff and department on every request, calls Report with verified user JWT, and fails closed if dependency unavailable. Manager with active department reviews unassigned cases and assigns/reassigns within own department; admin cross-department; agents only own current assignment. Proposed interpretations and integration config are for owner review, not changes to approved public contracts.

## Affected files, contracts and migrations

- Workflow V3 review/assignment migration (departments, assignments, priority_rules, review_history, comments), controller/DTO/service/directory/PriorityPolicy/Problem Details and request deserialization configuration; existing lifecycle called in same transaction, no V1/V2 migration changes. Workflow README and signed HTTP tests.
- Auth Account department getter, independent conditional internal directory security chain/controller/config, dedicated directory integration test; no login/refresh/Gateway changes.
- Report active category controller and existing HTTP integration suite; no submission/outbox/storage changes.
- Existing event schema, topology, CI and shared PROGRESS.md unchanged. Duplicate, statistics, Dashboard, Notification, Report projection and model integration remain separate.

## Tests and CI

Local workspace is not a Git checkout, Docker daemon unavailable; inspected remote tree/refs. Fresh offline Maven validate of the prior module checkout fails resolving uncached Spring Boot 4.1.2 parent; hosted Maven verifies actual compile and real PostgreSQL. [Initial Java CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49612336939) passed Workflow (5 tests) and Report (9 tests) with 0 failures/skips; Auth's new security-chain bean initially collided with its configuration class name, while existing Auth tests passed. Renamed the bean in `9db515a`. [Corrected Auth job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49612781446/job/152786376107) passed all 5 Auth tests, zero failures/errors/skips, including real signed workload directory HTTP test. [Corrected Java CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49612781446), [RabbitMQ CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49612781187), [Angular CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49612781133) and [Python CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49612781308) track current results. Marouane review requested on PR #40. Tests cover real Auth HTTP workload signature, scope, audience, TTL and disabled account; real Report HTTP catalog; Workflow PostgreSQL + signed staff JWTs and synthetic directory/catalog HTTP services (validating workload signature), priority/rules, correction, override, rejection, validation-before-assignment, role/department, repeat assignment/approval, reassignment and old agent denied, simultaneous start (one success/one conflict), status audit and event outbox. Existing #11 tests cover actual RabbitMQ dispatch. No claims of full cross-service smoke run.

## Security and privacy

Actors derived from verified JWT plus live Auth enabled/role/department from independently verified service lookup. No identity headers, cross-database reads, default production staff, keys or credentials. Dedicated keys configured outside Git; TLS and controlled key rotation/provisioning required in deployment. Error responses have stable Problem Details codes. Staff notes separate from citizen-visible status comments. Directory unavailable does not grant access.

## Blockers/integration

Auth staff creation and department membership administration are not implemented in this ticket; coordinate operator provisioning/admin endpoints with Marouane. Report category catalog exists; active category data must be provisioned by Report owner. Configure dedicated workload keypair and direct Auth/Report URLs as described in [Workflow README](../../backend/workflow-service/README.md). Existing legacy cases with no assignment record require reconciliation; no data invented/backfilled. Report projections, dashboard and notification consumer are follow-up integrations. Review request must approve additive internal route and manager department policy.

# Issue 014 — Workflow migrations and state machine

- Issue: https://github.com/marouaneouazry/CivicSignal/issues/14
- PR: https://github.com/marouaneouazry/CivicSignal/pull/38
- Responsible developer: Yazid; reviewer: Marouane
- Branch: `feature/workflow-state`; base develop: `d8d6b7f9d57dafa15ea8def46b7b5297edf04db6`
- Status: implemented, CI passed; pending review (2026-12-15).

## Implementation and decisions

Architecture v2.1 §4 and §6.2–6.3 and approved API contracts govern. Workflow owns lifecycle state; `WorkflowStateMachine` models t1/t2/t3/t4/t5/t6/t8/t9, including failed/timeout analysis, mandatory prior validation, reason for rejection, manager/admin correction/reassignment, and only the currently assigned agent starting/resolving. Terminal states cannot transition. `WorkflowLifecycle` provides internal commands, not a REST endpoint or listener. Illegal transitions produce HTTP 409 with code `ILLEGAL_WORKFLOW_TRANSITION`; missing case is 404. Validation records staff ID/time before assignment without changing status; correction/rejection invalidates approval. Assignment currently stores a minimal current-agent reference, not the future full department/assignment model.

An incoming ReportCreated creates a SUBMITTED case and transitions it to UNDER_ANALYSIS in one transaction; AI completion/failure transitions to AWAITING_VALIDATION. The event-ID claim, state update and history append commit atomically; a repeated logical event returns REPLAYED without further changes. A row-level lock serializes modifications; distinct event IDs that imply an illegal transition are rejected and their claims roll back. A timeout is a separate trusted system command. History uses a per-case monotonic workflow revision instead of relying on timestamp uniqueness.

## Affected files, contracts and migrations

- `backend/workflow-service/pom.xml`, `src/main/resources/application.yml`: Flyway/PostgreSQL and test dependencies, workflow schema.
- `src/main/resources/db/migration/V1__workflow_cases.sql`: workflow_cases, status_history and processed_events, unique report ID, consumer/event ID PK, local FK, status/priority indexes, actor and state constraints. Existing workflow_db is owned by the Workflow service; no cross-service foreign keys. Flyway creates the service-local schema and will validate version/checksum on restart.
- `src/main/java/ma/civicsignal/workflowservice/service/WorkflowStateMachine.java` and `WorkflowLifecycle.java`: internal rules and transactional JDBC persistence (explicit row locking).
- `src/test/java/ma/civicsignal/workflowservice/service/WorkflowStateMachineTest.java`, `WorkflowSchemaTest.java`: rule matrix and PostgreSQL integration.
- No REST, event wire schema, Report, Auth, deployment or shared CI changes. No edits to PROGRESS.md.

## Tests and CI

- Local Java 21 `javac` and standalone lifecycle smoke: passed (creation, failure/manual review, rejection of assignment without approval, assigned agent start/resolve).
- Attempted local offline Maven `mvn -o -B -ntp -Dtest=WorkflowStateMachineTest test`: unable to resolve uncached Spring Boot 4.1.2 parent, not a test failure. Docker daemon unavailable locally. GitHub API delivery replaces local Git checkout; remote branch/tree inspected.
- Maven tests: exhaustive state/trigger/actor/validation/assigned-agent matrix (1,400 combinations) plus guard cases. Real PostgreSQL Testcontainers (not disabled without Docker) verifies provision/migration, concurrent replay, rollback after missing case/illegal event, ordered and attributable history, assignment scope, failure/timeout, constraints, migration checksum and persistent replay after restart. Existing Java CI invokes Maven verify. [Java CI run 49604771744](https://github.com/marouaneouazry/CivicSignal/actions/runs/49604771744) at code commit `5d3c107`: all six service jobs passed. [Workflow job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49604771744/job/152757548315) confirmed Flyway V1 applied, 1 PostgreSQL integration test and 2 unit tests (3 total, zero failures/errors/skips), BUILD SUCCESS. Marouane review requested on PR #38.

## Security and privacy

Actor role/UUID and assigned-agent checks are service-internal invariants; future REST adapters must derive actors from trusted JWT and enforce resource/department scope, not accept caller-supplied roles. SYSTEM has no user UUID. No secrets or real user data; test identities are synthetic random UUIDs. Database tables use service-owned credentials, with no cross-service data access. Future public error mapping must preserve the approved problem details format.

## Blockers and integration

Dependencies #2 and #10 merged; PR #37 (#9) is in parallel. #11 will connect real consumer/durable outbox, publisher confirms, ack and retry/DLQ rules. This issue does not publish outgoing events; when integrating #11, persist outgoing event(s) in the same transaction and use workflowRevision for projections; the runtime must not acknowledge before commit. Do not interpret REPLAYED as a new state change. #15 owns full review payload, priority computation, department and assignment persistence and public Workflow APIs. Integrate those mutations in the same transaction as lifecycle calls and preserve the single authoritative assigned-agent reference; validation alone is not a status transition. No AI payload is persisted here. Timeout scheduling is future runtime work.

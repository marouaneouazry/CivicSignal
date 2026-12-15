# Issue 011 — Reliable RabbitMQ event delivery

- Issue: https://github.com/marouaneouazry/CivicSignal/issues/11
- PR: https://github.com/marouaneouazry/CivicSignal/pull/39
- Developer Yazid; reviewer Marouane
- Branch `feature/event-delivery`; develop base `5e94f2653017da0ce34fe41622912058706d2064`
- 2026-12-15: implementation tested, pending review; dependencies #9, #10 and #14 merged.

## Implementation and decisions

Coordinated Report submission hook with Marouane in #11; no changes to public REST contracts. Report V3 transactional outbox stores event IDs, report IDs and immutable JSON after attachment persistence before transaction commit. Broker-confirmed mandatory/persistent publication marks rows sent only after confirmation; a crash in this window can cause a duplicate with the same ID/body. Pending rows survive broker/connection failure and restart; the publisher uses FOR UPDATE SKIP LOCKED. Workflow V2 creates a durable attempt ledger, AI result inbox and status event outbox. A database advisory lock serializes polling across Workflow replicas; each claim is committed before invoking the transactional lifecycle. A committed effect is deduplicated via processed_events; ambiguous claimed attempts count toward the maximum of three, not additional invocations. Transient failures use confirmed retry.2 and retry.3 handoffs with 5s/10s TTL. Permanent invalid data/conflict and exhausted attempts go to the consumer's DLQ. No business requeue loop; closing an unacknowledged channel on transport failure allows recovery. Payload hash detects reuse of an ID with different bytes. State/history, processed ID, preserved AI outcome and status event outbox commit together. Actual status changes only (not correction/reassignment self transitions) publish ReportStatusChanged with monotonic revision and correlation/causation IDs. The current adapter validates the three Workflow v1 subscribed event types; AI results are preserved, not mapped into model decisions.

## Affected files, contracts and migrations

- Report Service: CitizenReportService, V3 event_outbox, messaging broker/dispatcher/pump and configuration/dependency; ReportApiTest and ReportSchemaTest.
- Workflow Service: V2 event delivery, WorkflowLifecycle, messaging broker/validator/consumer/effect/outbox dispatcher/pump and config/dependencies; WorkflowDeliveryTest.
- infrastructure/rabbitmq topology/provisioner, broker tests and README. Queue names, exchange names, routing keys and TTLs unchanged; upgrade classic to quorum with at-least-once dead-lettering and reject-publish overflow as documented in #11 coordination note. Existing queues need planned migration with draining, never automated deletion.
- Existing API/event schema and fixtures unchanged. Independent services have small broker adapters; no cross-database access. No PROGRESS.md modifications.

## Tests and CI

- Local Python AST parse and Maven XML parse passed; current workspace is not a Git checkout and Docker daemon is unavailable. Prior offline Maven lacked the Spring Boot parent; real Java/broker tests are delegated to hosted CI. Remote refs/tree and diff reviewed. Initial [Java CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49608333361) passed all six jobs, 8 Report and 4 Workflow tests, no skips. Initial [RabbitMQ CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49608333396) failed only the newly added missing-return-binding recovery test: RabbitMQ v4.2.9 broker's default internal publisher-confirm timeout is 180000 ms (upstream `deps/rabbit/Makefile`), exceeding the original test's 60 s wait. Test now allows 210 s by default and CI uses a test-only 1 s internal recovery timeout; [Corrected RabbitMQ CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49608964902) passed all 5 schema and 5 broker tests, including temporary absent binding recovery; same code as the successful Java run, only test/CI/docs changed. Java rerun at f13883c pending at time of handoff update. Marouane's review requested on #39.
- Real Report integration extends the successful HTTP/MinIO case with outbox payload, broker down/recovery, mandatory return, restart and confirmed publish; verifies no outbox row after failed attachment submission.
- Real Workflow PostgreSQL/RabbitMQ tests cover duplicate ReportCreated, out-of-order AI failure then retry success, projected event, both tiers and max attempts, simulated crash after claim, malformed message routing.
- RabbitMQ CI checks topology, routing, retries, DLQ and temporary return-binding outage. Non-skippable tests; verify logs/CI before claiming success.

## Security and privacy

Event payload contains private object keys, no signed links, images or credentials. Workload identity and least-privilege broker permissions/TLS must be provisioned for deployment; runtime logs omit event bodies. No real user data used. Controlled redrive/retention and privacy policy for outbox, AI inbox and DLQ are future operational work. The application does not guarantee exactly-once delivery or durable storage against destruction of the broker/DB.

## Blockers and integration

#15 will implement full review and assignment, #18 notification consumer, #23 AI worker/result mapping; Report projection runtime still pending and queued projection events remain durable. No historical report backfill or environment secret modifications. Runtime defaults off until provisioned and RABBITMQ_ENABLED=true. The old classic queues cannot be re-declared in place; coordinate migration with Marouane. One-node local RabbitMQ remains a single failure domain. Publisher mandatory confirmation proves routing to at least one queue, not that every expected binding exists: provision and verify the complete topology before enabling publishing. Monitor backlog and retain/reconcile historical reports.

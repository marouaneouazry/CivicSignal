# RabbitMQ event contracts, topology and reliable delivery (#10, #11)

This directory implements the existing [approved API contracts](../../docs/API-CONTRACTS.md) and v2.1 §3.4 / D4, with runtime adapters in Report and Workflow. `events.json` maps the seven event types to exact routing keys, producers and consumer owners. `schemas/v1/event.schema.json` is JSON Schema Draft 2020-12 (envelope plus seven payloads); `fixtures/` contains one synthetic message per event. Consumers validate with format checks enabled, match eventType and producer to the routing key, reject unsupported schema versions, and tolerate optional additions. Do not publish real user data in fixtures.

## Wire contract refinements for review

- UUIDs (event/correlation/causation and entity IDs), UTC RFC3339 timestamps, positive integer workflowRevision, approved status/severity/priority enums and confidence/distance constraints. Optional compatible properties are accepted; required v1 fields cannot be removed. The producer identifiers are `report-service`, `ai-service`, `workflow-service`; eventType is the PascalCase name. AMQP content type is application/json, message_id equals eventId, delivery_mode=2. The producer allocates a stable eventId once and retains the body across retries; correlationId traces the report flow and causationId references the triggering event when available.
- ReportCreated uses private object keys, never signed URLs or image bytes. ReportAssigned uses a nullable dueDate; ReportStatusChanged uses nullable changedBy for system changes and nullable comment. DuplicatesMerged uses canonicalReportId and mergedReportIds; workflowRevision applies to the canonical report, so consumers must fetch an authorized authoritative snapshot of any affected merged report rather than assuming the same revision for each. These representations are explicit v1 wire choices for owner review; API-CONTRACTS.md is unchanged.
- Schema checks structure, not authorization, entity existence, transition validity, monotonic ordering, identity spoofing or business semantics (e.g. duplicate candidate cannot be itself). Future services enforce those separately. Notifications must derive citizen status alerts only from ReportStatusChanged; other subscriptions do not independently emit the same citizen status message.

## Broker topology

Durable topic exchange `civicsignal.events` uses exact routing keys as listed in events.json. Four durable consumer-specific queues, not one shared work queue:

| Consumer | Primary queue | Keys |
| --- | --- | --- |
| ai | `civicsignal.ai.events` | report.created |
| workflow | `civicsignal.workflow.events` | report.created, ai.analysis.completed, ai.analysis.failed |
| report | `civicsignal.report.events` | workflow.validated, workflow.assigned, workflow.status.changed, workflow.duplicates.merged |
| notification | `civicsignal.notification.events` | ai.analysis.completed, workflow.validated, workflow.assigned, workflow.status.changed, workflow.duplicates.merged |

Each consumer has its own durable retry queues `civicsignal.<consumer>.retry.2` (5000 ms) and `...retry.3` (10000 ms), bound to direct exchange `civicsignal.retry` via `<consumer>.2` and `<consumer>.3`. On TTL expiry, they dead-letter to direct exchange `civicsignal.retry.return` with key `<consumer>`, bound only to its primary queue. Rejected primary messages (requeue=false) dead-letter to direct exchange `civicsignal.dead` and its own durable `civicsignal.<consumer>.dlq`. DLQs have no automatic return binding. Issue #11 declares durable quorum queues with at-least-once dead-lettering on primary/retry queues and reject-publish overflow. This retains a dead-lettered message until its destination confirms it; duplicates are possible. Primary and DLQ automatic delivery limits are disabled so transport redelivery cannot bypass the durable application attempt budget. See [RabbitMQ quorum guarantees](https://www.rabbitmq.com/docs/quorum-queues#dead-lettering).

| Processing attempt | Transient failure | Permanent failure |
| --- | --- | --- |
| 1 (initial) | Confirm republish to retry.2, then ack original | Reject to own DLQ |
| 2 | Confirm republish to retry.3, then ack original | Reject to own DLQ |
| 3 | Reject to own DLQ | Reject to own DLQ |

There are **three total processing attempts, never three retries**. The delays are increasing (5s then 10s, chosen for the baseline). On retry keep original eventId/body and increment the AMQP application header `civicsignal-attempt` from 1 to 2 or 3. Retry returns only to the failed consumer, never via the topic exchange (which would fan out again); derive original domain routing key from eventType and the manifest. Broker x-death is diagnostic, not a trusted total-attempt counter; consumer must not use requeue=true as a retry loop. Malformed or unsupported events go directly to the DLQ; do not propagate malformed data. DLQ redrive is controlled and preserves eventId; no automatic reset of the attempt budget. For AI permanent/exhausted failures, issue #23 will emit AIAnalysisFailed and trigger manual validation.

**Topology is not retry enforcement.** The Report and Workflow runtime adapters implement confirmed outbox publishing and Workflow implements durable processing-attempt claims and idempotent effects. Other consumers still require equivalent runtime rules; see Issue #11 handoff. A consumer crash/redelivery can duplicate deliveries, not completed Workflow effects. No claim of exactly-once or a broker-enforced attempt limit.

## Provision and test

Install the isolated Python dependencies in a virtual environment (Python 3.12 recommended):
```sh
cd infrastructure/rabbitmq
python -m pip install -r requirements.txt
python -m unittest -v test_contracts
```

Start the existing pinned Compose RabbitMQ service (`docker compose up -d --wait rabbitmq` from repo root). Export RABBITMQ_USER and RABBITMQ_PASSWORD from your local environment (same values as Compose, do not commit them), optionally RABBITMQ_HOST, RABBITMQ_PORT, RABBITMQ_VHOST (defaults localhost, 5672, /). Then from this directory execute `python topology.py`. It declares topology without deleting existing messages; repeat safely with equivalent declarations. If incompatible queue arguments exist, it fails instead of replacing or purging them; coordinate a migration before changes. Provision once after broker setup and before starting future consumers. This is an explicit bootstrap step, not a change to Compose startup.

For real tests, use a **fresh disposable** RabbitMQ broker with the same image as Compose, not a shared/development broker. Set RABBITMQ_TEST_ISOLATED=1, configure credentials/environment as above, and run `python -m unittest -v test_broker`. Tests fail rather than skip when the broker is unavailable. They check idempotent declaration, exact seven-event routing, unknown-route mandatory returns, isolated retries through both real TTL queues, event identity preservation, direct permanent failure and terminal DLQ with no subscriber replay. Dedicated [RabbitMQ CI](../../.github/workflows/rabbitmq.yml) launches the pinned broker and executes both test modules, with ephemeral credentials. Broker tests also exercise a temporarily missing return binding; Java integration tests cover runtime claims, outage and replay. RabbitMQ 4.2.9's internal dead-letter publisher confirmation timeout defaults to 180 seconds; the disposable CI broker uses a 1-second test-only override, and the test allows 210 seconds by default elsewhere. Production retry delays, policy and settings are unchanged.

Production broker credentials, TLS, least-privilege vhost/queue and publish permissions, DLQ access/retention and secret provisioning remain integration/deployment concerns. The local provisioner requires configure/write/read permissions; don't reuse the provisioning identity for workloads. No broker or application secrets are checked in.

## Enable the runtime (Issue #11)

1. Start PostgreSQL and RabbitMQ using the existing Compose setup. For a fresh broker, run the topology provisioner before enabling workloads. A pre-#11 broker has classic queues: **do not delete them or their volumes to migrate**. Stop producers/consumers, inspect and drain/export every primary, retry and DLQ message with original properties, plan recreation as quorum queues with the owning operators, then restore/reconcile messages and verify bindings before resuming. Provisioner intentionally fails on incompatible existing declarations.
2. Set `RABBITMQ_ENABLED=true` for Report and Workflow, and configure `RABBITMQ_HOST`, `RABBITMQ_PORT`, `RABBITMQ_VHOST`, `RABBITMQ_USER`, `RABBITMQ_PASSWORD` in the service environment. Default disabled permits database/API development without a broker; Report always records its outbox irrespective of this switch. No credential defaults. Production TLS and distinct permission-scoped workload credentials remain deployment work.
3. Report stores the exact ReportCreated body alongside the persisted report and attachment rows, with private keys only. A dispatcher claims a row with FOR UPDATE SKIP LOCKED, publishes persistently with mandatory routing and confirms, then records published_at. An unknown outcome may republish the same ID/body. Workflow applies the same outbox pattern to real status changes.
4. Workflow polls its own primary queue under a database session advisory lock (one active poller per workflow_db). It validates supported envelopes, claims an attempt durably before the business transaction, and acknowledges after commit. Retry handoff failure leaves the original delivery unacknowledged; a duplicate retry can arrive but the ledger permits only the next attempt. A crash after claiming an attempt conservatively consumes that attempt; an already committed event is recognized by processed_events. A permanent conflict/malformed body goes to DLQ. No automatic redrive; retain event IDs and the ledger, and reconcile under an explicit operator procedure. Do not advance the counter for transport-only failures before a claim.

Outbox publication can be delayed by a broker outage or disabled pump; monitor pending rows, oldest pending age, delivery_attempts dispositions, quorum health and DLQ depth. Retention and backfill of historical Report rows deliberately require an approved reconciliation process. One-node local quorum queues do not provide protection against loss of the entire broker disk. Only Workflow consumes application events in #11; Report projections, notification and AI adapters are later issues. The AI outcome envelope is durably stored in Workflow analysis_inbox for future mapping, not yet an evaluated AI result.

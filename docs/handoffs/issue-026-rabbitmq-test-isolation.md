# Issue 026 — RabbitMQ incident and integration test isolation

- [Issue #26](https://github.com/marouaneouazry/CivicSignal/issues/26) and [coordination with Yazid](https://github.com/marouaneouazry/CivicSignal/issues/26#issuecomment-7779961221).
- Branch `feature/integration-test-isolation` from develop `22c8776`, the squash merge of [PR #48](https://github.com/marouaneouazry/CivicSignal/pull/48).
- [Draft PR #49 to develop](https://github.com/marouaneouazry/CivicSignal/pull/49), with Yazid's review requested.
- Shared infrastructure and test task. Yazid owns broker and Workflow review. December 16, 2026.

## Root cause

The Workflow integration bootstraps passed `--spring.config.import=` while loading an application YAML document that declared its own import of the ignored root `.env`. Spring resolves imports where they are declared. The empty command-line property did not cancel the YAML document's import. A regression test reproduces this with a temporary synthetic dotenv file and runs ConfigData resolution without starting a service.

The first Workflow Review and Schema test contexts explicitly selected disposable PostgreSQL but inherited the development broker settings and `RABBITMQ_ENABLED=true`. Their scheduled Workflow pump could publish the disposable database's outbox to the development RabbitMQ. The incident envelopes were created between **16:40:27 and 16:40:45 UTC** on December 16, 2026. No published rows exist in the persistent Workflow outbox for that window. PR #48 disabled the pump in the final Workflow run. This change protects the other Spring suites and the direct Python broker suite as well.

## Read-only impact and inventory

The applications were stopped. All 16 queues were quorum queues with zero consumers and zero unacknowledged deliveries. The counts below are ready messages.

| Queue | Ready | Confirmed persistent events | Strongly attributed to test traffic |
| --- | ---: | ---: | ---: |
| `civicsignal.report.events` | 31 | 4 | 27 |
| `civicsignal.notification.dlq` | 26 | 1 | 25 |
| `civicsignal.ai.events` | 2 | 2 | 0 |
| Other 13 queues, including all retry queues | 0 | 0 | 0 |

The inventory covers 59 queue entries and 33 unique event IDs. Each AMQP message ID matched its envelope event ID. Each correlation ID matched its report ID. The seven confirmed entries matched the published Report or Workflow outbox on event ID, type, report ID and exact payload SHA-256. The confirmed DLQ entry is a copy of a confirmed Report queue event. The later manual-review status event and validation event account for the Report queue increase from 29 to 31.

The 52 suspect entries represent 27 unique events across six report IDs absent from the persistent Report DB, Workflow cases, and both persistent outboxes. The batch contains 22 status changes, three assignments and two approvals. Their event sequences match the Review and Schema fixture scenarios, including correction followed by approval, assignment and resolution, the forced timeout, and rejection. Their timestamps match the first local test run. The old runs generated random UUIDs and did not retain a fixture-to-ID manifest, so the sequences and timings support strong attribution without proving each event's original test method.

| Read-only database inventory | Result |
| --- | --- |
| Report | Two reports, two published outbox rows. The Report projection consumer has no implemented delivery ledger. |
| Workflow | Two cases, four published outbox rows, two processed intake events and two DONE attempt-one ledger rows. Analysis inbox is empty. The cases remain UNDER_ANALYSIS revision 1 and AWAITING_VALIDATION revision 3. The latter retains POTHOLE, HIGH, P2 and approval. |
| Notification | 31 attempt-ledger rows, with 26 DEAD at attempt three and five DONE at attempt one. Five processed IDs, two notification rows, zero email-delivery rows. |

All 26 Notification DLQ bodies matched their ledger SHA-256. The same join identifies two additional synthetic DONE/processed events corresponding to the test approvals. The incident window had zero notification records created. The earlier confirmed DLQ item remains a separate operational case; the ledger does not establish its original failure reason.

The broker evidence used the version-matched quorum peek read path. The standard CLI truncates the body preview, so the inspection selected envelope and business identifiers plus SHA-256 from the same positional Raft read. No AMQP delivery, requeue or acknowledgement was issued. PostgreSQL queries ran in read-only sessions. The exact UUIDs, hashes and queue positions are stored in ignored `.local-dev/rabbitmq-incident-classified.json` for local operator review. Citizen data and message bodies are excluded from the artifact and handoff. [RabbitMQ 4.2 CLI](https://www.rabbitmq.com/docs/4.2/man/rabbitmq-queues.8) · [Pinned quorum peek implementation](https://github.com/rabbitmq/rabbitmq-server/blob/v4.2.9/deps/rabbit/src/rabbit_quorum_queue.erl#L1859-L1886)

## Safeguards and affected files

- Shared Java test support runs before Spring ConfigData. It removes ambient environment and system property sources, disables ConfigData imports, and loads the packaged application defaults with configuration directives filtered out. Fixture arguments remain available. Spring discovery is disabled for test contexts and missing fixture endpoints fail closed. The guard refuses the development PostgreSQL, RabbitMQ and MinIO ports and direct config-import overrides.
- The six independent Maven builds load this support on their test classpaths. The Spring HTTP, schema, broker and directory tests no longer rely on the ineffective empty import. Existing Testcontainers fixture constructors continue to own direct PostgreSQL, RabbitMQ and MinIO connections. The Workflow regression suite reproduces the old import behavior, checks ambient isolation and rejects development ports; Java CI requires its report.
- The Python broker test used a flag plus ordinary broker connection variables. Its fixture now creates and owns a pinned disposable broker with generated credentials on a Docker-assigned loopback port. The suite performs authenticated readiness checks and removes its disposable container on shutdown. GitHub Actions uses that same suite. Runtime topology provisioning retains its existing contract.
- The browser write smoke previously defaulted to the local development portal. It now requires a separate loopback origin and a fixture marker served by a proxy configured for disposable dependencies. API requests to a different origin are blocked. This is an explicit fixture handshake, and the proxy operator remains responsible for its upstream wiring.
- FastAPI's standalone test performs a read-only health request against its test server. Angular unit tests use mock HTTP. No REST contracts, runtime processor logic, business migrations or local development startup changes were needed.

## Proposed reconciliation before the Report projection consumer

1. Keep the existing Report queue unconsumed as incident evidence. Confirm an explicit reconciliation window with both owners and take coordinated broker and database recovery snapshots. Verify a restored copy before using it to rehearse any projection or redrive steps.
2. On the isolated copy, compare the saved message IDs and SHA-256 hashes with the current outboxes. Rehearse handling confirmed events in per-report revision order, rejecting orphaned or mismatched revisions without altering business state. Include all event types that share a revision so status and validation updates are both applied.
3. Prefer an approved cutover to a fresh Report projection queue or isolated vhost. Pause producers briefly or establish a verified catch-up boundary before seeding the projection from the two authoritative Workflow cases. Reconcile their current statuses, revisions, validation metadata and assignment state. Resume against the new queue with durable deduplication, monotonic revision checks and inspection of any orphan input. Retain the old queue, both ledgers and the evidence.
4. Keep Notification DLQ entries separate. The 25 synthetic entries have exhausted their recorded attempts. For the one confirmed earlier DLQ entry, investigate recipient resolution and show whether it is still relevant. An operator would need separate approval for any redrive, and a safe method must preserve event IDs and the attempt ledger.

This procedure is proposed only. Any projection seed, queue cutover, quarantine or redrive requires explicit approval. The investigation left messages, ledgers, volumes and business statuses in place.

## Verification

- Local `mvnw.cmd -B -ntp -o verify` passed for all six Java modules with development endpoints and synthetic canary values injected into the Maven process environment. Across the suites, 25 tests ran with zero failures and zero skips. The test isolation bootstrap is absent from all six production JARs.
- The Python contract and disposable-broker suites passed 10 tests with decoy development RabbitMQ settings, including the old opt-in flag.
- Actionlint and diff checks passed for the changed workflows. Node syntax and fixture-marker checks passed against a temporary loopback server. The full browser write smoke requires its own disposable application stack and was outside this incident verification.
- After all local suites, all 59 persistent queue positions and SHA-256 hashes matched the baseline. Notification ledger counts and both persistent Workflow statuses and validation fields also matched. The development applications remained stopped.
- Implementation commit `5334a3b` triggered [Java CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49864824977) and [RabbitMQ CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49864824700). See the [PR checks](https://github.com/marouaneouazry/CivicSignal/pull/49/checks) for the current head.

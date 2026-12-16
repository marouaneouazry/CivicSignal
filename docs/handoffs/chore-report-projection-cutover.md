# Workflow-to-Report cutover preparation

- Related to [Issue #11](https://github.com/marouaneouazry/CivicSignal/issues/11), [Issue #13](https://github.com/marouaneouazry/CivicSignal/issues/13) and [coordination with Yazid](https://github.com/marouaneouazry/CivicSignal/issues/11#issuecomment-7788314972).
- Branch `chore/report-projection-cutover` began at `17ae6a6` after [PR #52](https://github.com/marouaneouazry/CivicSignal/pull/52) and now includes `b7f2ed2`, with PRs #53 and #54 merged. Marouane is the cutover approver and Yazid is the reviewer. [Review coordination](https://github.com/marouaneouazry/CivicSignal/pull/55#issuecomment-7788830987)
- [Draft PR #55](https://github.com/marouaneouazry/CivicSignal/pull/55) and [hosted checks](https://github.com/marouaneouazry/CivicSignal/pull/55/checks). Preparation only. Leave `REPORT_PROJECTION_ENABLED=false` pending explicit approval.

## Coordination with Yazid

| Evidence | What it covers for the cutover |
| --- | --- |
| [PR #53 recovery tests](https://github.com/marouaneouazry/CivicSignal/pull/53) | Reuse Yazid's assertions for an orphan delivered to the active projector, a changed body reusing a completed event ID, and a misleading public marker on a private rejection reason. Run them against the combined candidate so they exercise the new active lane. [Hosted Report check](https://github.com/marouaneouazry/CivicSignal/actions/runs/49925169590/job/153873969939) |
| [PR #55 lane and replay tests](https://github.com/marouaneouazry/CivicSignal/pull/55) | Confirm the legacy queue is never read, replay preserves exact bytes and message ID, and the dedicated replay exchange leaves Notification counts and legacy queue counts intact. The projector still owns retry, idempotency and citizen read checks. |
| [PR #54 staff inbox and SSE](https://github.com/marouaneouazry/CivicSignal/pull/54) | Uses existing recipient-scoped Notification APIs, bearer authentication and reconnect cursors. It adds no broker bindings, replay path, database migration or Report authorization changes. Deploy it independently. If it is in the candidate stack, verify on a disposable browser smoke that historical Report replay leaves the staff inbox unchanged and a new live notification refreshes only the intended recipient's inbox. [Hosted Angular check](https://github.com/marouaneouazry/CivicSignal/actions/runs/49925742037/job/153875966604) |

PR #53 owns the recovery assertions. PR #55 keeps the legacy queue fixture separate so the two test changes can merge without conflict. Both PRs must be represented in the candidate used for the final safety check. PR #54's inbox should follow its own rollout and must never be used as evidence that a citizen's Report projection caught up. Notification DLQ redrive remains a separate operator decision.

The combined Report recovery test passed with no skips against disposable PostGIS, RabbitMQ and MinIO before the two PRs were synchronized. The verification below covers the merged candidate.

## Read-only evidence

The initial inventory used the version-matched RabbitMQ 4.2.9 quorum peek path. It hashed the full body inside the RabbitMQ node, returning only event metadata. PostgreSQL queries used read-only, repeatable-read transactions. The broker had no registered consumers or unacknowledged deliveries. The inventory repeated the queue counters at the end. The last environment inspection found the flag unset in the root dotenv and the application default is false. [Incident handoff](issue-026-rabbitmq-test-isolation.md) · [Version-matched quorum peek implementation](https://github.com/rabbitmq/rabbitmq-server/blob/v4.2.9/deps/rabbit/src/rabbit_quorum_queue.erl#L1859-L1886)

| Queue | Ready | Confirmed outbox | Previously attributed test traffic | New |
| --- | ---: | ---: | ---: | ---: |
| `civicsignal.report.events` | 33 | 6 | 27 | 2 |
| `civicsignal.notification.dlq` | 26 | 1 | 25 | 0 |
| `civicsignal.ai.events` | 3 | 3 | 0 | 1 |
| Remaining 13 queues | 0 | 0 | 0 | 0 |

The 62 entries contain 36 unique event IDs. Each confirmed entry matched its published outbox by event ID, report ID, event type, producer, correlation ID and exact body SHA-256. The three new entries are one `ReportCreated` for a third report and its `UNDER_ANALYSIS` r1 and `AWAITING_VALIDATION` r2 transitions. The 52 prior test entries have the earlier UUID/hash fingerprints and remain absent from both persistent outboxes and from Report and Workflow business rows. The original uncertainty about attribution to individual test methods still applies. All 26 Notification DLQ entries matched their DEAD ledger record by ID and body hash. The one legitimate DLQ entry is a duplicate of a confirmed Report event and needs its own investigation before any redrive.

| Database | Observed state |
| --- | --- |
| Report | Three reports, all SUBMITTED. Three published outbox rows, none pending. Report V4 projection tables were absent. |
| Workflow | Three cases, five status transitions, six published outbox rows, none pending. Three DONE attempt-one intake records. Case outcomes are UNDER_ANALYSIS r1, AWAITING_VALIDATION r2 and AWAITING_VALIDATION r3. Only the r3 case is approved, with POTHOLE, HIGH and P2. |
| Notification | 33 delivery ledger rows, with 26 DEAD at attempt three and seven DONE at attempt one. Seven processed IDs, four notifications and zero email-delivery records. |

Exact identifiers, positions and hashes are in ignored `.local-dev/report-projection-inventory-final.json`. The public handoff contains aggregate results only.

## Decision and affected files

Keep the legacy queue, its bindings, retries and DLQ as evidence. The Report projector now reads only the separate quorum lane `civicsignal.report-projection.events`. Its two retry queues and DLQ use the distinct `report-projection` routing namespace. Normal Workflow events retain their current exchange and routing keys. An explicit replay exchange binds only the new Report queue, preserving the original routing key without sending historical events to Notification or the legacy Report queue. Duplicate merge remains out of scope for the new lane.

`infrastructure/rabbitmq/read_projection_inventory.py` performs a fixed-target read-only inventory. `report_projection_cutover.py` provides explicit provisioning, offline manifest validation, and mandatory confirmed delivery. Standard `topology.py` startup still declares the standard queues only. Report’s consumer and parser change their broker routing without changing how effects, IDs, revision watermarks, HTTP authorization, or the retry budget work. No schema migration is added by this PR. The rollout applies the existing Report V4.

## Cutover procedure after approval

1. Obtain explicit approval from Marouane and coordinate the maintenance window with Yazid. Verify the cutover PR is deployed from an approved revision and the Report process still has `REPORT_PROJECTION_ENABLED=false`. Pause citizen submissions and Workflow state transitions, allow legitimate pending work and both producer outboxes to drain, then stop publishers and projection workers. Keep no operator or scheduled writer active during capture. Check sizes, health, bindings, account permissions, and zero ready work in the Workflow main and retry queues before proceeding.
2. Take coordinated database and broker recovery snapshots and verify restoration on isolated infrastructure. Before authorizing live replay, compare restored report and case counts, outbox IDs and hashes, ledger rows and queue hashes to the frozen boundary. Run a disposable browser smoke with a fresh citizen report, an authorized staff assignment and resolution, recipient-scoped history and signed photo access. Protect the snapshots and any exact outbox bodies as sensitive data. Keep the original images, outbox records, queue copies, notification attempts and all business history. Do not use a definitions-only export as a queue data backup.
3. Generate a fresh inventory while the services are paused. Choose a new file name for each run. The input remains the pre-existing incident artifact.

   ```powershell
   python infrastructure/rabbitmq/read_projection_inventory.py .local-dev/rabbitmq-incident-classified.json .local-dev/report-projection-cutover-boundary.json
   ```

4. Generate and review the metadata manifest. The helper refuses unresolved queue evidence, an incomplete report/case set, pending outbox work, unsupported Workflow routes, or a mismatch between Workflow history, outbox transitions and approval metadata. Compare the latest assignments and case revisions to the candidate outbox separately. The current boundary has five status events and one approval event with no assignments. Additional data requires a fresh review. Use the existing RabbitMQ Python environment for the module imports.

   ```powershell
   Push-Location infrastructure/rabbitmq
   try {
     python -c 'import json; from pathlib import Path; from report_projection_cutover import plan; root=Path("../../.local-dev"); rows=plan(json.loads((root/"report-projection-cutover-boundary.json").read_text(encoding="utf-8"))); (root/"report-projection-approved.json").open("x",encoding="utf-8").write(json.dumps(rows))'
   } finally { Pop-Location }
   ```

   Have both developers review and freeze the generated manifest. Export exact UTF-8 outbox bytes from `workflow_db` using the reviewed event IDs as a parameterized UUID array. Run in a read-only transaction and save the single JSON result as `.local-dev/report-projection-bodies.json` using UTF-8. Never use JSON reserialization of the `body` column or material copied from a RabbitMQ preview. Verify the manifest and body batch before allowing broker access.

   ```sql
   PREPARE report_projection_cutover(uuid[]) AS
   SELECT coalesce(json_agg(json_build_object(
       'event_id', event_id,
       'body_base64', replace(encode(convert_to(body, 'UTF8'), 'base64'), chr(10), '')
   )), '[]'::json)
   FROM workflow.event_outbox
   WHERE published_at IS NOT NULL AND event_id = ANY($1::uuid[]);
   ```

   Run `EXECUTE report_projection_cutover(ARRAY[... ]::uuid[]);` in the same read-only session, substituting only the quoted `event_id` values from the reviewed manifest. With `psql -XqAt -v ON_ERROR_STOP=1`, capture just the JSON result, then roll back the read-only transaction.

5. With the flag still false, apply Report V4 in the normal service-owned Flyway startup and verify its migration checksum and projection tables. Keep user access behind the maintenance gate. A fresh rollout should have empty projection history and ledgers. A resumed rollout must preserve and reconcile existing ledgers. In the same reviewed broker/vhost, use the existing securely injected broker configuration for the maintenance process. Run the following only after authorization, while application producers stay paused. Inspect the new lane and its bindings after `provision` and before the first publish. A fresh lane starts empty. Confirm the replay exchange has only the new Report target. Do not reset a partly processed lane or reuse a changed manifest after a failed attempt.

   ```python
   import json
   from pathlib import Path
   from report_projection_cutover import provision, publish, verify_batch
   from topology import connect

   root = Path("../../.local-dev")
   manifest = json.loads((root / "report-projection-approved.json").read_text(encoding="utf-8"))
   export = json.loads((root / "report-projection-bodies.json").read_text(encoding="utf-8"))
   batch = verify_batch(manifest, export)
   with connect() as connection:
       with connection.channel() as channel:
           provision(channel)
   ```

   Pause here and inspect the bindings, counts and permissions. Run the second block in the same interpreter only after that checkpoint passes.

   ```python
   with connect() as connection:
       with connection.channel() as channel:
           publish(channel, batch)
   ```

   Provisioning is idempotent. Mandatory confirmed sends stop on the first publish failure. On a partial send, preserve the broker state and repeat the same validated batch. Event IDs, original bytes and body hashes stay the same. Never reclassify broker DLQ records as first attempts or send replay to `civicsignal.events`.

6. After a successful verified send, enable only the approved Report projection instance. Compare `report.projection_events`, `report.projection_attempts` and `report.public_status_history` with the reviewed manifest and Workflow snapshot. Each selected event must appear exactly once and be DONE with the expected body hash. Compare Report status to the latest status event, not the overall Workflow revision. Verify approved category/severity/priority and any assignment watermark separately. Require empty new main, retry and DLQ queues and confirm legacy queue fingerprints and Notification counts stayed fixed during replay.
7. Verify each citizen’s list and detail from the proper owner session. Compare the status filter, history order and current values. A different citizen must receive 404. Responses must omit staff IDs, internal comments, assignment metadata and legacy status comments. Only an explicit public note may appear. Remove the maintenance gate and resume publishers only after both developers verify the boundary. Confirm a new authorized state transition reaches the new lane, and watch outbox age, queue depth, attempts and DLQ counts.

## Rollback

Before reopening the maintenance window, a count, hash, status or privacy mismatch is a stop signal. Set `REPORT_PROJECTION_ENABLED=false` and stop projection workers. Preserve the new and legacy queues and all ledgers. The new bindings can safely retain subsequent valid events while the projector is stopped. Keep user access gated if a privacy or incorrect projection issue was detected. Confirm the incident and rollout boundaries from the recorded evidence before any retry.

After producers resume, roll back adoption by disabling the projector and keeping the durable new queue bound. If the application build must be rolled back, leave Report V4 in place and keep this flag explicitly false on the older build, which would otherwise read the legacy queue. Do not restore the shared database over newer reports, erase watermarks or reset attempt ledgers. Rehearse any recovery against coordinated snapshots and use a separately approved forward correction if partial materialized data is wrong. A snapshot restore to a live target requires its own approval, a new maintenance boundary and a plan for post-snapshot writes.

## Fresh installations

For a new installation, create an empty, named RabbitMQ vhost and grant only its designated topology operator configure/write/read permissions. Stop all applications and publishers, including scheduled pumps and one-off clients, and keep them stopped throughout initialization. Keep `REPORT_PROJECTION_ENABLED=false`. Confirm the vhost has never received production traffic and independently verify zero unacknowledged deliveries using the broker management UI or `rabbitmqctl list_queues -p <vhost> name messages_ready messages_unacknowledged consumers`. Ready counts and consumer counts alone cannot establish the absence of unacknowledged deliveries. [RabbitMQ queue metrics](https://www.rabbitmq.com/docs/4.2/queues)

Inject the designated operator credentials through environment variables, then set `RABBITMQ_VHOST` to the new name and run the command below. It passively checks all 20 expected queue names, including the projection main queue, both retry queues and DLQ, before declaring or binding topology. A missing queue is allowed. Any existing expected queue with ready messages or active consumers aborts initialization and preserves its contents. Run the command again while the vhost is still empty to confirm idempotency. Verify the 20 durable quorum queues, distinct retry and DLQ bindings, and the replay exchange's single target. Configure every publisher and consumer for the same vhost. Provisioning does not start the projector. Existing installations with history use the approved cutover procedure above.

```powershell
$env:RABBITMQ_VHOST = 'civicsignal-new'
python infrastructure/rabbitmq/report_projection_cutover.py --fresh-vhost civicsignal-new
```

## Legacy queue retention

While both lanes remain bound, normal events also accumulate in the legacy Report queue. Monitor its ready count, message bytes and broker disk headroom separately from the new projector. Keep the legacy queue and its dead-letter and retry queues intact during review. The first cutover does not need an unbind.

After an approved stability period, take a fresh evidence inventory and coordinated recovery snapshot. In a separate reviewed topology change, stop automatic re-creation of the specific legacy bindings being retired, then remove only the legacy event bindings for status, validation and assignment. Verify that current events still reach the new Report lane and Notification and that legacy message positions, IDs and hashes remain intact. Keep the duplicate-merge binding until its replacement can handle that event type or a separate retention destination is approved. Keep the original queue and recovery artifacts under an agreed retention schedule with restricted access. Any eventual archive export or disposal needs its own reviewed procedure and approval. A queue purge is outside this plan.

## Rehearsal and limits

- The metadata-only rehearsal selected six published Workflow events, five status transitions and one validation. The two live inspections matched each other on all 62 positions and hashes. All 59 earlier positions and hashes were still present.
- Local Python contract and disposable RabbitMQ tests passed all 14 cases after [Yazid's requested changes](https://github.com/marouaneouazry/CivicSignal/pull/55#pullrequestreview-6382302963). The fresh initializer now checks existing queues before any topology writes. Tests verify a fresh vhost initializes all 20 queues twice, and each of the four projection queues independently blocks initialization when it has a ready message or an active consumer. With empty legacy queues, blocked attempts preserve message IDs and bytes and leave replay and live event bindings absent. Existing broker tests still verify byte-identical replay with mandatory confirms and isolation from the legacy Report and Notification queues.
- The full Edge rehearsal used built Angular applications and all six real Java services behind the disposable Gateway. It passed citizen submission and tracking, manager review and assignment, agent resolution, signed private photos and unsigned denial, a real SSE-driven inbox refresh, a 409 for another recipient's cursor, owner-only resolution notification and cross-citizen 404. The citizen received the public resolution note without staff identifiers or internal comments. Replay isolation was verified separately on the disposable broker.
- After stopping the fixture writers, logical dumps of all four databases and a cold copy of the RabbitMQ node data were restored into independent disposable resources. The source and restored fingerprints matched across 31 application tables, eight outbox event IDs and body hashes, 20 queues, and all eight occupied queue positions and exact body hashes. Seven entries were in the fixture's legacy Report queue and one in its AI queue. An independent smaller restore also matched four tables, two outbox events and three queue positions.
- Local Angular build and 31 tests passed across shared, dashboard and portal. Report's disposable Maven suites enforce status filters, revision and history ordering, idempotency, retry recovery, DLQ ceiling, and access scope. See the [hosted checks](https://github.com/marouaneouazry/CivicSignal/pull/55/checks) for the merged candidate.
- Reproduce both gates with the [disposable rehearsal](../../infrastructure/rehearsal/README.md). Persistent maintenance, backups, actual snapshot restore, replay, Report V4 deployment and consumer enablement still require the approved window. This run made no persistent queue or database modifications.

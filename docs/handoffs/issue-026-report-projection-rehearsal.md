# Issue 026 — Report projection recovery rehearsal

- Issue #26; related #11/#13 and merged PR #52. Base 17ae6a6580a6ad369f318e1ef18a4a8bcd27090f. Yazid leads verification; Marouane reviews Report rollout.
- This branch adds synthetic, disposable PostGIS/RabbitMQ/MinIO checks for orphan events, changed payloads reusing an event ID and invalid public rejection markers. Existing checks cover late events, shared revisions and the retry ceiling. No connection is made to the development broker.

## Recovery gates (not executed)

1. Agree on an operator window, pause publishers as needed, and establish a common recovery point for RabbitMQ and the Report/Workflow databases. Retain the original queue and outbox/attempt ledgers. Follow the [incident handoff](issue-026-rabbitmq-test-isolation.md). Do not classify from timestamps alone.
2. Restore and verify independent disposable copies before any replay. Reconcile IDs, exact body hashes and report ownership against authoritative outboxes. Keep unmatched entries quarantined; compare per-facet revisions and ordered history. Never infer public notes from legacy internal text.
3. Before cutover, prove that the selected clean target and authoritative catch-up boundary cover every needed event. Verify a fresh citizen report, staff assignment and resolution, recipient-scoped history, duplicate deliveries and signed photo access. Record rollback criteria; do not silently skip an ambiguous event or reuse the contaminated queue.
4. Obtain both owners' approval of the reviewed evidence, target and rollback plan before enabling the persistent consumer. Report and Notification DLQ recovery are separate operator decisions.

This PR does not restore a live backup, seed production data, enable the consumer, change backlog contents, or complete the browser smoke. Hosted CI runs disposable fixtures; inspect PR checks before approval.

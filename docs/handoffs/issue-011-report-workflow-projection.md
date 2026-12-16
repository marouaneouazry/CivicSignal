# Issues 011 / 013 — Workflow projection and citizen tracking

- [Issue #11](https://github.com/marouaneouazry/CivicSignal/issues/11) · [Issue #13](https://github.com/marouaneouazry/CivicSignal/issues/13)
- PR: https://github.com/marouaneouazry/CivicSignal/compare/develop...feature/report-event-projection
- Owner: Yazid; reviewer: Marouane. Base develop: 0e212607111aa7f700e48b891050426712380cd4. Date: 2026-12-16.

## Implementation and decisions

Architecture v2.1 §3.4, §6.3 and CU-03: Workflow owns procedural state; Report owns the citizen read model. The Report-only consumer implements durable three-attempt claims, immutable body hashes, transient retry tiers with publisher confirmation, and transactional idempotency. Permanent invalid input, nonexistent reports and conflicting same-facet revision events go to the existing DLQ. Notification/Workflow consumers, retry topology, roles and account/department UI are unchanged.

- Report V4 stores independent status, validation and assignment revision watermarks. Persisted event ID and unique report/facet/revision prevent duplicate effects. Concurrent main-pump replicas serialize claims using a Report-db-local advisory lock. ACK follows the durable effect; crashed claims count toward the attempt ceiling.
- Late status events append missing history without moving the current status backwards; reads sort transitions by Workflow revision, not arrival time. Status, approval and assignment may arrive independently or share a revision. Approval events fill category, severity and priority; unapproved corrections remain Workflow drafts because no approved event projects them. Assignment is internal metadata, never an authorization grant. Duplicate merge stays out of scope (#22); unsupported inputs are retained in DLQ rather than hidden or acknowledged as applied.
- Existing citizen DTO and routes stay compatible. Optional v1 data.publicComment is emitted for the existing explicitly public START/RESOLVE note only. Raw legacy comment, rejection/correction reasons, authenticated comment history, actor and assignment fields are not projected into citizen responses. Old events without the marker contribute status history only. Authorization and signed photo behavior are unchanged.
- Existing portal tracking reads persisted status, shows metadata and public history, and provides explicit refresh on list/detail. No polling or notification SSE wiring is introduced. Consistency is eventual across services; after a reload the detail reads status/history in one DB snapshot.

## Files, contracts and rollout

Report V4, Report messaging/projector and CitizenReportService; Workflow public-marker production; additive event schema and API docs; portal detail/list refresh and tests. Code can be deployed with the projection flag off. Upgraded Workflow publishers are needed for new public notes; older payloads remain accepted. Shared route/authorization surfaces were not widened. Owner coordination recorded on #11.

**Keep REPORT_PROJECTION_ENABLED unset/false on the contaminated persistent broker.** It is independent of the existing producer flag. No queue or DB cutover, purge, redrive, seed, migration execution on persistent databases, or backlog access was performed. Follow [the isolation handoff](issue-026-rabbitmq-test-isolation.md); any existing-data reconciliation, recovery snapshots, replay/catch-up boundary or cutover needs separate approval. Test only against disposable broker/database/storage endpoints. Apply the Report migration on an approved target before enabling the consumer. Preserve existing delivery IDs/ledgers in any future reconciliation plan.

## Tests and CI

ReportApiTest now exercises real disposable PostGIS, RabbitMQ and MinIO with owner/foreign JWTs; out-of-order status and metadata, shared revision, replay, public marker isolation, same-facet conflict, delayed recovery and three-attempt DLQ. WorkflowReviewTest checks explicit public-note emission and rejection reason isolation. The portal suite tests refreshing status, metadata and public history. Docker Engine unavailable locally; local compile/test limitations and hosted runs are reported on the PR. No persistent endpoints or broker test runs were used.

## Remaining work

Approval-gated broker reconciliation and deployment; full citizen-to-staff browser smoke on disposable services (#26), separate push notification UX, and duplicate-merge workflow (#22). Do not automatically merge.

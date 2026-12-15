# Issue 010 — RabbitMQ event contracts and retry rules

- Issue [#10](https://github.com/marouaneouazry/CivicSignal/issues/10), depends on merged contract PR #28 (#2 remains open on GitHub).
- PR: [PR #34](https://github.com/marouaneouazry/CivicSignal/pull/34). Responsible developer Yazid; reviewer Marouane.
- Branch `docs/event-contracts` from develop `348601e2283def79b2f25122371d9bdee6b94c96`. PR #31 coordination, #32 Auth sessions and #33 authorization verified merged; no open PRs at start. Issue #5 handoff read; no overlap.

## Implementation and decisions
Implemented JSON Schema v1 envelope and seven payload definitions, seven synthetic fixtures and route/consumer manifest; idempotent AMQP provisioning for durable topic exchange, four consumer queues, direct retry/return/dead exchanges, two TTL retry tiers (5 and 10 seconds) and per-consumer DLQ. Preserves event IDs and three total attempts (one initial + two retries); runtime attempt accounting and outbox/confirm/ack crash recovery and deduplication remain #11. No #14 state machine work. v2.1 §3.4 and approved API-CONTRACTS.md govern; nullable fields, producer identifiers and canonical merge revision convention are documented for Marouane's review.

## Affected files, contracts and migrations
All implementation under `infrastructure/rabbitmq/` (README, events.json, schemas/v1, fixtures, topology.py, requirements and tests), new `.github/workflows/rabbitmq.yml`, and this handoff. No Auth, service, shared API contracts, Compose, PROGRESS or database migration changes. Run explicit bootstrap after starting broker; no business handlers or service consumers.

## Tests and CI
Local Docker engine unavailable and terminal workspace not a Git checkout; remote refs/tree checked via GitHub and cached v2.1 PDF hash matches develop. Latest develop Java, Angular and Python workflows successful. Initial local schema tests exposed a timestamp-format gap in the local installation; tightened the UTC pattern. Final schema and broker integration verification is required in CI (not skipped). Relative documentation links checked against the repository tree. [Live PR checks](https://github.com/marouaneouazry/CivicSignal/pull/34/checks) are the authoritative CI status. See README for exact commands.

## Security and privacy
Synthetic fixtures only, env-supplied credentials, persistent local broker queues with isolated retry/DLQ, no raw image bytes, signed URLs, secrets or real identity data. Classic queue DLX is not crash-proof; document rather than overclaim delivery guarantees. Production least-privilege permissions, TLS and DLQ operational policy remain future work.

## Blockers and integration
Marouane reviews the wire convention and topology before manual merge. #11 adds reliable publisher/consumer mechanisms and durable retry enforcement; #14 not started. AI failure publication and manual fallback are future #23. CI must run against real broker. No automatic merge.

- Hosted schema tests passed on initial implementation. First RabbitMQ CI run failed before AMQP testing because the readiness diagnostics raced with Erlang cookie initialization (`eacces`). Replaced early in-container diagnostics with host TCP readiness; the broker test remains mandatory. Java, Angular and Python checks on the prior PR head passed; follow live PR checks for the corrected workflow.

- Verified corrected implementation head `20e0520`: [RabbitMQ CI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49595688609) succeeded; the [job](https://github.com/marouaneouazry/CivicSignal/actions/runs/49595688609/job/152724908786) logs show 5 contract tests and 4 real RabbitMQ integration tests passed, no skips (actual retry/DLQ test suite ran 15.446 seconds). [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49595688518), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49595688691) and [Python](https://github.com/marouaneouazry/CivicSignal/actions/runs/49595688711) also succeeded. This evidence update changes only the handoff. Latest checks remain available on PR #34.

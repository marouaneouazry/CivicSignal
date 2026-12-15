# Historical handoff — Issue #2 API contracts

- Issue [#2](https://github.com/marouaneouazry/CivicSignal/issues/2); PR [#28](https://github.com/marouaneouazry/CivicSignal/pull/28) merged December 14, 2026; develop commit `2989bdf0b5c5dd63e978d411e6374f8c1478f943`. PR author Marouane. Issue remained open at initial audit.
- Verified merged CI: [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324176545), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324176801), [Python](https://github.com/marouaneouazry/CivicSignal/actions/runs/49324176592) — success.
- docs/API-CONTRACTS.md only: approved REST ownership, DTOs, role and resource checks, versioned event envelope, retries, outbox/deduplication, SSE and Problem Details. v2.1 controls. Decision approval documented separately from GitHub review.
- PR reports links, staged whitespace and decisions checked. No runtime implementation or migrations in this PR.
- Keep one authoritative owner per domain; never silently alter contracts. Private media, workload credentials and JWT verification are requirements, not implemented guarantees. OpenAPI and event fixtures, provisioning, owner migrations and e2e tests remain. #10 and #11 follow the baseline.

# Implementation handoffs

GitHub is the shared memory. Before starting, read the current develop instructions, [team responsibilities](../TEAM.md), [progress](../PROGRESS.md), relevant issue, PRs, CI and handoffs. Compare documentation against implementation and live evidence.

- Use `issue-NNN-short-description.md` for each numbered issue; use `chore-short-description.md` for a non-issue task. Copy [TEMPLATE.md](TEMPLATE.md). Do not overwrite unrelated records.
- Keep the handoff on the feature branch, alongside implementation; include actual technical details, affected paths, contracts, migration order, verification, limitations, security and integration.
- Commit and push both; open a PR to develop with issue/handoff links, update the record with PR URL and CI evidence when available, request the other developer's review. Never auto-merge.
- Reconcile PROGRESS.md periodically in a dedicated docs PR instead of editing it on every feature branch. Verify status from GitHub, not chat or outdated documentation. Never commit real data, credentials or private keys.

## Historical handoffs

- [Foundation and CI](chore-foundation-ci.md) — PR #1
- [API contracts](issue-002-api-contracts.md) — PR #28
- [Auth schema](issue-003-auth-schema.md) — PR #29
- [Auth login](issue-004-auth-login.md) — PR #30
- [Coordination onboarding](chore-agent-coordination.md)

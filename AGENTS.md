# CivicSignal agent instructions

## Scope and sources

Apply these instructions throughout the repository. The [UML and architecture document v2.1](docs/CivicSignal_Conception_UML_Architecture_PFA_EMSI.pdf) governs the architecture, endpoints and data ownership. The [cahier des charges v2.0](docs/CivicSignal_Cahier_des_charges_PFA_EMSI%20%281%29.pdf) supplies functional context. Apply v2.1 when they disagree. Preserve both original PDFs and use [PROGRESS.md](docs/PROGRESS.md) to distinguish verified behavior from planned work.

| Directory | Responsibility |
| --- | --- |
| `backend/eureka-server`, `backend/api-gateway` | Java service discovery and public API routing |
| `backend/{auth,report,workflow,notification}-service` | Independent Java 21 Maven services and service-owned data |
| `frontend/projects/{portal,dashboard,shared}` | Angular citizen UI, municipal UI and shared types, theme and fixtures |
| `ai-service/app`, `ai-service/training` | FastAPI serving and offline model development |
| `infrastructure/` | Local PostgreSQL bootstrap and MinIO image build |

## Architecture and conventions

- Expose browser API contracts through the Gateway under `/api`. Register Java services with Eureka. Keep FastAPI outside Eureka.
- Auth owns accounts and roles. Report owns report content, attachments, and PostGIS queries. Workflow owns status, priority, assignment and analysis decisions. Notification owns notification records and preferences.
- Use one database and dedicated credentials per business service. Keep migrations in the owning service and use APIs or events across service boundaries.
- Follow v2.1 for future RabbitMQ events and retries. Clearly label pending features and demonstration behavior. Keep fixtures out of future API adapters and production data.
- Use standalone Angular components, Material, SCSS and French copy. Share components and tokens where they serve both apps. Preserve useful UI loading, empty and error states.
- Keep model training outside the serving app. Record dataset provenance, split definitions and model versions when training is added.
- Protect `.env`, credentials and local volumes. Keep actual data and model artifacts out of Git. Preserve dependency locks, Maven wrappers and infrastructure scripts.

## Coordination and verification

- Inspect Git status and existing edits before writing. Preserve other developers' changes and keep task scope focused.
- Follow [CONTRIBUTING.md](CONTRIBUTING.md). Keep `main` for stable releases and `develop` for integration. Branch every task from remote `develop` using a feature, fix, chore, docs or test branch. Integrate changes through pull requests. Never push directly to `main` or force-push.
- Respect assigned service owners. Coordinate shared files, route contracts, schemas and event formats with affected owners before editing. Use [TEAM.md](docs/TEAM.md) for the agreed responsibilities and [ROADMAP.md](docs/ROADMAP.md) for sequencing.
- Keep persistence and contract changes compatible across services and coordinate release order when a breaking change is approved.
- Run the relevant Maven, Angular, Python or Compose checks before committing. Report modified files, tests, limitations and integration risks. Distinguish standalone checks from smoke tests that start or depend on services.
- Use Conventional Commits. Commit or push only when requested. Never automatically merge pull requests.
- Keep credentials, local environment files, generated builds and datasets out of Git. Update documentation when a change affects setup, routes or verification.

## Mandatory shared project memory

GitHub is the shared memory for both developers and agents. Consult [TEAM.md](docs/TEAM.md), [API-CONTRACTS.md](docs/API-CONTRACTS.md), [PROGRESS.md](docs/PROGRESS.md), and [handoff protocol](docs/handoffs/README.md). The architecture v2.1 controls over v2.0. Code and verified tests establish functionality; live issues, PRs and CI establish work/review status. Do not rely on prior chats or stale snapshots.

### Before every task

1. Fetch latest remote state (`git fetch --all --prune`), inspect `git status --short --branch` and preserve existing edits. Inspect `origin/develop`, relevant issues, assignees, dependencies, open PRs, recent merges and live CI.
2. Read instructions, contribution guide, team map, roadmap, progress, API contracts, relevant specifications and handoffs. Inspect the actual implementation; distinguish mock UI, planned work and verified behavior.
3. Confirm scope and owner; identify overlapping files, shared contracts and migrations. Coordinate with affected owners in GitHub before editing shared interfaces. Record dependency blockers; never duplicate another task or silently change contracts.
4. Work on a dedicated branch from the latest `origin/develop`. When using GitHub APIs rather than a local checkout, inspect the equivalent remote refs/tree and record unavailable local checks. Never commit directly to shared branches.

### After every task

1. Run relevant checks and inspect the diff. Record actual commands, results, skipped checks and limitations.
2. Create or update `docs/handoffs/issue-NNN-short-description.md` using [TEMPLATE.md](docs/handoffs/TEMPLATE.md) on the same branch. For chores without an issue, use `chore-short-description.md`; never invent an issue. Include implementation, decisions, actual affected files, contracts, migrations, tests, CI, security, blockers and integration instructions.
3. Commit handoff and implementation together using Conventional Commits; push the task branch and open a PR targeting develop when delivering authorized changes. Link the issue and handoff in the PR; update the handoff with the PR URL and CI evidence when available. Request the other developer's review. Never automatically merge.
4. Keep issue handoffs independent; do not routinely edit PROGRESS.md on feature branches. Reconcile it periodically in a separate docs PR. Recheck live issues, PRs and CI before reporting.
5. Never commit secrets, credentials, private keys, real user information, generated data, datasets or artifacts. Use synthetic fixtures.

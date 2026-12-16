# Contributing to CivicSignal

## Development workflow

1. Coordinate in an issue or draft pull request. Record the assigned owner, expected behavior and affected contracts. Use [TEAM.md](docs/TEAM.md) for ownership and the [roadmap](docs/ROADMAP.md) for dependencies.
2. Keep stable releases on `main` and integrate work on `develop`. Fetch `origin` and create a dedicated branch from `origin/develop` for every task. Use `feature/report-photo-validation`, `fix/postgres-bootstrap`, `chore/frontend-dependencies`, `docs/quick-start` or `test/workflow-transitions`. A `codex/` prefix may precede a task branch type.
3. Respect assigned service ownership. Agree on changes to API DTOs, Gateway routes, shared Angular types, database schemas and event contracts with affected owners before editing them. Record the agreement in the issue or PR.
4. Commit with [Conventional Commits](https://www.conventionalcommits.org/), for example `feat(report): validate photo uploads` or `docs(setup): clarify MinIO build requirements`. Use `fix`, `test`, `refactor`, `docs`, `build` or `chore` for the appropriate change.
5. Run the relevant checks before committing. Push your task branch and open a pull request against `develop`. Promote approved releases from `develop` to `main` through a separate pull request. Direct pushes to shared branches and force-pushes are prohibited.
6. Ask the other student to review before a maintainer merges. Codex must never merge PRs automatically. Codex reports modified files, test results, limitations and integration risks. Include screenshots for UI changes and migration or compatibility notes for schema and contract changes.

## Code quality

- Keep Java services independently buildable. Run the Maven wrapper from each affected service directory. Keep API DTOs separate from persistence entities and preserve per-service data ownership.
- Keep Angular components standalone, UI text in French and fixture data under the shared library's `mock/` directory. Build the workspace with `npm run build` and run `npm test -- shared --watch=false`. Check affected routes and responsive layouts.
- Keep AI serving and training separate. Run standalone dependency and syntax checks with `python -m pip check` and `python -m compileall -q app tests` from `ai-service`. For the HTTP smoke test, start Uvicorn and run `python -m unittest discover -s tests -p test_health.py`. Set `AI_TEST_URL` if using a different port. The Python workflow starts and stops its own local Uvicorn process.
- Java CI runs the wrapper's `verify` phase for each service without Compose. It verifies build, tests and packaging; Auth CI requires both PostgreSQL integration test reports to exist and contain no skipped tests. Angular CI uses the lockfile and runs the shared library's standalone unit tests. Compose and cross-service checks require local infrastructure.
- Validate Compose changes with `docker compose config --quiet`. Verify startup and affected health checks with an existing local environment. Preserve named volumes and coordinate any changes to persistent data.
- Commit dependency locks and wrapper files alongside changes to their dependencies. Keep credentials, local configuration, generated artifacts, data and trained models outside Git.
- Describe actual checks in the pull request. Record any skipped or blocked verification.
- Keep integration endpoints disposable. Java Spring tests load the shared test environment boundary and should supply endpoints from their fixtures. The Python RabbitMQ suite starts its own broker. Run the browser write smoke only through a proxy configured for a disposable stack.

See the [README](README.md) for local setup, [AGENTS.md](AGENTS.md) for architecture constraints and the [project specifications](docs/) for requirements.

Each delivered task must include an [implementation handoff](docs/handoffs/README.md) on its branch, linked in the PR. Follow the mandatory protocol in [AGENTS.md](AGENTS.md); reconcile PROGRESS.md periodically rather than editing it in routine feature PRs.

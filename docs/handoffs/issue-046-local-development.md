# Issue 046 — Reproducible Windows local development

- [Issue #46](https://github.com/marouaneouazry/CivicSignal/issues/46)
- [PR #47 to develop](https://github.com/marouaneouazry/CivicSignal/pull/47), with Yazid's review requested.
- Shared infrastructure task for Marouane and Yazid. Yazid reviews the broker and workload startup configuration.
- Branch `feature/local-dev-setup`, based on develop `afe6873` after PR #45.
- December 16, 2026.

## Implementation and decisions

`infrastructure/local-dev/Setup.ps1` checks prerequisites, starts the existing Compose project, and validates the four PostgreSQL database owners and Report's PostGIS extension. It reuses the versioned RabbitMQ topology provisioner and verifies private MinIO access with the dedicated Report credentials. For a fresh stack it creates a local `.env` with distinct random credentials. It preserves existing `.env` bytes, and an existing policy, queue, database or credential mismatch requires operator review.

`Start.ps1` applies the same bootstrap, uses the Maven wrappers and locked Angular dependencies, waits for health and Eureka registration, and runs the two Angular dev servers. `Stop.ps1` tracks its application processes by PID and creation time and can optionally stop the Compose services while retaining the volumes. The lifecycle uses the existing API, event and database boundaries in architecture v2.1 and the [approved contracts](../API-CONTRACTS.md).

## Affected files, contracts and migrations

- `infrastructure/local-dev/` contains the PowerShell entry points and helpers, Python MinIO provisioner and provisioning requirements.
- `.gitignore` excludes local runtime state, JWK files and named virtual environments. `README.md` links to the [Windows local development guide](../LOCAL-DEVELOPMENT.md).
- The existing Compose definitions, migrations, REST/event contracts and production service configuration have no edits. The normal Java startup still runs its service-owned Flyway migrations.

## Tests and CI

- Ran PowerShell parser checks on all seven scripts, Python compilation, and `git diff --check`.
- Ran setup twice against the existing healthy Windows Docker Desktop stack. Verified all four database owners and PostGIS, RabbitMQ declarations, and a MinIO put/stat/delete probe with the restricted Report user. Existing `.env` and signing key hashes, Compose container IDs and volume names matched between runs. Verified each private key ACL allowed only the current Windows user.
- An isolated Windows file test generated distinct first-run credentials and all three persistent RSA signing identities, then verified their bytes survived a second initialization. A disposable MinIO instance separately verified first-time bucket, policy and user creation and repeat provisioning.
- `Start.ps1` packaged all Java services, built the Angular library, launched both Angular apps and verified all five Eureka clients registered UP. HTTP smoke checks covered both UIs, the six Actuator health endpoints, allowed-origin CORS and a Gateway 401 for an unauthenticated report request. A repeat start reused application processes. Both stop modes passed, with the volume list unchanged. The full restart reused all three healthy containers, retained Auth's JWKS key ID and left the verified local stack running.
- The initial offline Maven attempt failed because packaging dependencies were absent from the local cache. Default online startup resolved them. Local Maven packaging skips tests by design. Hosted CI runs the normal test suites.
- All ten hosted checks passed on implementation commit `6b5c141`, including [Java](https://github.com/marouaneouazry/CivicSignal/actions/runs/49841434789), [Angular](https://github.com/marouaneouazry/CivicSignal/actions/runs/49841434961), [RabbitMQ](https://github.com/marouaneouazry/CivicSignal/actions/runs/49841434689), [FastAPI](https://github.com/marouaneouazry/CivicSignal/actions/runs/49841435029) and the secret scan. See the [pull request checks](https://github.com/marouaneouazry/CivicSignal/pull/47/checks) for the current head.

## Security and privacy

The private key files use Windows ACLs restricted to the current account. Existing Auth and workload keys can be adopted through paths in `.env`. Three separate identities are validated, and key material stays in ignored local files. Root MinIO credentials are used for provisioning only. Report uses the restricted object policy scoped to its `reports/*` prefix. The only object removed by provisioning is its own uniquely named access probe.

The HTTP refresh-cookie exception applies only to the loopback Auth process launched by the script. Production defaults remain secure. The stack uses the Compose loopback bindings and avoids writing credentials into application arguments or shared diagnostics.

## Blockers and integration

Use the documented port and tool versions. Close manually launched apps before the first scripted start. Back up credentials and signing keys securely, and coordinate any rotation with the existing infrastructure owners. Setup leaves existing sample credentials in place and warns when it detects them. Review the [local procedure](../LOCAL-DEVELOPMENT.md) before onboarding. No business or AI feature is included.

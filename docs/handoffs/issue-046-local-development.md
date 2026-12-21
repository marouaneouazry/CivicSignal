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

## Municipal administration follow-up

- [Draft PR #61](https://github.com/marouaneouazry/CivicSignal/pull/61) and [hosted checks](https://github.com/marouaneouazry/CivicSignal/pull/61/checks).
- The Windows scripts on develop baseline `8260662` add the dedicated Auth-to-Workflow eligibility RSA JWK pair. `Setup.ps1` and `Start.ps1` retain existing key bytes, validate matching public material and distinct identities, and restrict private key files to the current Windows account. Custom key paths can be adopted through the ignored configuration.
- Workflow starts and passes its health check before Auth starts its eligibility sender and outcome recovery. Workflow receives the public key and verifier flag, Auth receives the private key and direct loopback Workflow URL, and Report uses direct Auth authorization with projection explicitly disabled in its child environment.
- Stop the previously managed applications once before switching to the new scripts. The scripts retain existing Compose resources, credentials, data and key files. No persistent stack was used for verification. See the [Windows local development guide](../LOCAL-DEVELOPMENT.md) and the [Workflow rollout handoff](issue-015-workflow-staff-eligibility.md).
- PowerShell parser and scratch key checks passed, including byte-for-byte reuse, private ACLs, per-service environment mapping and rejection of mismatched key files. In an isolated checkout, the Windows entry points used prebuilt JARs and a fixture adapter for PostgreSQL/PostGIS, RabbitMQ and MinIO provisioning. Setup ran twice. Startup brought up all eight applications in order and all five Eureka clients registered UP. The repeat start reused the same processes. A Gateway invitation, membership change and activation produced two committed eligibility operations, and the activated agent appeared in the department directory.
- A sentinel remained ready on the disposable Report projection queue across multiple polling intervals even when the scratch shell and dotenv requested projection. The first rehearsal hit the harness's 180-second overall startup timeout and stopped its own processes. The rerun allowed for the sequential startup of all eight applications.
- A full stop and fresh start launched new managed processes, retained the activated account and its department, and preserved both committed Workflow operations, the signing key bytes and the fixture dotenv. The rehearsal stopped its managed apps and removed its disposable infrastructure at exit.

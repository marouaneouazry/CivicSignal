# Chore — Portable Workstation Setup & Final Local Development Integration

- Issue URL (or reason none): Chore (portability, reproducibility, configuration, documentation, and final local development integration following merged PRs #77–#80; no separate feature issue)
- PR URL: `https://github.com/marouaneouazry/CivicSignal/pull/81`
- Responsible developer / reviewer: Marouane (`@marouaneouazry`) / Yazid (`@yazidixon`)
- Branch and base develop SHA: `chore/portable-local-setup` based on `origin/develop` (`b85bdbe`, including merged PRs #79 and #80)
- Status and date (verify live): Implemented, isolated fresh-checkout (path with spaces) + existing-workstation preservation + live E2E + automated tests verified; PR open for review (2026-12-23)

## Portability problems discovered

1. **Minimal `Setup.ps1` lacked workstation onboarding, model verification, and safe `.env` sync:** The prior 18-line `Setup.ps1` did not check Git or Maven wrappers, did not collect all prerequisite failures into actionable install guidance, did not verify or import the EfficientNet-B0 ONNX bundle (`artifact_checksums.sha256` and `model.onnx` SHA-256), did not safely append missing defaults onto an existing `.env`, did not offer secure one-time interactive Gemini / external-processing-mode setup, and did not pre-package the Maven JARs or build the shared Angular library.
2. **Fresh checkouts defaulted Mailpit email delivery off:** `.env.example` keeps `AUTH_EMAIL_ENABLED=false` (safe default for CI), and `Initialize-DotEnv` copied it verbatim; because `'false'` is a non-empty string in `Applications.ps1`, fresh checkouts silently disabled local Mailpit password recovery emails until `.env` was edited manually.
3. **Gateway `AI_SERVICE_URL` mismatch:** `backend/api-gateway/src/main/resources/application.yml` defaults `AI_SERVICE_URL` to `http://localhost:8000`, and `Applications.ps1` did not pass `AI_SERVICE_URL=http://127.0.0.1:8002` to `api-gateway`.
4. **Reproducible-build JAR timestamps caused unnecessary Maven rebuilds on every start:** Spring Boot 4 reproducible JARs carry `1980-02-01` mtime (`project.build.outputTimestamp`), so `Test-BackendJarCurrent` always evaluated `src mtime > jar mtime` as true and rebuilt all six Java services on every `Start.ps1` / `Restart.ps1`.
5. **Windows JAR lock during repeat `Setup.ps1`:** Re-running `Setup.ps1` while managed Java services were already running could fail Maven `package` on Windows file locks unless running services were skipped safely.
6. **Outdated root `README.md` & hardcoded example paths:** `README.md` still described early skeleton status (FastAPI on port `8000`, dashed "Planned" architecture lines), and `ai-service/docs/HYBRID_AI_SETUP.md` / `.env.example` referenced `D:\CivicSignal\...` / `D:\Dev\CivicSignal\...` rather than a portable Windows default outside Git (`%LOCALAPPDATA%\CivicSignal\models\classification\v1`).
7. **`Status.ps1` worker readiness checked PID only:** `Status.ps1` previously marked `ai-worker` ready from process existence alone without checking RabbitMQ isolated queue declaration (`civicsignal.ai-analysis.events`), pending message count, or worker initialization/ledger readiness.
8. **First-administrator bootstrap required manual environment assembly:** Although `auth-service` already provided the interactive `bootstrap-admin` CLI, new users had to wire `AUTH_DB_*` and `AUTH_JWT_PRIVATE_KEY_LOCATION` manually before running it.

## Implemented fixes and configuration decisions

1. **Portable one-time setup (`infrastructure/local-dev/Setup.ps1`, `LocalDev.ps1`, `Provision.ps1`)**:
   - **Repository-relative resolution**: Uses `$Root = (Resolve-Path "$PSScriptRoot/../..").Path` everywhere (works from any drive letter, Windows username, or directory path containing spaces).
   - **Prerequisite validator (`Test-AllPrerequisites` / `Assert-AllPrerequisites`)**: Checks PowerShell 7.4+, Git, Java 21 JDK (`java`, `javac`, `JAVA_HOME`), all 6 Maven wrappers (`backend/*/mvnw.cmd`), Python 3.12, Node.js 26.x / npm 11.x, Docker Desktop local named-pipe Linux engine, and Docker Compose 2.24+. Fails safely with clear install instructions; never silently installs system software or changes execution policies. Supports `-CheckOnly`.
   - **Portable `.env` lifecycle**:
     - Fresh checkouts: Refuses if orphaned `civicsignal` volumes/containers already exist; otherwise generates distinct 256-bit random local credentials (PostgreSQL service owners, RabbitMQ, MinIO root, dedicated Report MinIO, dedicated read-only AI MinIO), enables `AUTH_EMAIL_ENABLED=true` for local Mailpit (while keeping `.env.example` at `AUTH_EMAIL_ENABLED=false`, `GEMINI_ENABLED=false`, `AI_EXTERNAL_PROCESSING_MODE=MANUAL_APPROVAL`), and restricts NTFS ACLs to the current Windows user.
     - Existing checkouts: `Sync-DotEnvMissingKeys` preserves every existing secret, Gemini key, and external-processing mode untouched and appends only missing keys from `.env.example` (defaulting `AUTH_EMAIL_ENABLED=true` for local Mailpit if newly appended).
     - `Format-DotEnvValue` normalizes `.env` path keys with forward slashes (avoiding Java `.properties` backslash-escape pitfalls) and single-quotes values containing spaces, `#`, or `$` (preventing Docker Compose variable interpolation).
   - **EfficientNet-B0 ONNX model portability (`Test-ModelBundle`, `Import-ModelArchive`)**:
     - Portable default location outside tracked files: `%LOCALAPPDATA%\CivicSignal\models\classification\v1` (override via `-ModelDir`, `-ModelArchive <.zip>`, or `AI_MODEL_DIR`).
     - Verifies the complete required bundle (`artifact_checksums.sha256`, `model.onnx` expected SHA-256 `400800ad4c842a0efc8cf1bca634895873b9853c6ff677a933a3cd78500ab739`, `class_mapping.json` canonical order, `preprocessing.json`, `model_metadata.json` temperature/threshold/`CPUExecutionProvider`/`ORT_ENABLE_EXTENDED`, and every checksummed file in the manifest).
     - `-ModelArchive` rejects zip-slip paths before verifying and copying extracted files. Corrupted or mismatched bundles fail safely.
   - **Optional one-time Gemini & processing mode setup**: Interactive mode offers hidden `Read-Host -AsSecureString` key entry stored once in `.env` (never printed, never in command history) and clearly explains `MANUAL_APPROVAL` (safe default) vs `ACADEMIC_AUTO` (explicit opt-in for controlled local academic testing with non-sensitive data), aligning `AI_WORKER_ALLOW_EXTERNAL_GEMINI` and `DUPLICATE_GEMINI_ENABLED` consistently when `ACADEMIC_AUTO` is explicitly chosen. Supports `-NonInteractive`, `-EnableGemini`, `-DisableGemini`, `-ExternalProcessingMode`, `-SkipMavenBuild`, `-OfflineMaven`, `-CheckOnly`.
   - **Idempotent dependency & build preparation**: Prepares `.local-dev/python`, `ai-service/.venv` (runtime inference dependencies only; no PyTorch/training/GPU deps), locked `npm ci`, shared Angular library, and all six Maven service JARs (skipping running services on Windows to avoid JAR locks).
2. **First-administrator bootstrap helper (`infrastructure/local-dev/Bootstrap-Admin.ps1`)**:
   - Wraps Auth Service's existing interactive `bootstrap-admin` CLI with least-privilege Auth DB + JWT signing key environment variables in memory (hidden password input, Flyway migrations, PostgreSQL serialization, Auth audit log, zero hardcoded passwords or DB backdoors).
3. **Runtime & diagnostics (`infrastructure/local-dev/Applications.ps1`, `Start.ps1`, `Status.ps1`)**:
   - Passes `AI_SERVICE_URL=http://127.0.0.1:8002` to `api-gateway`.
   - Replaces mtime-based JAR staleness checks with deterministic SHA-256 source+JAR stamps (`.local-dev/<service>-build.sha256`) so reproducible `1980-02-01` JAR timestamps no longer trigger unnecessary Maven rebuilds and unstamped/partial JARs are never reused.
   - `Status.ps1` distinguishes infrastructure health, Java health + Eureka registration, FastAPI `/ai/health`, EfficientNet ONNX `/ai/ready` + checksum verification, Gemini provider status + mode (without exposing keys), `ai-worker` readiness (`workerReady`, `queueDeclared`, `pending` count on `civicsignal.ai-analysis.events`, ledger/startup verification), and frontend availability.
4. **Documentation (`README.md`, `docs/LOCAL-DEVELOPMENT.md`, `ai-service/docs/HYBRID_AI_SETUP.md`, `.env.example`)**:
   - Updated root `README.md` with a concise, accurate quick-start reflecting the complete architecture, software versions, fresh clone, one-time `Setup.ps1`, model bundle acquisition/verification, Gemini setup, `Bootstrap-Admin.ps1`, `Start.ps1`/`Status.ps1`/`Restart.ps1`/`Stop.ps1`, URLs, and Mailpit password recovery.
   - Expanded `docs/LOCAL-DEVELOPMENT.md` with full Windows onboarding, model relocation/verification, existing-workstation adoption, troubleshooting, and a **Safe Smartphone Testing (Local Academic Network)** section covering loopback-by-default security, same-origin `/api` routing, HTTPS secure-context requirements for geolocation/camera, trusted local HTTPS reverse proxy (or Android `adb reverse` over USB), Windows Firewall Private-profile scoping, and strict non-exposure of infrastructure/internal services.

## Affected files, contracts and migrations

- **Local development scripts**:
  - `infrastructure/local-dev/LocalDev.ps1`
  - `infrastructure/local-dev/Provision.ps1`
  - `infrastructure/local-dev/Applications.ps1`
  - `infrastructure/local-dev/Setup.ps1`
  - `infrastructure/local-dev/Start.ps1`
  - `infrastructure/local-dev/Status.ps1`
  - `infrastructure/local-dev/Bootstrap-Admin.ps1` (new)
- **Configuration & documentation**:
  - `.env.example`
  - `README.md`
  - `docs/LOCAL-DEVELOPMENT.md`
  - `ai-service/docs/HYBRID_AI_SETUP.md`
  - `docs/handoffs/chore-portable-local-setup.md`
- **No business-logic, database migration, REST/event contract, or model-weight changes.**

## Verification evidence

### 1. Isolated fresh-checkout verification (separate temp directory containing spaces, disposable Docker resources & isolated ports)
Executed against a fresh checkout at `C:\Users\marsh\AppData\Local\Temp\CivicSignal Fresh Setup ...\CivicSignal Repo With Spaces` (no `.env`, no `.local-dev`, no inherited app env vars, no existing keys or DB data, disposable Compose project `civicsignal-fresh-verify` torn down with `-v` at exit):
1. `Setup.ps1 -CheckOnly` on fresh checkout in path with spaces: **PASS** (PowerShell 7.7.1, Git 2.56.0, Java 21.0.13, 6/6 `mvnw.cmd`, Python 3.12.10, Node v26.13.1 / npm 11.20.0, Docker Linux engine / Compose 5.7.0).
2. Model bundle verification & archive import: **PASS** (real `efficientnet_b0_cls_v1` verified 8 checksummed files + exact `model.onnx` SHA-256; missing dir rejected; 1-byte corrupted `model.onnx` rejected with SHA-256 mismatch; `.zip` import into `Models With Spaces\classification\v1` verified; zip-slip `../escape.txt` archive rejected).
3. Fresh `.env`, special characters, NTFS ACL & preservation: **PASS** (orphaned-volume guard triggered when `civicsignal` volumes existed without `.env`; generated distinct random credentials + `AUTH_EMAIL_ENABLED=true` + `GEMINI_ENABLED=false` + `MANUAL_APPROVAL`; space-containing `AI_MODEL_DIR` and `$`/space/`#` single-quote escaping round-tripped cleanly through Compose; user-only protected NTFS ACL verified; `Sync-DotEnvMissingKeys` appended only removed key while preserving existing passwords).
4. Five 3072-bit RSA signing identities in path with spaces: **PASS** (all 5 generated with `file:///...%20...auth-private.pem` URI; byte-identical SHA-256 across repeat initialization).
5. Environment isolation, invalid config & port conflict: **PASS** (`api-gateway` receives `AI_SERVICE_URL=http://127.0.0.1:8002`; `GEMINI_API_KEY` nulled in Java services and confined to AI; non-loopback `DB_HOST` rejected; occupied TCP port `19876` detected with PID/process name without terminating the listener).
6. Maven wrapper packaging in path with spaces: **PASS** (`eureka-server` and `auth-service` built via `./mvnw.cmd`; repeat `Build-BackendApp` skipped rebuild in `329 ms` via SHA-256 build stamp).
7. Disposable Compose infrastructure (`postgres`, `rabbitmq`, `minio`, `mailpit`): **PASS** (4 fresh DB owners + PostGIS verified; RabbitMQ isolated lanes declared; MinIO private bucket + Report read/write/delete + AI read-only write-denied verified 2x idempotently).
8. First administrator bootstrap & Mailpit on fresh DB: **PASS** (Flyway `V1`–`V6` applied cleanly; 1st admin created; 2nd bootstrap attempt refused; admin login + `GET /users/me` succeeded; password-reset email captured in disposable Mailpit).
9. FastAPI AI in path with spaces (`ai-service/.venv` created fresh with inference deps only): **PASS** (loaded imported `efficientnet_b0_cls_v1` with `checksumsVerified=True`, `severityAvailable=False` when `GEMINI_ENABLED=false`; missing-model run kept `/ai/health` HTTP 200 and returned HTTP 503 on `/ai/ready` without fabricating predictions).
10. Restart persistence on fresh isolated stack: **PASS** (restarted `auth-service` validated previously issued access JWT using persisted RS256 key and retained the bootstrapped admin in `auth_db`).

### 2. Existing workstation preservation, idempotency & live end-to-end verification (`D:\Dev\CivicSignal`)
- **PowerShell AST parser check**: **10/10** scripts under `infrastructure/local-dev/*.ps1` valid.
- **Preservation & repeat `Setup.ps1`**:
  - Run 1 appended missing default keys (including `AUTH_EMAIL_ENABLED=true`) without modifying `POSTGRES_PASSWORD`, `GEMINI_API_KEY`, `AI_EXTERNAL_PROCESSING_MODE=ACADEMIC_AUTO`, signing keys, or Docker container IDs.
  - Run 2 completed in `14.4s` with identical `.env` SHA-256, identical signing key hashes, identical Docker container IDs, and confirmed `Verified existing administrator account(s): 1`.
- **Lifecycle**: `Start.ps1` + `Status.ps1` (`Overall: HEALTHY`, `AI Async Pipeline: ready=True`, `workerReady=True`, `queueDeclared=True`, `pending=0`), timed `Restart.ps1` reusing all 6 stamped JARs (`150.5s`, zero Maven rebuilds), and idempotent repeat `Start.ps1` (`15.2s`).
- **Live functional E2E on standard ports (`4200`, `4201`, `8080`, `8002`, `8025`)** using a dedicated fresh test citizen account (`portable-verify-*@civicsignal.test`) and non-sensitive synthetic pothole photo (existing accounts and decisions untouched):
  - Portal `4200` / Dashboard `4201` HTTP `200 / 200`; `/api/reports/ai-processing-policy` enforced auth (`401` unauthenticated, `ACADEMIC_AUTO` authenticated).
  - Profile edit (`Amine-Youssef Tazi`) + full Mailpit password recovery (email captured → token validated → reset confirmed → new password login) passed.
  - Consented report `a4dd21a2-3da7-4a67-be6d-7331821b696c` completed automatic async hybrid AI: EfficientNet-B0 **`POTHOLE`** (`0.995561`), Gemini `gemini-3.5-flash-lite` severity **`MEDIUM`** (`ASSESSED`), indicative MAD cost (`available=true`, `ma-demo-synthetic-2026.1`), Workflow transition → Report projection (`AWAITING_VALIDATION`), and **2** citizen notifications.
  - Gateway `POST /api/ai/cost-estimate` returned `403` for citizen role (confirming Gateway reached the route cleanly without `502`/`503`).

### 3. Automated regression suites
- **Python AI (`ai-service/`)**: **74/74** offline unit tests + **1/1** live `/ai/health` smoke test (`AI_TEST_URL=http://127.0.0.1:8002`) passed.
- **RabbitMQ contracts (`infrastructure/rabbitmq/test_contracts.py`)**: **6/6** passed.
- **Angular (`frontend/`)**: **72/72** unit tests passed (`shared` 3/3, `portal` 35/35, `dashboard` 34/34).
- **Hosted CI (PR #81, commit `c043fb6` — 10/10 passed)**:
  - `Angular build and unit tests`: pass (47s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449662870/job/158987644079
  - `FastAPI checks and HTTP smoke test`: pass (33s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449662917/job/158987644252
  - `GitGuardian Security Checks`: pass (1s)
  - `Maven / api-gateway`: pass (26s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449663086/job/158987644047
  - `Maven / auth-service`: pass (1m10s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449663086/job/158987644687
  - `Maven / eureka-server`: pass (18s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449663086/job/158987645189
  - `Maven / notification-service`: pass (1m20s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449663086/job/158987644749
  - `Maven / report-service`: pass (1m35s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449663086/job/158987644550
  - `Maven / workflow-service`: pass (1m36s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449663086/job/158987644614
  - `contracts-and-broker`: pass (1m4s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51449662871/job/158987644301

## Security considerations

- Root `.env`, `.local-dev/`, `ai-service/.venv/`, and model artifacts remain excluded by `.gitignore` and restricted to the current Windows user via protected NTFS ACLs.
- `GEMINI_API_KEY` is never echoed during interactive setup, never printed in logs or `Status.ps1`, explicitly nulled in all Java service environments, and passed solely to server-side `ai-service` and `ai-worker`.
- Loopback (`127.0.0.1`) remains the strict default for all infrastructure, backend, AI, and frontend services; optional smartphone testing documentation requires trusted local HTTPS and forbids exposing databases, brokers, MinIO, Mailpit, or internal service ports.
- No destructive Docker actions (`down -v`, volume deletion, or legacy queue purges) exist in any local-dev script.

## Remaining manual steps & known limitations

- **Manual prerequisites on a new PC**: Installing Git, PowerShell 7.4+, Java 21 JDK, Python 3.12, Node.js 26 / npm 11, and Docker Desktop (Linux containers / WSL2), plus downloading the authorized EfficientNet-B0 ONNX bundle (`MyDrive/CivicSignal/models/classification/v1`) from private Google Drive (not publicly redistributed).
- **Same-machine isolation limitation**: Fresh-installation verification was executed in an isolated checkout (in a separate path containing spaces) with disposable Docker containers, volumes, network, and ports on the same Windows workstation rather than a separate physical second PC. Hardware/network differences on an unconfigured second PC (e.g., corporate proxies, antivirus locks, or missing WSL2 virtualization) were not directly exercised.
- **Smartphone HTTPS testing**: Physical smartphone LAN testing via local HTTPS reverse proxy is documented as an opt-in procedure and was not executed on a physical phone in this chore.

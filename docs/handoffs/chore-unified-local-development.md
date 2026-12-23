# Chore — Unified local development environment

- Issue URL (or reason none): Chore (unifies local development across Issues #17, #20, #22, #23, and #46; no separate feature issue)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/77
- Responsible developer / reviewer: Marouane (`@marouaneouazry`) / Yazid (`@yazidixon`)
- Branch and base develop SHA: `chore/unified-local-development` based on `origin/develop` (`66b1f91`, including merged PRs #75 and #76)
- Status and date (verify live): PR #77 open for review, 10/10 hosted CI checks passed on `ab7bf78`, persistent unified environment running HEALTHY on standard ports (2026-12-23)

## Implementation and decisions

Unifies CivicSignal's standard local development workflow under `infrastructure/local-dev/` so a single command (`pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1`) starts Docker infrastructure, all six Java Spring Boot services, the Python FastAPI AI service (port `8002`), the background asynchronous AI worker (`python -m app.worker`), the Angular shared library, Citizen Portal (`4200`), and Municipal Dashboard (`4201`) using root `.env` and fixed standard ports — retiring `Academic-Demo.ps1` from normal development usage.

1. **Isolated RabbitMQ AI lane (`infrastructure/rabbitmq/topology.py`, `ai-service/app/settings.py`, `ai-service/app/worker.py`)**:
   - Adds `AI_ANALYSIS = "ai-analysis"` (`civicsignal.ai-analysis.events`, `civicsignal.ai-analysis.retry.2`, `civicsignal.ai-analysis.retry.3`, `civicsignal.ai-analysis.dlq`) bound to `civicsignal.events` (`report.created`), `civicsignal.retry` (`ai-analysis.2`, `ai-analysis.3`), `civicsignal.retry.return` (`ai-analysis`), and `civicsignal.dead` (`ai-analysis`).
   - Adds `worker_retry_prefix` (`AI_WORKER_RETRY_PREFIX`, auto-derived from `civicsignal.<lane>.events`) so worker retries route strictly to `ai-analysis.2` / `ai-analysis.3` and terminal rejections dead-letter strictly to `civicsignal.ai-analysis.dlq`, leaving legacy `civicsignal.ai.events` (5 historical messages), `civicsignal.report.events` (54 historical messages), and `civicsignal.notification.dlq` (26 messages) completely untouched.
   - Adds `topology.py --include-isolated-lanes` to declare standard topology + `report-projection` + `ai-analysis` non-destructively.
2. **Dedicated read-only MinIO AI credentials (`infrastructure/minio/ai-photos-readonly-policy.json`, `infrastructure/local-dev/provision_minio.py`)**:
   - Provisions a dedicated read-only MinIO policy (`ai-photos-readonly`: `s3:GetObject` only on `arn:aws:s3:::<bucket>/reports/*`) and dedicated AI user (`AI_MINIO_ACCESS_KEY` / `AI_MINIO_SECRET_KEY`), verifying read access succeeds and write attempts are rejected (`AccessDenied`).
3. **Unified PowerShell management scripts (`infrastructure/local-dev/`)**:
   - `LocalDev.ps1`: Preserves all standard ports (`4200`, `4201`, `8080`–`8084`, `8761`, `8002`, `5432`, `5672`/`15672`, `9000`/`9001`), adds exact supported AI/projection/workload variables from `.env`, and enforces restrictive NTFS ACLs on root `.env`.
   - `SigningKeys.ps1`: Adds dedicated 5th RSA identity `AI_WORKLOAD` (`.local-dev/ai-workload-{private,public}.jwk`) while preserving existing keys byte-for-byte.
   - `Provision.ps1`: Reuses/provisions `ai-service/.venv` (Python 3.12, SHA-256 stamped against `ai-service/requirements.txt`), declares isolated RabbitMQ lanes, and verifies read-only AI MinIO access.
   - `Applications.ps1`: Least-privilege per-process environment (`GEMINI_API_KEY` passed exclusively to `ai-service` and `ai-worker`, never to Java or Angular), port-conflict detection reporting PID/process without terminating unrelated processes, smart JAR/Angular rebuild avoidance (overridable via `-Rebuild`), and AI health/readiness probing.
   - `Start.ps1`, `Status.ps1` (new), `Stop.ps1`, `Restart.ps1` (new), `Setup.ps1`: Idempotent startup, rich non-secret `Status.ps1` distinguishing AI service health, EfficientNet model readiness/checksums, Gemini availability, and AI worker health, graceful shutdown retaining volumes, and safe restart.
4. **Documentation & `.env.example`**:
   - Updated `.env.example` (complete variables, Gemini disabled by default), `docs/LOCAL-DEVELOPMENT.md` (full developer onboarding & daily commands), and `ai-service/docs/HYBRID_AI_SETUP.md`.

## Affected files, contracts and migrations

- `infrastructure/rabbitmq/topology.py`, `infrastructure/rabbitmq/test_broker.py`
- `infrastructure/minio/ai-photos-readonly-policy.json`
- `infrastructure/local-dev/{LocalDev,SigningKeys,Provision,Applications,Setup,Start,Status,Stop,Restart}.ps1`, `infrastructure/local-dev/provision_minio.py`
- `ai-service/app/{settings,worker}.py`, `ai-service/tests/test_hybrid_ai.py`, `ai-service/docs/HYBRID_AI_SETUP.md`
- `.env.example`, `docs/LOCAL-DEVELOPMENT.md`
- **Existing pending migrations on original persistent DB (`civicsignal-postgres-1`, NOT YET APPLIED pending approval)**:
  - `report_db`: `V6__citizen_category_preservation.sql` (currently at V5; 5 reports, 4 categories, 5 attachments, 27 projection_events, 19 public_status_history)
  - `workflow_db`: `V7__duplicate_candidates.sql`, `V8__external_ai_approvals.sql` (currently at V6; 5 cases, 1 department)
  - `auth_db` (V5, 6 users) and `notification_db` (V1, 22 notifications): already up to date (0 pending migrations).

## Tests and CI

### Automated tests & disposable rehearsals (all passed)
- **PowerShell 7 AST syntax check**: 9/9 scripts under `infrastructure/local-dev/*.ps1` valid.
- **Python AI unit suites**: **73/73** passed (`test_dataset_prep.py` 24, `test_classification.py` 15, `test_inference.py` 10, `test_hybrid_ai.py` 14 including `test_isolated_worker_retry_routing_prefix_never_routes_back_to_legacy_ai_queue`, `test_duplicates.py` 8, `test_external_ai_approval.py` 2) + `test_health.py` smoke **1/1** passed.
- **RabbitMQ contracts & disposable broker**: `test_contracts.py` **6/6** passed; `test_broker.py` **10/10** passed (including `test_isolated_ai_analysis_lane_keeps_retries_and_dlq_separate_from_legacy_ai`).
- **Disposable backup-restore + migration rehearsal**:
  - Created read-only `pg_dump` backups with SHA-256 checksums under protected `.local-dev/backups/pre-unification-20261223/` (`auth_db.sql`, `report_db.sql`, `workflow_db.sql`, `notification_db.sql`).
  - Restored all 4 dumps into disposable PostGIS 17-3.7 and applied Report `V6` + Workflow `V7` + `V8`: zero data loss (`users=6`, `reports=5`, `workflow_cases=5`, `notifications=22`; historical staff-validated reports honestly marked `UNKNOWN_HISTORICAL`, unselected report marked `CITIZEN_UNSELECTED`).
- **Disposable read-only MinIO rehearsal**: `provision_minio.py` passed 2x idempotently against disposable MinIO (Report read/write/delete verified; AI read verified and write denied with `AccessDenied`).
- **Disposable local-dev PowerShell behavioral rehearsal**: Verified 5 distinct RSA signing keys (2x idempotent), least-privilege `GEMINI_API_KEY` confinement, port `8002` conflict detection without killing listener, missing-model graceful degradation (`serviceHealthy=True, modelReady=False`), and real EfficientNet-B0 ONNX loading on port `8002` (`efficientnet_b0_cls_v1`, `checksumsVerified=True`).
- **Java & Angular baseline (`develop` `66b1f91`, untouched by this branch)**: Java Maven 6 services **43/43** passed; Angular build + **57/57** unit tests + `municipal-maps.smoke.cjs` passed.

### Live persistent activation & verification (approved by Marouane, standard ports)
- **Root `.env` preserved**: Retained all existing PostgreSQL, RabbitMQ, MinIO, JWT, and Marouane's `AI_MODEL_DIR` + `GEMINI_*` settings; appended dedicated random read-only `AI_MINIO_ACCESS_KEY`/`AI_MINIO_SECRET_KEY` and isolated lane settings (`AI_WORKER_QUEUE=civicsignal.ai-analysis.events`, `AI_WORKER_RETRY_PREFIX=ai-analysis`, `REPORT_PROJECTION_ENABLED=true`, `DUPLICATE_*`); NTFS ACL enforced.
- **Persistent migrations applied cleanly (`civicsignal-postgres-1`)**:
  - `report_db`: Flyway `V1`–`V6` (`V6__citizen_category_preservation.sql` `success=t`, historical reports preserved as `UNKNOWN_HISTORICAL`).
  - `workflow_db`: Flyway `V1`–`V8` (`V7__duplicate_candidates.sql` and `V8__external_ai_approvals.sql` `success=t`).
  - `auth_db` (`V1`–`V5`) and `notification_db` (`V1`): preserved untouched.
- **Isolated RabbitMQ lanes & read-only MinIO (`civicsignal-rabbitmq-1`, `civicsignal-minio-1`)**:
  - Declared `civicsignal.ai-analysis.{events,retry.2,retry.3,dlq}` and `civicsignal.report-projection.*`; legacy queues (`civicsignal.ai.events`, `civicsignal.report.events`, `civicsignal.notification.dlq`) untouched (`0` consumers).
  - Provisioned dedicated `ai-photos-readonly` MinIO policy & user (read verified, write denied).
  - Provisioned dedicated 5th RSA identity `.local-dev/ai-workload-{private,public}.jwk`.
- **Lifecycle scripts verified live**:
  - `Setup.ps1` -> `Start.ps1` -> repeated `Start.ps1` (idempotent) -> `Restart.ps1` -> `Status.ps1` (`Overall: HEALTHY` across all 3 Docker containers, 6 Java services registered UP on Eureka `8761`, AI FastAPI `8002` with `efficientnet_b0_cls_v1` checksums verified & `gemini-3.5-flash-lite` + `duplicateGemini=True`, `ai-worker` on `civicsignal.ai-analysis.events`, Portal `4200`, Dashboard `4201`).
  - Caught & fixed 3 live PowerShell strict-mode/status bugs during verification (`Status.ps1` `@(...)` array wrapping + `$state` case-insensitive shadowing `$State`, `Applications.ps1` `duplicateDetection.geminiComparisonEnabled` key, and `Restart.ps1` strict-mode `$LASTEXITCODE` check).
- **Live browser & AI checks on standard ports**:
  - Stopped legacy academic demo via `Academic-Demo.ps1 Stop` (retaining its containers, volumes, photos, and DPAPI key untouched) after detecting cross-stack Eureka registration on port `8761`.
  - Registered fresh citizen account (`verify-unified-22aca025@civicsignal-local.test`) through `http://localhost:4200/inscription`, logged in at `/connexion`, submitted fresh pothole report `b5a92f83-7646-41ff-8b08-c2f1616988ba` via `/signaler` -> `ai-worker` consumed from `civicsignal.ai-analysis.events`, read private photo via read-only MinIO user, classified `POTHOLE` (`0.997014`), ran RS256 PostGIS nearby lookup, failed closed on external Gemini (`EXTERNAL_PROCESSING_NOT_APPROVED`), transitioned case `8db8f090-6a73-4af4-9681-23900f16dc70` to `AWAITING_VALIDATION`, and synced `report.reports` via `civicsignal.report-projection.events`.
  - Verified live `gemini-3.5-flash-lite` loaded from root `.env` on `http://localhost:8002/ai/classify/upload` with an approved synthetic fixture: `POTHOLE` (`0.995561`, `42.2 ms`), severity **`MEDIUM`**, French justification, recommended intervention, and indicative **`515.00 – 1730.00 MAD`** repair cost (`ma-demo-synthetic-2026.1`, `approvedBudget: false`).
  - Note: Steps requiring Marouane's existing staff credentials (`manager@civicsignal.test` / `test@gmail.com`) in `http://localhost:4201/signalements/b5a92f83-7646-41ff-8b08-c2f1616988ba` remain available for Marouane's direct interactive verification without altering any existing account passwords.

### Hosted CI (PR #77, commit `ab7bf78` — 10/10 passed)
- `Angular build and unit tests`: pass (43s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297191/job/158713094906
- `FastAPI checks and HTTP smoke test`: pass (28s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297197/job/158713095739
- `GitGuardian Security Checks`: pass (0s)
- `Maven / api-gateway`: pass (25s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297086/job/158713096230
- `Maven / auth-service`: pass (1m3s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297086/job/158713096147
- `Maven / eureka-server`: pass (15s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297086/job/158713096162
- `Maven / notification-service`: pass (1m9s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297086/job/158713095695
- `Maven / report-service`: pass (1m23s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297086/job/158713096228
- `Maven / workflow-service`: pass (1m43s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297086/job/158713096146
- `contracts-and-broker`: pass (1m8s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51370297058/job/158713095039

## Security and privacy

- Root `.env` remains gitignored and NTFS-restricted to the current Windows user; no secrets committed, echoed, or copied into plaintext scratch files.
- `GEMINI_API_KEY` is injected exclusively into server-side `ai-service` and `ai-worker` processes (explicitly nulled in all Java processes, absent from Angular).
- Dedicated read-only MinIO policy (`ai-photos-readonly`) restricts AI storage access to `s3:GetObject` on `reports/*`.
- Dedicated RS256 AI workload keypair (`ai-workload-{private,public}.jwk`) authenticates internal Report nearby lookup and Workflow external-AI reassessment polling.
- Ordinary citizen submissions continue to fail closed for external Gemini (`EXTERNAL_PROCESSING_NOT_APPROVED`) until explicit `MANAGER`/`ADMIN` 3-checkbox review approval.

## Persistent activation and rollback plan (awaiting approval)

### Activation steps (only after Marouane's explicit approval)
1. Marouane manually adds `GEMINI_API_KEY` (and approves appending the non-destructive AI/projection variables without touching any existing credentials) to `D:\Dev\CivicSignal\.env`.
2. Run `pwsh -NoProfile -File .\infrastructure\local-dev\Setup.ps1` (provisions isolated `civicsignal.ai-analysis.*` lane without touching legacy queues, provisions read-only AI MinIO user, creates `ai-workload-{private,public}.jwk`).
3. Run `pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1` (applies Report `V6` and Workflow `V7`–`V8` on `civicsignal-postgres-1`, starts all 6 Java services + FastAPI `8002` + `ai-worker` + Portal `4200` + Dashboard `4201`).
4. Run full 12-step real-browser verification on standard ports (`4200`, `4201`, `8080`, `8002`) + `Status.ps1` + `Restart.ps1` persistence verification.
5. Stop (do **not** delete) the legacy academic demo via `Academic-Demo.ps1 Stop` while keeping its containers/volumes/backups intact as recovery fallback.

### Rollback plan
- **Application / consumer rollback**: Run `Stop.ps1`, set `REPORT_PROJECTION_ENABLED=false` and/or `GEMINI_ENABLED=false` in `.env`, leaving isolated queues durable and legacy queues (`civicsignal.ai.events`, `civicsignal.report.events`, `civicsignal.notification.dlq`) untouched.
- **Database rollback (if needed)**: Stop managed apps (`Stop.ps1`), restore verified pre-unification dumps from `.local-dev/backups/pre-unification-20261223/*.sql` (verified via `checksums.sha256`).
- **Immediate demo recovery**: Academic demo remains retained and startable via `Academic-Demo.ps1 Start` until Marouane explicitly authorizes its cleanup.

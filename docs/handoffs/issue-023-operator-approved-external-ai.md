# Issue 023 — Operator-controlled external Gemini approval and reassessment workflow

- Issue URL: https://github.com/marouaneouazry/CivicSignal/issues/23
- PR URL: https://github.com/marouaneouazry/CivicSignal/pull/76
- Responsible developer / reviewer: Marouane (`@marouaneouazry`) / Yazid (`@yazidixon`)
- Branch and base develop SHA: `feature/operator-approved-external-ai` based on `origin/develop` (`85a1764`)
- Status and date (verify live): PR #76 open for review, 10/10 hosted CI checks passed on `872c50b` (2026-12-23)

## Implementation and decisions

This follow-up enables newly submitted non-sensitive citizen demonstration reports in the isolated academic testing environment to receive real asynchronous Gemini-assisted severity assessment, indicative MAD repair cost estimation, and dual-approved duplicate comparison **only after explicit authorized municipal staff review**, while preserving fail-closed privacy guarantees for all ordinary citizen submissions.

1. **Workflow-owned snapshot and cryptographic approval records (`V8__external_ai_approvals.sql`, `WorkflowExternalAiService`)**:
   - Captures `workflow.report_event_snapshots` from incoming `ReportCreated` events (image keys, description, citizen category, coordinates, timestamp — never exposing `userId`, coordinates, or storage URLs to Gemini).
   - Stores explicit staff approvals in `workflow.external_ai_approvals` bound to exact SHA-256 hashes of every reviewed photograph (`approved_photo_sha256s`) and the normalized description (`approved_description_sha256`).
   - Requires `MANAGER` or `ADMIN` authorization (enforced at both `api-gateway` and `workflow-service`) and three explicit staff confirmations (`confirmedAllPhotosReviewed`, `confirmedDescriptionReviewed`, `confirmedNoSensitiveData`). Citizen consent alone is never accepted as proof of anonymization.
   - Automatically invalidates approval (`INVALIDATED_CONTENT_CHANGED`, HTTP `409` on reassessment) if the report's photo hashes or normalized description hash change after review.
   - Refuses approval/reassessment on `RESOLVED` or `REJECTED` cases (`409`) and preserves existing citizen-selected categories, original EfficientNet predictions, staff validation decisions, `CONFIRMED_DUPLICATE`/`DISMISSED` duplicate review links, and resolved workflow history when applying reassessment outcomes.
   - Exposes manager/admin endpoints:
     - `GET /api/workflow/cases/{id}/external-ai-approval`
     - `POST /api/workflow/cases/{id}/external-ai-approval`
     - `POST /api/workflow/cases/{id}/external-ai-reassessment`
   - Exposes internal machine-only polling endpoint `GET /internal/workflow/external-ai-requests/pending` guarded by an independent RS256 machine JWT trust boundary (`AiReassessmentSecurity`: `iss=https://civicsignal.internal/ai`, `aud=civicsignal-workflow-ai`, `sub=ai-service`, `scope=workflow:ai-reassessment`, max 60 s expiry). User JWTs are rejected and `/api/internal/**` remains denied at `api-gateway`.

2. **AI worker cryptographic re-verification and reassessment pipeline (`ai-service`)**:
   - Emits additive `contentHashes` (`photoSha256s`, `descriptionSha256`) in `AIAnalysisCompleted` payloads for `ReportCreated` so `workflow-service` can bind approvals to the exact private MinIO photo bytes.
   - Polls `AI_WORKFLOW_URL` (`/internal/workflow/external-ai-requests/pending`) using a short-lived RS256 machine JWT when configured (`WorkflowReassessmentClient`).
   - Before invoking Gemini, re-fetches every photo from private MinIO, recomputes live SHA-256 hashes, and verifies exact match against both `approvedPhotoSha256s` and `approvedDescriptionSha256`. On any mismatch, makes **zero** external Gemini calls and publishes `APPROVAL_INVALIDATED_CONTENT_CHANGED`.
   - Preserves local EfficientNet-B0 ONNX classification (`CPUExecutionProvider`, `ORT_ENABLE_EXTENDED`), never retrains or replaces EfficientNet, and never alters workflow priority rules.
   - Runs Gemini severity assessment, local MAD demonstration cost estimation, and dual-approved duplicate comparison (requiring cryptographic approval of **both** reports — either via operator approval or the pre-existing approved synthetic manifest).
   - Preserves idempotency via the worker's SQLite ledger (`reassess:<requestEventId>`) and publishes results on the existing v1 `AIAnalysisCompleted` event contract (`ai.analysis.completed`) with additive optional fields (`reassessment`, `approvalId`, `contentHashes`). No RabbitMQ topology or `notification-service` changes are required.

3. **Municipal dashboard French operator review UI (`frontend/projects/dashboard`)**:
   - Displays clear French Gemini analysis status on report detail pages:
     - `En attente d’approbation` (`AWAITING_APPROVAL`)
     - `Analyse Gemini en cours` (`PENDING_ANALYSIS`, with automatic polling every 3 s)
     - `Analyse Gemini terminée` (`COMPLETED`)
     - `Approbation invalidée (contenu modifié)` (`INVALIDATED_CONTENT_CHANGED`)
     - `Analyse Gemini indisponible` (`UNAVAILABLE`)
   - Renders the 3-checkbox review confirmation panel exclusively for `MANAGER`/`ADMIN` roles (hidden from `AGENT`), keeping the submit button disabled until all 3 checkboxes are explicitly checked (using reactive Angular signals for zoneless change detection).
   - Keeps all user-facing messages in professional French with zero technical diagnostics or environment variable names exposed.

## Affected files, contracts and migrations

- **API Gateway (`backend/api-gateway`)**:
  - `backend/api-gateway/src/main/java/ma/civicsignal/apigateway/config/GatewayAuthorizationConfiguration.java`
  - `backend/api-gateway/src/test/java/ma/civicsignal/apigateway/GatewayAuthorizationTest.java`
- **Workflow Service (`backend/workflow-service`)**:
  - `backend/workflow-service/src/main/resources/db/migration/V8__external_ai_approvals.sql` (additive migration: `workflow.report_event_snapshots`, `workflow.external_ai_approvals`)
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/config/AiReassessmentSecurity.java`
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/config/ApiAuthorizationConfiguration.java`
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/controller/InternalExternalAiController.java`
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/controller/WorkflowReviewController.java`
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/dto/WorkflowDtos.java`
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/messaging/WorkflowEventEffect.java`
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/service/WorkflowExternalAiService.java`
  - `backend/workflow-service/src/test/java/ma/civicsignal/workflowservice/WorkflowExternalAiApprovalTest.java`
- **AI Service (`ai-service`)**:
  - `ai-service/app/settings.py`
  - `ai-service/app/events.py`
  - `ai-service/app/duplicates.py`
  - `ai-service/app/worker.py`
  - `ai-service/tests/test_external_ai_approval.py`
  - `ai-service/docs/HYBRID_AI_SETUP.md`
  - `.env.example`
  - `.github/workflows/python.yml`
- **Municipal Dashboard (`frontend/projects/dashboard`)**:
  - `frontend/projects/dashboard/src/app/dashboard-api.ts`
  - `frontend/projects/dashboard/src/app/report-detail-text.ts`
  - `frontend/projects/dashboard/src/app/report-detail.ts`
  - `frontend/projects/dashboard/src/app/report-detail.html`
  - `frontend/projects/dashboard/src/app/report-detail.spec.ts`
- **Contract compatibility**:
  - Event contract `AIAnalysisCompleted` (v1) remains backward-compatible with additive optional fields (`contentHashes`, `reassessment`, `approvalId`). Verified by `infrastructure/rabbitmq/test_contracts.py`.
  - No changes to `auth-service`, `report-service`, `notification-service`, `frontend/projects/portal`, municipal map files, or RabbitMQ topology.
  - Rollout order: `workflow-service` (applies `V8` migration) -> `api-gateway` -> `ai-service` -> `dashboard`.

## Tests and CI

### Local automated checks (all executed and passed)
- **API Gateway**: `& "backend\api-gateway\mvnw.cmd" -f "backend\api-gateway\pom.xml" test "-Dtest=GatewayAuthorizationTest"` -> **PASS (1/1)**
- **Workflow Service (PostgreSQL Testcontainers)**: `& "backend\workflow-service\mvnw.cmd" -f "backend\workflow-service\pom.xml" test "-Dtest=WorkflowExternalAiApprovalTest,WorkflowDuplicateReviewTest,WorkflowHybridEventTest"` -> **PASS (4/4)** (covers RBAC 403 for CITIZEN/AGENT, 400 on missing confirmations, 409 on stale hashes, idempotent approval, RS256 machine JWT scope/audience/user-JWT rejection, reassessment preserving EfficientNet & citizen categories & `CONFIRMED_DUPLICATE` links, content modification invalidation, and `RESOLVED` case protection)
- **AI Service Python unit suites**: `AI_SKIP_MODEL_LOAD=true python -m unittest discover` across `test_external_ai_approval.py` (2/2), `test_hybrid_ai.py` (13/13), `test_duplicates.py` (8/8), `test_inference.py` (10/10), `test_classification.py` (15/15), `test_dataset_prep.py` (24/24) -> **PASS (72/72)** (includes mocked live MinIO SHA-256 verification, content-tamper blocking with 0 Gemini calls, dual-approved duplicate comparison, idempotency ledger, and provider failure fallback)
- **FastAPI smoke test**: `AI_TEST_URL=http://127.0.0.1:18087 python -m unittest discover -s ai-service/tests -p "test_health.py" -v` -> **PASS (1/1)**
- **RabbitMQ event contracts**: `python -m unittest discover -s infrastructure/rabbitmq -p "test_contracts.py" -v` -> **PASS (6/6)**
- **Frontend build & unit tests**: `npm run build` (`shared`, `portal`, `dashboard`) + `ng test shared` (1/1) + `ng test dashboard` (22/22) + `ng test portal` (28/28) -> **PASS (51/51)**

### Live end-to-end verification on isolated academic demo (real `gemini-3.5-flash-lite`, Edge browser)
Executed against the retained isolated academic demo (`cs-projection-f0cddae112ae-demo-{db,broker,minio}`, `gemini-3.5-flash-lite`, encrypted DPAPI key preserved, persistent `civicsignal-*` containers untouched):
1. **Fresh Citizen Portal submission + Manager Dashboard approval + real async Gemini (`2053bcd2-9893-4d11-a0ca-1bae03d727e7` / case `005b8c55-f389-4d8f-9ead-bd3a73097efd`)**:
   - Submitted through actual Citizen Portal `/signaler` UI using a fresh unmanifested pothole JPEG (`sha256=f0bd406ddba071f2...`, absent from `approved-synthetic-manifest.json`).
   - Initial local EfficientNet classification: `POTHOLE` (`0.997199`), citizen category `POTHOLE`, `severity=null`, `status=EXTERNAL_PROCESSING_NOT_APPROVED`, `displayState=AWAITING_APPROVAL`.
   - Unauthorized API checks: `CITIZEN` approve `403`, `AGENT` approve `403`, `CITIZEN` get `403`, `AGENT` get `403`, `AGENT` reassess `403`; Agent Dashboard UI renders `0` approval panels.
   - Manager Dashboard `/signalements/2053bcd2-...`: approve button disabled until all 3 checkboxes checked -> clicked *« Approuver et lancer l’analyse Gemini »* -> observed *« Analyse Gemini en cours »* -> auto-refreshed to *« Analyse Gemini terminée »*.
   - Persisted real Gemini outcome: severity **`MEDIUM`**, French justification, recommended intervention, indicative MAD repair cost **`515.00 – 1620.00 MAD`** (`ma-demo-synthetic-2026.1`, `approvedBudget: false`), preserved citizen category (`POTHOLE`) and EfficientNet prediction (`POTHOLE`, `0.997199`), `0` exposed forbidden technical tokens.
2. **Real Gemini disagreement & dual-approval duplicate gating (`b4016095-721e-4421-8633-46655b25e73e`)**:
   - When EfficientNet predicted `WASTE` (`0.616053`) vs citizen `POTHOLE`, real `gemini-3.5-flash-lite` refused to fabricate severity/cost and returned `UNAVAILABLE` / `INSUFFICIENT_EVIDENCE` / `INSPECTION_ONLY` with French explanation; nearby unapproved duplicate candidates remained blocked (`sourceExternalApproved: true`, `candidateExternalApproved: false`, `EXTERNAL_PROCESSING_NOT_APPROVED`).
3. **Unapproved fresh citizen control (`7db1fdb1-019b-498d-982c-a3b38719a86e`)**:
   - Remained blocked (`AWAITING_APPROVAL`, `EXTERNAL_PROCESSING_NOT_APPROVED`, `severity=null`) after waiting across worker poll cycles.
4. **Preservation checks**:
   - Existing synthetic Gemini reports (`883073ff-...`, etc.), unapproved control (`61578cf9-...`), legacy report (`82155693-...`), preserved `RESOLVED` report (`3b61bb81-d4b3-47ef-930d-0804a5e7e2b6`), and Windows DPAPI key (`gemini.dpapi`) all remained intact (`dashboardRendered: true`, `forbiddenTokensExposed: 0`).

### Hosted CI (PR #76, commit `872c50b` — 10/10 passed)
- `Angular build and unit tests`: pass (42s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684679/job/158645232308
- `FastAPI checks and HTTP smoke test`: pass (21s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684732/job/158645231990
- `GitGuardian Security Checks`: pass (1s)
- `Maven / api-gateway`: pass (26s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684700/job/158645233156
- `Maven / auth-service`: pass (1m16s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684700/job/158645233370
- `Maven / eureka-server`: pass (12s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684700/job/158645233506
- `Maven / notification-service`: pass (1m10s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684700/job/158645233294
- `Maven / report-service`: pass (1m22s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684700/job/158645232709
- `Maven / workflow-service`: pass (1m54s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684700/job/158645233317
- `contracts-and-broker`: pass (1m6s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51350684596/job/158645232125

## Security and privacy

- **Fail-closed default**: Ordinary citizen submissions never transmit photographs or descriptions to Gemini automatically. Citizen consent alone is never accepted as proof of anonymization.
- **Role & scope enforcement**: Only enabled `MANAGER` (within department scope) or `ADMIN` accounts may view or submit external AI approvals. `CITIZEN` and `AGENT` receive `403`.
- **Cryptographic content binding**: Approval records bind to exact photo SHA-256 hashes and normalized description SHA-256. Both `workflow-service` and `ai-service` (re-hashing live MinIO bytes before any external call) enforce this binding and fail closed (`APPROVAL_INVALIDATED_CONTENT_CHANGED`, 0 Gemini calls) on any discrepancy.
- **Minimal external payload**: Never transmits `userId`, citizen names/emails, credentials, precise GPS coordinates, or private MinIO URLs to Gemini. Strips image EXIF/GPS metadata and applies regex text redaction as defense-in-depth on top of explicit human non-sensitive review.
- **Internal machine trust boundary**: `/internal/workflow/external-ai-requests/pending` accepts only short-lived RS256 machine JWTs (`aud=civicsignal-workflow-ai`, `scope=workflow:ai-reassessment`), disabled by default unless `CIVICSIGNAL_AI_REASSESSMENT_ENABLED=true`.
- **Secrets hygiene**: No API keys, credentials, DPAPI files, datasets, or model weights are committed.

## Blockers and integration

- **Coordination**: Coordinated in Issue #23 (`#issuecomment-7994469515`) confirming zero file overlap with Codex's `feature/municipal-maps` branch (Issue #17).
- **Required configuration names (academic/local testing)**:
  - `workflow-service`: `CIVICSIGNAL_AI_REASSESSMENT_ENABLED=true`, `AI_WORKLOAD_PUBLIC_JWK_FILE=<path>`
  - `ai-service` worker: `AI_WORKFLOW_URL=<workflow-service-url>`, `AI_WORKFLOW_TIMEOUT_SECONDS=10`, `AI_WORKLOAD_PRIVATE_JWK_FILE=<path>`, `GEMINI_ENABLED=true`, `AI_WORKER_ALLOW_EXTERNAL_GEMINI=true`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `GEMINI_API_KEY=<secret>`
- **Scope reminder**: Intended for local academic testing with non-sensitive reviewed fixtures; Issue #21 remains open for future dedicated local severity model training. Do not merge automatically; awaiting `@yazidixon` review and green hosted CI.

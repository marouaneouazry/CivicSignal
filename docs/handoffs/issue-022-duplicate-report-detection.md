# Issue 022 — Duplicate report detection (PostGIS, SHA-256, optional Gemini comparison, Workflow & Dashboard review)

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/22 (coordination comment: https://github.com/marouaneouazry/CivicSignal/issues/22#issuecomment-7965259322)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/73
- Responsible developer / reviewer: `@marouaneouazry` / `@yazidixon`
- Branch and base develop SHA: `feature/duplicates` based on `origin/develop` (`faf5374`, preserving PR #72 citizen map improvements)
- Status and date (verify live): Ready for review — 2026-12-22

## Implementation and decisions

Implements Architecture v2.1 (EF07, CU-05, D7) and [API-CONTRACTS.md](../API-CONTRACTS.md) duplicate detection for the CivicSignal academic functional prototype without modifying EfficientNet-B0 classification (`D:\CivicSignal\models\classification\v1`, `CPUExecutionProvider`, `ORT_ENABLE_EXTENDED`), Gemini severity assessment, or local MAD repair cost estimation:

1. **Report-owned PostGIS geographic candidate selection (`backend/report-service`):**
   - Added indexed `ST_DWithin` query `ReportRepository.findDuplicateCandidates` (configurable defaults: `100 m` radius, `30 days` window, capped to max `3` Gemini comparison candidates in AI service).
   - Excludes the source report itself, `REJECTED` reports, and `RESOLVED` reports; **retains category disagreements** because citizen and AI classifications may be inaccurate.
   - Exposed `GET /reports/nearby` via `NearbyCandidateController`, protected by a dedicated RS256 internal machine-token security filter chain (`AiWorkloadSecurity`, `@ConditionalOnProperty("civicsignal.ai-nearby.enabled")`, `iss=https://civicsignal.internal/ai`, `aud=civicsignal-report-ai`, `sub=ai-service`, `scope=reports:nearby`). User JWTs receive 401/403 and Gateway keeps `GET /api/reports/nearby` set to `denyAll()`.
   - Response omits `user_id` and absolute `latitude`/`longitude` coordinates (returning only relative `distanceMeters`, `createdAt`, `status`, `categoryCode`, `citizenCategoryCode`, `description`, and `imageKeys`).

2. **Local exact-image SHA-256 matching & ranking (`ai-service/app/duplicates.py`):**
   - Computes local SHA-256 digests across all authorized report photographs (`compute_image_sha256_hashes`, `compare_exact_image_hashes`). Multi-photo reports are supported; exact matches are recorded as strong supporting evidence only (`supportingEvidenceOnly: true`) and never auto-confirm duplication.
   - Ranks PostGIS candidates (`rank_duplicate_candidates`) by distance (55%), temporal proximity (30%), and category agreement bonus (15%) while keeping category disagreements eligible.

3. **Optional fail-closed Gemini multimodal comparison (`ai-service/app/duplicates.py`):**
   - Separate module reusing `google-genai` SDK and configured `gemini-3.5-flash-lite` model with an explicit `types.Schema` wire schema (`build_gemini_duplicate_schema`) and strict local Pydantic v2 validation (`GeminiRawDuplicateOutput`).
   - **Disabled by default** (`DUPLICATE_GEMINI_ENABLED=false`) and enforces the **dual-report fail-closed privacy gate**: BOTH source and candidate reports must explicitly carry `external_processing_approved=True` with `approval_basis` in `{"SYNTHETIC_FIXTURE", "MANUALLY_REVIEWED_NON_SENSITIVE"}`. If either report lacks approval, Gemini is skipped (`EXTERNAL_PROCESSING_NOT_APPROVED`) and local geographic + exact-image evidence is preserved for manual review.
   - Sends only metadata-stripped resized images, sanitized descriptions wrapped as untrusted data, reported categories, and coarse relative distance/elapsed time; never transmits absolute coordinates, citizen identities, credentials, or private MinIO URLs/keys.
   - Returns `LIKELY_DUPLICATE`, `POSSIBLE_DUPLICATE`, `DIFFERENT_INCIDENT`, or `INSUFFICIENT_EVIDENCE` plus similarities, differences, environmental context, explanation, uncertainty notes, missing information, `calibratedProbability: false`, and `requiresManualReview: true`.
   - Exposes `POST /ai/similarity` and reports duplicate configuration under `GET /ai/models`.

4. **Resilient asynchronous integration (`ai-service/app/worker.py`, `app/events.py`):**
   - Integrates `DuplicateDetectionService` inside an isolated `try/except` block in `AIAnalysisWorker`: duplicate detection failures, Report service outages, or Gemini timeouts never block ordinary EfficientNet classification, severity assessment, MAD cost estimation, or `AIAnalysisCompleted` publication.
   - Preserves idempotent SQLite ledger deduplication, bounded retries, DLQ routing, and keeps the persistent RabbitMQ backlog untouched.

5. **Workflow persistence, non-destructive canonical linking & review API (`backend/workflow-service`, `backend/api-gateway`):**
   - Added Flyway migration `V7__duplicate_candidates.sql` creating:
     - `workflow.duplicate_candidates` with generated ordered pair columns (`pair_report_a`, `pair_report_b`) and `UNIQUE (pair_report_a, pair_report_b)` plus `CHECK (source_report_id <> candidate_report_id)` to prevent duplicate unordered pairs and self-links.
     - `workflow.duplicate_links` for non-destructive canonical report relationships (preserving citizen ownership and original reports; never auto-deleting, auto-merging, or auto-rejecting).
     - `workflow.duplicate_review_audit` for immutable reviewer/timestamp/decision/reason history.
   - `WorkflowDuplicateService` ingests `duplicateCandidates` from `AIAnalysisCompleted` without overwriting already reviewed decisions; provides `GET /workflow/cases/{id}/duplicates`, `POST /workflow/duplicates/{id}/merge`, and `POST /workflow/duplicates/{id}/dismiss` restricted to live `MANAGER`/`ADMIN` roles (enforced in both Gateway and Workflow).
   - Handles repeated requests idempotently, locks candidate rows (`FOR UPDATE`) against concurrent merge/dismiss races, prevents circular/chained merge graphs (409), and emits contract-valid v1 `DuplicatesMerged` events (`workflow.duplicates.merged`) via `workflow.event_outbox`.

6. **Municipal Dashboard review UI (`frontend/projects/dashboard`):**
   - Added standalone `ReportDuplicates` component (`report-duplicates.ts` / `report-duplicates.html`) inside the report detail view for `MANAGER`/`ADMIN` only (hidden from agents).
   - Displays candidate details & authorized photos, exact French labels (`Doublons potentiels`, `Rapport similaire`, `Distance entre les signalements`, `Analyse comparative`, `Éléments similaires`, `Différences observées`, `Confirmer le doublon`, `Écarter le doublon`), exact SHA-256 matching evidence, Gemini comparison reasoning, confirm/dismiss controls, canonical link banner, and audit trail.

## Affected files, contracts and migrations

- **Report Service (`backend/report-service` — owner `@yazidixon`, coordinated on Issue #22):**
  - `src/main/java/ma/civicsignal/reportservice/repository/ReportRepository.java` (additive `findDuplicateCandidates`; existing `findNearby` unchanged)
  - `src/main/java/ma/civicsignal/reportservice/repository/AttachmentRepository.java` (`findObjectKeysByReportIds`)
  - `src/main/java/ma/civicsignal/reportservice/config/AiWorkloadSecurity.java` (new, opt-in via `civicsignal.ai-nearby.enabled=true`)
  - `src/main/java/ma/civicsignal/reportservice/controller/NearbyCandidateController.java` (new internal `GET /reports/nearby`)
  - `src/test/java/ma/civicsignal/reportservice/NearbyCandidatesTest.java` (new Testcontainers PostGIS suite)
- **AI Service (`ai-service` — owner `@marouaneouazry`):**
  - `app/duplicates.py` (new), `app/settings.py`, `app/schemas.py`, `app/events.py`, `app/worker.py`, `app/main.py`
  - `requirements.txt` (added `cryptography>=42.0,<47.0` for RS256 workload JWT signing)
  - `tests/test_duplicates.py` (new), `docs/HYBRID_AI_SETUP.md`
- **Workflow Service (`backend/workflow-service` — owner `@yazidixon`, coordinated on Issue #22):**
  - `src/main/resources/db/migration/V7__duplicate_candidates.sql` (additive migration)
  - `src/main/java/ma/civicsignal/workflowservice/service/WorkflowDuplicateService.java` (new)
  - `src/main/java/ma/civicsignal/workflowservice/dto/WorkflowDtos.java`
  - `src/main/java/ma/civicsignal/workflowservice/messaging/WorkflowEventEffect.java`
  - `src/main/java/ma/civicsignal/workflowservice/controller/WorkflowReviewController.java`
  - `src/main/java/ma/civicsignal/workflowservice/config/ApiAuthorizationConfiguration.java`
  - `src/test/java/ma/civicsignal/workflowservice/WorkflowDuplicateReviewTest.java` (new Testcontainers PostgreSQL suite)
- **API Gateway (`backend/api-gateway`):**
  - `src/main/java/ma/civicsignal/apigateway/config/GatewayAuthorizationConfiguration.java` (`GET /api/workflow/cases/{id}/duplicates` for `MANAGER`/`ADMIN`)
  - `src/test/java/ma/civicsignal/apigateway/GatewayAuthorizationTest.java`
- **Municipal Dashboard (`frontend/projects/dashboard`):**
  - `src/app/report-duplicates.ts` (new), `src/app/report-duplicates.html` (new)
  - `src/app/dashboard-api.ts`, `src/app/report-detail-text.ts`, `src/app/report-detail.ts`, `src/app/report-detail.html`, `src/app/report-detail.spec.ts`
- **Config & CI:**
  - `.env.example`, `.github/workflows/python.yml` (added `test_duplicates.py` job step)

**Event & API compatibility / rollout order:**
- Fully backward compatible: `AIAnalysisCompleted` adds optional `duplicateCandidates` and `duplicateDetectionStatus` alongside existing v1 `possibleDuplicate` and `similarReports` fields; `DuplicatesMerged` emits the existing v1 schema already consumed by `notification-service`.
- Safe rollout order: (1) Workflow Service (applies `V7__duplicate_candidates.sql`), (2) Report Service + API Gateway, (3) AI Service, (4) Dashboard frontend.

## Tests and CI

### 1. Local Standalone & Containerized Unit/Integration Tests
- **Report Service (Testcontainers PostGIS 17):**
  - `.\mvnw.cmd -f backend\report-service\pom.xml test -Dtest=NearbyCandidatesTest` → `PASS` (RS256 workload auth, 401/403 rejection for user/wrong-scope JWTs, radius, 30-day window, excluded statuses, kept category disagreements, omitted PII/coordinates).
- **Workflow Service (Testcontainers PostgreSQL 17):**
  - `.\mvnw.cmd -f backend\workflow-service\pom.xml test -Dtest=WorkflowDuplicateReviewTest,WorkflowHybridEventTest` → `3/3 PASS` (V7 schema, pair dedup, self-link ignored, 403 for AGENT/CITIZEN, idempotent non-destructive merge + `DuplicatesMerged` outbox, 409 on dismiss-after-merge and circular chains, late-AI non-overwrite, concurrent merge-vs-dismiss resolving cleanly to `[200, 409]`).
- **API Gateway:**
  - `.\mvnw.cmd -f backend\api-gateway\pom.xml test -Dtest=GatewayAuthorizationTest` → `PASS`.
- **AI Service (Python 3.12):**
  - `python -m compileall -q ai-service/app ai-service/tests ai-service/training` → exit `0`.
  - Unit suites (`test_dataset_prep.py`, `test_classification.py`, `test_inference.py`, `test_hybrid_ai.py`, `test_duplicates.py`) → `68/68 PASS` (includes real `google.genai._transformers.t_schema` wire-schema validation, dual-report privacy gate, multi-photo SHA-256, ranking, Gemini failure modes, resilient worker, `/ai/similarity`).
  - Live FastAPI smoke test (`test_health.py` on `127.0.0.1:18087`) → `1/1 PASS`.
- **RabbitMQ Contracts & Broker:**
  - `python -m unittest discover -s infrastructure/rabbitmq -p "test_*.py" -v` → `15/15 PASS`.
- **Angular Build & Unit Tests (verified on `faf5374`, preserving PR #72):**
  - `npm run build` (`shared`, `portal`, `dashboard`) → `PASS`.
  - `npm test -- shared --watch=false`, `dashboard`, `portal` → `PASS` (including PR #72 `incident-location` and `location-geocoder` specs + new `ReportDuplicates` French label and agent-hiding spec).

### 2. Disposable End-to-End Async Integration
Executed against disposable Docker PostgreSQL/PostGIS, RabbitMQ, and MinIO containers with live `report-service`, `workflow-service`, and `notification-service` Spring Boot processes plus real CPU EfficientNet-B0 ONNX (`D:\CivicSignal\models\classification\v1`) and RS256 `ReportNearbyClient`:
- **PASS 1:** Report A processed cleanly through real EfficientNet-B0 ONNX (no prior candidates).
- **PASS 2:** Report B at 13.31 m with identical photo detected Report A via real PostGIS + RS256 JWT + MinIO SHA-256 (`exactImageMatch=True`, fail-closed privacy gate skipped Gemini with `0` external calls).
- **PASS 3:** Authorized manager merge recorded non-destructive canonical link, immutable audit entry, and `DuplicatesMerged` was consumed cleanly by `notification-service` (`notification.dlq=0`).
- **PASS 4:** Distinct nearby report dismissed cleanly with audit record.
- **PASS 5:** Distant report (500 m > 100 m radius) excluded by PostGIS (`0` duplicate candidates).
- All disposable containers were removed; persistent containers (`civicsignal-postgres-1`, `civicsignal-rabbitmq-1`, `civicsignal-minio-1`) were never touched.

### 3. Live Gemini (`gemini-3.5-flash-lite`) Evaluation on Synthetic Report Pairs
Executed separately in Marouane's local PowerShell environment with `GEMINI_API_KEY` set (never logged or committed) using 8 manually labeled non-sensitive synthetic report pairs (4 `DUPLICATE`, 4 `NOT_DUPLICATE`) with dual-report `SYNTHETIC_FIXTURE` approval, plus 3 negative controls:

| Pair ID | Scenario | Ground Truth | SHA-256 Match | Gemini Assessment | Latency (ms) |
|---|---|---|---:|---|---:|
| `pos_01_identical_pothole` | Identical pothole photo (8 m, 15 min) | `DUPLICATE` | `true` | `LIKELY_DUPLICATE` | `5560.75` |
| `pos_02_perspective_pothole` | Re-framed/lit same pothole (12 m, 2 h) | `DUPLICATE` | `false` | `LIKELY_DUPLICATE` | `12435.75` |
| `pos_03_category_disagreement_streetlight` | Same broken lamp, `STREETLIGHT` vs `WASTE` (15 m, 1 h) | `DUPLICATE` | `false` | `LIKELY_DUPLICATE` | `3265.74` |
| `pos_04_perspective_waste` | Re-framed same waste pile (10 m, 30 min) | `DUPLICATE` | `false` | `LIKELY_DUPLICATE` | `4193.06` |
| `neg_01_distinct_potholes_same_street` | Two distinct potholes on same street (30 m, 3 h) | `NOT_DUPLICATE` | `false` | `DIFFERENT_INCIDENT` | `5130.65` |
| `neg_02_pothole_vs_waste` | Pothole vs nearby waste pile (35 m, 4 h) | `NOT_DUPLICATE` | `false` | `DIFFERENT_INCIDENT` | `6363.23` |
| `neg_03_streetlight_vs_clean_street` | Broken lamp vs clean street (25 m, 1 d) | `NOT_DUPLICATE` | `false` | `DIFFERENT_INCIDENT` | `3423.29` |
| `neg_04_waste_vs_streetlight` | Waste pile vs broken lamp (40 m, 2 d) | `NOT_DUPLICATE` | `false` | `DIFFERENT_INCIDENT` | `2870.41` |

- **Coverage & Reliability:** `8/8` valid decisive assessments (`evaluationCoverage = 1.0`), `0` abstentions (`INSUFFICIENT_EVIDENCE`), `0` blocked/failed calls.
- **Screening Metrics (`LIKELY_DUPLICATE | POSSIBLE_DUPLICATE`):** `TP=4, FP=0, TN=4, FN=0`, `Precision=1.0000`, `Recall=1.0000`, `F1=1.0000`, `Accuracy=1.0000`.
- **Strict Metrics (`LIKELY_DUPLICATE` only):** `TP=4, FP=0, TN=4, FN=0`, `Precision=1.0000`, `Recall=1.0000`, `F1=1.0000`, `Accuracy=1.0000`.
- **API Latency (8 assessed calls):** `min = 2,870.41 ms`, `mean = 5,405.36 ms`, `max = 12,435.75 ms`.
- **Negative Controls (3/3 PASS):**
  - `unapprovedCandidateBlocked`: `EXTERNAL_PROCESSING_NOT_APPROVED` (`failureStage="privacy_gate"`, `assessment=null`, `sourceExternalApproved=true`, `candidateExternalApproved=false`).
  - `invalidApprovalBasisBlocked`: `EXTERNAL_PROCESSING_NOT_APPROVED` (`failureStage="privacy_gate"`, `assessment=null`).
  - `missingImageInsufficientEvidence`: `INSUFFICIENT_EVIDENCE` (`diagnosticCode="MISSING_IMAGES"`, no Gemini call).
- **Honest Evaluation Limitations:**
  - Small synthetic sample size (`N=8`: 4 positive, 4 negative); metrics are not statistically representative of real Moroccan urban field submissions.
  - Non-identical positive pairs were constructed via deterministic crop/rotation/lighting transforms rather than independent multi-angle field photographs taken by different citizens.
  - Gemini output is an uncalibrated assisted assessment (`calibratedProbability: false`); municipal human review remains mandatory for all confirmations and dismissals.

### 4. Hosted CI (PR #73 — 10/10 PASS on commit `32c6770`)
- `Angular build and unit tests`: `pass` (42 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292510/job/157999997715
- `FastAPI checks and HTTP smoke test`: `pass` (25 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292474/job/157999997362
- `contracts-and-broker`: `pass` (1 m 6 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292448/job/157999997288
- `Maven / api-gateway`: `pass` (31 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292452/job/157999998822
- `Maven / auth-service`: `pass` (1 m 12 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292452/job/157999998915
- `Maven / eureka-server`: `pass` (16 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292452/job/157999998374
- `Maven / notification-service`: `pass` (1 m 18 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292452/job/157999998770
- `Maven / report-service`: `pass` (1 m 42 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292452/job/157999998711
- `Maven / workflow-service`: `pass` (1 m 28 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51159292452/job/157999998663
- `GitGuardian Security Checks`: `pass` (1 s)

## Security and privacy

- **Fail-closed dual-report privacy gate:** External Gemini duplicate comparison is disabled by default (`DUPLICATE_GEMINI_ENABLED=false`) and requires explicit non-sensitive approval (`SYNTHETIC_FIXTURE` or `MANUALLY_REVIEWED_NON_SENSITIVE`) for **both** the source and candidate reports. Unapproved citizen reports always skip Gemini and preserve local PostGIS + SHA-256 evidence for manual review.
- **No PII or precise coordinates sent externally:** Absolute coordinates, `userId`, credentials, and private MinIO keys/URLs stay strictly local. Only coarse relative distance/elapsed time, sanitized descriptions (explicitly marked untrusted), and metadata-stripped photos leave the host when dual-approved.
- **Internal workload trust boundary:** `GET /reports/nearby` requires a short-lived (≤ 60 s) RS256 machine JWT (`scope=reports:nearby`) and remains denied at the API Gateway (`GET /api/reports/nearby` → `denyAll()`).
- **No secrets or datasets committed:** `GEMINI_API_KEY`, JWK keypairs, model weights, and photos remain strictly outside Git.
- **Human-in-the-loop invariant:** AI never deletes, merges, or rejects reports; confirmation and dismissal require live `MANAGER`/`ADMIN` authority and write immutable audit entries.

## Blockers and integration

- **External configuration names (values kept outside Git):**
  - AI Service: `DUPLICATE_DETECTION_ENABLED` (default `true`), `DUPLICATE_RADIUS_METERS` (default `100`), `DUPLICATE_TIME_WINDOW_DAYS` (default `30`), `DUPLICATE_MAX_CANDIDATES` (default `3`), `DUPLICATE_GEMINI_ENABLED` (default `false`), `AI_REPORT_URL`, `AI_WORKLOAD_PRIVATE_JWK_FILE`, `GEMINI_API_KEY`, `GEMINI_MODEL` (`gemini-3.5-flash-lite`), `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_RETRIES`.
  - Report Service: `CIVICSIGNAL_AI_NEARBY_ENABLED` (default `false`), `AI_WORKLOAD_PUBLIC_JWK_FILE`.
- **Separate open work preserved:** Issue #21 remains open for dedicated trained severity estimation; the persistent RabbitMQ backlog remains untouched.
- **Review & merge:** Awaiting `@yazidixon`'s review and green hosted CI; do not merge automatically.

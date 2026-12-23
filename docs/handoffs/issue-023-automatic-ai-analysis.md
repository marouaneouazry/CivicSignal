# Issue #23 — Automatic hybrid AI analysis in local academic mode (`ACADEMIC_AUTO`)

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/23 (follow-up extending asynchronous hybrid AI integration for controlled local academic testing)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/78
- Responsible developer / reviewer: Marouane (`@marouaneouazry`) / Yazid (`@yazidixon`)
- Branch and base develop SHA: `feature/automatic-ai-analysis` based on `origin/develop` (`9975e41`, including merged PRs #75, #76, and #77)
- Status and date (verify live): PR #78 open for `@yazidixon` review, 10/10 hosted CI checks passed on `ea317c6`, live E2E verified on standard local stack (2026-12-23)

## Implementation and decisions

Introduces an explicit opt-in **`AI_EXTERNAL_PROCESSING_MODE`** configuration (`MANUAL_APPROVAL` safe default; `ACADEMIC_AUTO` for controlled local academic testing with non-sensitive data only) so newly submitted consented test reports automatically execute the full asynchronous hybrid AI pipeline (EfficientNet-B0 + Gemini severity + indicative MAD repair cost + PostGIS/SHA-256/Gemini duplicate comparison) without requiring the municipal manager to complete three approval checkboxes for each report.

1. **Report Service (`backend/report-service`) & API Gateway (`backend/api-gateway`)**:
   - Added additive Flyway migration `V7__external_ai_consent.sql` adding `external_ai_consent boolean NOT NULL DEFAULT false` and `external_ai_consent_basis varchar(48)` on `report.reports`, preserving all existing reports untouched.
   - Added authenticated endpoint `GET /api/reports/ai-processing-policy` (`GET /reports/ai-processing-policy`) returning `{ mode, academicAutoEnabled, consentBasis }`.
   - Added optional `externalAiConsent` on `SubmitReport`; `CitizenReportService` records `external_ai_consent=true` and `external_ai_consent_basis=ACADEMIC_TEST_PARTICIPANT_CONSENT` **only** when `AI_EXTERNAL_PROCESSING_MODE=ACADEMIC_AUTO` and `externalAiConsent == true` (never falsely labeling uploads as `MANUALLY_REVIEWED_NON_SENSITIVE` or `SYNTHETIC_FIXTURE`).
   - Updated `ReportOutbox` to emit additive `externalProcessingApproved: true` and `externalProcessingApprovalBasis: "ACADEMIC_TEST_PARTICIPANT_CONSENT"` in `ReportCreated` when consented, and updated `ReportRepository` / `NearbyCandidateController` (`/reports/nearby`) to project `externalProcessingApproved` and `externalApprovalBasis` (still omitting precise coordinates and `userId`) so dual-consented nearby reports receive automatic Gemini duplicate comparison.
2. **Citizen Portal (`frontend/projects/portal`)**:
   - `SubmissionPage` queries `GET /api/reports/ai-processing-policy`. In `ACADEMIC_AUTO` mode, renders `[data-testid="academic-external-ai-notice"]` with a concise French academic testing notice explaining external AI processing (Gemini) on non-sensitive test data and an explicit opt-in checkbox (unchecked by default) with a local-only fallback notice when declined. Completely hidden in default `MANUAL_APPROVAL` mode.
3. **Python AI Service & Worker (`ai-service/app/`)**:
   - Added `ACADEMIC_CONSENT_APPROVAL_BASIS = "ACADEMIC_TEST_PARTICIPANT_CONSENT"` and `allowed_approval_bases_for_mode(mode)` in `anonymizer.py`, plus `external_processing_mode` (`AI_EXTERNAL_PROCESSING_MODE`, defaulting to `MANUAL_APPROVAL`) in `settings.py`.
   - Updated `severity.py`, `duplicates.py` (including reading `externalProcessingApproved`/`externalApprovalBasis` in `ReportNearbyClient.fetch_nearby`), `worker.py`, `events.py`, and `main.py` (`/ai/models`):
     - In `ACADEMIC_AUTO`, consented reports (`ACADEMIC_TEST_PARTICIPANT_CONSENT`) run EfficientNet-B0, Gemini severity, MAD cost estimation, and dual-consented Gemini duplicate comparison automatically; declined reports (`externalProcessingApproved=false`) fail closed (`EXTERNAL_PROCESSING_NOT_APPROVED`) while retaining local EfficientNet and local PostGIS/SHA-256 duplicate evidence.
     - In default `MANUAL_APPROVAL` mode, `ACADEMIC_TEST_PARTICIPANT_CONSENT` is strictly rejected fail-closed.
     - Fixed `events.py` `parse_report_created_message` to accept isolated retry return routing key `ai-analysis` in addition to `ai`.
     - Emits additive `externalProcessingMode` in `AIAnalysisCompleted` envelopes.
4. **Workflow Service (`backend/workflow-service`) & Municipal Dashboard (`frontend/projects/dashboard`)**:
   - Updated `WorkflowDtos` (`Analysis.externalProcessingMode`, `ExternalAiApprovalView.processingMode`), `WorkflowReviewService`, and `WorkflowExternalAiService` (`@Value("${AI_EXTERNAL_PROCESSING_MODE:MANUAL_APPROVAL}")`).
   - In `ACADEMIC_AUTO`, `WorkflowExternalAiService` sets `canApprove=false`, `canRequestReassessment=false`, and `displayState` to `IN_PROGRESS`, `COMPLETED`, or `PARTIAL`; in `MANUAL_APPROVAL`, the full 3-checkbox operator review & hash-verification flow remains 100% preserved.
   - Updated `ReportDetailPage` to hide the 3-checkbox approval panel in `ACADEMIC_AUTO` mode, auto-poll while `IN_PROGRESS`, and display French automatic states (`Analyse en cours`, `Analyse terminée`, `Analyse partiellement disponible`) alongside `Validation municipale requise` whenever status is `AWAITING_VALIDATION`.
5. **Unified Local Development Scripts & Docs**:
   - Updated `infrastructure/local-dev/{LocalDev,Applications,Status}.ps1` to pass `AI_EXTERNAL_PROCESSING_MODE` from root `.env` (default `MANUAL_APPROVAL`) to `report-service`, `workflow-service`, `ai-service`, and `ai-worker`, and report `mode=<...>` in `Status.ps1`.
   - Updated `.env.example` (keeping `AI_EXTERNAL_PROCESSING_MODE=MANUAL_APPROVAL` as safe default), `docs/LOCAL-DEVELOPMENT.md`, and `ai-service/docs/HYBRID_AI_SETUP.md`.

## Affected files, contracts and migrations

- **Migration**: `backend/report-service/src/main/resources/db/migration/V7__external_ai_consent.sql` (additive columns with safe default `false` on `report.reports`).
- **Gateway & Report**:
  - `backend/api-gateway/src/main/java/ma/civicsignal/apigateway/config/GatewayAuthorizationConfiguration.java`
  - `backend/report-service/src/main/java/ma/civicsignal/reportservice/{config/ApiAuthorizationConfiguration,controller/CitizenReportController,controller/NearbyCandidateController,dto/SubmitReport,entity/Report,messaging/ReportOutbox,repository/ReportRepository,service/CitizenReportService}.java`
- **Workflow**:
  - `backend/workflow-service/src/main/java/ma/civicsignal/workflowservice/{dto/WorkflowDtos,service/WorkflowExternalAiService,service/WorkflowReviewService}.java`
- **AI Service**:
  - `ai-service/app/{anonymizer,duplicates,events,main,settings,severity,worker}.py`
- **Frontend**:
  - `frontend/projects/portal/src/app/{portal-reports-api,submission}.ts`, `frontend/projects/portal/src/app/submission.html`
  - `frontend/projects/dashboard/src/app/{dashboard-api,report-detail-text,report-detail}.ts`, `frontend/projects/dashboard/src/app/report-detail.html`
- **Local Dev, Config & Docs**:
  - `infrastructure/local-dev/{LocalDev,Applications,Status}.ps1`, `.env.example`, `docs/LOCAL-DEVELOPMENT.md`, `ai-service/docs/HYBRID_AI_SETUP.md`
- **Tests**:
  - `ai-service/tests/test_external_ai_approval.py`
  - `backend/api-gateway/src/test/java/ma/civicsignal/apigateway/GatewayAuthorizationTest.java`
  - `backend/report-service/src/test/java/ma/civicsignal/reportservice/{CitizenCategoryPreservationTest,NearbyCandidatesTest,ReportSchemaTest}.java`
  - `backend/workflow-service/src/test/java/ma/civicsignal/workflowservice/WorkflowExternalAiApprovalTest.java`
  - `frontend/projects/portal/src/app/portal-reports.spec.ts`
  - `frontend/projects/dashboard/src/app/report-detail.spec.ts`

## Tests and CI

### Automated suites (all passed locally)
- **Python AI unit suites + smoke**: **75/75** passed (`python -m unittest discover -s tests -p "test_*.py" -v` with `AI_TEST_URL=http://127.0.0.1:8002`, including `test_academic_auto_mode_runs_full_pipeline_and_preserves_fail_closed_controls`).
- **RabbitMQ contracts**: **6/6** passed (`infrastructure/rabbitmq/test_contracts.py`).
- **Java Maven**:
  - `backend/api-gateway`: **1/1** passed (`GatewayAuthorizationTest`).
  - `backend/report-service`: **19/19** passed (including `ReportSchemaTest` verifying Flyway `V1`–`V7`, `NearbyCandidatesTest`, `CitizenCategoryPreservationTest`, `CitizenCategoryMigrationTest`, `ReportApiTest`, `ReportPhotoStorageTest`).
  - `backend/workflow-service`: **12/12** passed (including `WorkflowExternalAiApprovalTest` verifying both `MANUAL_APPROVAL` and `ACADEMIC_AUTO`).
- **Angular**:
  - `npm run build` (`shared`, `portal`, `dashboard`): passed.
  - `ng test shared --watch=false`: **1/1** passed.
  - `ng test portal --watch=false`: **29/29** passed.
  - `ng test dashboard --watch=false`: **29/29** passed.

### Live end-to-end verification on standard local environment (`Restart.ps1 -Rebuild` + `Status.ps1` = `HEALTHY`)
- Configured `AI_EXTERNAL_PROCESSING_MODE=ACADEMIC_AUTO` in ignored root `.env` (preserving all existing credentials and NTFS ACLs) and ran `Restart.ps1 -Rebuild` + `Status.ps1`:
  - Report Flyway `V7__external_ai_consent.sql` applied cleanly (`success=t`) on persistent `civicsignal-postgres-1`.
  - All services healthy on standard ports (`4200`, `4201`, `8080`–`8084`, `8761`, `8002`), `ai-worker` on `civicsignal.ai-analysis.events`, `Gemini Provider available=True model=gemini-3.5-flash-lite duplicateGemini=True mode=ACADEMIC_AUTO`.
- Executed live Playwright browser verification on `http://localhost:4200` (registered fresh citizen `verify-auto-02417214@civicsignal-local.test`, verified French academic notice + opt-in checkbox initially unchecked, 0 page errors, 0 manager approval clicks):
  1. **Report 1 (`2f99e0cb-67b3-4cbc-bd1f-fa97f1ebf739`, case `9e173aed-fd32-4e20-96cc-d5b8cfff93b2`) — Consented + citizen/AI category disagreement**:
     - Citizen selected `WASTE` with informed permission checked (`external_ai_consent=t`, `ACADEMIC_TEST_PARTICIPANT_CONSENT`).
     - Automatic EfficientNet-B0: `POTHOLE` (`0.997699`), `categoryDisagreement.disagreement = true`.
     - Automatic real `gemini-3.5-flash-lite`: severity **`HIGH`** (`status=ASSESSED`, `calibrated=false`), French observable damage, justification, and recommended intervention.
     - Automatic indicative repair cost: **`533.00 – 1725.00 MAD`** (`available=true`, demo catalog).
     - Workflow transitioned automatically to `AWAITING_VALIDATION` (`validated_at = NULL`, never auto-validated/rejected).
  2. **Report 2 (`17330953-af5b-4757-ac0c-5edbe7c67a69`, case `d0aa2df8-cbfa-4892-a795-1f0e5c793c09`) — Consented nearby duplicate**:
     - Automatic EfficientNet-B0: `POTHOLE` (`0.997699`); real Gemini severity **`MEDIUM`**; indicative cost **`533.00 – 1835.00 MAD`**.
     - Automatic PostGIS + SHA-256 + real `gemini-3.5-flash-lite` multimodal duplicate comparison against Report 1: `distance_meters = 0`, `exact_image_match = true`, **`gemini_assessment = LIKELY_DUPLICATE`**, `gemini_status = ASSESSED`, `dualReportApprovalVerified = true`, `review_status = PENDING_REVIEW` (never auto-merged).
     - Earlier unconsented nearby report (`b5a92f83-...`) remained blocked (`EXTERNAL_PROCESSING_NOT_APPROVED`, `dualReportApprovalVerified = false`).
  3. **Report 3 (`68faa06f-14e8-4f66-ba9b-1e9d791d93e9`, case `a0d7c523-9c4b-452a-b170-2a7a76bb81d4`) — Declined permission negative control**:
     - Submitted with consent checkbox unchecked (`external_ai_consent=f`).
     - Local EfficientNet ran (`WASTE`, `0.585303`, disagreement with citizen `POTHOLE`); external Gemini severity and duplicate comparisons stayed blocked (`EXTERNAL_PROCESSING_NOT_APPROVED`, `predictedSeverity=null`, `costAvailable=false`, professional French fallback).
- **Legacy RabbitMQ queues**: Verified untouched (`civicsignal.ai.events`, `civicsignal.report.events`, `civicsignal.notification.dlq` all at `0` consumers).
- **Dashboard interactive manager inspection**: Login page verified on `http://localhost:4201/connexion` with 0 errors; existing staff credentials were not modified, so Marouane can directly inspect `/signalements/2f99e0cb-67b3-4cbc-bd1f-fa97f1ebf739`, `/signalements/17330953-af5b-4757-ac0c-5edbe7c67a69`, and `/signalements/68faa06f-14e8-4f66-ba9b-1e9d791d93e9` with his manager account.

### Hosted CI (PR #78, commit `ea317c6` — 10/10 passed)
- `Angular build and unit tests`: pass (41s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108645/job/158743865484
- `FastAPI checks and HTTP smoke test`: pass (31s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108402/job/158743864656
- `GitGuardian Security Checks`: pass (1s)
- `Maven / api-gateway`: pass (31s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108714/job/158743867493
- `Maven / auth-service`: pass (1m5s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108714/job/158743867078
- `Maven / eureka-server`: pass (12s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108714/job/158743867372
- `Maven / notification-service`: pass (1m19s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108714/job/158743867462
- `Maven / report-service`: pass (1m57s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108714/job/158743867587
- `Maven / workflow-service`: pass (1m44s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108714/job/158743866501
- `contracts-and-broker`: pass (1m3s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51379108761/job/158743865143

## Security, privacy and limitations

- `AI_EXTERNAL_PROCESSING_MODE` defaults safely to `MANUAL_APPROVAL` in `.env.example` and all services; `ACADEMIC_AUTO` is explicitly scoped to controlled local academic testing with non-sensitive data only.
- Participant consent is explicit opt-in (checkbox starts unchecked) and recorded honestly as `ACADEMIC_TEST_PARTICIPANT_CONSENT` — never mislabeled as `MANUALLY_REVIEWED_NON_SENSITIVE` or `SYNTHETIC_FIXTURE` — and rejected fail-closed whenever the service runs in `MANUAL_APPROVAL` mode.
- Image EXIF/GPS/XMP/IPTC metadata continues to be stripped; citizen identities (`userId`), precise coordinates, credentials, and private MinIO storage URLs are never sent to Gemini.
- AI outputs never automatically validate, reject, merge, or assign reports; municipal validation remains mandatory.
- Limitation: Metadata stripping and regex redaction do not detect or blur faces, license plates, or personal details inside arbitrary photographs, which is why `ACADEMIC_AUTO` carries an explicit non-sensitive data notice before submission and is not intended for production citizen deployments.

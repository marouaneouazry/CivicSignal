# Issue 023 / Hybrid AI (Part 1) — Optional Gemini Severity, Local MAD Cost Estimator, and Async AI Worker

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/23 (also prepares optional cost estimation #24 while keeping dedicated severity training #21 and duplicate detection #22 separate)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/68
- Responsible developer / reviewer: Marouane (`@marouaneouazry`, AI owner) / Yazid (`@yazidixon`, reviewer & RabbitMQ/Workflow/Cost owner)
- Branch and base develop SHA: `feature/ai-hybrid-severity-cost-worker` from `origin/develop` (`a62b928`, including merged PRs #65, #66, #67)
- Status and date (verify live): Ready for review — 2026-12-22

## Implementation and decisions

Implements Part 1 of the CivicSignal hybrid AI architecture strictly inside Marouane-owned `ai-service/` (plus opt-in `.env.example` placeholders and Python CI), preserving the verified EfficientNet-B0 ONNX classifier (`D:\CivicSignal\models\classification\v1`, `CPUExecutionProvider`, `ORT_ENABLE_EXTENDED`, temperature `1.90588`, threshold `0.40`, `model_version=efficientnet_b0_cls_v1`) completely intact.

1. **Category disagreement detection (`app/model_runtime.py`):**
   - Preserves `citizenCategoryCode`, EfficientNet `predictedCategory`, and calibrated `confidence` separately without overwriting citizen choices or auto-rejecting reports (`autoRejectReport=false`).
   - Detects `CATEGORY_MISMATCH` and `MODEL_PREDICTED_OTHER` disagreements and appends `CATEGORY_DISAGREEMENT` to `manualReviewReasons`.
2. **Optional, replaceable Gemini multimodal severity provider (`app/severity.py`, `app/anonymizer.py`):**
   - Uses official `google-genai` SDK and configurable Flash model (`GEMINI_MODEL=gemini-2.5-flash`), **disabled by default** (`GEMINI_ENABLED=false`).
   - **Fail-closed external processing gate:** Real external Gemini calls are blocked unless the input explicitly declares `externalProcessingApproved=true` AND `externalProcessingApprovalBasis` in `{SYNTHETIC_FIXTURE, MANUALLY_REVIEWED_NON_SENSITIVE}` (and for the async worker, `AI_WORKER_ALLOW_EXTERNAL_GEMINI=true` must also be enabled; defaults to `false`). Unapproved citizen inputs always preserve local EfficientNet classification and fall back to manual severity review (`EXTERNAL_PROCESSING_NOT_APPROVED`, zero Gemini calls).
   - Applies best-effort pre-processing (EXIF/GPS/XMP/IPTC metadata stripping + regex redaction of emails/phones/URLs/CINs/coordinates) and treats citizen text and image-embedded text strictly as untrusted data. Explicitly documents that metadata stripping and regex redaction are **NOT** complete image/text anonymization (visible faces, license plates, personal names, and identifying visual/textual details remain present unless manually reviewed or synthetic).
   - Enforces structured JSON output and strict Pydantic v2 validation aligned with `ai-service/training/docs/LABEL_RUBRIC.md`.
   - Never overrides EfficientNet classification, never sets Workflow priority, never authorizes intervention, and explicitly marks `calibratedProbability=false` and `isTemporaryAssistedProvider=true` (Issue #21 stays open for a dedicated trained severity model).
   - Safe manual-review fallback on disabled provider, missing key, privacy gate, timeout (bounded retries), quota/429, malformed JSON, or insufficient evidence — always preserving EfficientNet classification.
3. **Local indicative MAD repair cost estimation (`app/cost_estimation.py`, `app/catalogs/morocco_indicative_unit_prices_demo.json`):**
   - Deterministic local calculation over `materials`, `labor`, `equipment`, and `transport` in **MAD** using a configurable unit-price catalog (`AI_COST_CATALOG_PATH`).
   - Explicitly tagged `DEMONSTRATION_SYNTHETIC` / `authoritativeMarketPrices=false` / `approvedBudget=false` / `manualValidationStatus=REQUIRES_MANAGER_REVIEW`. Never invents authoritative Moroccan market prices or approved budgets.
   - Returns `available=false` (omitting bounds per `API-CONTRACTS.md`) when measurements/intervention types are missing, when category is `OTHER`, or when demo fallback is disabled without a verified catalog.
4. **FastAPI endpoints (`app/main.py`, `app/schemas.py`):**
   - Preserves `GET /ai/health`, `GET /ai/ready`, `GET /ai/models`, `POST /ai/classify`, `POST /ai/classify/upload`.
   - Adds optional hybrid parameters (`citizenCategoryCode`, `description`, `includeSeverity`, `includeCostEstimate`) and dedicated `POST /ai/severity` and `POST /ai/cost-estimate` endpoints.
5. **Opt-in asynchronous RabbitMQ AI worker (`app/events.py`, `app/worker.py`):**
   - Consumes `ReportCreated` from `civicsignal.ai.events`, loads private MinIO images, runs EfficientNet-B0 ONNX + disagreement check + optional Gemini severity + MAD cost, and publishes validated v1 `AIAnalysisCompleted` (with deterministic UUIDv5 `eventId`, nullable `predictedSeverity` when unavailable — never fabricated — and `imageEmbeddingReference: null` while duplicate detection Issue #22 stays separate) or `AIAnalysisFailed` after bounded 3 attempts.
   - Implements SQLite/in-memory `EventLedger` idempotency, manual `basic_ack`/`basic_reject(requeue=False)`, `civicsignal.retry` (`ai.2`/`ai.3`) -> DLQ routing, publisher confirms, and wall-clock job timeout. Never auto-started by FastAPI and never touches persistent RabbitMQ queues in tests.

## Affected files, contracts and migrations

- **Modified:** `ai-service/requirements.txt`, `ai-service/app/settings.py`, `ai-service/app/model_runtime.py`, `ai-service/app/schemas.py`, `ai-service/app/main.py`, `.env.example`, `.github/workflows/python.yml`.
- **Added:** `ai-service/app/anonymizer.py`, `ai-service/app/severity.py`, `ai-service/app/cost_estimation.py`, `ai-service/app/catalogs/morocco_indicative_unit_prices_demo.json`, `ai-service/app/events.py`, `ai-service/app/worker.py`, `ai-service/tests/test_hybrid_ai.py`, `ai-service/docs/HYBRID_AI_SETUP.md`, `docs/handoffs/issue-023-hybrid-ai-service.md`.
- **Unmodified:** Java services, Angular apps, RabbitMQ schemas/persistent queues (coordinated in Issue #23 comment for follow-up PRs B and C).

## Tests and CI

### Local verification (2026-12-22, Windows Python 3.12.10, `ai-service/` cwd)
- `python -m pip check` -> PASS
- `python -m compileall -q app tests training` -> PASS
- `python -m unittest discover -s tests -p test_dataset_prep.py -v` -> PASS (24/24)
- `python -m unittest discover -s tests -p test_classification.py -v` -> PASS (15/15)
- `python -m unittest discover -s tests -p test_inference.py -v` -> PASS (10/10)
- `python -m unittest discover -s tests -p test_hybrid_ai.py -v` -> PASS (11/11 mocked Gemini + fail-closed privacy-gating + MAD cost + category disagreement + disposable-broker worker tests; zero real Gemini API calls)
- Local Uvicorn + `test_health.py` -> PASS (1/1)

### Deferred / pending
- Live real Gemini Flash API verification with non-sensitive fixtures after Marouane sets `GEMINI_API_KEY` locally.
- Hosted CI: pending PR creation (will be recorded once checks pass).

## Security and privacy

- Zero API keys, credentials, weights, or private citizen photos committed.
- **Fail-closed privacy gate:** External Gemini processing never executes unless explicitly approved per input with `externalProcessingApproved=true` and `externalProcessingApprovalBasis` (`SYNTHETIC_FIXTURE` or `MANUALLY_REVIEWED_NON_SENSITIVE`), plus `AI_WORKER_ALLOW_EXTERNAL_GEMINI=true` for async worker events.
- Best-effort EXIF/GPS/XMP/IPTC stripping and regex redaction are explicitly documented as **not** complete image or text anonymization (visible faces, license plates, personal names, and identifying details are not automatically removed). Academic demo tests must use only non-sensitive synthetic or manually reviewed fixtures.
- Citizen descriptions and image-embedded text are explicitly isolated as untrusted input.

## Blockers and integration

- Coordination note posted on Issue #23 (`https://github.com/marouaneouazry/CivicSignal/issues/23#issuecomment-7958327870`) for `@yazidixon`.
- Companion PRs follow separately: Report citizen-category preservation (PR B) and RabbitMQ/Workflow/Notification/Dashboard hybrid integration (PR C).

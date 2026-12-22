# Chore — French AI fallback copy, sanitized diagnostics, and operator-approved synthetic fixture manifest

- Issue URL (or reason none): Follow-up chore for Issues #22 and #23 (academic demonstration finalization; no new issue created per `AGENTS.md`).
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/74
- Responsible developer / reviewer: `@marouaneouazry` / `@yazidixon`
- Branch and base develop SHA: `fix/ai-french-fallbacks-and-demo-gate` based on `origin/develop` (`9808a2c`)
- Status and date (verify live): Ready for review — 2026-12-22

## Implementation and decisions

Addresses user-facing fallback messaging and safe asynchronous Gemini demonstration support while strictly preserving the fail-closed privacy gate for ordinary citizen submissions, EfficientNet-B0 classification, and existing Workflow priority/review rules:

1. **Fail-closed operator-approved synthetic fixture manifest (`ai-service/app/anonymizer.py`, `settings.py`, `worker.py`, `duplicates.py`):**
   - Added optional `AI_APPROVED_SYNTHETIC_MANIFEST_FILE` (`ApprovedSyntheticFixtureRegistry`, disabled/empty by default).
   - When `AI_WORKER_ALLOW_EXTERNAL_GEMINI=true`, an async `ReportCreated` event (or nearby duplicate candidate) without explicit event-level approval is approved for external Gemini processing **only if BOTH** every uploaded photograph SHA-256 **and** the exact normalized description SHA-256 match an operator-approved entry (`SYNTHETIC_FIXTURE` or `MANUALLY_REVIEWED_NON_SENSITIVE`).
   - Ordinary citizen submissions (non-allowlisted photos, custom descriptions, or mixed photo batches) continue to fail closed (`EXTERNAL_PROCESSING_NOT_APPROVED`, `0` external calls), retaining local EfficientNet-B0 classification and manual review.
   - Dual-report approval remains strictly enforced for duplicate Gemini comparison (`DUPLICATE_GEMINI_ENABLED=true`).

2. **Professional French user-facing fallback copy + sanitized internal diagnostics (`ai-service/app/severity.py`, `cost_estimation.py`, `duplicates.py`):**
   - Translated all user-facing AI fallback messages (`justification`, `uncertaintyNotes`, `missingInformation`, `explanation`, `informationRequiringConfirmation`) into professional French for municipal staff.
   - Removed all environment variable names (`GEMINI_ENABLED`, `GEMINI_API_KEY`, `DUPLICATE_GEMINI_ENABLED`), raw HTTP codes, SDK/Pydantic jargon, and raw exception strings from user-facing outputs.
   - Added French narrative output guidance to Gemini system instructions while preserving exact schema enum values (`LOW`/`MEDIUM`/`HIGH`/`CRITICAL`/`UNAVAILABLE`, `LIKELY_DUPLICATE`/etc., catalog `item_code`s).
   - Preserved detailed sanitized diagnostics (`status`, `diagnosticCode`, `failureStage`, `diagnosticDetail`, `model`) in internal Python logs (`civicsignal.ai.severity`, `civicsignal.ai.duplicates`) without logging secrets or untrusted citizen text.

3. **Defensive French fallback sanitization in Municipal Dashboard (`frontend/projects/dashboard`):**
   - Added status-based French fallback mapping and technical-string scrubbing in `report-detail-text.ts`, `report-detail.ts`, `report-detail.html`, `report-duplicates.ts`, and `report-duplicates.html`.
   - Ensures previously persisted analyses from earlier offline/disabled runs never expose `GEMINI_ENABLED=false` or English technical diagnostics to municipal users while rendering genuine `ASSESSED` Gemini analyses faithfully.

4. **Reanalysis vs. fresh submission decision (preserving existing review decisions):**
   - By design, `WorkflowStateMachine` only accepts `AIAnalysisCompleted` while a case is `UNDER_ANALYSIS` to prevent late AI outcomes from overwriting staff review decisions.
   - Existing academic demo cases (including the `RESOLVED` case `3b61bb81-...`) were therefore preserved untouched; fresh approved non-sensitive synthetic reports were submitted through the real asynchronous `POST /reports` → RabbitMQ → `AIAnalysisWorker` → `workflow-service` pipeline to persist genuine `gemini-3.5-flash-lite` results alongside a live unapproved citizen negative control.

## Affected files, contracts and migrations

- **AI Service (`ai-service`):**
  - `app/anonymizer.py` (`ApprovedSyntheticFixtureRegistry`, `normalize_description_for_hash`, `compute_description_sha256`)
  - `app/settings.py` (`AI_APPROVED_SYNTHETIC_MANIFEST_FILE`)
  - `app/severity.py` (French user-facing fallbacks, internal sanitized diagnostic logging, French narrative prompt instruction)
  - `app/cost_estimation.py` (French unavailable/disclaimer/assumption strings)
  - `app/duplicates.py` (French fallbacks, internal sanitized diagnostic logging, manifest support for dual-approved synthetic candidates)
  - `app/worker.py` (wires `ApprovedSyntheticFixtureRegistry` into worker and `DuplicateDetectionService`)
  - `tests/test_hybrid_ai.py`, `tests/test_duplicates.py` (regression tests for French fallbacks, zero env-var leakage, internal diagnostic logs, and strict photo+description manifest gating)
  - `docs/HYBRID_AI_SETUP.md`
- **Municipal Dashboard (`frontend/projects/dashboard`):**
  - `src/app/report-detail-text.ts`, `src/app/report-detail.ts`, `src/app/report-detail.html`
  - `src/app/report-duplicates.ts`, `src/app/report-duplicates.html`
  - `src/app/report-detail.spec.ts` (regression test verifying legacy `GEMINI_ENABLED=false` / `DUPLICATE_GEMINI_ENABLED=false` payloads render clean French)
- **Configuration example:** `.env.example` (added `AI_APPROVED_SYNTHETIC_MANIFEST_FILE=`)
- **Database / API / Event contracts:** No database migrations, no breaking REST/event schema changes, no changes to Java services or priority rules.

## Tests and CI

### 1. Local Automated Unit & Build Checks
- **Python AI (`ai-service`):**
  - `python -m compileall -q app tests training` → exit `0`.
  - `test_dataset_prep.py` (`24/24`), `test_classification.py` (`15/15`), `test_inference.py` (`10/10`), `test_hybrid_ai.py` (`13/13`), `test_duplicates.py` (`8/8`) → `70/70 PASS`.
  - Live Uvicorn smoke test (`test_health.py` on `127.0.0.1:18087`) → `1/1 PASS`.
- **Angular (`frontend`):**
  - `npm run build` (`shared`, `portal`, `dashboard`) → `PASS`.
  - `npm test -- shared --watch=false` (`1/1`), `dashboard` (`21/21`), `portal` (`28/28`) → `50/50 PASS`.

### 2. Isolated Academic Demo Live Verification (Real Async RabbitMQ + `gemini-3.5-flash-lite`)
Verified against the running isolated Academic Demo (`cs-projection-f0cddae112ae-demo-{db,broker,minio}` with Windows current-user DPAPI-encrypted `gemini.dpapi`; original persistent `civicsignal-*` containers untouched):
- **4 explicitly approved non-sensitive synthetic reports** completed the real asynchronous `POST /reports` → RabbitMQ `ReportCreated` → `AIAnalysisWorker` → `gemini-3.5-flash-lite` → `AIAnalysisCompleted` → Workflow pipeline:
  - Pothole primary (`2293048f-...`): EfficientNet `POTHOLE` (99.6%), Gemini `MEDIUM` (`ASSESSED`), French justification/intervention, indicative cost `515.00–1620.00 MAD` (4 lines).
  - Pothole duplicate (`883073ff-...`): EfficientNet `POTHOLE` (99.6%), Gemini `MEDIUM` (`ASSESSED`), indicative cost `515.00–1620.00 MAD` (4 lines), **live Gemini duplicate comparison** vs `2293048f-...` (`11.09 m`, `exactImageMatch=true`, `geminiStatus=ASSESSED`, `geminiAssessment=LIKELY_DUPLICATE`, `PENDING_REVIEW`, French explanation).
  - Waste (`0bfcfafc-...`): Citizen `WASTE` vs EfficientNet `POTHOLE` (53.3%, disagreement flagged), Gemini `MEDIUM` (`ASSESSED`), indicative cost `480.00–1390.00 MAD` (3 lines).
  - Streetlight (`7c6000fb-...`): Citizen `STREETLIGHT` vs EfficientNet `WASTE` (66.2%, disagreement flagged), Gemini `CRITICAL` (`ASSESSED`), indicative cost `5815.00–13325.00 MAD` (6 lines).
  - Transient Gemini `HTTP 503` observed once during testing cleanly retried and, on exhausted attempts, logged sanitized internal warning while returning clean French fallback without env var names.
- **Unapproved ordinary citizen negative control (`61578cf9-...`):** Processed locally by EfficientNet-B0, **blocked from Gemini** (`EXTERNAL_PROCESSING_NOT_APPROVED`, `0` external calls), persisted clean French privacy-gate fallback.
- **Existing review decision preservation:** `3b61bb81-...` remained `RESOLVED` with its public resolution note intact.
- **Headless Edge Municipal Dashboard Rendering & Restart Verification:** Verified before and after full `Academic-Demo.ps1 Restart` that DPAPI key reloads cleanly (`geminiEnabled=true`, `duplicateGeminiEnabled=true`), persisted Gemini severity/justification/intervention/MAD cost/duplicate comparison render in French, unapproved and legacy reports render clean French fallbacks with `0` exposed forbidden technical tokens (`GEMINI_ENABLED`, `GEMINI_API_KEY`, `DUPLICATE_GEMINI_ENABLED`), and the `RESOLVED` case remains intact.

### 3. Hosted CI (PR #74 — 10/10 PASS on commit `801d846`)
- `Angular build and unit tests`: `pass` (31 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650056/job/158053181575
- `FastAPI checks and HTTP smoke test`: `pass` (24 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650043/job/158053181605
- `contracts-and-broker`: `pass` (1 m 0 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650051/job/158053181580
- `Maven / api-gateway`: `pass` (24 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650037/job/158053182423
- `Maven / auth-service`: `pass` (1 m 22 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650037/job/158053182489
- `Maven / eureka-server`: `pass` (14 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650037/job/158053182677
- `Maven / notification-service`: `pass` (1 m 27 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650037/job/158053182468
- `Maven / report-service`: `pass` (1 m 35 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650037/job/158053182359
- `Maven / workflow-service`: `pass` (1 m 28 s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51174650037/job/158053181990
- `GitGuardian Security Checks`: `pass` (1 s)

## Security and privacy

- **Fail-closed gate preserved:** External Gemini calls remain disabled by default (`GEMINI_ENABLED=false`, `AI_WORKER_ALLOW_EXTERNAL_GEMINI=false`, `DUPLICATE_GEMINI_ENABLED=false`, `AI_APPROVED_SYNTHETIC_MANIFEST_FILE=""`). Even when enabled for an academic demo, ordinary citizen submissions cannot match the cryptographic photo+description manifest and never transmit photos or descriptions externally.
- **Zero secret exposure:** The isolated demo stores `GEMINI_API_KEY` solely via Windows current-user DPAPI (`gemini.dpapi`) inside an owner-restricted ignored directory; no keys, credentials, or private photos are logged, returned in API responses, or committed to Git.
- **Sanitized UI & logs:** Municipal users see professional French copy only; technical diagnostic codes stay in internal service logs.

## Blockers and integration

- **External configuration names (values kept outside Git):** `AI_APPROVED_SYNTHETIC_MANIFEST_FILE`, `AI_WORKER_ALLOW_EXTERNAL_GEMINI`, `GEMINI_ENABLED`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `DUPLICATE_GEMINI_ENABLED`.
- **Unchanged boundaries:** Original persistent Docker stack untouched; Issue #21 remains open for dedicated severity training; EfficientNet weights and Workflow priority rules unchanged.
- **Review:** Requesting `@yazidixon`'s review; do not merge automatically.

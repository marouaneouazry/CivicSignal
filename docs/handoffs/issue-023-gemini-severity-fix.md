# Issue 023 — Fix Gemini Severity Structured Output Schema, Diagnostics & Live Hybrid AI Verification

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/23 (keeps dedicated severity training Issue #21 and duplicate detection Issue #22 separate)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/compare/develop...fix/ai-gemini-severity
- Responsible developer / reviewer: Marouane (`@marouaneouazry`, AI owner) / Yazid (`@yazidixon`, reviewer)
- Branch and base develop SHA: `fix/ai-gemini-severity` from `origin/develop` (`3984c2f`, including merged PRs #68, #69, #70)
- Status and date (verify live): Ready for review — 2026-12-22

## Implementation and decisions

### Root cause diagnosed with evidence
Reproducing the live `MALFORMED_RESPONSE` failure on `google-genai==1.75.0` revealed a two-part bug that failed locally **before** any Gemini API response was parsed:
1. **SDK Schema Conversion Failure (`exclusiveMinimum` rejected by `google.genai.types.Schema`):**
   - `ProposedMaterialItem` defined `estimated_quantity_min` and `estimated_quantity_max` using `Field(..., gt=0.0, le=1000.0)`, which Pydantic v2 exports as JSON Schema `"exclusiveMinimum": 0.0`.
   - `google.genai._transformers.t_schema(..., GeminiRawSeverityOutput)` validates against `types.Schema` (`extra='forbid'`), raising:
     `pydantic_core._pydantic_core.ValidationError: 2 validation errors for Schema` (`properties.proposed_materials.items.properties.estimated_quantity_min.exclusiveMinimum: Extra inputs are not permitted`).
2. **Exception Swallowing Conflating SDK Errors with Response Parsing:**
   - `GeminiSeverityProvider.assess()` wrapped `caller(...)`, `json.loads(...)`, and `GeminiRawSeverityOutput.model_validate(...)` inside one `except (json.JSONDecodeError, ValidationError, ValueError)` handler, silently misreporting the local SDK `ValidationError` as `MALFORMED_RESPONSE`.

Additionally, `gemini-2.5-flash` returned HTTP 404 for new API keys; Google recommended `gemini-3.5-flash-lite`, which has now been verified live across all 4 approved synthetic fixtures.

### Implemented changes
- **Explicit SDK-compatible wire schema (`ai-service/app/severity.py`):**
  - Added `build_gemini_response_schema()` constructing an explicit `google.genai.types.Schema` using OpenAPI/Gemini-supported inclusive bounds (`minimum=0.01`, `maximum=1000.0`, `enum`, `property_ordering`, `max_items`) so SDK conversion succeeds cleanly while preserving strict local Pydantic v2 validation via `GeminiRawSeverityOutput`.
- **Stage-separated sanitized diagnostics (`ai-service/app/severity.py`):**
  - Separated SDK request schema errors, API execution errors, empty response extraction, JSON parsing (tolerating optional markdown JSON fences), and local Pydantic validation with sanitized `status`, `diagnosticCode`, `failureStage`, and `diagnosticDetail` (never leaking API keys or raw untrusted inputs):
    - `INVALID_SCHEMA` (`SDK_SCHEMA_CONVERSION_ERROR`, `request_schema`)
    - `PROVIDER_ERROR` (`PROVIDER_MODEL_NOT_FOUND` for 404, `PROVIDER_AUTH_ERROR`, `PROVIDER_INVALID_ARGUMENT`, `PROVIDER_UNAVAILABLE`, `PROVIDER_API_ERROR`)
    - `PROVIDER_TIMEOUT`, `PROVIDER_QUOTA_EXCEEDED`
    - `EMPTY_RESPONSE`, `MALFORMED_JSON`, `VALIDATION_FAILED` (`PYDANTIC_VALIDATION_FAILED`, sanitized field paths only)
- **Verified default model & Windows configuration (`ai-service/app/settings.py`, `.env.example`, `ai-service/docs/HYBRID_AI_SETUP.md`):**
  - Updated `DEFAULT_GEMINI_MODEL` and examples from `gemini-2.5-flash` to `gemini-3.5-flash-lite` after live verification.
  - Added safe Windows PowerShell 5.1 key-capture instructions (`Read-Host -AsSecureString` + `System.Net.NetworkCredential` + length check) to prevent single-character capture errors without echoing secrets.
- **Preserved invariants:** EfficientNet-B0 ONNX classifier (`D:\CivicSignal\models\classification\v1`, `CPUExecutionProvider`, `ORT_ENABLE_EXTENDED`, `efficientnet_b0_cls_v1`) unchanged; citizen-selected category preserved separately; `OTHER` remains model-only; never auto-rejects; fail-closed external processing privacy gate preserved; `calibratedProbability=false`; `approvedBudget=false`; Issue #21 and Issue #22 remain separate.

## Affected files, contracts and migrations

- `ai-service/app/severity.py` (Marouane — explicit `types.Schema`, stage-separated sanitized diagnostics)
- `ai-service/app/settings.py` (Marouane — `DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"`)
- `ai-service/tests/test_hybrid_ai.py` (Marouane — SDK `t_schema` + MLDev serialization regression test + distinct failure-stage tests + default model assertion)
- `ai-service/docs/HYBRID_AI_SETUP.md` (Marouane — updated default model & safe PowerShell 5.1 key capture)
- `.env.example` (shared opt-in placeholder `GEMINI_MODEL=gemini-3.5-flash-lite`; zero breaking changes)
- `docs/handoffs/issue-023-gemini-severity-fix.md`
- **Migrations / REST / RabbitMQ contracts:** Additive sanitized diagnostic fields (`diagnosticCode`, `failureStage`, `diagnosticDetail`) on `severityAssessment` only; zero breaking schema, REST, or database changes.

## Tests and CI

### 1. Live hybrid AI verification (2026-12-22 — real CPU ONNX `D:\CivicSignal\models\classification\v1` + real `gemini-3.5-flash-lite` + local MAD demo catalog, approved `SYNTHETIC_FIXTURE` inputs only)

| Fixture | Citizen Category | EfficientNet ONNX Prediction (Confidence, Latency) | Disagreement | Gemini `gemini-3.5-flash-lite` Severity & Intervention (Latency) | Local MAD Demo Cost (Non-Approved Budget) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `pothole_1797953808622.jpg` | `POTHOLE` | `POTHOLE` (`0.995561`, `15.495 ms`) | `false` | `MEDIUM` / `POTHOLE_PATCHING`, 2 materials (`9,595.53 ms`, `calibratedProbability=false`, `requiresManualReview=true`) | `459.00 – 1,580.00 MAD` (5 lines) |
| `waste_1797953803992.jpg` | `WASTE` | `POTHOLE` (`0.533023`, `19.997 ms`) | `true` | `LOW` / `WASTE_COLLECTION`, 1 material (`3,764.32 ms`, did not override EfficientNet) | `480.00 – 1,390.00 MAD` (3 lines) |
| `streetlight_1797953805510.jpg` | `STREETLIGHT` | `WASTE` (`0.661619`, `17.738 ms`) | `true` | `CRITICAL` / `STREETLIGHT_POLE_REPLACEMENT`, 3 materials (`9,180.36 ms`, exposed wires / bent pole) | `5,815.00 – 13,325.00 MAD` (6 lines) |
| `other_1797953807366.jpg` | `POTHOLE` | `OTHER` (`0.816143`, `19.487 ms`) | `true` | `UNAVAILABLE` (`INSUFFICIENT_EVIDENCE`, `UNKNOWN`, 0 materials, `5,736.01 ms`, `requiresManualReview=true`) | Unavailable (`available=false`, `min/max=null`) |

**Documented limitations observed in live testing:**
- EfficientNet-B0 misclassified two synthetic non-Moroccan fixtures (`waste` → `POTHOLE` at `0.533`, `streetlight` → `WASTE` at `0.662`), consistent with previously documented single-source `STREETLIGHT` and `WASTE` dataset bias. This directly confirms why preserving the citizen's selected category, flagging disagreements, and requiring manual municipal validation are mandatory.
- Free-tier `gemini-3.5-flash-lite` round-trip latency ranged from `3.76 s` to `9.60 s` (vs `15.5–20.0 ms` local CPU ONNX).
- All MAD cost ranges come from the synthetic demonstration catalog (`isDemonstrationEstimate=true`, `authoritativeMarketPrices=false`, `approvedBudget=false`).

### 2. Local offline Python suite (2026-12-22, `ai-service/` cwd)
- `python -m pip check` -> PASS
- `python -m compileall -q app tests training` -> PASS
- `test_dataset_prep.py` -> PASS (24/24)
- `test_classification.py` -> PASS (15/15)
- `test_inference.py` -> PASS (10/10)
- `test_hybrid_ai.py` -> PASS (12/12, including SDK `t_schema` + MLDev serialization regression test and all distinct failure stages; zero real Gemini API calls)

### 3. Asynchronous disposable infrastructure integration (2026-12-22)
- Verified end-to-end against disposable Docker PostGIS 17, RabbitMQ 4.2.9 (20 quorum queues), and MinIO with packaged `report-service`, `workflow-service`, `notification-service`, real CPU EfficientNet-B0 ONNX, and mocked Gemini responses (6/6 scenarios: disagreement + fail-closed privacy gate + validation + immutable citizen category projection + notifications; approved synthetic fixture + mocked Gemini + MAD cost; duplicate delivery idempotency; Gemini timeout fallback & worker job timeout 3-attempt bounded retries → DLQ; late AI outcome after manual validation; model-only `OTHER` non-rejection).
- Persistent local RabbitMQ containers/backlog were **never** touched.

### 4. Hosted CI
- Pending PR creation (will verify all required GitHub Actions checks pass).

## Security and privacy

- Zero API keys, credentials, ONNX weights, datasets, or private citizen photos committed.
- Live verification used strictly non-sensitive synthetic fixtures with explicit `externalProcessingApproved=true` and `externalProcessingApprovalBasis=SYNTHETIC_FIXTURE`.
- Fail-closed privacy gate and honest metadata-stripping limitations (visible faces, license plates, personal names, and identifying visual/textual details are not removed automatically) remain strictly enforced.
- Sanitized diagnostics never echo API keys, raw citizen text, or raw model responses.

## Blockers and integration

- Keep Issue #21 open for future dedicated severity model training; Gemini remains a temporary, optional, replaceable assisted provider (`GEMINI_ENABLED=false` by default).
- Keep duplicate detection Issue #22 separate.
- Do not enable `python -m app.worker` against any persistent RabbitMQ backlog until operator review/clearance is complete.

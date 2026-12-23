# CivicSignal Hybrid AI — Windows Configuration & Safe Verification Guide

This guide covers configuring the CivicSignal hybrid AI architecture on Windows:
1. **Local CPU EfficientNet-B0 ONNX classifier** (portable default `%LOCALAPPDATA%\CivicSignal\models\classification\v1` or custom `AI_MODEL_DIR`, `CPUExecutionProvider`, `ORT_ENABLE_EXTENDED`).
2. **Optional, replaceable Gemini multimodal Flash severity provider** (disabled by default; Issue #21 stays open for a future dedicated trained severity model).
3. **Local indicative repair cost estimation in MAD** (configurable synthetic demonstration catalog; never treated as approved budgets).
4. **Opt-in asynchronous RabbitMQ worker** (`python -m app.worker` — never auto-started by FastAPI).

> **Security & Privacy (Fail-Closed Gate):** Never commit `GEMINI_API_KEY`, MinIO/RabbitMQ credentials, `.env`, model weights, or private citizen photos.
>
> **Important limitation:** `app/anonymizer.py` strips container metadata (EXIF/GPS/XMP/IPTC) and applies best-effort regex redaction (emails, phones, URLs, CIN patterns, coordinates), which is **NOT** complete image or text anonymization — it does **not** remove visible faces, license plates, personal names, or other identifying visual/textual details.
>
> External Gemini calls therefore **fail closed** unless the request explicitly sets `externalProcessingApproved=true` with an allowed approval basis for the configured `AI_EXTERNAL_PROCESSING_MODE`:
> - **`MANUAL_APPROVAL` (safe default):** only `SYNTHETIC_FIXTURE` or `MANUALLY_REVIEWED_NON_SENSITIVE` (and for the async worker, `AI_WORKER_ALLOW_EXTERNAL_GEMINI=true`). Arbitrary citizen uploads always remain local-only until explicitly reviewed and approved by a `MANAGER`/`ADMIN`.
> - **`ACADEMIC_AUTO` (controlled local academic testing with non-sensitive data only):** also accepts `ACADEMIC_TEST_PARTICIPANT_CONSENT` recorded when an informed test participant opts in on the citizen submission form. Declined consent remains local-only (`EXTERNAL_PROCESSING_NOT_APPROVED`), and uploaded photos are never falsely labeled as `MANUALLY_REVIEWED_NON_SENSITIVE` or `SYNTHETIC_FIXTURE`.

## 1. Install Dependencies (`ai-service/`)

```powershell
cd ai-service
python -m pip install -r requirements.txt
```

## 2. Standard Unified Local Configuration (Root `.env` + `Start.ps1`)

For normal local development, configure all AI settings once in the ignored repository root `.env` file (see [`.env.example`](../../.env.example) and [`docs/LOCAL-DEVELOPMENT.md`](../../docs/LOCAL-DEVELOPMENT.md)) and start the complete stack with:

```powershell
pwsh -NoProfile -File .\infrastructure\local-dev\Start.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Status.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Restart.ps1
pwsh -NoProfile -File .\infrastructure\local-dev\Stop.ps1
```

`Start.ps1` automatically manages the `ai-service/.venv` Python 3.12 virtual environment, provisions the dedicated RS256 AI workload keypair (`.local-dev/ai-workload-{private,public}.jwk`) and read-only MinIO user (`AI_MINIO_ACCESS_KEY`), declares the isolated RabbitMQ AI lane (`civicsignal.ai-analysis.{events,retry.2,retry.3,dlq}`), starts FastAPI on **`http://localhost:8002`**, and starts `python -m app.worker` as a managed background process. `GEMINI_API_KEY` is read from root `.env` and passed **only** to server-side AI processes (never printed or forwarded to Java/Angular).

## 3. Standalone FastAPI Manual Run (Optional Diagnostics)

To run FastAPI standalone outside `Start.ps1`, set the same environment variables in PowerShell:

```powershell
# 1. Verified EfficientNet-B0 ONNX classifier (required for classification)
# Portable default: "$env:LOCALAPPDATA\CivicSignal\models\classification\v1"
$env:AI_MODEL_DIR = "$env:LOCALAPPDATA\CivicSignal\models\classification\v1"
$env:AI_VERIFY_CHECKSUMS = "true"
$env:AI_FAIL_FAST_ON_MISSING_MODEL = "true"

# 2. Optional Gemini severity provider (DISABLED by default)
$env:GEMINI_ENABLED = "false"                # Set "true" only when GEMINI_API_KEY is configured in root .env
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"  # Verified with google-genai>=1.0; gemini-2.5-flash may return 404 for new keys
$env:GEMINI_TIMEOUT_SECONDS = "20"
$env:GEMINI_MAX_RETRIES = "2"

# 3. Local MAD cost catalog (optional override; defaults to bundled demonstration synthetic catalog)
$env:AI_COST_CATALOG_PATH = ""
$env:AI_COST_ALLOW_DEMO_FALLBACK = "true"

# 4. Issue #22 duplicate detection (PostGIS + local SHA-256 + optional fail-closed Gemini comparison)
$env:DUPLICATE_DETECTION_ENABLED = "true"
$env:DUPLICATE_RADIUS_METERS = "100"
$env:DUPLICATE_TIME_WINDOW_DAYS = "30"
$env:DUPLICATE_MAX_CANDIDATES = "3"
$env:DUPLICATE_GEMINI_ENABLED = "false"      # External duplicate comparison disabled by default; requires dual-report approval
$env:AI_REPORT_URL = "http://127.0.0.1:8082"
$env:AI_WORKFLOW_URL = "http://127.0.0.1:8083"
$env:AI_WORKLOAD_PRIVATE_JWK_FILE = ""       # RS256 private JWK paired with report/workflow AI_WORKLOAD_PUBLIC_JWK_FILE
```

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8002
```

Verify liveness, readiness, and hybrid metadata:
```powershell
Invoke-RestMethod http://127.0.0.1:8002/ai/health
Invoke-RestMethod http://127.0.0.1:8002/ai/ready
Invoke-RestMethod http://127.0.0.1:8002/ai/models | ConvertTo-Json -Depth 6
```

Test hybrid classification + optional Gemini severity + indicative MAD cost using a **non-sensitive synthetic or manually reviewed** fixture (never private citizen photos):
```powershell
curl.exe -sS -X POST "http://127.0.0.1:8002/ai/classify/upload" `
  -F "photos=@C:\path\to\non_sensitive_pothole.jpg;type=image/jpeg" `
  -F "citizenCategoryCode=POTHOLE" `
  -F "description=Nid-de-poule profond sur la chaussée" `
  -F "includeSeverity=true" `
  -F "includeCostEstimate=true" `
  -F "externalProcessingApproved=true" `
  -F "externalProcessingApprovalBasis=SYNTHETIC_FIXTURE"
```

## 4. Isolated RabbitMQ AI Lane (`civicsignal.ai-analysis.*`)

> **WARNING:** Never point the worker at the legacy `civicsignal.ai.events` queue when historical unconsumed messages exist. Always use the isolated lane `civicsignal.ai-analysis.events` with `AI_WORKER_RETRY_PREFIX=ai-analysis` so retries (`ai-analysis.2` / `ai-analysis.3`) and dead-letter rejections (`civicsignal.ai-analysis.dlq`) stay completely isolated from legacy `civicsignal.ai.*` queues.

```powershell
$env:AI_MINIO_ENABLED = "true"
$env:AI_MINIO_ENDPOINT = "http://127.0.0.1:9000"
$env:AI_MINIO_BUCKET = "civicsignal-report-photos"
$env:AI_MINIO_ACCESS_KEY = "<readonly-minio-key>"
$env:AI_MINIO_SECRET_KEY = "<readonly-minio-secret>"
$env:AI_RABBITMQ_HOST = "127.0.0.1"
$env:AI_RABBITMQ_PORT = "5672"
$env:AI_RABBITMQ_USER = "<rabbitmq-user>"
$env:AI_RABBITMQ_PASSWORD = "<rabbitmq-password>"
$env:AI_WORKER_QUEUE = "civicsignal.ai-analysis.events"
$env:AI_WORKER_RETRY_PREFIX = "ai-analysis"
$env:AI_WORKER_STATE_DB = (Join-Path (Resolve-Path ..).Path ".local-dev\ai-worker.sqlite3")

python -m app.worker
```

## 5. Automated Offline CI Tests (No Real Gemini Key Required)

```powershell
python -m unittest discover -s tests -p test_hybrid_ai.py -v
python -m unittest discover -s tests -p test_duplicates.py -v
python -m unittest discover -s tests -p test_external_ai_approval.py -v
```

## 6. Issue #22 Duplicate Detection Configuration (Report Service + AI Worker)

To enable PostGIS candidate querying between `ai-service` and `report-service` locally without exposing `/reports/nearby` to browser traffic:

1. Generate a disposable RS256 JWK pair outside Git (for example under `D:\CivicSignal\secrets\`), keeping the private JWK restricted to `ai-service` (`AI_WORKLOAD_PRIVATE_JWK_FILE`) and the public JWK in `report-service` (`AI_WORKLOAD_PUBLIC_JWK_FILE`).
2. Enable internal AI nearby lookups on `report-service`:
   ```powershell
   $env:CIVICSIGNAL_AI_NEARBY_ENABLED = "true"
   $env:AI_WORKLOAD_PUBLIC_JWK_FILE = "D:\CivicSignal\secrets\ai-workload-public.jwk.json"
   ```
3. On `ai-service`, point `AI_REPORT_URL` at `report-service` (`http://127.0.0.1:8082`) and set `AI_WORKLOAD_PRIVATE_JWK_FILE`.
4. Keep `DUPLICATE_GEMINI_ENABLED=false` unless testing approved non-sensitive fixtures where **both** source and candidate reports explicitly carry external-processing approval (`SYNTHETIC_FIXTURE` or `MANUALLY_REVIEWED_NON_SENSITIVE`). For isolated academic demonstrations, operators may supply an ignored JSON manifest via `AI_APPROVED_SYNTHETIC_MANIFEST_FILE` (requiring exact photo SHA-256 and exact normalized description SHA-256 matches) alongside `AI_WORKER_ALLOW_EXTERNAL_GEMINI=true`; ordinary citizen submissions still fail closed and never leave the local host.
5. Test direct synchronous duplicate comparison via `POST /ai/similarity` (requires explicit approval flags for both reports when `DUPLICATE_GEMINI_ENABLED=true`; otherwise retains local SHA-256 and text-similarity evidence for manual municipal review).

## 7. Operator-Controlled Approval for Newly Uploaded Non-Sensitive Reports

To allow authorized municipal managers/admins to approve newly uploaded non-sensitive test reports for asynchronous Gemini analysis after manual review of all photos and description:

1. On `workflow-service`, enable internal AI reassessment polling using the same RS256 public JWK:
   ```powershell
   $env:CIVICSIGNAL_AI_REASSESSMENT_ENABLED = "true"
   $env:AI_WORKLOAD_PUBLIC_JWK_FILE = "D:\CivicSignal\secrets\ai-workload-public.jwk.json"
   ```
2. On `ai-service` (worker), set `$env:AI_WORKFLOW_URL = "http://127.0.0.1:8083"` alongside `$env:AI_WORKLOAD_PRIVATE_JWK_FILE` and `$env:AI_WORKER_ALLOW_EXTERNAL_GEMINI = "true"`.
3. Every newly uploaded citizen report still fails closed initially (`EXTERNAL_PROCESSING_NOT_APPROVED`, local EfficientNet only). Only after a live `MANAGER` or `ADMIN` explicitly confirms full review of all photos, description, and absence of sensitive personal data (`POST /api/workflow/cases/{id}/external-ai-approval`) does `AIAnalysisWorker` re-verify live MinIO photo SHA-256 hashes and normalized description SHA-256 before calling Gemini and publishing a standard v1 `AIAnalysisCompleted` reassessment event. Any content change invalidates approval automatically (`APPROVAL_INVALIDATED_CONTENT_CHANGED`).

## 8. Academic Automatic-Processing Mode (`AI_EXTERNAL_PROCESSING_MODE=ACADEMIC_AUTO`)

For controlled local academic testing with non-sensitive test data only, set `AI_EXTERNAL_PROCESSING_MODE=ACADEMIC_AUTO` in root `.env` (alongside `GEMINI_ENABLED=true`, `GEMINI_API_KEY`, and `DUPLICATE_GEMINI_ENABLED=true`):

1. `report-service`, `workflow-service`, `ai-service`, and `ai-worker` all receive `AI_EXTERNAL_PROCESSING_MODE=ACADEMIC_AUTO` automatically via `Start.ps1` / `Restart.ps1`.
2. Citizen Portal queries `GET /api/reports/ai-processing-policy` and displays a concise French academic testing notice with an informed-permission checkbox.
3. Consented test reports record `external_ai_consent=true` and `external_ai_consent_basis=ACADEMIC_TEST_PARTICIPANT_CONSENT`, emit those additive fields in `ReportCreated` and `GET /reports/nearby`, and automatically execute EfficientNet + Gemini severity + MAD cost + dual-consented Gemini duplicate comparison without requiring the three manager approval checkboxes.
4. Declined submissions (`externalAiConsent=false`) still run local EfficientNet classification and fail closed for Gemini (`EXTERNAL_PROCESSING_NOT_APPROVED`), and the dashboard displays French automatic states (`Analyse en cours`, `Analyse terminée`, `Analyse partiellement disponible`, `Validation municipale requise`).
5. Switching back to `AI_EXTERNAL_PROCESSING_MODE=MANUAL_APPROVAL` (the safe default) immediately rejects `ACADEMIC_TEST_PARTICIPANT_CONSENT` in both `severity.py` and `duplicates.py` and restores the three-checkbox manager approval panel.

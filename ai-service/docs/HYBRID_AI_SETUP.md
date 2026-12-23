# CivicSignal Hybrid AI — Windows Configuration & Safe Verification Guide

This guide covers configuring the CivicSignal hybrid AI architecture on Windows:
1. **Local CPU EfficientNet-B0 ONNX classifier** (`D:\CivicSignal\models\classification\v1`, `CPUExecutionProvider`, `ORT_ENABLE_EXTENDED`).
2. **Optional, replaceable Gemini multimodal Flash severity provider** (disabled by default; Issue #21 stays open for a future dedicated trained severity model).
3. **Local indicative repair cost estimation in MAD** (configurable synthetic demonstration catalog; never treated as approved budgets).
4. **Opt-in asynchronous RabbitMQ worker** (`python -m app.worker` — never auto-started by FastAPI).

> **Security & Privacy (Fail-Closed Gate):** Never commit `GEMINI_API_KEY`, MinIO/RabbitMQ credentials, `.env`, model weights, or private citizen photos.
>
> **Important limitation:** `app/anonymizer.py` strips container metadata (EXIF/GPS/XMP/IPTC) and applies best-effort regex redaction (emails, phones, URLs, CIN patterns, coordinates), which is **NOT** complete image or text anonymization — it does **not** remove visible faces, license plates, personal names, or other identifying visual/textual details.
>
> External Gemini calls therefore **fail closed** unless the request explicitly sets `externalProcessingApproved=true` with `externalProcessingApprovalBasis=SYNTHETIC_FIXTURE` or `MANUALLY_REVIEWED_NON_SENSITIVE` (and for the async worker, `AI_WORKER_ALLOW_EXTERNAL_GEMINI=true` must also be enabled). Unapproved citizen reports always retain local EfficientNet-B0 classification and return a safe manual-review severity fallback without contacting Gemini. For the academic demo, use **only** non-sensitive synthetic or manually reviewed test fixtures.

## 1. Install Dependencies (`ai-service/`)

```powershell
cd ai-service
python -m pip install -r requirements.txt
```

## 2. Configure Local Environment Variables (PowerShell / Ignored `.env`)

```powershell
# 1. Verified EfficientNet-B0 ONNX classifier (required for classification)
$env:AI_MODEL_DIR = "D:\CivicSignal\models\classification\v1"
$env:AI_VERIFY_CHECKSUMS = "true"
$env:AI_FAIL_FAST_ON_MISSING_MODEL = "true"

# 2. Optional Gemini severity provider (DISABLED by default)
$env:GEMINI_ENABLED = "false"                # Set "true" only when GEMINI_API_KEY is configured
$env:GEMINI_MODEL = "gemini-3.5-flash-lite"  # Verified with google-genai>=1.0; gemini-2.5-flash may return 404 for new keys
$env:GEMINI_TIMEOUT_SECONDS = "20"
$env:GEMINI_MAX_RETRIES = "2"

# Safe PowerShell 5.1 key capture (never echo, never commit, and verify length > 20):
# $sec = Read-Host -AsSecureString "Enter GEMINI_API_KEY"
# $env:GEMINI_API_KEY = [System.Net.NetworkCredential]::new("", $sec).Password.Trim()
# Write-Host "GEMINI_API_KEY length:" $env:GEMINI_API_KEY.Length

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
$env:AI_WORKLOAD_PRIVATE_JWK_FILE = ""       # RS256 private JWK paired with report-service AI_WORKLOAD_PUBLIC_JWK_FILE
```

## 3. Start FastAPI and Verify with Non-Sensitive Fixtures

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Verify liveness, readiness, and hybrid metadata:
```powershell
Invoke-RestMethod http://127.0.0.1:8000/ai/health
Invoke-RestMethod http://127.0.0.1:8000/ai/ready
Invoke-RestMethod http://127.0.0.1:8000/ai/models | ConvertTo-Json -Depth 6
```

Test hybrid classification + optional Gemini severity + indicative MAD cost using a **non-sensitive synthetic or manually reviewed** fixture (never private citizen photos):
```powershell
curl.exe -sS -X POST "http://127.0.0.1:8000/ai/classify/upload" `
  -F "photos=@C:\path\to\non_sensitive_pothole.jpg;type=image/jpeg" `
  -F "citizenCategoryCode=POTHOLE" `
  -F "description=Nid-de-poule profond sur la chaussée" `
  -F "includeSeverity=true" `
  -F "includeCostEstimate=true" `
  -F "externalProcessingApproved=true" `
  -F "externalProcessingApprovalBasis=SYNTHETIC_FIXTURE"
```

## 4. Opt-In Issue #23 RabbitMQ Worker (Disposable Broker First!)

> **WARNING:** Do **NOT** point the worker at any contaminated persistent RabbitMQ queue until that backlog has been inspected/cleared per operator policy. Always test first against a **disposable** RabbitMQ instance and MinIO bucket.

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
$env:AI_WORKER_QUEUE = "civicsignal.ai.events"
$env:AI_WORKER_STATE_DB = "D:\CivicSignal\state\ai_worker_ledger.sqlite3"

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

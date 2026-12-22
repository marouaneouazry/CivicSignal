# Issue 022 — FastAPI CPU ONNX Classification Inference Service

- Issue URL (or reason none): FastAPI classification inference integration (tracks Issue #22 classification serving scope; note: in the original `docs/TEAM.md` backlog table, GitHub Issue #22 is titled `Detect and review possible duplicate reports` owned by Yazid — this PR implements strictly FastAPI classification inference without duplicating Yazid's duplicate-detection work or starting the Issue #23 RabbitMQ worker).
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/66
- Responsible developer / reviewer: Marouane (`@marouaneouazry`, AI classification owner) / Yazid (`@yazidixon`, reviewer)
- Branch and base develop SHA: `feature/ai-fastapi-classification-inference` from `origin/develop` (`0ee6275`)
- Status and date (verify live): Ready for review — 2026-12-22

## Implementation and decisions

Implemented local CPU ONNX image classification inference inside `ai-service/app/` using `onnxruntime`, `numpy`, `Pillow`, `python-multipart`, and `httpx` — with **no PyTorch, no GPU, no Gemini, and no paid inference API at runtime**.

### Endpoint & Contract Design Decisions (aligned with v2.1 & `docs/API-CONTRACTS.md`)
- **`GET /ai/health` (liveness):** Preserved exact response `{"status": "ok", "service": "ai-service"}` (HTTP 200) so existing `test_health.py` and CI/orchestrator liveness probes remain 100% backwards-compatible even before weights are mounted.
- **`GET /ai/ready` (readiness):** Returns HTTP `200` only after startup ONNX loading, `artifact_checksums.sha256` verification, schema compatibility validation, and a finite-output warmup inference pass; otherwise returns HTTP `503` RFC 7807 `application/problem+json` (`ready: false`) without leaking secrets or filesystem paths.
- **`GET /ai/models`:** Exposes loaded `modelVersion`, canonical class order (`POTHOLE`, `WASTE`, `STREETLIGHT`, `OTHER`), `reportCategories`, `modelOnlyCategories`, calibration `temperatureScaling`, validation-selected `confidenceThreshold` (read from `model_metadata.json`, never hardcoded), `CPUExecutionProvider` / `ORT_ENABLE_EXTENDED`, checksum verification status, severity fallback status, and honest dataset/domain limitations.
- **`POST /ai/classify` (internal JSON):** Accepts `reportId?` and `1..5` unique private MinIO object keys matching `ReportPhotoStorage.java`'s strict pattern `reports/<reportId>/<photoId>.(jpg|png|webp)`. Fetches bytes over AWS Signature Version 4 (`AWS4-HMAC-SHA256`) using dedicated read-only MinIO credentials (`AI_MINIO_*`), preserving private MinIO access and enforcing the 5 MiB per-photo and 26 MiB combined payload ceilings.
- **`POST /ai/classify/upload` (internal / local multipart):** Accepts `1..5` uploaded JPEG, PNG, or WebP images with the exact same byte/format/MIME/25M-pixel validation for local verification and Swagger `/docs` testing without requiring MinIO.
- **Exact runtime parity with Issue #20:**
  - Startup loads the ONNX model **once** via FastAPI `lifespan` with explicit `CPUExecutionProvider` and `ORT_ENABLE_EXTENDED` (rejects `ORT_ENABLE_ALL` metadata).
  - Reproduces exact training evaluation preprocessing (`ImageOps.exif_transpose` -> `RGB` -> aspect-ratio-preserving `224×224` letterbox with `PIL.Image.Resampling.BILINEAR` and `pad_fill_rgb=[124, 116, 104]` -> float32 `/255` -> ImageNet mean/std normalization loaded from `preprocessing.json`).
  - Applies temperature scaling (`T` from `model_metadata.json`) and validation-selected confidence threshold (`recommended_confidence_threshold` from `model_metadata.json`, e.g., `0.40`).
- **Multi-photo aggregation decision (`1..5` photos):**
  - Averages temperature-calibrated probability vectors across the report's photos (`mean_calibrated_probabilities`). This is deterministic, order-invariant, reduces identically to single-image inference when `N = 1`, and naturally reduces confidence when photos disagree.
  - Also detects high-confidence cross-category disagreement (`photoDisagreement = true`), adding `MULTI_PHOTO_DISAGREEMENT` to `routing.manualReviewReasons`.
- **Missing severity contract-compatible fallback & non-rejection:**
  - **Never fabricates severity predictions** (`predictedSeverity: null`, `severityFallback: {available: false, status: "MANUAL_REVIEW_REQUIRED", reason: "SEVERITY_MODEL_NOT_IMPLEMENTED", requiresManualReview: true}`). Issue #21 remains separate.
  - Note for future Issue #23 (RabbitMQ worker): `infrastructure/rabbitmq/schemas/v1/event.schema.json` and `WorkflowEvent.java` currently require `predictedSeverity` on `AIAnalysisCompleted`; until Issue #21 supplies a real severity model (or the event schema is extended in coordination with Yazid), `ai-service` must not invent severity values and routes reports to manual staff validation (`AWAITING_VALIDATION`).
  - `OTHER` remains model-only (`isReportCategory: false`). Uncertain or `OTHER` predictions route to staff review and `autoRejectReport` is strictly `false`.
- **RFC 7807 error handling:** Structured `application/problem+json` responses (`400` corrupt image / invalid key / invalid count, `404` missing MinIO object, `413` >5 MiB or >26 MiB, `415` unsupported format or MIME mismatch, `502` MinIO unavailable, `503` model not ready, `500` non-finite / runtime error) with zero stack traces, secrets, or filesystem paths.

## Affected files, contracts and migrations

- **Modified:**
  - `ai-service/requirements.txt` — added CPU runtime dependencies (`numpy`, `onnxruntime`, `Pillow`, `python-multipart`, `httpx`; zero PyTorch/GPU/Gemini).
  - `ai-service/app/main.py` — FastAPI app factory, `lifespan` startup loader, `/ai/health`, `/ai/ready`, `/ai/models`, `/ai/classify`, `/ai/classify/upload`, RFC 7807 handlers.
  - `ai-service/README.md` — documented FastAPI endpoints, contract guarantees, and test commands.
  - `.env.example` — added opt-in `AI_MODEL_DIR`, `AI_VERIFY_CHECKSUMS`, `AI_FAIL_FAST_ON_MISSING_MODEL`, and `AI_MINIO_*` placeholders (empty secrets).
  - `.github/workflows/python.yml` — added `Classification inference unit tests` step (`test_inference.py`) inside `FastAPI checks and HTTP smoke test` without renaming the job or breaking existing steps.
- **Added:**
  - `ai-service/app/settings.py`
  - `ai-service/app/errors.py`
  - `ai-service/app/preprocessing.py`
  - `ai-service/app/storage.py`
  - `ai-service/app/model_runtime.py`
  - `ai-service/app/schemas.py`
  - `ai-service/docs/LOCAL_INFERENCE_DEPLOYMENT.md` — Google Drive -> Windows transfer, PowerShell SHA-256 verification, secure env setup, and real-model smoke checks.
  - `ai-service/tests/test_inference.py` — automated tests using a disposable real ONNX opset-17 model and disposable local HTTP MinIO stub.
  - `docs/handoffs/issue-022-ai-classification-inference.md`
- **Unmodified boundaries:** Zero edits to Java services, Angular apps, `ai-service/training/`, RabbitMQ topology/consumers (Issue #23), severity models (Issue #21), or persistent infrastructure.

## Tests and CI

### Local verification (2026-12-22, Windows Python 3.12.10, `ai-service/` cwd)
1. `python -m pip check` -> PASS
2. `python -m compileall -q app tests training` -> PASS
3. `python -m unittest discover -s tests -p test_dataset_prep.py -v` -> PASS (24/24)
4. `python -m unittest discover -s tests -p test_classification.py -v` -> PASS (15/15)
5. `python -m unittest discover -s tests -p test_inference.py -v` -> PASS (10/10, covering EXIF + letterbox padding parity, missing model `/ai/health` 200 vs `/ai/ready` 503, SHA-256 checksum tampering rejection, non-finite startup rejection, `ORT_ENABLE_ALL` rejection, real `onnxruntime` CPU inference across `POTHOLE`/`OTHER`/`STREETLIGHT`, dynamic metadata threshold, multi-photo disagreement, missing severity fallback, corrupt/unsupported/MIME-mismatch/oversized/too-many-photos RFC 7807 errors, and private MinIO SigV4 end-to-end reads against a local disposable HTTP server)
6. Local Uvicorn + `test_health.py` -> PASS (1/1)

### Hosted GitHub Actions CI (PR #66, commit `b49416f`, 10/10 PASS on 2026-12-22)
- `FastAPI checks and HTTP smoke test` (includes `test_dataset_prep.py`, `test_classification.py`, `test_inference.py`, and `test_health.py` Uvicorn smoke test): **PASS** (20s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51087164055/job/157747303851
- `Angular build and unit tests`: **PASS** (43s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51087164048/job/157747301637
- `contracts-and-broker`: **PASS** (1m1s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51087164183/job/157747302839
- `Maven` (6/6 services): **PASS** — https://github.com/marouaneouazry/CivicSignal/actions/runs/51087164366
- `GitGuardian Security Checks`: **PASS** (1s)

### Deferred / pending
- **Verification with the real re-exported EfficientNet-B0 ONNX bundle:** Pending Marouane running the updated `ORT_ENABLE_EXTENDED` export in Colab (PR #65), downloading `/content/drive/MyDrive/CivicSignal/models/classification/v1` to Windows, and executing the verification steps in `ai-service/docs/LOCAL_INFERENCE_DEPLOYMENT.md`.

## Security and privacy

- Zero model weights, raw datasets, private citizen photos, or credentials committed.
- Private MinIO access enforces strict regex key validation (`reports/<reportId>/<photoId>.(jpg|png|webp)`), report ownership prefix matching, AWS SigV4 signing, streaming 5 MiB byte limits, and zero credential/URL leakage.
- Enforces `Image.MAX_IMAGE_PIXELS` (25M pixels) and single-frame JPEG/PNG/WebP checks against decompression bombs and polyglot uploads.
- `OTHER` and uncertain predictions never auto-reject citizen reports.

## Blockers and integration

- **Known model limitations (do not overclaim):** `WASTE` carries dataset source-bias warnings; `STREETLIGHT` held-out evaluation has only `35` single-source test images; the model has **not** been validated on real Moroccan citizen submissions yet — collect and evaluate independent Moroccan urban images before production deployment.
- **Next steps:**
  1. Merge PR #65 (Issue #20 ONNX export fix) and this PR after Yazid's review.
  2. Marouane runs Colab re-export (PR #65) and transfers `/content/drive/MyDrive/CivicSignal/models/classification/v1` to Windows using `ai-service/docs/LOCAL_INFERENCE_DEPLOYMENT.md` to verify real EfficientNet-B0 inference locally.
  3. Proceed separately with Issue #21 (severity estimation) and Issue #23 (RabbitMQ asynchronous worker, coordinating `AIAnalysisCompleted` severity schema handling with Yazid if shipped before Issue #21).

# Issue 022 — FastAPI CPU ONNX Classification Inference Service

- Issue URL (or reason none): FastAPI classification inference integration (tracks Issue #22 classification serving scope; note: in the original `docs/TEAM.md` backlog table, GitHub Issue #22 is titled `Detect and review possible duplicate reports` owned by Yazid — this PR implements strictly FastAPI classification inference without duplicating Yazid's duplicate-detection work or starting the Issue #23 RabbitMQ worker).
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/66
- Responsible developer / reviewer: Marouane (`@marouaneouazry`, AI classification owner) / Yazid (`@yazidixon`, reviewer)
- Branch and base develop SHA: `feature/ai-fastapi-classification-inference` from `origin/develop` (`0ee6275`)
- Status and date (verify live): Merged via PR #66 (`3d96bc8`); real local ONNX bundle verified on Windows CPU — 2026-12-22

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
- **Live Moroccan citizen photo validation:** Not yet performed; see real-model verification section below.

## Real ONNX Model Verification (Windows CPU, 2026-12-22)

Verified on branch `test/ai-real-model-verification` (from `origin/develop` `3d96bc8`, which includes squash-merged PR #65 and PR #66) against the Colab-exported `ORT_ENABLE_EXTENDED` model bundle extracted externally at `D:\CivicSignal\models\classification\v1` (not committed to Git).

### 1. Full Artifact Checksum Verification (`artifact_checksums.sha256` — 8/8 PASS)
- `MODEL_CARD.md`: `3614755728a729a6b3395a291fb2e4e66fb169118f880bbea756efe01de76cf4` — **OK**
- `best_model.pt`: `79a50ecad3f8a53f7020261eb57a65b1439cd0a6af9026a34f17ba03c06e393c` — **OK**
- `class_mapping.json`: `328e4be75395db5dd09e44e60ee7f22d507e38e362ae1b33af85584e0b5f40c7` — **OK**
- `dataset_manifest_checksums.json`: `5a126df7e00e0604e35375f34aaf1a7d08e716ecadb6a73ce6b09dfd3c7d9039` — **OK**
- `evaluation_metrics.json`: `34759f4b9543eb438204a6ce724c6343ddc5e4fc5d5f00cc5519b02023c6ba52` — **OK**
- `model.onnx`: `400800ad4c842a0efc8cf1bca634895873b9853c6ff677a933a3cd78500ab739` — **OK** (matches verified Colab export)
- `model_metadata.json`: `70fe7a9a06e67aacf840632bdc95d7d8b9fc34c5f8ebe14f7731da58dde73489` — **OK**
- `preprocessing.json`: `a5f256241c1e2357c215fba40ee46f74c8d760954b23e18f2f0c3e9d538633ab` — **OK**

### 2. Local Runtime Startup & Health/Readiness Verification
- Environment: Windows Python `3.12.10`, `onnxruntime==1.32.0`, `numpy==2.5.5`, `Pillow==11.3.0`, `AI_MODEL_DIR=D:\CivicSignal\models\classification\v1`, `AI_VERIFY_CHECKSUMS=true`, `AI_FAIL_FAST_ON_MISSING_MODEL=true`.
- `GET /ai/health` -> HTTP `200` `{"status":"ok","service":"ai-service"}`
- `GET /ai/ready` -> HTTP `200` (`ready=true`, `modelVersion="efficientnet_b0_cls_v1"`, `executionProvider="CPUExecutionProvider"`, `graphOptimizationLevel="ORT_ENABLE_EXTENDED"`, `checksumsVerified=true`, `severityAvailable=false`, `minioConfigured=false`)
- `GET /ai/models` -> HTTP `200` confirming `temperatureScaling=1.90588`, `confidenceThreshold=0.4`, `autoRejectReport=false`, full 664-image Colab parity evidence (`max_logit_abs_diff=0.00021267`, `max_prob_abs_diff=0.00003283`, `argmax_agreement_rate=1.0`, `manual_review_routing_agreement_rate=1.0`), and documented limitations.

### 3. Real EfficientNet-B0 Inference on 4 Unseen Representative Urban Photos
Tested via live `POST /ai/classify/upload` using 4 freshly generated out-of-distribution photorealistic smartphone-style test images stored outside Git (not real Moroccan citizen photos):

| Target Scene | Image Size | Predicted | Confidence | All Calibrated Probs (`P / W / S / O`) | Routing & Contract Checks |
| --- | --- | --- | ---: | --- | --- |
| `POTHOLE` (asphalt road pothole) | `1152×864` | `POTHOLE` | `0.9956` | `0.9956 / 0.0032 / 0.0001 / 0.0011` | `isReportCategory=true`, `autoRejectReport=false`, `predictedSeverity=null`, `SEVERITY_MODEL_UNAVAILABLE` |
| `WASTE` (sidewalk illegal dumping pile) | `1152×864` | `POTHOLE` (OOD miss) | `0.5330` | `0.5330 / 0.2158 / 0.0015 / 0.2496` | `isReportCategory=true`, `autoRejectReport=false`, `predictedSeverity=null`, `SEVERITY_MODEL_UNAVAILABLE` |
| `STREETLIGHT` (daytime bent lamp pole) | `864×1152` | `WASTE` (OOD miss) | `0.6616` | `0.0419 / 0.6616 / 0.1327 / 0.1638` | `isReportCategory=true`, `autoRejectReport=false`, `predictedSeverity=null`, `SEVERITY_MODEL_UNAVAILABLE` |
| `OTHER` (clean intact street & sidewalk) | `1152×864` | `OTHER` | `0.8161` | `0.0318 / 0.1487 / 0.0034 / 0.8161` | `isReportCategory=false`, `OTHER_MODEL_ONLY_CATEGORY`, `autoRejectReport=false` |

**Honest OOD domain-shift finding:** While the model scored `91.88%` macro F1 on the in-distribution held-out test split, out-of-distribution testing immediately surfaced the exact dataset biases previously warned about: `WASTE` (`85.4%` TACO close-up litter vs `14.6%` illegal dumping in `v2_1_clean`) misclassified a wide-shot sidewalk dumping pile, and `STREETLIGHT` (`163` train / `35` test images from one source) misclassified a daytime broken pole against an overcast sky. Furthermore, the `0.40` validation-selected threshold allowed both OOD errors to exceed `0.40`, underscoring why human staff review (`AWAITING_VALIDATION`), `autoRejectReport=false`, and real Moroccan urban dataset collection/re-calibration are required before production deployment.

### 4. Calibration, Multi-Photo Aggregation, Invalid Input & Contract Checks
- **Temperature calibration:** Direct CPU `onnxruntime` `softmax(logits / 1.90588)` matched FastAPI HTTP probabilities within `4.2e-7` (`raw_logits_finite=true`).
- **Multi-photo aggregation:** Consistent 2-photo batch preserved `POTHOLE` (`0.9956`, `photoDisagreement=false`); mixed conflicting pair (`POTHOLE 0.9956` + `WASTE 0.6616`) produced order-invariant averaged probabilities (`POTHOLE 0.5187`, `WASTE 0.3324`), `photoDisagreement=true`, `MULTI_PHOTO_DISAGREEMENT` + `SEVERITY_MODEL_UNAVAILABLE`, and `autoRejectReport=false`.
- **Invalid-image & security handling (all RFC 7807 `application/problem+json`):** corrupt JPEG (`400 CORRUPT_IMAGE`), unsupported GIF (`415 UNSUPPORTED_MEDIA_TYPE`), PNG-as-JPEG MIME mismatch (`415 UNSUPPORTED_MEDIA_TYPE`), >5 MiB upload (`413 IMAGE_TOO_LARGE`), 6 photos (`400 INVALID_IMAGE_COUNT`), and `../etc/passwd.jpg` MinIO key traversal (`400 INVALID_IMAGE_KEY`).
- **API & RabbitMQ contract compatibility:** `predictedCategory {code, confidence}` and `modelVersion` passed `jsonschema` validation against `infrastructure/rabbitmq/schemas/v1/event.schema.json` (`AIAnalysisCompleted`). Confirmed `predictedSeverity` is required in the current v1 RabbitMQ schema (`WorkflowEvent.java`); HTTP `/ai/classify` returns `predictedSeverity=null` + `severityFallback` (`MANUAL_REVIEW_REQUIRED`) without fabricating severity, so Issue #23 RabbitMQ integration must wait for Issue #21 or a coordinated nullable severity schema update with Yazid.

### 5. Measured Local CPU Latency (Windows CPU, `ORT_ENABLE_EXTENDED`, `1152×864` JPEGs)

| Workload | Samples | Min (ms) | Median (ms) | Mean (ms) | P95 (ms) | Max (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Single photo — ONNX Runtime inference only | 20 | 31.21 | 38.61 | 40.05 | 54.52 | 56.86 |
| Single photo — end-to-end HTTP (`/ai/classify/upload`) | 20 | 87.11 | 116.25 | 117.97 | 142.02 | 145.47 |
| 3-photo batch — ONNX Runtime inference only | 10 | 122.93 | 158.73 | 170.71 | 302.03 | 302.03 |
| 3-photo batch — end-to-end HTTP (`/ai/classify/upload`) | 10 | 370.24 | 403.23 | 418.73 | 574.51 | 574.51 |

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

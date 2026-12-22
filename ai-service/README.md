# AI Service

Local CPU ONNX image classification service for CivicSignal (FastAPI, Python 3.12). Runs without PyTorch, a GPU, Gemini, or any paid inference API.

## Quick Start

Run from `ai-service/` with Python 3.12:

```powershell
python -m pip install -r requirements.txt
$env:AI_MODEL_DIR = "C:\CivicSignal\models\classification\v1"  # optional; see deployment guide
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

See [docs/LOCAL_INFERENCE_DEPLOYMENT.md](docs/LOCAL_INFERENCE_DEPLOYMENT.md) for full Google Drive -> Windows transfer, SHA-256 verification, and private MinIO configuration instructions.

## HTTP Endpoints

| Method & Path | Scope | Behavior |
| --- | --- | --- |
| `GET /ai/health` | Liveness | Returns `{"status": "ok", "service": "ai-service"}` (HTTP 200) |
| `GET /ai/ready` | Readiness | Returns HTTP 200 only when the ONNX bundle passes checksum, compatibility, and startup warmup checks; HTTP 503 Problem Details otherwise |
| `GET /ai/models` | Metadata | Exposes loaded `modelVersion`, canonical classes, calibration temperature, validation-selected confidence threshold, `CPUExecutionProvider` / `ORT_ENABLE_EXTENDED`, severity fallback status, and honest limitations |
| `POST /ai/classify` | Internal (JSON) | Classifies 1–5 private MinIO report photo keys (`reports/<reportId>/<photoId>.(jpg\|png\|webp)`) |
| `POST /ai/classify/upload` | Internal / local (multipart) | Classifies 1–5 uploaded JPEG/PNG/WebP photos (max 5 MiB each, 26 MiB total, 25M pixels) |

## Design & Contract Guarantees

- **Runtime parity:** Explicitly pins `CPUExecutionProvider` and `ORT_ENABLE_EXTENDED` (matching Issue #20 export verification).
- **Exact preprocessing:** RGB, EXIF auto-orientation, `224×224` aspect-preserving letterbox (`fill=[124, 116, 104]`), and ImageNet normalization loaded from `preprocessing.json`.
- **Multi-photo aggregation:** Averages temperature-calibrated probabilities across 1–5 report photos (`mean_calibrated_probabilities`) and flags high-confidence cross-category disagreement for manual review.
- **No auto-rejection & `OTHER` model-only:** `OTHER` is never a `Report` category; uncertain or `OTHER` predictions route to staff manual validation (`AWAITING_VALIDATION`) and `autoRejectReport` is always `false`.
- **No fabricated severity:** `predictedSeverity` is `null` with an explicit `severityFallback` (`MANUAL_REVIEW_REQUIRED`) until Issue #21 implements a verified severity model.
- **Boundary:** Strictly separate from `ai-service/training/`. Does not consume RabbitMQ messages (Issue #23).

## Automated Tests

```powershell
python -m unittest discover -s tests -p test_dataset_prep.py -v
python -m unittest discover -s tests -p test_classification.py -v
python -m unittest discover -s tests -p test_inference.py -v
# With Uvicorn running on AI_TEST_URL:
python -m unittest discover -s tests -p test_health.py -v
```

# models

Local model weights, ONNX exports, evaluation summaries, and versioned preprocessing metadata.

All binary weights and exported artifacts inside this directory are **gitignored** (except this `README.md`). Trained models are stored in Google Drive during Colab runs (`/content/drive/MyDrive/CivicSignal/models/classification/v1`) and mounted or provisioned into `ai-service/models/` during serving integration.

## Expected Classification Bundle Layout (`classification/v1`)

Produced by `python -m classification export` (Issue #20):

- `best_model.pt` — PyTorch EfficientNet-B0 checkpoint (selected by validation macro F1)
- `model.onnx` — ONNX opset-17 model with dynamic batch axis (PyTorch/ONNX parity-verified)
- `class_mapping.json` — Deterministic `POTHOLE` / `WASTE` / `STREETLIGHT` / `OTHER` mapping & routing policy
- `preprocessing.json` — `224x224` aspect-preserving letterbox + ImageNet normalization contract
- `model_metadata.json` — Model version, training hyperparameters, calibrated temperature, confidence threshold, provenance & licenses
- `dataset_manifest_checksums.json` — SHA-256 checksums of the `v2_1_clean` split manifests
- `evaluation_metrics.json` — Validation and held-out test metrics, calibration, source breakdown, and latency
- `MODEL_CARD.md` — Model card documenting dataset composition, provenance, real evaluation metrics, and known limitations
- `artifact_checksums.sha256` — SHA-256 checksums of every exported artifact file

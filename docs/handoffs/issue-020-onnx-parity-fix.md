# Issue 020 (Follow-up) — Permanent ONNX `ORT_ENABLE_EXTENDED` Parity Verification Fix

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/20
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/65
- Responsible developer / reviewer: Marouane (`@marouaneouazry`, AI owner) / Yazid (`@yazidixon`, reviewer)
- Branch and base develop SHA: `fix/ai-onnx-parity-verification` from `origin/develop` (`0ee6275`)
- Status and date (verify live): Ready for review & Colab re-export execution — 2026-12-22

## Implementation and decisions

### Verified Colab L4 GPU Training & Held-Out Evaluation Results (completed by Marouane)
- Dataset: `v2_1_clean` (`4,429` images: `3,101` train / `664` val / `664` held-out test, `seed=42`).
- Best checkpoint: epoch `17` (`best_model.pt` in Google Drive `/content/drive/MyDrive/CivicSignal/models/classification/v1`).
- Validation accuracy: `93.98%` | Validation macro F1: `94.09%`.
- Held-out test accuracy: `91.27%` | Test balanced accuracy: `92.24%` | Test macro F1: `91.88%` | Test weighted F1: `91.25%` | Test ECE: `0.0354`.
- Validation-fitted calibration temperature: `1.90588` | Validation-selected confidence threshold: `0.40`.
- Held-out test per-class results:
  - `POTHOLE` (n=224): P `0.8889`, R `0.8571`, F1 `0.8727`
  - `WASTE` (n=225): P `0.9912`, R `1.0000`, F1 `0.9956`
  - `STREETLIGHT` (n=35): P `0.9444`, R `0.9714`, F1 `0.9577`
  - `OTHER` (n=180): P `0.8378`, R `0.8611`, F1 `0.8493`

### Root cause & permanent ONNX export verification fix
- Initial opset-17 ONNX export passed structural validation (`onnx.checker.check_model`), but default ONNX Runtime (`ORT_ENABLE_ALL`) produced a max logit difference of `0.00124383` against the `0.001` tolerance. Disabling PyTorch MKLDNN did not resolve it; `ORT_DISABLE_ALL`, `ORT_ENABLE_BASIC`, and `ORT_ENABLE_EXTENDED` all passed parity.
- Diagnostic verification with `ORT_ENABLE_EXTENDED` on `CPUExecutionProvider` (`onnxruntime==1.32.0`) across all `664` validation images produced: `passed=true`, max logit diff `0.00021267`, mean logit diff `0.00001714`, max prob diff `0.00003283`, `100%` argmax agreement, `100%` manual-review routing agreement.
- Permanent changes implemented:
  - Explicitly pinned `onnx_execution_provider="CPUExecutionProvider"` and `onnx_graph_optimization_level="ORT_ENABLE_EXTENDED"` in `config.py` and `configs/efficientnet_b0_v1.json`, disallowing `ORT_ENABLE_ALL` while preserving both numerical tolerances (`0.001` logits and `0.001` probabilities).
  - Extended `verify_logit_parity` with finite-value checks (`NaN`/`Inf` rejection), calibrated `temperature` + `confidence_threshold` routing checks, `OTHER` class routing agreement, and `manual_review_routing_agreement_rate == 1.0`.
  - Updated `run_pytorch_onnx_parity_check` and `cli.py` (`export` and `verify-onnx`) to explicitly configure `SessionOptions().graph_optimization_level = ORT_ENABLE_EXTENDED` and stream the **full validation split** (`664/664` images) using the validation-fitted `temperature` and `recommended_confidence_threshold` from existing `evaluation_metrics.json`.
  - Recorded `inference_runtime_contract` (`CPUExecutionProvider`, `ORT_ENABLE_EXTENDED`, opset `17`, tolerances `0.001`), runtime versions (`python`, `torch`, `numpy`, `onnxruntime`, `onnx`), and full parity metrics in `model_metadata.json` and `MODEL_CARD.md`.
  - Preserved existing `best_model.pt` and `evaluation_metrics.json` verbatim on re-export so Marouane can re-export in Colab without retraining, regenerating splits, or repeating held-out test evaluation.
  - Updated `civicsignal_issue20_classification.ipynb` and `CLASSIFICATION_GUIDE.md` with the exact Re-Export Only procedure and documented dataset bias, the limited `35`-image `STREETLIGHT` test set, and the requirement for independent Moroccan urban citizen images before production rollout.
- **Important disclosure:** The regenerated Google Drive artifact bundle is **not** reported as verified until Marouane executes the updated Cell 8 export procedure in Google Colab.

## Affected files, contracts and migrations

- `ai-service/training/classification/config.py`
- `ai-service/training/classification/configs/efficientnet_b0_v1.json`
- `ai-service/training/classification/export.py`
- `ai-service/training/classification/cli.py`
- `ai-service/training/notebooks/civicsignal_issue20_classification.ipynb`
- `ai-service/training/docs/CLASSIFICATION_GUIDE.md`
- `ai-service/tests/test_classification.py`
- `docs/handoffs/issue-020-onnx-parity-fix.md`
- **No changes** to Java services, Angular apps, `ai-service/app`, `ai-service/requirements.txt`, RabbitMQ, or database migrations.

## Tests and CI

### Local standalone verification (2026-12-22, `ai-service/` cwd, Python 3.12.10)
- `python -m pip check` -> PASS
- `python -m compileall -q app tests training` -> PASS
- `python -m unittest discover -s tests -p test_dataset_prep.py -v` -> PASS (24/24)
- `python -m unittest discover -s tests -p test_classification.py -v` -> PASS (15/15, including new regression tests for `ORT_ENABLE_ALL` rejection, `0.00124383` failure vs `0.00021267` pass, `NaN`/`Inf` rejection, confidence-threshold routing disagreement failure, and `evaluation_metrics.json` preservation on re-export)
- Local Uvicorn + `test_health.py` -> PASS (1/1)

### Hosted GitHub Actions CI (PR #65, commit `c6f0e88`, 10/10 PASS on 2026-12-22)
- `FastAPI checks and HTTP smoke test`: **PASS** (19s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51085251237/job/157740623835
- `Angular build and unit tests`: **PASS** (41s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51085251239/job/157740624860
- `contracts-and-broker`: **PASS** (1m6s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/51085251187/job/157740624347
- `Maven` (6/6 services): **PASS** — https://github.com/marouaneouazry/CivicSignal/actions/runs/51085251085
- `GitGuardian Security Checks`: **PASS** (1s)

### Deferred / pending
- Re-running `python -m classification export` in Google Colab against `/content/drive/MyDrive/CivicSignal/models/classification/v1` to produce the regenerated `ORT_ENABLE_EXTENDED` bundle and fresh `artifact_checksums.sha256` (executed by Marouane after reviewing/pulling this branch).

## Security and privacy

- Zero model weights, raw images, private photos, or credentials committed.
- Preserves `OTHER` model-only policy and `autoRejectReport=false`.

## Blockers and integration

- FastAPI CPU inference (Issue #22 follow-up PR) pins the identical `CPUExecutionProvider` + `ORT_ENABLE_EXTENDED` contract exported in `model_metadata.json`.
- Before production deployment, validate the model on independent Moroccan municipal urban photographs (especially streetlights and waste) to measure real-world domain shift beyond the `35`-image single-source `STREETLIGHT` test set.

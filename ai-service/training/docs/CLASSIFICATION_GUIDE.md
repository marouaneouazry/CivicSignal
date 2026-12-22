# CivicSignal Issue #20 — EfficientNet-B0 Image Classification Guide (Google Colab + Drive)

This guide explains how to train, evaluate, and export the CivicSignal baseline 4-class urban incident classifier (`POTHOLE`, `WASTE`, `STREETLIGHT`, `OTHER`) in Google Colab using the verified `v2_1_clean` dataset already stored in Google Drive.

## 1. Prerequisites & Google Drive Layout

No dataset downloads or credentials are required. Verify these existing Drive folders exist before running:

| Role | Google Drive Path | Access |
| --- | --- | --- |
| Raw images | `/content/drive/MyDrive/CivicSignal/datasets/raw` | Read-only (reused as-is) |
| Verified manifests (`seed=42`) | `/content/drive/MyDrive/CivicSignal/datasets/v2_1_clean` | Read-only (**never** regenerated) |
| Model artifacts output | `/content/drive/MyDrive/CivicSignal/models/classification/v1` | Read/write (checkpoints, plots, ONNX, Model Card) |

### Verified Dataset Composition (`v2_1_clean`, `seed=42`, total = `4,429` images)

| Category | Train | Validation | Test | Notes |
| --- | ---: | ---: | ---: | --- |
| `POTHOLE` | 1,048 | 224 | 224 | Multi-source road damage |
| `WASTE` | 1,050 | 225 | 225 | Multi-source; carries source-bias warnings |
| `STREETLIGHT` | 163 | 35 | 35 | **Underrepresented; single source** (clean Damaged Lights fork v2) |
| `OTHER` | 840 | 180 | 180 | **Model-only** hard-negative/catch-all class |

### Dataset Provenance, Licenses & Attribution

- **Damaged Lights clean export provenance:** Replaced the augmented `Damaged Lights v1` export with an unaugmented Roboflow fork version 2 containing **619 original images** (derived from `godspeed-yqpeo/damaged-lights`). Verify the exact fork workspace/project URL and `CC BY 4.0` attribution in your Colab `source_inventory.json` before external model distribution.
- **Smartathon Urban Visual Pollution** (`smartathon-n3kfm/visual-pollution-iojfm`): `CC BY 4.0` (verify live; questionable `WASTE`/`STREETLIGHT` annotations were quarantined in v2.1).
- **Annotated Potholes with Severity Levels** (`kaggle.com/datasets/idanbaru/annotated-potholes-with-severity-levels`): `ODbL-1.0 / DbCL-1.0` (verify share-alike and attribution terms; severity annotations are **not** used here).
- **Annotated Potholes Kaggle (Roboflow)** (`salem-team/annotated-potholes-kaggle`, v1 unaugmented): `CC BY 4.0` (verify live).
- **Illegal Dumping** (`development-outcomex/illegal-dumping`): verify license on live Roboflow project page.
- **TACO v12 (unaugmented)** (`mohamed-traore-2ekkp/taco-trash-annotations-in-context/dataset/12`): `CC BY 4.0` (Pedro F. Proenca & Pedro Simoes / Mohamed Traore export).

### Honest Limitations

- **`STREETLIGHT` underrepresentation & single-source risk:** Only 163 training, 35 validation, and 35 test images originate from a single dataset source. Class-weighted cross-entropy (computed strictly from training counts) compensates during optimization, but the 35-image test sample carries wide confidence intervals and may generalize poorly to new lighting hardware or night/day conditions.
- **`WASTE` source bias:** Monitor the per-source evaluation table in `evaluation_metrics.json` to ensure strong performance across both Illegal Dumping and TACO sources.
- **Moroccan domain validation pending:** Public training and test datasets do not represent real Moroccan municipal citizen submissions. Independent Moroccan urban images have **not** been validated yet and must be evaluated before production rollout.
- **`OTHER` policy:** `OTHER` is strictly model-only (never a `Report` category in `report-service`). Uncertain or `OTHER` predictions route to staff manual validation (`AWAITING_VALIDATION`) and **never** auto-reject a citizen report.
- **Severity out of scope:** Unverified source severity hints are never used; severity estimation is deferred to Issue #21.

## 2. Step-by-Step Google Colab Execution

1. Open [civicsignal_issue20_classification.ipynb](../notebooks/civicsignal_issue20_classification.ipynb) in Google Colab.
2. Enable GPU acceleration: **Runtime -> Change runtime type -> T4 GPU** (or L4/A100 if available).
3. Run cells sequentially from top to bottom:
   - **Cell 1–2 (GPU & Drive Mount):** Mounts Drive, confirms CUDA GPU, and sets Drive paths (`raw`, `v2_1_clean`, `models/classification/v1`).
   - **Cell 3–4 (Repo & Dependencies):** Clones/updates CivicSignal (`feature/ai-image-classification`, or `develop` once merged) and installs only missing packages (`onnx`, `onnxruntime`) without overwriting Colab's CUDA PyTorch.
   - **Cell 5–6 (Manifest Validation):** Runs `python -m classification validate-manifests --verify-decode` to confirm zero cross-split leakage, readable images, manifest SHA-256 checksums, and train-only class weights.
   - **Cell 7–8 (Scratch Staging):** Runs `python -m classification stage-data` to copy only the 4,429 selected images into `/content/scratch_images` for fast GPU I/O.
   - **Cell 9–10 (Two-Stage Training):** Runs `python -m classification train`:
     - Stage 1: frozen feature extractor, 5 epochs, `AdamW(lr=1e-3)`, `CosineAnnealingLR`, AMP.
     - Stage 2: full fine-tuning from best Stage-1 weights, up to 20 epochs, `AdamW(backbone_lr=1e-4, head_lr=3e-4)`, `CosineAnnealingLR`, early stopping on **validation macro F1** (`patience=6`).
     - Saves `last_checkpoint.pt` and `best_model.pt` to Google Drive every epoch. If Colab disconnects, simply re-run Cells 1–4, 7–8, and 9–10 (`FRESH_START = False`) to resume from the exact epoch, optimizer, scheduler, scaler, and early-stopper state.
   - **Cell 11–14 (Evaluation & Plots):** Runs `python -m classification evaluate`:
     - Evaluates validation split first, fits temperature scaling `T` and selects the confidence threshold **exclusively on validation**.
     - Locks `T` and the threshold, then runs the **single final evaluation on the untouched held-out test split**.
     - Renders training loss/accuracy/macro-F1 curves, validation/test confusion matrices, calibration reliability diagrams, and top misclassification grids into `models/classification/v1/plots/`.
   - **Cell 15–16 (ONNX Export & Artifact Bundle):** Runs `python -m classification export`:
     - Exports `model.onnx` (opset 17, dynamic batch axis, input `pixel_values`, output `logits`).
     - Runs CPU PyTorch vs `onnxruntime` numerical, finite-value, and routing parity verification across the **full validation split (all 664 images)** using **`CPUExecutionProvider`** and **`ORT_ENABLE_EXTENDED`** (`max_abs_diff_tol=0.001`, `prob_abs_diff_tol=0.001`, `argmax_agreement_rate=1.0`, `manual_review_routing_agreement_rate=1.0`, `other_class_agreement_rate=1.0`) — exits non-zero if parity fails.
     - Preserves existing `best_model.pt` and `evaluation_metrics.json` verbatim and writes all 8 required artifacts plus `artifact_checksums.sha256` to Google Drive.

## 2b. Re-Export Only Procedure (After ONNX `ORT_ENABLE_EXTENDED` Fix — No Retraining)

If you have already completed training and held-out test evaluation in Google Drive (`/content/drive/MyDrive/CivicSignal/models/classification/v1`), regenerate the verified ONNX artifact bundle **without retraining, regenerating splits, or re-evaluating the held-out test set**:

1. Open [civicsignal_issue20_classification.ipynb](../notebooks/civicsignal_issue20_classification.ipynb) in Google Colab (CPU or GPU runtime is fine for CPU ONNX export & parity).
2. Run **Cell 1–2** (mount Drive and set `RAW_ROOT`, `MANIFESTS_DIR`, `ARTIFACT_DIR`).
3. Run **Cell 3–4** (clone/pull `fix/ai-onnx-parity-verification` or `develop` once merged, and verify `onnx`/`onnxruntime` are installed).
4. Optionally run **Cell 7–8** (`stage-data`) to copy the 4,429 images to `/content/scratch_images` for fast validation I/O (or skip and let Cell 16 read directly from `RAW_ROOT`).
5. **Skip Cells 9–14** (do **not** re-run training or held-out evaluation).
6. Run **Cell 15–16** (`python -m classification export`). Confirm:
   - `onnx_parity.passed == true` and `onnx_parity.all_finite == true`
   - `onnx_parity.graph_optimization_level == "ORT_ENABLE_EXTENDED"` and `onnx_parity.execution_provider == "CPUExecutionProvider"`
   - `onnx_parity.sample_count == 664` (`input_source == "full_validation_split"`)
   - `argmax_agreement_rate == 1.0` and `manual_review_routing_agreement_rate == 1.0`
   - `best_model.pt` and `evaluation_metrics.json` timestamps/contents remain preserved, and `artifact_checksums.sha256` is regenerated with every artifact hash.

> **Why `ORT_ENABLE_EXTENDED`?** Diagnostics on the trained EfficientNet-B0 checkpoint showed that ONNX Runtime's `ORT_ENABLE_ALL` graph optimization produced a max logit drift of `0.00124383` (exceeding the `0.001` tolerance), while `ORT_DISABLE_ALL`, `ORT_ENABLE_BASIC`, and `ORT_ENABLE_EXTENDED` all passed parity (`0.00021267` max logit diff across all 664 validation images on `ORT_ENABLE_EXTENDED`). Both export verification and FastAPI production CPU inference explicitly pin `ORT_ENABLE_EXTENDED`.

## 3. Exported Artifact Bundle (`/models/classification/v1`)

| File | Description |
| --- | --- |
| `best_model.pt` | Best PyTorch checkpoint selected by validation macro F1 |
| `model.onnx` | ONNX Runtime model (opset 17, dynamic batch, parity-verified) |
| `class_mapping.json` | Deterministic class indices + CivicSignal routing (`OTHER` model-only, `auto_reject_report: false`) |
| `preprocessing.json` | Exact `224x224` letterbox (`fill=[124,116,104]`) + ImageNet mean/std contract |
| `model_metadata.json` | Model version, hyperparameters, inference contract, provenance, licenses, parity report |
| `dataset_manifest_checksums.json` | SHA-256 checksums and exact split counts of `v2_1_clean` manifests |
| `evaluation_metrics.json` | Full validation & held-out test metrics, calibration, source breakdowns, latency |
| `MODEL_CARD.md` | Human-readable model card documenting dataset provenance, real metrics, and limitations |
| `artifact_checksums.sha256` | SHA-256 checksums of all exported artifact files |

## 4. Security & Git Hygiene

- Never commit `.pt`, `.onnx`, raw images, private photos, or credentials to Git.
- Record verified Colab training metrics in a follow-up handoff or Issue #20 comment after Colab execution completes.

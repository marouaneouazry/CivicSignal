# Issue 020 — EfficientNet-B0 image classification training, evaluation, and ONNX export pipeline

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/20
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/64
- Responsible developer / reviewer: Marouane (`@marouaneouazry`, AI owner) / Yazid (`@yazidixon`, reviewer)
- Branch and base develop SHA: `feature/ai-image-classification` from `origin/develop` (`a6d7caf14a5d3b52dcafebd3655c22645dd6924d`)
- Status and date (verify live): Ready for review & Colab GPU execution — 2026-12-22

## Implementation and decisions

Implemented the offline PyTorch + torchvision **EfficientNet-B0** transfer-learning, evaluation, calibration, ONNX export, and Google Colab execution workflow for CivicSignal Issue #20, aligned with `docs/CivicSignal_Conception_UML_Architecture_PFA_EMSI.pdf` (v2.1), `docs/API-CONTRACTS.md`, and the Issue #19 handoffs (`v2_1_clean` dataset).

### Dataset consumption, provenance & honest limitations
- Consumes existing verified Google Drive `v2_1_clean` split manifests read-only (`/content/drive/MyDrive/CivicSignal/datasets/v2_1_clean`) and existing raw images (`/content/drive/MyDrive/CivicSignal/datasets/raw`) without re-downloading datasets or regenerating/reshuffling splits.
- Actual verified `v2_1_clean` split counts (`seed=42`, total `4,429` images):
  - `POTHOLE`: `1,048` train / `224` val / `224` test
  - `WASTE`: `1,050` train / `225` val / `225` test
  - `STREETLIGHT`: `163` train / `35` val / `35` test
  - `OTHER`: `840` train / `180` val / `180` test
- **Clean Damaged Lights export provenance:** Replaced the augmented `Damaged Lights v1` export with an unaugmented Roboflow fork version 2 containing **619 original images** (derived from `godspeed-yqpeo/damaged-lights`). Exact fork URL and upstream `CC BY 4.0` / `ODbL-1.0` attribution notes are documented in `ai-service/training/classification/configs/efficientnet_b0_v1.json`, `ai-service/training/docs/CLASSIFICATION_GUIDE.md`, and generated `MODEL_CARD.md`.
- **Recorded limitations:**
  - `STREETLIGHT` remains underrepresented (`163/35/35`) and originates from a single dataset source, creating domain/background overfitting risk and wider test recall/F1 variance.
  - `WASTE` carries source-bias warnings from Issue #19 diagnostics; per-source evaluation metrics are computed and surfaced in `evaluation_metrics.json` and `MODEL_CARD.md`.
  - Severity estimation is explicitly out of scope (deferred to Issue #21 with human-verified ground truth only); unverified severity hints are never read or used.
  - `OTHER` remains strictly model-only (`is_report_category = false`, never a `Report` category in `report-service`). Uncertain or `OTHER` predictions route to staff manual validation (`AWAITING_VALIDATION`) and **never** automatically reject citizen reports (`autoRejectReport = false`).

### Model, training, evaluation & export architecture
- **Modular offline package (`ai-service/training/classification/`):**
  - `__init__.py` & `config.py` + `configs/efficientnet_b0_v1.json`: canonical deterministic class order `("POTHOLE", "WASTE", "STREETLIGHT", "OTHER")`, validated hyperparameters (`224x224`, `seed=42`, `stage2_backbone_lr < stage1_lr`), Drive paths, provenance, licenses, and limitations.
  - `dataset.py`: read-only CSV/JSONL split loader, cross-split leakage verifier (`record_id`, `relative_path`, `sha256`, `incident_group_id`), image integrity checks (existence, non-empty, optional Pillow decode), manifest SHA-256 hashing, **train-only** inverse-frequency class weights (`compute_train_class_weights`), and idempotent Colab scratch SSD staging (`stage_selected_images_to_scratch`) copying only selected images.
  - `transforms.py`: `224x224` aspect-ratio-preserving letterbox (`ResizePadToSquare` filled with ImageNet RGB mean `(124, 116, 104)` + ImageNet normalization), training-only augmentations (horizontal flip, mild affine, color jitter; no vertical flip), zero augmentation on val/test, and serving-ready `preprocessing.json` metadata.
  - `model.py`: reproducible RNG seeding, `torchvision.models.efficientnet_b0(weights=IMAGENET1K_V1)` with Dropout + 4-class linear head, Stage-1 feature-extractor freeze, Stage-2 unfreeze with differential parameter groups.
  - `trainer.py`: two-stage transfer learning (`Stage 1`: frozen backbone 5 epochs `lr=1e-3`; `Stage 2`: fine-tuning up to 20 epochs `backbone_lr=1e-4` / `head_lr=3e-4`), `AdamW`, `CosineAnnealingLR`, mixed precision (`torch.amp.autocast` + `GradScaler`), gradient clipping, early stopping on **validation macro F1** (`EarlyStopper`), per-epoch Google Drive `last_checkpoint.pt` persistence/resume, `best_model.pt` selection, and strict isolation (test split never accessed).
  - `metrics.py` & `plots.py`: pure-Python metrics (accuracy, balanced accuracy, macro/weighted P/R/F1, per-class P/R/F1/support, confusion matrix), source-specific breakdown, confidence calibration & uncertainty (ECE, MCE, Brier score, NLL, normalized entropy, reliability bins), **validation-only** scalar temperature scaling and confidence threshold tuning, top misclassifications extraction, CivicSignal `API-CONTRACTS.md` prediction formatting, and matplotlib plots (loss curves, accuracy/macro-F1 curves, val/test confusion matrices, reliability diagrams, misclassification thumbnail grids).
  - `export.py` & `cli.py`: ONNX opset-17 export with dynamic batch axis (`pixel_values` -> `logits`, forcing `dynamo=False` on PyTorch >= 2.5 for compatibility), CPU PyTorch vs `onnxruntime` numerical parity verification (`max_abs_diff_tol=1e-3`, `prob_abs_diff_tol=1e-3`, `argmax_agreement_rate=1.0`), and full 8-artifact bundle export (`best_model.pt`, `model.onnx`, `class_mapping.json`, `preprocessing.json`, `model_metadata.json`, `dataset_manifest_checksums.json`, `evaluation_metrics.json`, `MODEL_CARD.md`, plus `artifact_checksums.sha256`).
- **Google Colab GPU notebook & guide:**
  - `ai-service/training/notebooks/civicsignal_issue20_classification.ipynb` (clean, unexecuted, pure-Python AST-verified cells, GPU runtime hint, mounts Drive, stages selected images to `/content/scratch_images`, supports resume from Drive checkpoints, runs single final held-out test evaluation, exports ONNX + parity verification + Model Card to `/content/drive/MyDrive/CivicSignal/models/classification/v1`).
  - `ai-service/training/docs/CLASSIFICATION_GUIDE.md` with sequential Colab execution instructions, provenance, licenses, and limitations.
- **Remaining work (external to this PR):** Marouane executes `civicsignal_issue20_classification.ipynb` on a Google Colab GPU runtime to produce real trained weights, real evaluation metrics, and real ONNX parity outputs in Google Drive (`/models/classification/v1`). No training metrics have been invented.

## Affected files, contracts and migrations

- **Owner:** Marouane (`ai-service/training`, `ai-service/tests`, `ai-service/models/README.md`, `.github/workflows/python.yml`).
- **Added files:**
  - `ai-service/training/requirements-classification.txt`
  - `ai-service/training/classification/__init__.py`
  - `ai-service/training/classification/__main__.py`
  - `ai-service/training/classification/config.py`
  - `ai-service/training/classification/configs/efficientnet_b0_v1.json`
  - `ai-service/training/classification/dataset.py`
  - `ai-service/training/classification/transforms.py`
  - `ai-service/training/classification/model.py`
  - `ai-service/training/classification/metrics.py`
  - `ai-service/training/classification/plots.py`
  - `ai-service/training/classification/trainer.py`
  - `ai-service/training/classification/export.py`
  - `ai-service/training/classification/cli.py`
  - `ai-service/training/notebooks/civicsignal_issue20_classification.ipynb`
  - `ai-service/training/docs/CLASSIFICATION_GUIDE.md`
  - `ai-service/tests/test_classification.py`
  - `docs/handoffs/issue-020-ai-image-classification.md`
- **Modified files:**
  - `.github/workflows/python.yml` — added `Classification unit tests` step (`test_classification.py`) inside existing `FastAPI checks and HTTP smoke test` job; preserved job name, `test_dataset_prep.py`, and `test_health.py` Uvicorn smoke test.
  - `ai-service/training/README.md` — documented Issue #20 CLI commands and notebook/guide links.
  - `ai-service/models/README.md` — documented expected `classification/v1` exported artifact layout.
- **Unmodified boundaries:** Zero changes to Java services, Angular apps, `ai-service/app`, `ai-service/requirements.txt`, RabbitMQ topology, database migrations, or `infrastructure/`.
- **Contracts / migrations:** None changed; exported `class_mapping.json`, `preprocessing.json`, `model_metadata.json`, and `format_prediction_for_contract` align with `docs/API-CONTRACTS.md` (`AIAnalysisCompleted`: `predictedCategory {code, confidence}`, `modelVersion`, `OTHER` model-only, `autoRejectReport: false`).

## Tests and CI

### Local standalone verification (executed 2026-12-22 on Windows Python 3.12.10, `ai-service/` cwd)
1. `python -m pip check` -> **PASS** (`No broken requirements found.`)
2. `python -m compileall -q app tests training` -> **PASS** (exit 0)
3. `python -m unittest discover -s tests -p test_dataset_prep.py -v` -> **PASS** (`Ran 24 tests in 4.446s — OK`)
4. `python -m unittest discover -s tests -p test_classification.py -v` -> **PASS** (`Ran 15 tests in 0.831s — OK`) — covers config invariants/rejections, notebook JSON/AST/hygiene, manifest validation & cross-split leakage rejection (`record_id`, `relative_path`, `sha256`, `incident_group_id`), missing/empty/traversal path rejection, idempotent scratch staging, train-only class weights on exact `v2_1_clean` counts (`1048/1050/163/840`), aspect-preserving letterbox math, preprocessing metadata, `EarlyStopper` checkpoint round-trip, classification/source/calibration/temperature-scaling/threshold/misclassification metrics, CivicSignal non-rejection contract, PyTorch/ONNX logit parity pass/fail verifier, artifact bundle & non-fabricated `MODEL_CARD.md` rendering, and CLI subcommands (`validate-manifests`, `stage-data`, `render-model-card`).

### Local HTTP smoke test (starts Uvicorn)
5. `python -m uvicorn app.main:app --host 127.0.0.1 --port 18087` + `AI_TEST_URL=http://127.0.0.1:18087 python -m unittest discover -s tests -p test_health.py -v` -> **PASS** (`Ran 1 test in 0.066s — OK`)

### Hosted GitHub Actions CI (PR #64, commit `db28cea`, 10/10 PASS on 2026-12-22)
- `FastAPI checks and HTTP smoke test` (includes `test_dataset_prep.py`, `test_classification.py`, and `test_health.py` Uvicorn smoke test): **PASS** (14s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50942620880/job/157262211512
- `Angular build and unit tests`: **PASS** (32s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50942621177/job/157262212416
- `contracts-and-broker`: **PASS** (1m0s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50942621072/job/157262212160
- `Maven` (`api-gateway`, `auth-service`, `eureka-server`, `notification-service`, `report-service`, `workflow-service`): **PASS** (6/6) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50942621544
- `GitGuardian Security Checks`: **PASS** (1s)

### Skipped / deferred checks (disclosed)
- **Live GPU training, evaluation plots, and ONNX export on real `v2_1_clean` images:** Not executed locally because `torch`, `torchvision`, `Pillow`, `matplotlib`, `onnx`, and a CUDA GPU are not installed in this local environment, and actual datasets reside on Google Drive. Deferred to Marouane's Google Colab T4 GPU execution of `civicsignal_issue20_classification.ipynb`.

## Security and privacy

- No trained weights (`.pt`, `.onnx`), raw images, datasets, private photos, or credentials are committed; all remain gitignored and stored in Google Drive.
- Manifest loader enforces safe relative paths (`_assert_safe_relative_path` rejects absolute paths and `..` traversal) and raises `SplitIntegrityError` on cross-split leakage or corrupt/empty files.
- Colab notebook contains zero secrets, zero executed cell outputs, and requires no API keys because it reuses existing Drive datasets.
- Inference contract strictly preserves non-rejection of citizen reports on low confidence or `OTHER` predictions.

## Blockers and integration

- **Dependencies:** Builds cleanly on merged Issue #19 PRs (#60, #62, #63) and verified Colab `v2_1_clean` dataset.
- **No overlapping edits** with Java/Angular PRs or `ai-service/app` serving code.
- **Next steps:**
  1. Merge this PR into `develop` after Yazid's review and green CI.
  2. Marouane runs `ai-service/training/notebooks/civicsignal_issue20_classification.ipynb` in Google Colab (T4 GPU) to train `efficientnet_b0_cls_v1`, review validation/test metrics, source-bias tables, calibration, and misclassification grids, and verify ONNX parity in `/content/drive/MyDrive/CivicSignal/models/classification/v1`.
  3. Record actual Colab training/test metrics and ONNX parity evidence before integrating ONNX inference into `ai-service/app` (Issue #22) and proceeding to severity estimation (Issue #21).

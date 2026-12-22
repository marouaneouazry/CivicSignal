# training

Offline dataset preparation, PyTorch model training, evaluation, and ONNX export code for CivicSignal AI.

This directory stays strictly separate from the FastAPI serving application (`ai-service/app`) and its runtime dependencies (`ai-service/requirements.txt`). Do not import from `ai-service/training` inside `ai-service/app`.

## Issue #20 — Image classification (`EfficientNet-B0`)

The `classification` package trains, evaluates, calibrates, and exports the 4-class urban incident classifier (`POTHOLE`, `WASTE`, `STREETLIGHT`, `OTHER`) on top of the verified Issue #19 `v2_1_clean` manifests:

- **Training & export config:** [configs/efficientnet_b0_v1.json](classification/configs/efficientnet_b0_v1.json)
- **Offline ML requirements:** [requirements-classification.txt](requirements-classification.txt)
- **Step-by-step Colab GPU guide:** [CLASSIFICATION_GUIDE.md](docs/CLASSIFICATION_GUIDE.md)
- **Colab GPU notebook:** [civicsignal_issue20_classification.ipynb](notebooks/civicsignal_issue20_classification.ipynb)

### Quick CLI usage (from `ai-service/training`)

```bash
python -m pip install -r requirements-classification.txt

# 1. Validate existing v2_1_clean split manifests read-only (zero leakage + train-only class weights)
python -m classification validate-manifests \
  --manifests-dir ../datasets/v2_1_clean \
  --image-root ../datasets/raw \
  --verify-decode

# 2. Optional: stage only selected images to fast local Colab scratch storage
python -m classification stage-data \
  --manifests-dir ../datasets/v2_1_clean \
  --raw-root ../datasets/raw \
  --scratch-root /content/scratch_images

# 3. Train two-stage EfficientNet-B0 (frozen -> fine-tune) with checkpointing/resume
python -m classification train \
  --manifests-dir ../datasets/v2_1_clean \
  --image-root /content/scratch_images \
  --artifact-dir ../models/classification/v1

# 4. Tune temperature & confidence threshold on validation, then evaluate held-out test once
python -m classification evaluate \
  --manifests-dir ../datasets/v2_1_clean \
  --image-root /content/scratch_images \
  --artifact-dir ../models/classification/v1

# 5. Export ONNX, verify PyTorch vs ONNX numerical parity, and write all 8 artifacts + MODEL_CARD.md
python -m classification export \
  --manifests-dir ../datasets/v2_1_clean \
  --image-root /content/scratch_images \
  --artifact-dir ../models/classification/v1
```

## Issue #19 — Dataset preparation pipeline

The `dataset_prep` package prepares reproducible, leakage-free datasets from external public sources using Google Colab and Google Drive:

- **Source registry & class mapping:** [configs/](dataset_prep/configs/) (`sources.json`, `class_mapping.json`, `pipeline.json` [v1], `pipeline_v2.json` [v2], `pipeline_v2_1.json` [v2.1 — corrected multi-signal dedup, provenance checks, balanced sampling, readiness gate])
- **Label & severity rubric:** [LABEL_RUBRIC.md](docs/LABEL_RUBRIC.md)
- **Step-by-step Colab + Drive guide:** [COLAB_GUIDE.md](docs/COLAB_GUIDE.md)
- **Colab notebooks:** [civicsignal_issue19_dataset_prep_v2_1.ipynb](notebooks/civicsignal_issue19_dataset_prep_v2_1.ipynb) (v2.1 recommended rerun) | [civicsignal_issue19_dataset_prep_v2.ipynb](notebooks/civicsignal_issue19_dataset_prep_v2.ipynb) (v2) | [civicsignal_issue19_dataset_prep.ipynb](notebooks/civicsignal_issue19_dataset_prep.ipynb) (v1)

### Additional v2 CLI commands (from `ai-service/training`)

```bash
# Run v2 pipeline into a separate v2 output directory with visual contact sheets
python -m dataset_prep run-all \
  --raw-root ../datasets/raw \
  --output-dir ../datasets/v2 \
  --pipeline-config dataset_prep/configs/pipeline_v2.json \
  --generate-contact-sheets

# Export annotation QA queue (quarantined + stratified audit sample) and apply human decisions
python -m dataset_prep qa-init --manifest ../datasets/v2/manifest_all.jsonl --output-dir ../datasets/v2/annotation_qa
python -m dataset_prep qa-apply --manifest ../datasets/v2/manifest_all.jsonl --decisions ../datasets/v2/annotation_qa/completed.csv --output-dir ../datasets/v2 --pipeline-config dataset_prep/configs/pipeline_v2.json

# Optional training-only bounding-box crops (strictly split == 'train')
python -m dataset_prep export-crops --manifest ../datasets/v2/manifest_all.jsonl --raw-root ../datasets/raw --output-dir ../datasets/v2/train_crops
```

### Quick CLI usage (from `ai-service/training`)

```bash
python -m pip install -r requirements-dataset.txt

# 1. Inspect local raw directory and license/credential status
python -m dataset_prep inventory --raw-root ../datasets/raw --output-dir ../datasets/v1

# 2. Dry-run acquisition check (no credentials printed; shows missing manual steps)
python -m dataset_prep acquire --raw-root ../datasets/raw --output-dir ../datasets/v1 --dry-run

# 3. Run full pipeline (parse -> validate -> dedup -> incident group -> 70/15/15 split -> manifests & stats)
python -m dataset_prep run-all --raw-root ../datasets/raw --output-dir ../datasets/v1

# 4. Export human-reviewable severity queue (CSV + Label Studio JSON)
python -m dataset_prep severity-init --manifest ../datasets/v1/manifest_all.jsonl --output-dir ../datasets/v1/severity_review

# 5. Merge completed human reviews and compute agreement / Cohen's kappa
python -m dataset_prep severity-merge \
  --manifest ../datasets/v1/manifest_all.jsonl \
  --reviews ../datasets/v1/severity_review/severity_review_queue_completed.csv \
  --output-manifest ../datasets/v1/manifest_with_severity.jsonl
```

### Policy reminders

- `OTHER` is a **model-only** class, not a `Report` category (`report.categories`). It must never trigger automatic citizen report rejection; reports predicted as `OTHER` or below the validation-tuned confidence threshold go to staff manual validation (`AWAITING_VALIDATION`).
- Source-generated severity labels are stored as `source_hint_unverified` and are **never** automatically promoted to human-verified ground truth.
- Never commit raw images, private photos, credentials (`kaggle.json`, `ROBOFLOW_API_KEY`), generated datasets, or model weights.

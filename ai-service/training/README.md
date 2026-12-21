# training

Offline dataset preparation, future PyTorch training, and evaluation code for CivicSignal AI.

This directory stays strictly separate from the FastAPI serving application (`ai-service/app`) and its runtime dependencies (`ai-service/requirements.txt`). Do not import from `ai-service/training` inside `ai-service/app`.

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

- `OTHER` is a **model-only** class, not a `Report` category (`report.categories`). It must never trigger automatic citizen report rejection; reports predicted as `OTHER` go to staff manual validation (`AWAITING_VALIDATION`).
- Source-generated severity labels are stored as `source_hint_unverified` and are **never** automatically promoted to human-verified ground truth.
- Never commit raw images, private photos, credentials (`kaggle.json`, `ROBOFLOW_API_KEY`), generated datasets, or model weights.

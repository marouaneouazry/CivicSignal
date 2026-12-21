# Google Colab & Google Drive Execution Guide (Issue #19)

This guide explains how to acquire the initial 5 datasets, verify licenses, run the reproducible dataset preparation pipeline, and export the human-reviewable severity queue using Google Colab and Google Drive.

> **Do not train models in this step.** Issue #19 stops at verified dataset manifests, statistics, and the severity annotation workflow. Model training happens in Issues #20 and #21.

## Prerequisites

1. **Google Drive** with enough free storage (at least **15–20 GB** recommended if downloading full RDD2022; **3–5 GB** if downloading only selected RDD2022 countries).
2. **Roboflow account** (free tier) + API key for:
   - `smartathon_visual_pollution`: `https://universe.roboflow.com/smartathon-n3kfm/visual-pollution-iojfm`
   - `roboflow_illegal_dumping`: `https://universe.roboflow.com/development-outcomex/illegal-dumping`
   - `roboflow_damaged_lights`: `https://universe.roboflow.com/godspeed-yqpeo/damaged-lights`
3. **Kaggle account** + API token (`kaggle.json` -> username & key) for:
   - `kaggle_annotated_potholes_severity`: `https://www.kaggle.com/datasets/idanbaru/annotated-potholes-with-severity-levels`
4. **RDD2022 manual download** (no API key required for Figshare DOI):
   - Repo: `https://github.com/sekilab/RoadDamageDetector` (code is MIT)
   - Dataset DOI: `https://doi.org/10.6084/m9.figshare.21431547` (verify dataset archive license before use)
   - Challenge portal (requires login if used): `https://crddc2022.sekilab.global/`

## Step 1 — Configure secrets in Google Colab (never in code or Git)

In Google Colab, click the **Key (Secrets)** icon in the left sidebar and add:

- `ROBOFLOW_API_KEY` — your Roboflow private API key
- `KAGGLE_USERNAME` — your Kaggle username
- `KAGGLE_KEY` — your Kaggle API key

Toggle **Notebook access** ON for each secret. Never paste these values into notebook cells, `.env` files in the repo, or Git commits.

## Step 2 — Open the notebook in Colab

Upload or open `ai-service/training/notebooks/civicsignal_issue19_dataset_prep.ipynb` from GitHub in Google Colab (CPU runtime is sufficient; no GPU is needed for dataset preparation).

## Step 3 — Mount Google Drive & clone the repository

Run Cells 1–3 of the notebook:
1. Mount Google Drive at `/content/drive`.
2. Create `/content/drive/MyDrive/CivicSignal/datasets/raw` and `/content/drive/MyDrive/CivicSignal/datasets/v1`.
3. Clone `CivicSignal` into `/content/CivicSignal` (ephemeral Colab disk) and check out the `chore/dataset` branch (or `develop` once merged).
4. Install `ai-service/training/requirements-dataset.txt` (plus `roboflow` and `kaggle` for automated downloads).

## Step 4 — Verify licenses and acquire datasets

Before downloading, open each of the 5 upstream URLs in your browser and confirm:
- The exact license and any attribution/share-alike obligations (especially **ODbL/DbCL** on Kaggle and **CC BY-SA** / Figshare terms on RDD2022).
- The latest **clean, unaugmented** dataset version number on each Roboflow project (or note if only augmented versions exist — our pipeline groups `.rf.<hash>` variants automatically to prevent leakage).

Then run the notebook's acquisition cell:
- First run with `--dry-run` to confirm credentials are detected.
- Run Roboflow downloads passing `--roboflow-version <source_id>=<N>` and `--roboflow-format coco` (recommended).
- Run the Kaggle download (make sure you accepted dataset terms on Kaggle's website first if prompted).
- For **RDD2022**, download the zip archive(s) from Figshare (`https://doi.org/10.6084/m9.figshare.21431547`) into Colab scratch space, unzip into `/content/drive/MyDrive/CivicSignal/datasets/raw/rdd2022/`, and keep only `<Country>/train/` folders (official `test/` folders have no labels and are skipped by the parser).

> **Tip on Drive speed:** Extracting tens of thousands of tiny files directly onto Google Drive can be slow. You can extract to `/content/datasets/raw` for fast validation/hashing, then copy the final cleaned manifests (`v1/`) and raw zip archives to Google Drive for persistence.

## Step 5 — Run the preparation pipeline

Run `python -m dataset_prep run-all` in the notebook (partial-source runs work cleanly when some datasets are missing; pass `--require-all-sources` or set `ALLOW_PARTIAL_SOURCES = False` in the notebook to fail fast until all 5 sources are present):
- Inspect `source_inventory.csv` to verify every downloaded source.
- Inspect `dataset_report.md` and `dataset_stats.json`:
  - Check **Missing Sources** if fewer than 5 sources are present under `RAW_ROOT`.
  - Check **Target vs. Verified Availability** for any shortfalls (especially `STREETLIGHT`).
  - Check **Unmapped Source Classes** — if a Roboflow export uses a new class name, add it explicitly to `ai-service/training/dataset_prep/configs/class_mapping.json` and re-run.
  - Check **Validation Rejections** and **Warnings** (note: nighttime streetlight images may trigger `low_brightness_night_streetlight` warnings without being rejected unless pitch-black).
  - Confirm **Leakage check: `PASSED`**.
- Verify `manifests_checksums.sha256` (two consecutive runs on identical raw files produce identical manifest SHA-256 hashes).

## Step 6 — Update `license_verified` after manual review

Once Marouane and Yazid have manually checked and agreed on the live license of each source, set `"license_verified": true` in a follow-up commit to `sources.json` (and re-run with `--strict-licenses`).

## Step 7 — Human severity annotation workflow

1. Run `severity-init` in the notebook to export `severity_review_queue.csv` (and `severity_label_studio_tasks.json`) to Google Drive.
   - `test` and `val` images are prioritized first so evaluation sets are verified before `train`.
   - 20% of rows are flagged `double_review_recommended = true` for inter-annotator agreement.
   - Source severity hints are hidden by default to prevent anchoring bias.
2. Open `severity_review_queue.csv` in Google Sheets (or import `severity_label_studio_tasks.json` into Label Studio) and annotate using [LABEL_RUBRIC.md](LABEL_RUBRIC.md).
3. Always fill in `reviewer_1_id` (and `reviewer_2_id` for double-reviewed rows).
4. Export the completed sheet as CSV to Google Drive and run `severity-merge` to produce `manifest_with_severity.jsonl` and inspect **exact agreement** and **Cohen's kappa**.
5. Resolve any `disputed` rows by filling `adjudicated_label` and `adjudicated_by`, then re-run `severity-merge`.

## What to keep on Drive vs. what to commit to Git

- **Keep on Google Drive ONLY (never commit):** `raw/` images, `kaggle.json`, API keys, extracted archives, and future `.pt`/`.onnx` model weights.
- **Keep in Git (when updated via PR):** `configs/*.json` (e.g. verified license flags, updated class mappings, adjusted target counts), pipeline code, tests, docs, and handoffs.

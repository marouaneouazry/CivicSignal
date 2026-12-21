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

## v2.1 Deduplication, Provenance & Readiness Rerun (Preserves `v1/` and `v2/`)

Use [civicsignal_issue19_dataset_prep_v2_1.ipynb](../notebooks/civicsignal_issue19_dataset_prep_v2_1.ipynb) with `configs/pipeline_v2_1.json` to rerun cleanly on your **existing Google Drive `raw/` downloads** without re-downloading datasets and without touching `v1/` or `v2/`:

1. **Mount Google Drive** and confirm `RAW_ROOT = /content/drive/MyDrive/CivicSignal/datasets/raw` (reuses all already-downloaded datasets) and `OUTPUT_DIR = /content/drive/MyDrive/CivicSignal/datasets/v2_1`.
2. **Checkout `fix/dataset-deduplication`** (or `develop` once merged) and install `requirements-dataset.txt`.
3. **Run `inventory`** to inspect `README.roboflow.txt` export provenance per downloaded source:
   - Confirms whether Roboflow applied augmentations (`source_applied_augmentations`) or exported raw unaugmented originals (`verified_no_augmentation`, e.g. `Annotated Potholes v1`, `TACO v12`).
   - If `Damaged Lights v1` or `Illegal Dumping v1` shows `source_applied_augmentations`, multi-`.rf.` uncertain variants remain excluded from verified originals while keeping parent/incident grouping intact.
4. **Run `run-all` with `--pipeline-config dataset_prep/configs/pipeline_v2_1.json --generate-contact-sheets`**:
   - Evaluates augmentation provenance and quarantine rules **before** deduplication so excluded or quarantined records can never eliminate eligible verified originals.
   - Uses anchor-verified (1-hop) multi-signal near-duplicate confirmation (`dHash` + `vHash` + `aHash` + aspect ratio + `8×8` thumbnail MAD/correlation) — eliminating transitive single-dHash chaining.
   - Quarantines conflicting duplicate labels across different canonical categories and quarantines ambiguous daytime (`mean_brightness >= 115`) or very-dark (`mean_brightness <= 20`) `Not Working` streetlight images for human fault verification.
   - Balances multi-source selection per category (preventing TACO from crowding out eligible Illegal Dumping images).
   - Evaluates the **Training-Readiness Gate** (exits with code `3` if any required class fails minimum independent groups or train/val/test counts, while still writing all manifests, `dedup_diagnostics.json`, and `dataset_report.md` for inspection; pass `--allow-unready` only when scripting diagnostic runs).
5. **Inspect `v2_1/dataset_report.md`, `v2_1/dedup_diagnostics.json`, and `v2_1/contact_sheets/`** (especially `Damaged Lights` `Not Working` contact sheets to verify actual streetlight faults vs daytime/dark ambiguity).
6. **Complete human QA & severity review** via `qa-init` / `run-all --qa-decisions` and `severity-init` / `severity-merge` before starting model training in Issues #20 and #21.

## v2 Quality & Expansion Workflow (Historical)

Use [civicsignal_issue19_dataset_prep_v2.ipynb](../notebooks/civicsignal_issue19_dataset_prep_v2.ipynb) with `configs/pipeline_v2.json` to keep v1 outputs untouched while generating clean v2 outputs:

1. **Reuse existing Drive `raw/` downloads** (`smartathon_visual_pollution`, `kaggle_annotated_potholes_severity`, etc.) and write strictly to `/content/drive/MyDrive/CivicSignal/datasets/v2/`.
2. **Prioritize the 6 Tier-1 sources** (`--priority-tier 1`):
   - `roboflow_illegal_dumping`, `roboflow_damaged_lights`, `roboflow_taco_v12` (pinned to version `12`, no augmentation), `mendeley_illegal_dumping_bangladesh` (manual download from `https://data.mendeley.com/datasets/rkh7nz2rcp/1`; verify CC BY-NC 4.0 terms; augmented subfolders are excluded automatically), `roboflow_damages_detection`, and `roboflow_annotated_potholes_kaggle`.
   - Prefer non-augmented Roboflow versions; `pipeline_v2.json` excludes uncertain multi-`.rf.` variants and explicit augmentation suffixes/folders.
   - `rdd2022` is disabled by default for v2 (existing raw files remain untouched).
3. **Optional Tier-2 selective sources** (only if more waste or hard-negative diversity is needed):
   - `streetview_waste`: register and accept GDPR academic terms at `https://streetview-waste.di.ubi.pt/`, then extract a diverse track-sampled subset.
   - `mapillary_vistas_v2`: accept gated CC BY-NC-SA 4.0 terms on Hugging Face, add `HF_TOKEN` to Colab Secrets, install `datasets huggingface_hub`, and stream a capped hard-negative subset (`--max-samples 300`).
4. **Run `run-all` with `--pipeline-config dataset_prep/configs/pipeline_v2.json --generate-contact-sheets`**:
   - Reviews `dataset_report.md` for **Source Distribution by Category**, **Source Distribution by Split**, **Dataset-Source Bias Warnings**, **Quarantined Annotations** (Smartathon `WASTE`/`STREETLIGHT` and `Crack-damage-hole`), and **Verified Hard-Negative Subtypes**.
5. **Visually audit contact sheets (`v2/contact_sheets/`)** showing original images + bounding boxes + primary object crops, then run `qa-init` and re-run with `--qa-decisions` (or `qa-apply`) to apply explicit human `APPROVE` / `REJECT` / `RELABEL` / `UNCERTAIN` decisions.
6. **Optional training-only crops (`export-crops`)**: generates crops strictly from `split == "train"` records (`val`/`test`/`quarantined` are never cropped).
7. **Preserved human severity review (`severity-init` / `severity-merge`)**: unverified hints remain `source_hint_unverified` until human-verified.

## What to keep on Drive vs. what to commit to Git

- **Keep on Google Drive ONLY (never commit):** `raw/` images, `kaggle.json`, API keys, extracted archives, and future `.pt`/`.onnx` model weights.
- **Keep in Git (when updated via PR):** `configs/*.json` (e.g. verified license flags, updated class mappings, adjusted target counts), pipeline code, tests, docs, and handoffs.

# Issue 019 — Dataset quality audit & expansion (v2)

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/19 (follow-up to merged PR #60)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/62
- Responsible developer / reviewer: Both (@marouaneouazry & @yazidixon per `docs/TEAM.md`); reviewer requested on PR
- Branch and base develop SHA: `chore/dataset-quality` based on `origin/develop` (`ac0af8c80fd56c262811e0e6e2d464837e859e97`)
- Status and date (verify live): Ready for review (v2 pipeline extensions, source expansion, quarantine/QA, visual contact sheets, source-bias reporting, training-only crops, v2 Colab notebook, and 17 unit tests complete; live Colab execution pending) — 2026-12-21

## Implementation and decisions

Follow-up to real Google Colab v1 execution (which processed 8,700 images and selected 2,412 across 4 categories) where manual visual inspection found questionable Smartathon `WASTE` and `STREETLIGHT` annotations whose bounding boxes frequently highlighted buildings, walls, fences, and sky. Because the original COCO coordinates matched the parsed coordinates with matching image dimensions, this is an upstream annotation quality issue rather than a coordinate conversion bug.

Extends the existing offline pipeline (`ai-service/training/dataset_prep/`) without replacing v1 or touching `ai-service/app`, `ai-service/requirements.txt`, backend Java services, Angular apps, or persistent infrastructure. Preserves existing Drive `raw/` downloads and writes v2 outputs separately to `v2/`.

### Key extensions delivered

1. **Expanded source registry & revised v2 targets** (`configs/sources.json`, `configs/class_mapping.json`, `configs/pipeline_v2.json`):
   - Preserves `configs/pipeline.json` (v1) and adds `configs/pipeline_v2.json` with revised targets totaling **5,000 unique, validated original images** (`POTHOLE: 1,500`, `WASTE: 1,500`, `STREETLIGHT: 800`, `OTHER: 1,200`; flexible based on verified availability).
   - Registers all 8 candidate sources alongside retained v1 sources while disabling `rdd2022` (`enabled: false`, skipped for now, existing files preserved):
     - **Prioritized Tier-1 (6 candidates + 2 retained v1 sources):**
       1. `roboflow_illegal_dumping` (`development-outcomex/illegal-dumping`) — Roboflow (`ROBOFLOW_API_KEY`; license & non-augmented version pending verification).
       2. `roboflow_damaged_lights` (`godspeed-yqpeo/damaged-lights`) — Roboflow (`ROBOFLOW_API_KEY`; preliminary CC BY 4.0).
       3. `roboflow_taco_v12` (`mohamed-traore-2ekkp/taco-trash-annotations-in-context/dataset/12`) — Roboflow, pinned `roboflow_version: 12`, `no_augmentation: true` (`v12.raw-images`, preliminary CC BY 4.0).
       4. `mendeley_illegal_dumping_bangladesh` (`https://data.mendeley.com/datasets/rkh7nz2rcp/1`) — manual Mendeley download, folder classification parser, preliminary **CC BY-NC 4.0** (non-commercial — verify), automatically excludes `augmented/` training subfolders.
       5. `roboflow_damages_detection` (`john-saint-suarnaba/damages-detection-ixvjc-zolih`) — Roboflow (`ROBOFLOW_API_KEY`; preliminary CC BY 4.0).
       6. `roboflow_annotated_potholes_kaggle` (`salem-team/annotated-potholes-kaggle`) — Roboflow (`ROBOFLOW_API_KEY`; preliminary CC BY 4.0; cross-dataset dedup checks overlap with `kaggle_annotated_potholes_severity`).
     - **Secondary Tier-2 selective large sources:**
       7. `streetview_waste` (`https://streetview-waste.di.ubi.pt/`) — manual GDPR academic registration required; selective track-sampled acquisition.
       8. `mapillary_vistas_v2` (`https://huggingface.co/datasets/candylion/mapillary-vistas-v2`) — gated Hugging Face dataset (`HF_TOKEN`, preliminary **CC BY-NC-SA 4.0** — verify non-commercial + share-alike); selective streaming hard-negative acquisition (`--max-samples`).
   - All sources remain `license_verified: false` until manually verified on live pages.
2. **Class distinctions & verified hard negatives** (`configs/class_mapping.json`, `parsers.py`):
   - **Damaged streetlights vs ordinary streetlights & traffic lights:** `broken_streetlight` / `street light broken` / `Not Working` -> `STREETLIGHT`; `Working` -> `OTHER` (`healthy_streetlight`); `traffic light broken` / `traffic light` -> `OTHER` (`traffic_light`).
   - **Reportable waste vs ordinary rubbish containers:** `Overflow` / `Litter` / dumping / TACO litter -> `WASTE`; StreetView-Waste municipal containers (`Default`, `Green`, `Blue`, `Yellow`, `Biodegradable`, `Oil`, `Battery`, `trash_bin`, `container`) -> `OTHER` (`rubbish_container`).
   - **Clean urban & intact road hard negatives:** Mendeley `Negative` / `Clean` / `Critical Clean` and Mapillary Vistas selective picks -> `OTHER` (`clean_urban_scene`, `intact_road`, `healthy_streetlight`, `traffic_light`, `rubbish_container`).
   - **`OTHER` remains strictly model-only** (`is_report_category: false`, `auto_reject_report: false`) and never triggers automatic citizen report rejection.
   - Added folder-tree parser (`_parse_folder`) and `mapped_category` per-bbox metadata preservation.
3. **Quarantine & human-reviewable annotation QA workflow** (`qa.py`, `cli.py`):
   - Under `pipeline_v2.json` (`apply_quarantine_rules: true`), Smartathon `WASTE` and `STREETLIGHT` and `roboflow_damages_detection` `Crack-damage-hole` are placed in `split = "quarantined"` (`annotation_qa_status = "quarantined_pending_review"`) and written to `quarantined.csv`.
   - Original category is preserved — **uncertain or quarantined records are NEVER automatically relabeled as `OTHER`**.
   - `qa-init` exports `annotation_qa_queue.csv` (all quarantined items + stratified audit sample across active sources). `qa-apply` / `run-all --qa-decisions` validates explicit human `APPROVE`, `REJECT`, `RELABEL` (with explicit `corrected_category`), and `UNCERTAIN` (keeps quarantined) with mandatory `reviewer_id`.
4. **Visual contact sheets** (`contact_sheets.py`):
   - `contact-sheets` (and `run-all --generate-contact-sheets`) generates visual contact sheets grouped by `(source_id, category, active/quarantined)`, showing original images with bounding boxes side-by-side with primary object crops (Pillow PNG sheets in Colab + self-contained `index.html` and `contact_sheets_index.json`).
5. **Augmentation provenance, sequence grouping & leakage prevention** (`grouping.py`, `splitting.py`):
   - Evaluates `augmentation_provenance`: excludes `source_augmented_folder`, `explicit_augmented_variant`, and `uncertain_roboflow_augmentation` (multi-`.rf.` stems when `no_augmentation=False`) under `pipeline_v2.json` (`exclude_uncertain_augmentations: true`), while preserving verified unaugmented `.rf.` originals when `no_augmentation=True` (e.g. TACO v12).
   - Groups repeated incident / camera frames (`extract_sequence_key`: `track_04_frame_0001`, `seq01_frame_0002`, etc.) into atomic `incident_group_id` values and verifies zero cross-split overlap in `verify_no_leakage()`.
   - Collapses exact and near-duplicates across all sources (`drop_exact_duplicates: true`, `drop_near_duplicates: true` in v2) while preserving deterministic 70/15/15 grouped splitting (`seed=42`).
6. **Dataset-source bias reporting** (`stats.py`):
   - Adds `selected_source_by_category`, `source_share_by_category`, `source_by_split`, `source_by_split_and_category`, automatic `source_bias_warnings` (when a single source contributes ≥ 75% of a category with n ≥ 10), `quarantined_by_source_category`, `hard_negative_subtype_counts`, and `augmentation_provenance_counts` to `dataset_stats.json` and `dataset_report.md`.
7. **Optional training-only crops** (`crops.py`):
   - `export-crops` exports padded bounding-box crops **strictly from `split == "train"`** records (`val`, `test`, `quarantined`, `pool_unused`, `excluded`, and `OTHER` are never cropped), verifies `verify_no_leakage()` before writing, and records parent linkage in `train_crops_manifest.{jsonl,csv}`.
8. **Preserved severity workflow & updated v2 Colab notebook**:
   - Human severity workflow (`severity-init`, `severity-merge`, `severity-summary`) preserved unchanged; unverified hints are never promoted to ground truth.
   - Added `ai-service/training/notebooks/civicsignal_issue19_dataset_prep_v2.ipynb` reusing Drive `raw/` and Colab Secrets while writing all outputs to `v2/`.

### Remaining work (out of scope for this PR)

- Execute `civicsignal_issue19_dataset_prep_v2.ipynb` in Google Colab, verify live licenses (noting CC BY-NC 4.0 on Mendeley, CC BY-NC-SA 4.0 on Mapillary, and GDPR terms on StreetView-Waste), visually audit contact sheets, and complete human QA & severity review.
- Train baseline models in Issues #20 and #21 after v2 QA completes.

## Affected files, contracts and migrations

- **No changes** to `ai-service/app`, `ai-service/requirements.txt`, `backend/`, `frontend/`, `infrastructure/`, `.github/workflows/`, `docs/PROGRESS.md`, or `docs/handoffs/issue-019-ai-dataset-preparation.md`.
- **No REST, event, or database schema/migration changes.** No rollout order required.
- **Modified:**
  - `ai-service/datasets/README.md`
  - `ai-service/training/README.md`
  - `ai-service/training/docs/COLAB_GUIDE.md`
  - `ai-service/training/docs/LABEL_RUBRIC.md`
  - `ai-service/training/dataset_prep/__init__.py`
  - `ai-service/training/dataset_prep/models.py`
  - `ai-service/training/dataset_prep/config.py`
  - `ai-service/training/dataset_prep/configs/sources.json`
  - `ai-service/training/dataset_prep/configs/class_mapping.json`
  - `ai-service/training/dataset_prep/inventory.py`
  - `ai-service/training/dataset_prep/acquire.py`
  - `ai-service/training/dataset_prep/parsers.py`
  - `ai-service/training/dataset_prep/grouping.py`
  - `ai-service/training/dataset_prep/splitting.py`
  - `ai-service/training/dataset_prep/manifests.py`
  - `ai-service/training/dataset_prep/stats.py`
  - `ai-service/training/dataset_prep/cli.py`
  - `ai-service/tests/test_dataset_prep.py`
- **Added:**
  - `ai-service/training/dataset_prep/configs/pipeline_v2.json`
  - `ai-service/training/dataset_prep/qa.py`
  - `ai-service/training/dataset_prep/contact_sheets.py`
  - `ai-service/training/dataset_prep/crops.py`
  - `ai-service/training/notebooks/civicsignal_issue19_dataset_prep_v2.ipynb`
  - `docs/handoffs/issue-019-dataset-quality-v2.md`

## Tests and CI

### Local standalone & service-backed checks (Python 3.12.10, Windows worktree, 2026-12-21)

- `python -m pip check` (from `ai-service`) -> `No broken requirements found.` (exit 0)
- `python -m compileall -q app tests training` (from `ai-service`) -> exit 0
- `python -m unittest discover -s tests -p test_dataset_prep.py -v` (from `ai-service`) -> `Ran 17 tests in 4.526s — OK` (exit 0). Covers v1 & v2 configs/targets, AST syntax & content validation for both v1 and v2 notebooks, folder parser + augmented folder exclusion, Smartathon & `Crack-damage-hole` quarantine without auto-relabeling to `OTHER`, traffic-light & rubbish-container hard-negative distinctions, sequence frame grouping, TACO v12 `no_augmentation` provenance vs uncertain multi-`.rf.` exclusion, contact sheet generation, human QA decisions (`APPROVE`/`REJECT`/`UNCERTAIN`), training-only crop isolation, source-bias warnings, severity workflow & Cohen's kappa, and secret redaction.
- Local FastAPI HTTP smoke test (`uvicorn app.main:app --host 127.0.0.1 --port 18090` + `AI_TEST_URL=http://127.0.0.1:18090 python -m unittest discover -s tests -p test_health.py -v`) -> `Ran 1 test in 0.051s — OK` (exit 0).
- End-to-end v2 notebook dry execution (all code cells except `pip install` executed against an empty temporary `raw_root`) -> exit 0 (`V2_NOTEBOOK_DRY_EXEC_OK`).

### Skipped / deferred checks

- **Pillow PNG rendering & JPEG/WebP decoding:** Pillow is not installed in the local Python environment; unit tests exercised the stdlib 8-bit PNG fallback (`require_pillow=False`) and HTML/JSON contact-sheet & crop-manifest generation. Full Pillow contact-sheet PNG rendering and crop JPEG writing execute in Google Colab after installing `requirements-dataset.txt`.
- **Live dataset downloads:** Not executed locally (require Colab Secrets `ROBOFLOW_API_KEY`, `KAGGLE_USERNAME`/`KAGGLE_KEY`, optional `HF_TOKEN`, manual Mendeley download, and manual StreetView-Waste GDPR registration).
- **Java / Angular / RabbitMQ local suites:** Executed by GitHub Actions CI on the PR.

### CI runs (PR #62, commit `0372ca4`, 2026-12-21, 10/10 passed)

- **Python CI (`FastAPI checks and HTTP smoke test`):** `pass` (11s — runs `pip check`, `compileall -q app tests training`, 17 `test_dataset_prep.py` unit tests, and Uvicorn `test_health.py` smoke test) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50885855906/job/157069156227
- **Angular CI (`Angular build and unit tests`):** `pass` (37s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50885855936/job/157069156955
- **Java CI (all 6 Maven services):** `pass` — https://github.com/marouaneouazry/CivicSignal/actions/runs/50885855847 (`api-gateway` 21s, `auth-service` 1m35s, `eureka-server` 14s, `notification-service` 1m18s, `report-service` 1m21s, `workflow-service` 1m31s)
- **RabbitMQ CI (`contracts-and-broker`):** `pass` (1m4s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50885855820/job/157069156296
- **GitGuardian Security Checks:** `pass` (1s)

## Security and privacy

- No secrets, API keys, `kaggle.json`, `HF_TOKEN`, raw datasets, private citizen photos, or model weights are committed.
- `acquire.py` scrubs `ROBOFLOW_API_KEY`, `KAGGLE_KEY`, `KAGGLE_USERNAME`, and `HF_TOKEN` from error/stderr snippets (`[REDACTED]`) and never bypasses gated portals or GDPR registration forms.
- Manifests enforce relative POSIX paths without `..` or absolute roots.

## Blockers and integration

- **Manual actions required in Colab before v2 training:**
  - Verify live licenses on all newly added sources, especially **CC BY-NC 4.0** (Mendeley Bangladesh), **CC BY-NC-SA 4.0** (Mapillary Vistas v2), and **GDPR academic license** (StreetView-Waste).
  - Inspect Roboflow project pages for non-augmented version numbers (`roboflow_illegal_dumping`, `roboflow_damaged_lights`, `roboflow_damages_detection`, `roboflow_annotated_potholes_kaggle`); `roboflow_taco_v12` is already pinned to version `12`.
  - Manually download Mendeley Illegal Dumping in Bangladesh into `raw/mendeley_illegal_dumping_bangladesh/` (and optionally register for StreetView-Waste / accept gated Hugging Face terms for Mapillary Vistas v2).
  - Visually audit `v2/contact_sheets/` and record human QA decisions for quarantined Smartathon `WASTE`/`STREETLIGHT` and `Crack-damage-hole` records before starting Issues #20 and #21.

# Issue 019 — AI dataset preparation

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/19
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/60
- Responsible developer / reviewer: Both (@marouaneouazry & @yazidixon per `docs/TEAM.md`); reviewer requested on PR
- Branch and base develop SHA: `chore/dataset` synchronized with `origin/develop` (`88a8ee0` via merge `c58edf8`; original base `ca5ac1588ee07ed20e2c1df6179c9d480a6e5c80`)
- Status and date (verify live): Ready for review (synchronized with `origin/develop`, dataset prep tests added to Python CI, Colab notebook and missing-dataset acquisition workflow hardened and verified) — 2026-12-21

## Implementation and decisions

Implemented the offline, reproducible dataset preparation pipeline for CivicSignal AI under `ai-service/training/dataset_prep/`, keeping training/data tooling strictly outside the FastAPI serving application (`ai-service/app`) and its runtime dependencies (`ai-service/requirements.txt`), per Architecture v2.1 and `docs/API-CONTRACTS.md`.

### Key capabilities delivered

1. **Source inventory & acquisition** (`configs/sources.json`, `inventory.py`, `acquire.py`):
   - Registered the 5 initial dataset sources:
     - `smartathon_visual_pollution` (`https://universe.roboflow.com/smartathon-n3kfm/visual-pollution-iojfm`) — Roboflow (`ROBOFLOW_API_KEY`).
     - `rdd2022` (`https://github.com/sekilab/RoadDamageDetector`, archive DOI `https://doi.org/10.6084/m9.figshare.21431547`) — GitHub repo code license verified as `MIT` via GitHub API on 2026-12-17; dataset archive license remains `license_verified: false` pending operator verification on Figshare/CRDDC.
     - `kaggle_annotated_potholes_severity` (`https://www.kaggle.com/datasets/idanbaru/annotated-potholes-with-severity-levels`) — Kaggle (`KAGGLE_USERNAME`, `KAGGLE_KEY`).
     - `roboflow_illegal_dumping` (`https://universe.roboflow.com/development-outcomex/illegal-dumping`) — Roboflow (`ROBOFLOW_API_KEY`).
     - `roboflow_damaged_lights` (`https://universe.roboflow.com/godspeed-yqpeo/damaged-lights`) — Roboflow (`ROBOFLOW_API_KEY`).
   - All 5 sources start with `license_verified: false` until manually verified on the live upstream pages; `--strict-licenses` blocks `run-all` if any present source is unverified.
   - Credential-aware acquisition supports `--dry-run` (surfacing missing credentials, unset Roboflow versions, and manual download steps upfront), checks for actual image/annotation files before marking `already_present` (ignoring empty/`.gitkeep` folders), catches Roboflow/Kaggle errors per source with secret redaction (`[REDACTED]`) so remaining sources continue safely, and returns structured `blocked_manual_action` guidance.
   - `run-all` reports `present_sources` and `missing_sources` in `dataset_stats.json` and a `## Missing Sources` section in `dataset_report.md`, succeeds cleanly on empty or partial raw directories without inventing counts, and supports `--require-all-sources` to fail fast if any configured source is missing. `severity-init`, `severity-merge`, and `severity-summary` return exit code `2` cleanly if the manifest file is missing.
2. **Source-specific annotation parsing & image-level category extraction** (`parsers.py`, `configs/class_mapping.json`):
   - Supports COCO JSON, Pascal VOC XML (with `<!ENTITY` guard), YOLO `.txt` + `data.yaml`/`classes.txt`, and CSV.
   - Harmonizes to canonical classes: `POTHOLE`, `WASTE`, `STREETLIGHT` (report categories) and `OTHER` (**model-only**, `is_report_category: false`, `auto_reject_report: false`).
   - Enforces `OTHER` invariants on config load; `OTHER` must never be inserted into `report.categories` and must never trigger automatic citizen report rejection (reports route to staff manual validation under `AWAITING_VALIDATION`).
   - Multi-box images: `target_over_other` keeps the single report category alongside `OTHER`; multi-target conflicts (e.g. `POTHOLE` + `WASTE`) are flagged and excluded by default into `multi_target_conflicts.csv` (configurable to `largest_area`). Unknown raw labels are preserved in `unmapped_raw_labels` for explicit audit.
   - Unlabeled `test/` splits (e.g. RDD2022) are skipped by default (`skip_unlabeled_test_splits: true`).
3. **Image validation & quality checks** (`image_backend.py`, `validation.py`):
   - Checks existence, non-empty size, max size (50 MiB) + warning above `API-CONTRACTS.md` upload limit (5 MiB), magic-byte format vs extension mismatch, corrupt/truncated decoding (with decompression bomb cap `150_000_000` pixels), resolution, aspect ratio, brightness, contrast, and 4-neighbor Laplacian variance sharpness.
   - Conservative brightness rejection (`< 5.0` pitch-black) with a dedicated `low_brightness_night_streetlight` warning so nighttime streetlight photos are not blindly discarded.
   - Pillow-first with EXIF transpose (`require_pillow=True` by default in CLI/Colab). When `--allow-stdlib-png-fallback` is explicitly passed in minimal test environments, a strict 8-bit non-interlaced PNG stdlib decoder runs while still rejecting non-PNG images without Pillow.
4. **Duplicate detection, incident grouping & grouped 70/15/15 split** (`dedup.py`, `grouping.py`, `splitting.py`):
   - Exact duplicate detection via SHA-256 across all datasets (one canonical record retained by default).
   - Near-duplicate detection via 64-bit dHash Hamming distance (default threshold `6`) across all datasets.
   - Same-source stem normalization merges Roboflow `.rf.<hex>` exports and crop/tile/patch/flip/rotation/augmentation suffixes into one `incident_group_id` without falsely merging identical generic filenames (e.g. `0001.png`) across different datasets.
   - Deterministic greedy stratified group-based **70/15/15** split (`seed=42`) with configurable group-aware capping toward initial targets (`POTHOLE: 800`, `WASTE: 800`, `STREETLIGHT: 400`, `OTHER: 600`); surplus valid groups are preserved as `pool_unused`.
   - `verify_no_leakage()` asserts zero cross-split overlap on `incident_group_id`, `sha256`, `near_dup_cluster_id`, and `(source_id, base_stem)`. Augmented variants in `val`/`test` are excluded when a non-augmented original is in the same group (`drop_augmented_in_eval: true`).
5. **Reproducible manifests, checksums & stats** (`manifests.py`, `stats.py`):
   - Writes deterministic sorted `manifest_all.{jsonl,csv}`, `{train,val,test}.{jsonl,csv}`, `multi_target_conflicts.csv`, `run_metadata.json`, `manifests_checksums.sha256`, `dataset_stats.json`, and `dataset_report.md`.
   - Enforces relative POSIX paths without `..` or absolute roots so local/Drive usernames never leak into manifests.
6. **Human-reviewable severity annotation workflow** (`severity.py`, `docs/LABEL_RUBRIC.md`):
   - Aligns with `API-CONTRACTS.md` severity levels `LOW` (`P4`), `MEDIUM` (`P3`), `HIGH` (`P2`), `CRITICAL` (`P1`).
   - Source-provided severity labels (e.g. Kaggle `minor_pothole`/`medium_pothole`/`major_pothole`) are stored strictly as `source_severity_hint` with `severity_verification_status = "source_hint_unverified"` and `severity_label = None`. They are never automatically promoted to `human_verified`.
   - `severity-init` exports a Google Sheets-ready `severity_review_queue.csv` and `severity_label_studio_tasks.json`, prioritizing `test` and `val`, flagging 20% for double review, excluding `OTHER`, and hiding source hints by default to reduce anchoring bias.
   - `severity-merge` validates labels and reviewer IDs, marks disagreements `disputed` until adjudicated, leaves untouched rows unverified, and computes observed agreement and exact Cohen's kappa.
7. **Google Colab & Google Drive notebook, CI & documentation**:
   - `ai-service/training/notebooks/civicsignal_issue19_dataset_prep.ipynb` (clean unexecuted nbformat 4.5 notebook; every code cell uses pure Python + `sys.executable`, passes `ast.parse()`, resolves repo root and absolute paths safely across `os.chdir`, supports partial source selection via `SELECTED_SOURCES` and `ALLOW_PARTIAL_SOURCES`, and handles missing datasets cleanly through `inventory`, `run-all`, report rendering, and `severity-init`/`severity-merge`).
   - `.github/workflows/python.yml` updated to compile `training` (`compileall -q app tests training`) and run `python -m unittest discover -s tests -p test_dataset_prep.py -v` while preserving the existing `FastAPI checks and HTTP smoke test` job name and `test_health.py` Uvicorn smoke test.
   - `ai-service/training/docs/COLAB_GUIDE.md` and `ai-service/training/docs/LABEL_RUBRIC.md`.

### Remaining work (out of scope for this PR)

- Execute the notebook in Google Colab using team credentials (Roboflow API key, Kaggle token) and manual RDD2022 Figshare download.
- Manually verify upstream licenses on all 5 pages and update `license_verified: true` in `sources.json` via follow-up PR.
- Inspect `unmapped_classes` and target shortfalls in `dataset_report.md` and adjust `class_mapping.json` / `pipeline.json` targets if needed.
- Complete human severity annotation on the exported review queue.
- Train baseline classification (Issue #20) and severity (Issue #21) models.

## Affected files, contracts and migrations

- **No changes** to `ai-service/app`, `ai-service/requirements.txt`, `backend/`, `frontend/`, `infrastructure/`, or `docs/PROGRESS.md`.
- **No REST, event, or database schema/migration changes.** No rollout order required.
- **Synchronized cleanly** with `origin/develop` (`88a8ee0`, including merged PRs #56, #57, #58, #59, and #61) with zero conflicts.
- **Modified:**
  - `.github/workflows/python.yml` (added `training` to `compileall` and added `Dataset preparation unit tests` step running `test_dataset_prep.py`; preserved existing `FastAPI checks and HTTP smoke test` job name and `test_health.py` smoke test)
  - `.gitignore` (added `kaggle.json` and `*.kaggle.json` credential exclusions)
  - `ai-service/datasets/README.md` (documented local/Google Drive directory layout)
  - `ai-service/training/README.md` (documented Issue #19 pipeline CLI and policies)
- **Added:**
  - `ai-service/training/requirements-dataset.txt`
  - `ai-service/training/dataset_prep/__init__.py`
  - `ai-service/training/dataset_prep/__main__.py`
  - `ai-service/training/dataset_prep/cli.py`
  - `ai-service/training/dataset_prep/models.py`
  - `ai-service/training/dataset_prep/config.py`
  - `ai-service/training/dataset_prep/configs/sources.json`
  - `ai-service/training/dataset_prep/configs/class_mapping.json`
  - `ai-service/training/dataset_prep/configs/pipeline.json`
  - `ai-service/training/dataset_prep/inventory.py`
  - `ai-service/training/dataset_prep/acquire.py`
  - `ai-service/training/dataset_prep/parsers.py`
  - `ai-service/training/dataset_prep/image_backend.py`
  - `ai-service/training/dataset_prep/validation.py`
  - `ai-service/training/dataset_prep/dedup.py`
  - `ai-service/training/dataset_prep/grouping.py`
  - `ai-service/training/dataset_prep/splitting.py`
  - `ai-service/training/dataset_prep/manifests.py`
  - `ai-service/training/dataset_prep/stats.py`
  - `ai-service/training/dataset_prep/severity.py`
  - `ai-service/training/docs/LABEL_RUBRIC.md`
  - `ai-service/training/docs/COLAB_GUIDE.md`
  - `ai-service/training/notebooks/civicsignal_issue19_dataset_prep.ipynb`
  - `ai-service/tests/test_dataset_prep.py`
  - `docs/handoffs/issue-019-ai-dataset-preparation.md`

## Tests and CI

### Local standalone & service-backed checks (Python 3.12.10, Windows worktree, 2026-12-21)

- `python -m pip check` (from `ai-service`) -> `No broken requirements found.` (exit 0)
- `python -m compileall -q app tests training` (from `ai-service`) -> exit 0
- `python -m unittest discover -s tests -p test_dataset_prep.py -v` (from `ai-service`) -> `Ran 15 tests in 6.256s — OK` (exit 0). Covers configs, `OTHER` invariants, notebook JSON & Python AST validity across every code cell, image validation rules, all 4 annotation parsers, unverified severity hints, stem normalization (`.rf.` and `_crop_`/`_flip_`), cross-dataset exact dedup & leakage assertions, target capping, byte-identical reproducibility across runs, severity export/merge/Cohen's kappa, empty inventory honesty, dry-run secret non-leakage & missing-version reporting, placeholder directory handling, Roboflow error redaction, missing/partial dataset `run-all` + `--require-all-sources` + `severity-init`, and `--strict-licenses`.
- Local FastAPI HTTP smoke test (`uvicorn app.main:app --host 127.0.0.1 --port 18089` + `AI_TEST_URL=http://127.0.0.1:18089 python -m unittest discover -s tests -p test_health.py -v`) -> `Ran 1 test in 0.106s — OK` (exit 0).
- End-to-end notebook dry execution (all code cells except `pip install` executed against an empty temporary `raw_root`) -> exit 0 (`NOTEBOOK_DRY_EXEC_OK`), verified `0/5` missing sources reported in `source_inventory.csv` and `dataset_report.md` and `0` review tasks exported without crashing.

### Skipped / deferred checks

- **Pillow-backed image decoding (JPEG/WebP/EXIF):** Pillow is not installed in the local Python environment; unit tests exercised the strict stdlib 8-bit PNG fallback (`require_pillow=False`). Full Pillow decoding executes in Google Colab after installing `requirements-dataset.txt`.
- **Live dataset downloads:** Not executed locally because `ROBOFLOW_API_KEY` and `KAGGLE_USERNAME`/`KAGGLE_KEY` are not configured in this environment, and raw datasets are stored on Google Drive rather than Git.
- **Java / Angular / RabbitMQ local suites:** Deferred to GitHub Actions CI on PR #60 (no Java, Angular, or Compose files modified by this PR).

### CI runs (PR #60)

- **Latest synchronized implementation commit (`7b3b886`, 2026-12-21, all 10/10 checks passed):**
  - **Python CI (`FastAPI checks and HTTP smoke test`):** `pass` (12s; verified steps `Standalone dependency and syntax checks`, `Dataset preparation unit tests`, and `HTTP smoke test with Uvicorn` all `success`) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50858622996/job/156974186083
  - **Angular CI (`Angular build and unit tests`):** `pass` (38s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50858621346/job/156974178386
  - **Java CI (all 6 Maven services):** `pass` — https://github.com/marouaneouazry/CivicSignal/actions/runs/50858621490 (`api-gateway` 1m0s, `auth-service` 1m13s, `eureka-server` 12s, `notification-service` 1m5s, `report-service` 1m21s, `workflow-service` 1m33s)
  - **RabbitMQ CI (`contracts-and-broker`):** `pass` (1m2s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50858621354/job/156974178717
  - **GitGuardian Security Checks:** `pass` (4s)
- **Historical initial baseline (commit `b87702a`, 2026-12-17):** All 10/10 checks passed.

## Security and privacy

- No secrets, API keys, `kaggle.json`, raw datasets, private citizen photos, or model weights are committed.
- `.gitignore` excludes `/ai-service/datasets/*` (except `README.md`), `/ai-service/models/*`, `.env*`, `credentials.json`, `kaggle.json`, `*.kaggle.json`, and model weight extensions.
- `acquire.py` reads credentials strictly from environment variables (`ROBOFLOW_API_KEY`, `KAGGLE_USERNAME`, `KAGGLE_KEY`) and never prints or writes secret values.
- `parsers.py` validates resolved paths stay inside `source_dir` and rejects Pascal VOC XML containing `<!ENTITY` declarations.
- `image_backend.py` caps Pillow `MAX_IMAGE_PIXELS` at `150_000_000` and checks magic bytes against extensions.
- `manifests.py` rejects absolute paths or `..` segments in `relative_path`.

## Blockers and integration

- **Manual authentication & license verification required before training:**
  - `ROBOFLOW_API_KEY` (Colab Secret) + confirmed clean dataset version numbers for Smartathon, Illegal Dumping, and Damaged Lights.
  - `KAGGLE_USERNAME` and `KAGGLE_KEY` (Colab Secrets) + acceptance of dataset terms for Kaggle Annotated Potholes.
  - Manual download and license confirmation of RDD2022 archive from `https://doi.org/10.6084/m9.figshare.21431547` (or `https://crddc2022.sekilab.global/`).
  - Note potential share-alike obligations on Kaggle (`ODbL-1.0 / DbCL-1.0`) and RDD2022 (verify on Figshare) before redistributing derived artifacts.
- **Next steps:** Follow `ai-service/training/docs/COLAB_GUIDE.md` in Google Colab, then proceed to Issue #20 (classification baseline) and Issue #21 (severity prediction using `human_verified` rows only).

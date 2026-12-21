# Issue 019 — Dataset deduplication, provenance, balanced sampling & readiness gate (v2.1)

- Issue URL (or reason none): https://github.com/marouaneouazry/CivicSignal/issues/19 (follow-up to merged PRs #60 and #62)
- PR URL (branch/compare until opened; update afterward): https://github.com/marouaneouazry/CivicSignal/pull/63
- Responsible developer / reviewer: Both (@marouaneouazry & @yazidixon per `docs/TEAM.md`); reviewer requested on PR
- Branch and base develop SHA: `fix/dataset-deduplication` based on `origin/develop` (`d4b53881446c7639f5b34452ab1d962b7217b759`)
- Status and date (verify live): Ready for review (deduplication root causes fixed, provenance/diagnostics/balanced sampling/readiness gate/streetlight fault plausibility checks implemented, 24 tests passing, v2.1 Colab rerun notebook ready; real Drive rerun pending in Colab) — 2026-12-21

## Implementation and decisions

Addresses critical dataset-selection failures observed in real Google Colab v2 execution (15,866 parsed records from 6 sources; only 3 `STREETLIGHT` images selected; 335 `Damaged Lights` images and all 665 unaugmented `Annotated Potholes v1` images excluded as near duplicates, with the same representative `b6370bfe4fbfabb4` appearing across unrelated sources and categories; 729 eligible `Illegal Dumping` images left unused while `WASTE` overshot to 1,756).

### Root causes identified and fixed

1. **Unbounded transitive single-dHash clustering (`dedup.py`, `image_backend.py`, `validation.py`):**
   - Previously, `detect_duplicates` ran Union-Find transitive closure over pairwise 64-bit horizontal `dHash` (`threshold=6`), allowing unrelated smooth/dark/road scenes across different datasets and categories to chain (`A~B~C~D...`) into a single giant connected component anchored by one record (`b6370bfe4fbfabb4`).
   - **Fix:** Extended `decode_image_stats` to compute **4 complementary visual signatures** (`dhash` 9×8 horizontal, `vhash` 8×9 vertical, `ahash` 8×8 average, and `thumb_hex` 8×8 grayscale bytes). Replaced transitive Union-Find chaining with an exact multi-band pigeonhole index on `dhash` + **1-hop anchor-verified multi-signal confirmation** (`Hamming(dhash) <= 4`, `Hamming(vhash) <= 4`, `Hamming(ahash) <= 6`, aspect-ratio similarity `>= 0.85`, and `8×8` thumbnail MAD `<= 12.0` with Pearson correlation `>= 0.92` or tight MAD `<= 6.0`).
   - Added **conflicting duplicate label quarantine** (`quarantine_conflicting_duplicates: true`): when genuinely confirmed exact or near-duplicates carry different canonical categories across sources, the conflicting eligible records are quarantined (`conflicting_exact_duplicate_labels` / `conflicting_near_duplicate_labels`) instead of silently dropping one category.
2. **Broken pipeline order & ineligible canonical representatives (`cli.py`, `grouping.py`, `dedup.py`):**
   - Previously, `detect_duplicates` ran before `assign_incident_groups` (augmentation provenance) and `apply_quarantine_rules`, so an excluded or quarantined record could win canonical representative and eliminate eligible originals in its cluster.
   - **Fix:** Split `evaluate_augmentation_provenance` out of `assign_incident_groups` and reordered `run-all` to:
     `parse` → `validate` → `evaluate_augmentation_provenance` → `apply_quarantine_rules` → `apply_qa_decisions` → `detect_duplicates` → `assign_incident_groups` → `assign_grouped_splits`.
   - Updated `_canonical_sort_key` to rank final eligibility (`is_record_eligible_for_canonical`) first, and ensured non-canonical duplicate exclusion only fires when the canonical representative itself is eligible.
3. **Roboflow export-version provenance verification (`inventory.py`, `grouping.py`, `configs/sources.json`):**
   - Added `inspect_roboflow_export_provenance` parsing `README.roboflow.txt` / `README.dataset.txt` at runtime (`verified_no_augmentation` vs `source_applied_augmentations`), overriding misconfigured flags if Roboflow explicitly logged applied augmentations while verifying unaugmented exports such as `Annotated Potholes v1` (`roboflow_version: 1`, `no_augmentation: true`) and `TACO v12`.
   - Uncertain augmented variants stay separated from verified originals while preserving parent `incident_group_id` across all derived images so augmented variants never leak across splits.
4. **Deduplication & cluster diagnostics (`dedup.py`, `stats.py`, `manifests.py`):**
   - Added `dedup_diagnostics.json` (plus summary in `dataset_stats.json` and `dataset_report.md`) reporting exact and near-duplicate cluster counts, max/median sizes, size histograms, cross-source/cross-category counts, oversized cluster flags (`max_near_dup_cluster_size: 25`), top clusters (with canonical eligibility, source/category distributions, exclusion reasons), and per-source exclusion breakdowns.
5. **Category-aware multi-source balanced selection (`splitting.py`):**
   - Updated `_select_groups_toward_targets` to process categories rarest-first and round-robin across ALL contributing sources per category (with overshoot avoidance), preventing a single source (e.g. TACO) from monopolizing `WASTE` while discarding eligible `Illegal Dumping` examples.
6. **Training-readiness gate (`stats.py`, `cli.py`, `configs/pipeline_v2_1.json`):**
   - Added `evaluate_training_readiness` verifying every required class meets minimum independent groups (`20` in v2.1) and minimum `train`/`val`/`test` counts (`10`/`2`/`2` in v2.1).
   - Under `pipeline_v2_1.json` (`enforce_readiness_gate: true`), `run-all` writes all manifests, diagnostics, and reports first, then exits with code `3` if any required class fails readiness (overridable for inspection scripts with `--allow-unready`).
7. **Streetlight `Not Working` fault plausibility checks (`validation.py`, `qa.py`, `docs/LABEL_RUBRIC.md`):**
   - Flags non-physical `Not Working`/`off` streetlight images that are bright daytime (`mean_brightness >= 115`) or very dark (`mean_brightness <= 20`) with `streetlight_daytime_off_needs_fault_verification` / `streetlight_dark_needs_fault_verification`, and under `pipeline_v2_1.json` (`quarantine_ambiguous_streetlight_not_working: true`) quarantines them pending human fault confirmation (`fault_evidence_type` column in `annotation_qa_queue.csv`) without automatically relabeling them as `OTHER`.
8. **Separate `v2.1` outputs & Colab rerun procedure (`configs/pipeline_v2_1.json`, `notebooks/civicsignal_issue19_dataset_prep_v2_1.ipynb`, `docs/COLAB_GUIDE.md`):**
   - Preserves `v1/` and `v2/` completely untouched, reuses existing Drive `raw/` downloads, and writes corrected outputs strictly to `v2_1/`.

### Remaining work (out of scope for this PR)

- Execute `civicsignal_issue19_dataset_prep_v2_1.ipynb` in Google Colab against the real downloaded Drive `raw/` datasets to measure actual recovered counts, inspect `dedup_diagnostics.json`, verify `Damaged Lights` `Not Working` contact sheets, and verify whether `Training-Readiness Gate` passes or additional clean streetlight sources are needed.
- Do not invent recovered image counts until real Colab v2.1 execution runs.
- Train baseline models in Issues #20 and #21 only after v2.1 readiness and human QA/severity review pass.

## Affected files, contracts and migrations

- **No changes** to `ai-service/app`, `ai-service/requirements.txt`, `backend/`, `frontend/`, `infrastructure/`, `.github/workflows/`, `docs/PROGRESS.md`, `configs/pipeline.json`, `configs/pipeline_v2.json`, or prior handoffs (`issue-019-ai-dataset-preparation.md`, `issue-019-dataset-quality-v2.md`).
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
  - `ai-service/training/dataset_prep/image_backend.py`
  - `ai-service/training/dataset_prep/validation.py`
  - `ai-service/training/dataset_prep/inventory.py`
  - `ai-service/training/dataset_prep/grouping.py`
  - `ai-service/training/dataset_prep/qa.py`
  - `ai-service/training/dataset_prep/dedup.py`
  - `ai-service/training/dataset_prep/splitting.py`
  - `ai-service/training/dataset_prep/manifests.py`
  - `ai-service/training/dataset_prep/stats.py`
  - `ai-service/training/dataset_prep/cli.py`
  - `ai-service/tests/test_dataset_prep.py`
- **Added:**
  - `ai-service/training/dataset_prep/configs/pipeline_v2_1.json`
  - `ai-service/training/notebooks/civicsignal_issue19_dataset_prep_v2_1.ipynb`
  - `docs/handoffs/issue-019-dataset-deduplication-v2-1.md`

## Tests and CI

### Local standalone & service-backed checks (Python 3.12.10, Windows worktree, 2026-12-21)

- `python -m pip check` (from `ai-service`) -> `No broken requirements found.` (exit 0)
- `python -m compileall -q app tests training` (from `ai-service`) -> exit 0
- `python -m unittest discover -s tests -p test_dataset_prep.py -v` (from `ai-service`) -> `Ran 24 tests in 5.548s — OK` (exit 0). Includes regression tests for:
  - Excluded/quarantined canonical representative never eliminating eligible originals.
  - Cross-category single-dHash collision rejection AND conflicting confirmed-duplicate quarantine.
  - Non-transitive near-duplicate clustering (6-step chain never chains endpoints into one cluster).
  - Roboflow `README.roboflow.txt` provenance verification (`Annotated Potholes v1` unaugmented vs augmented export) and augmented-variant cross-split leakage guard (`LeakageError`).
  - Training-readiness gate failing (exit code `3`) on absent/underrepresented classes and `--allow-unready` override.
  - Category-aware multi-source balanced selection preventing TACO monopoly over Illegal Dumping (`10` + `10`).
  - Streetlight `Not Working` daytime/dark fault plausibility warnings & quarantine (preserving `STREETLIGHT` without auto-relabeling to `OTHER`) while allowing physically damaged daytime streetlights.
  - AST & JSON validation across all 3 notebooks (`v1`, `v2`, `v2.1`).
- Local FastAPI HTTP smoke test (`uvicorn app.main:app --host 127.0.0.1 --port 18091` + `AI_TEST_URL=http://127.0.0.1:18091 python -m unittest discover -s tests -p test_health.py -v`) -> `Ran 1 test in 0.062s — OK` (exit 0).
- End-to-end v2.1 notebook dry execution against an empty temp directory -> exit 0 (`V2_1_NOTEBOOK_DRY_EXEC_OK`), confirmed `run-all` exited `3` on readiness gate failure while emitting `dataset_report.md`, `dedup_diagnostics.json`, `annotation_qa_queue.csv`, and `severity_review_queue.csv`.

### Skipped / deferred checks

- **Real Google Drive v2.1 rerun:** Must be executed in Google Colab against the existing downloaded Drive `raw/` datasets (no raw datasets exist in Git or local workspace; no recovered counts invented).
- **Pillow decoding/rendering:** Pillow is not installed locally; executes in Colab with `requirements-dataset.txt`.
- **Java / Angular / RabbitMQ suites:** Executed by GitHub Actions CI on the PR.

### CI runs (PR #63, commit `10bdf43`, 2026-12-21, 10/10 passed)

- **Python CI (`FastAPI checks and HTTP smoke test`):** `pass` (17s — runs `pip check`, `compileall -q app tests training`, all 24 `test_dataset_prep.py` unit/regression tests, and Uvicorn `test_health.py` smoke test) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50907553291/job/157143554231
- **Angular CI (`Angular build and unit tests`):** `pass` (40s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50907553482/job/157143554530
- **Java CI (all 6 Maven services):** `pass` — https://github.com/marouaneouazry/CivicSignal/actions/runs/50907553476 (`api-gateway` 23s, `auth-service` 1m18s, `eureka-server` 12s, `notification-service` 1m12s, `report-service` 1m43s, `workflow-service` 2m18s)
- **RabbitMQ CI (`contracts-and-broker`):** `pass` (1m4s) — https://github.com/marouaneouazry/CivicSignal/actions/runs/50907553376/job/157143554228
- **GitGuardian Security Checks:** `pass` (1s)

## Security and privacy

- No secrets, API keys, raw datasets, private photos, or model weights are committed.
- All manifest paths remain relative POSIX paths without `..` or absolute roots.

## Blockers and integration

- Execute `civicsignal_issue19_dataset_prep_v2_1.ipynb` in Google Colab reusing Drive `raw/` to obtain verified v2.1 counts, inspect `dedup_diagnostics.json` and `README.roboflow.txt` export provenance (for `Damaged Lights v1`, `Illegal Dumping v1`, and `Annotated Potholes v1`), visually audit `Damaged Lights` `Not Working` contact sheets, and verify `Training-Readiness Gate` passes before Issues #20 and #21.

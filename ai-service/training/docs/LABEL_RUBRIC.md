# CivicSignal AI Label & Severity Rubric (Issue #19)

This rubric governs dataset harmonization for Issue #19 and downstream baseline training (Issues #20 and #21). It aligns with `docs/API-CONTRACTS.md`, `report-service` / `workflow-service` database constraints, and Architecture v2.1.

## 1. Category taxonomy

| Class | Report category? | v1 target | v2 target | Included examples | Excluded / hard-negative rules |
| --- | --- | ---: | ---: | --- | --- |
| `POTHOLE` | Yes | 800 | 1,500 | Road surface cavities, potholes, localized deep pavement depressions (`D40`, `POTHOLES`, `Pothole`, `*_pothole`). | Simple linear/transverse/alligator cracks without a pothole (`D00`, `D10`, `D20`) map to `OTHER`. Mixed `Crack-damage-hole` labels are quarantined pending human QA review. |
| `WASTE` | Yes | 800 | 1,500 | Reportable illegal dumping, overflowing waste (`Overflow`, `Litter`), accumulated garbage, rubbish piles, TACO litter, discarded bulky items (`pallet`, `tyre`, `mattress`, `furniture`). | **Ordinary intact rubbish containers** (`Default`/`Green`/`Blue`/`Yellow`/`Biodegradable`/`Oil`/`Battery` bins in StreetView-Waste, `trash_bin`, `Object--Trash-Can`) map to `OTHER` (`rubbish_container` hard negative), NOT `WASTE`. |
| `STREETLIGHT` | Yes | 400 | 800 | Damaged, broken, tilted, fallen, or non-working public streetlights (`Not Working`, `broken_streetlight`, `street light broken`). | **Healthy/working streetlights** (`Working`, `Object--Street-Light`) and **traffic lights** (`traffic light broken`, `Object--Traffic-Light`) map to `OTHER` (`healthy_streetlight` / `traffic_light` hard negatives), NOT `STREETLIGHT`. |
| `OTHER` | **No (model-only)** | 600 | 1,200 | Verified hard negatives (intact roads, healthy streetlights, traffic lights, ordinary rubbish containers, clean urban environments such as Mendeley `Negative`/`Critical Clean` and Mapillary Vistas) plus other urban visual pollution (graffiti, broken signage, bad billboard). | **Never** insert `OTHER` into `report.categories`. **Never** auto-reject a citizen report predicted as `OTHER`; route to municipal staff manual validation (`AWAITING_VALIDATION`). **Never** automatically relabel uncertain or quarantined items as `OTHER`. |

v2 total target: **5,000 unique, validated original images** (flexible based on verified availability after visual QA).

### Annotation quality quarantine & human review rules

Real Colab v1 visual inspection showed that Smartathon `WASTE` and `STREETLIGHT` bounding boxes frequently highlight buildings, walls, fences, and sky even though parsed coordinates matched the raw COCO annotations. Therefore in `pipeline_v2.json`:

1. Smartathon `WASTE` and `STREETLIGHT` records and `roboflow_damages_detection` `Crack-damage-hole` records are placed in `split = "quarantined"` (`annotation_qa_status = "quarantined_pending_review"`).
2. Reviewers visually inspect contact sheets (`contact_sheets/`) and record explicit human decisions in `annotation_qa_queue.csv`:
   - `APPROVE` -> promotes the record to `human_approved` (eligible for splits).
   - `REJECT` -> excludes the record (`human_rejected`).
   - `RELABEL` -> requires an explicit `corrected_category` and `reviewer_id`.
   - `UNCERTAIN` -> keeps the record quarantined (`quarantined_pending_review`); **never** relabeled to `OTHER`.

### Image-level category extraction (multi-box images)

Because the initial datasets contain object-detection annotations (multiple boxes per image):

1. Only mapped classes are considered; unknown raw labels are logged in `unmapped_raw_labels` for explicit review.
2. If an image has **only `OTHER`** boxes -> `OTHER`.
3. If an image has **exactly one** report target class (`POTHOLE`, `WASTE`, or `STREETLIGHT`), with or without `OTHER` boxes -> that target class (`target_over_other`).
4. If an image has **two or more** distinct report target classes (e.g. `POTHOLE` + `WASTE`) -> flagged `has_target_conflict = true` and excluded by default (`multi_target_conflict`) into `multi_target_conflicts.csv` so a single-label baseline is not trained on ambiguous images. (Configurable to `largest_area` in `pipeline.json` if needed.)
5. Empty/unannotated images are marked `background_empty` and excluded by default (`include_background_as_other = false`).

3. **Streetlight `Not Working` fault validation (`pipeline_v2_1.json`):**
   - A daytime photo of an unlit streetlight (`mean_brightness >= 115`) or a very dark nighttime photo (`mean_brightness <= 20`) with a non-physical label (`Not Working` / `off`) **must NOT be assumed to demonstrate malfunction**.
   - Such images are flagged with `streetlight_daytime_off_needs_fault_verification` or `streetlight_dark_needs_fault_verification` and quarantined (`streetlight_fault_verification_required`) pending human visual confirmation of an actual fault (physical fixture/pole damage, broken glass/wires, or clearly unlit fixture surrounded by lit nighttime streetlights).
   - Reviewers record `fault_evidence_type` (`PHYSICAL_DAMAGE`, `NIGHT_UNLIT_CONFIRMED`, `DAYTIME_AMBIGUOUS`, `TOO_DARK_AMBIGUOUS`, `NOT_A_STREETLIGHT`) in `annotation_qa_queue.csv`. Uncertain cases stay quarantined and are **never** automatically relabeled as `OTHER`.
4. **Conflicting duplicate labels:** When confirmed exact or near-duplicates carry different canonical categories across sources, the conflicting records are quarantined (`conflicting_exact_duplicate_labels` / `conflicting_near_duplicate_labels`) for human adjudication instead of silently dropping one category.

## 2. Severity rubric (4 levels)

Severity levels and base priority mappings match `API-CONTRACTS.md` (v2.1 §6.3):

| Severity | Base priority | General safety & impact rule | `POTHOLE` guidance | `WASTE` guidance | `STREETLIGHT` guidance |
| --- | --- | --- | --- | --- | --- |
| `LOW` | `P4` | Minor nuisance, no immediate hazard, routine maintenance. | Shallow/small surface depression on low-speed lane or shoulder; easily avoided. | Small localized pile of litter/bags not blocking sidewalk or road. | Minor cosmetic casing damage or flickering lamp with surrounding area still lit. |
| `MEDIUM` | `P3` | Moderate degradation, partial inconvenience or early damage risk. | Medium-width/depth pothole in a travel lane or crosswalk causing drivers/cyclists to swerve. | Noticeable illegal dump (several bags, bulky item) partially narrowing a sidewalk or curb. | Single streetlight visibly out in a residential or secondary street. |
| `HIGH` | `P2` | Significant hazard to vehicles/pedestrians or sanitation risk. | Deep or wide pothole(s) or cluster likely to damage tires/suspension or trip pedestrians on a busy street. | Large dump blocking a sidewalk/lane, decomposing/organic waste, or construction debris/tyres. | Multiple adjacent streetlights out, badly bent pole, or exposed lamp housing at an intersection/crosswalk. |
| `CRITICAL` | `P1` | Imminent danger requiring urgent intervention. | Massive road collapse/sinkhole-like pothole obstructing a lane or causing immediate accident risk. | Hazardous/burning/toxic waste, medical waste, or full roadway blockage. | Fallen/downed pole blocking road/sidewalk or visibly exposed/sparking live electrical wires. |

Additional review-only choices during human annotation:
- `NOT_APPLICABLE`: Image is actually `OTHER`, mislabeled, or not an inspectable incident (e.g. too blurry/dark to judge severity).
- `UNCERTAIN`: Reviewer cannot decide confidently; flags item for second reviewer / adjudication (`pending_human_review`).

### Strict verification rule for source-provided severity labels

- Source-provided severity labels (such as `minor_pothole`, `medium_pothole`, `major_pothole` in Kaggle's *Annotated Potholes with Severity Levels*) are recorded **only** in `source_severity_raw` and `source_severity_hint` with `severity_verification_status = "source_hint_unverified"`.
- They are **never** automatically written to `severity_label` or treated as `human_verified` ground truth.
- By default, `severity-init` hides source hints (`[hidden_to_prevent_bias]`) during human review to avoid anchoring bias.
- Downstream severity model training (Issue #21) must filter strictly to `severity_verification_status == "human_verified"`.
- Target at least 20% double-annotated overlap between Marouane and Yazid to measure inter-annotator agreement (Cohen's kappa). Disagreements become `disputed` until adjudicated.

## 3. Incident grouping & leakage prevention

The split is **70% train / 15% validation / 15% test** with default fixed seed `42`. All of the following are merged into the same atomic `incident_group_id` before splitting:

1. **Exact duplicates** (identical SHA-256 bytes, **across all datasets**). Only one canonical record is retained in splits.
2. **Near-duplicates** (64-bit dHash Hamming distance ≤ 6, **across all datasets**).
3. **Roboflow augmentation exports** (`<stem>_jpg.rf.<hex>.jpg` within the same source).
4. **Crops, tiles, patches, flips, rotations, and copies** (e.g. `_crop1`, `_tile_2`, `_aug3`, `_flip_h`, `_rot90`, `(1)` within the same source).
5. **Explicit incident/group IDs** when provided in a source CSV.

The pipeline runs `verify_no_leakage()` after splitting and raises `LeakageError` if any `incident_group_id`, `sha256`, `near_dup_cluster_id`, or `(source_id, base_stem)` crosses split boundaries.

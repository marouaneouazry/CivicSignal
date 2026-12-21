# datasets

Local scratch directory for raw datasets and generated manifests. Everything inside this directory except this `README.md` is gitignored (`.gitignore`).

**Do not commit raw images, private photos, credentials, generated dataset archives, or trained model weights.**

For team execution, dataset files and generated manifests are stored in Google Drive and processed in Google Colab (see [COLAB_GUIDE.md](../training/docs/COLAB_GUIDE.md)).

## Expected directory layout (local or Google Drive)

```text
CivicSignal/datasets/
  raw/
    smartathon_visual_pollution/
    kaggle_annotated_potholes_severity/
    roboflow_illegal_dumping/
    roboflow_damaged_lights/
    roboflow_taco_v12/
    mendeley_illegal_dumping_bangladesh/
    roboflow_damages_detection/
    roboflow_annotated_potholes_kaggle/
    streetview_waste/
    mapillary_vistas_v2/
    rdd2022/                 # skipped by default in v2; preserved if already present
  v1/                        # preserved v1 outputs
  v2/                        # preserved v2 outputs
  v2_1/                      # separate v2.1 corrected deduplication & readiness outputs
    source_inventory.{json,csv}
    acquisition_log.json
    manifest_all.{jsonl,csv}
    train.{jsonl,csv}
    val.{jsonl,csv}
    test.{jsonl,csv}
    quarantined.csv
    multi_target_conflicts.csv
    dedup_diagnostics.json
    dataset_stats.json
    dataset_report.md
    run_metadata.json
    manifests_checksums.sha256
    contact_sheets/
    annotation_qa/
    train_crops/             # optional training-only crops
    severity_review/
```

Record dataset provenance, verified license statuses, and class mapping adjustments in [ai-service/training/dataset_prep/configs/](../training/dataset_prep/configs/).

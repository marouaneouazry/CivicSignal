# datasets

Local scratch directory for raw datasets and generated manifests. Everything inside this directory except this `README.md` is gitignored (`.gitignore`).

**Do not commit raw images, private photos, credentials, generated dataset archives, or trained model weights.**

For team execution, dataset files and generated manifests are stored in Google Drive and processed in Google Colab (see [COLAB_GUIDE.md](../training/docs/COLAB_GUIDE.md)).

## Expected directory layout (local or Google Drive)

```text
CivicSignal/datasets/
  raw/
    smartathon_visual_pollution/
    rdd2022/
    kaggle_annotated_potholes_severity/
    roboflow_illegal_dumping/
    roboflow_damaged_lights/
  v1/
    source_inventory.json
    source_inventory.csv
    acquisition_log.json
    manifest_all.jsonl
    manifest_all.csv
    train.csv
    train.jsonl
    val.csv
    val.jsonl
    test.csv
    test.jsonl
    multi_target_conflicts.csv
    dataset_stats.json
    dataset_report.md
    run_metadata.json
    manifests_checksums.sha256
    severity_review/
      severity_review_queue.csv
      severity_label_studio_tasks.json
```

Record dataset provenance, verified license statuses, and class mapping adjustments in [ai-service/training/dataset_prep/configs/](../training/dataset_prep/configs/).

"""Lightweight stdlib-only unit tests for CivicSignal Issue #20 classification pipeline.

Runs cleanly in minimal CI environments (no PyTorch, Pillow, or GPU required)
using deterministic synthetic fixtures.
"""

from __future__ import annotations

import ast
import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

AI_SERVICE_ROOT = Path(__file__).resolve().parents[1]
TRAINING_ROOT = AI_SERVICE_ROOT / "training"
if str(TRAINING_ROOT) not in sys.path:
    sys.path.insert(0, str(TRAINING_ROOT))

from classification import (  # noqa: E402
    CANONICAL_CLASS_ORDER,
    CLASS_TO_IDX,
    MODEL_ONLY_CATEGORIES,
    REPORT_CATEGORIES,
)
from classification.cli import main as cli_main  # noqa: E402
from classification.config import DEFAULT_CONFIG_PATH, load_classification_config  # noqa: E402
from classification.dataset import (  # noqa: E402
    ManifestSample,
    SplitIntegrityError,
    compute_train_class_weights,
    stage_selected_images_to_scratch,
    validate_splits_and_images,
)
from classification.export import (  # noqa: E402
    build_class_mapping_artifact,
    export_artifact_bundle,
    render_model_card_md,
    verify_logit_parity,
)
from classification.metrics import (  # noqa: E402
    apply_temperature_to_logits,
    compute_calibration_and_uncertainty,
    compute_classification_metrics,
    compute_source_metrics,
    extract_misclassifications,
    fit_temperature_scaling,
    format_prediction_for_contract,
    tune_confidence_threshold,
)
from classification.trainer import EarlyStopper  # noqa: E402
from classification.transforms import (  # noqa: E402
    build_preprocessing_metadata,
    compute_letterbox_dimensions,
)


def _create_synthetic_dataset(root: Path) -> tuple[Path, Path]:
    """Create synthetic raw files and leak-free train/val/test CSV manifests."""
    raw_root = root / "raw"
    manifests_dir = root / "v2_1_clean"
    manifests_dir.mkdir(parents=True, exist_ok=True)

    # Include an unselected file to verify staging copies ONLY selected images.
    unselected = raw_root / "unselected_src" / "ignored.jpg"
    unselected.parent.mkdir(parents=True, exist_ok=True)
    unselected.write_bytes(b"\xff\xd8\xff\xe0UNSELECTED")

    sources = {
        "POTHOLE": "kaggle_annotated_potholes_severity",
        "WASTE": "roboflow_illegal_dumping",
        "STREETLIGHT": "roboflow_damaged_lights",
        "OTHER": "smartathon_visual_pollution",
    }
    split_counts = {"train": 3, "val": 2, "test": 2}
    counter = 0

    for split_name, per_cat in split_counts.items():
        rows: list[dict[str, str]] = []
        for cat in CANONICAL_CLASS_ORDER:
            src = sources[cat]
            for i in range(per_cat):
                counter += 1
                rid = f"{split_name}_{cat.lower()}_{i:03d}"
                rel = f"{src}/{split_name}/{rid}.jpg"
                img_path = raw_root / rel
                img_path.parent.mkdir(parents=True, exist_ok=True)
                img_path.write_bytes(f"SYNTHETIC_IMAGE_{counter}_{rid}".encode("ascii"))
                rows.append(
                    {
                        "record_id": rid,
                        "source_id": src,
                        "relative_path": rel,
                        "split": split_name,
                        "category": cat,
                        "incident_group_id": f"grp_{split_name}_{cat.lower()}_{i:03d}",
                        "sha256": f"{counter:064x}",
                    }
                )
        csv_path = manifests_dir / f"{split_name}.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    return raw_root, manifests_dir


class ClassificationConfigAndNotebookTests(unittest.TestCase):
    def test_default_config_invariants(self) -> None:
        cfg = load_classification_config(DEFAULT_CONFIG_PATH)
        self.assertEqual(cfg.classes, CANONICAL_CLASS_ORDER)
        self.assertEqual(cfg.image_size, 224)
        self.assertEqual(cfg.seed, 42)
        self.assertLess(cfg.stage2_backbone_lr, cfg.stage1_lr)
        self.assertTrue(cfg.preserve_aspect_ratio)
        self.assertEqual(cfg.onnx_execution_provider, "CPUExecutionProvider")
        self.assertEqual(cfg.onnx_graph_optimization_level, "ORT_ENABLE_EXTENDED")
        self.assertEqual(cfg.onnx_max_abs_diff_tol, 0.001)
        self.assertEqual(cfg.onnx_prob_abs_diff_tol, 0.001)
        self.assertTrue(cfg.default_manifests_dir.endswith("v2_1_clean"))
        self.assertTrue(cfg.default_artifact_dir.endswith("models/classification/v1"))
        self.assertIn("OTHER", MODEL_ONLY_CATEGORIES)
        self.assertNotIn("OTHER", REPORT_CATEGORIES)

        joined_prov = " ".join(cfg.dataset_provenance_notes).lower()
        self.assertIn("619", joined_prov)
        self.assertIn("damaged lights", joined_prov)

        joined_lim = " ".join(cfg.dataset_limitations).lower()
        self.assertIn("streetlight", joined_lim)
        self.assertIn("single dataset source", joined_lim)
        self.assertIn("waste", joined_lim)
        self.assertIn("moroccan", joined_lim)

    def test_invalid_configs_rejected(self) -> None:
        base = json.loads(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"

            bad_order = dict(base, classes=["WASTE", "POTHOLE", "STREETLIGHT", "OTHER"])
            p.write_text(json.dumps(bad_order), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_classification_config(p)

            bad_res = dict(base, image_size=256)
            p.write_text(json.dumps(bad_res), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_classification_config(p)

            bad_lr = dict(base, stage1_lr=1e-4, stage2_backbone_lr=1e-3)
            p.write_text(json.dumps(bad_lr), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_classification_config(p)

            bad_ort = dict(base, onnx_graph_optimization_level="ORT_ENABLE_ALL")
            p.write_text(json.dumps(bad_ort), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_classification_config(p)

    def test_colab_notebook_json_ast_and_hygiene(self) -> None:
        nb_path = TRAINING_ROOT / "notebooks" / "civicsignal_issue20_classification.ipynb"
        self.assertTrue(nb_path.is_file(), f"Missing notebook: {nb_path}")
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb.get("nbformat"), 4)
        self.assertEqual(nb.get("metadata", {}).get("colab", {}).get("accelerator"), "GPU")

        code_sources: list[str] = []
        for cell in nb["cells"]:
            if cell["cell_type"] == "code":
                self.assertIsNone(cell.get("execution_count"))
                self.assertEqual(cell.get("outputs"), [])
                src = "".join(cell["source"])
                ast.parse(src)
                code_sources.append(src)

        all_code = "\n".join(code_sources)
        self.assertIn("sys.executable", all_code)
        self.assertIn("v2_1_clean", all_code)
        self.assertIn("models", all_code)
        self.assertIn("scratch_images", all_code)
        self.assertNotIn("ROBOFLOW_API_KEY", all_code)
        self.assertNotIn("kaggle.json", all_code)


class DatasetIntegrityAndWeightsTests(unittest.TestCase):
    def test_valid_manifests_and_staging_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_root, manifests_dir = _create_synthetic_dataset(root)
            bundle = validate_splits_and_images(manifests_dir, raw_root, check_files=True)
            self.assertEqual(bundle.summary["total_images"], 28)
            self.assertEqual(bundle.summary["split_totals"], {"train": 12, "val": 8, "test": 8})
            self.assertTrue(bundle.summary["leakage_verified"])
            self.assertIn("train.csv", bundle.manifest_checksums)

            scratch = root / "scratch"
            first = stage_selected_images_to_scratch(bundle, raw_root, scratch)
            self.assertEqual(first["copied"], 28)
            self.assertEqual(first["skipped_existing"], 0)
            self.assertFalse((scratch / "unselected_src" / "ignored.jpg").exists())

            second = stage_selected_images_to_scratch(bundle, raw_root, scratch)
            self.assertEqual(second["copied"], 0)
            self.assertEqual(second["skipped_existing"], 28)

    def test_cross_split_leakage_rejected(self) -> None:
        for leak_field in ("record_id", "relative_path", "sha256", "incident_group_id"):
            with self.subTest(leak_field=leak_field):
                with tempfile.TemporaryDirectory() as tmp:
                    raw_root, manifests_dir = _create_synthetic_dataset(Path(tmp))
                    with (manifests_dir / "train.csv").open("r", encoding="utf-8", newline="") as fh:
                        train_rows = list(csv.DictReader(fh))
                    with (manifests_dir / "val.csv").open("r", encoding="utf-8", newline="") as fh:
                        val_rows = list(csv.DictReader(fh))

                    val_rows[0][leak_field] = train_rows[0][leak_field]
                    with (manifests_dir / "val.csv").open("w", encoding="utf-8", newline="") as fh:
                        writer = csv.DictWriter(fh, fieldnames=list(val_rows[0].keys()))
                        writer.writeheader()
                        writer.writerows(val_rows)

                    with self.assertRaises(SplitIntegrityError):
                        validate_splits_and_images(manifests_dir, raw_root, check_files=True)

    def test_missing_empty_and_unsafe_paths_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw_root, manifests_dir = _create_synthetic_dataset(Path(tmp))
            with (manifests_dir / "test.csv").open("r", encoding="utf-8", newline="") as fh:
                test_rows = list(csv.DictReader(fh))

            # Empty file rejected
            first_file = raw_root / test_rows[0]["relative_path"]
            first_file.write_bytes(b"")
            with self.assertRaises(SplitIntegrityError):
                validate_splits_and_images(manifests_dir, raw_root, check_files=True)

            # Missing file rejected
            first_file.unlink()
            with self.assertRaises(SplitIntegrityError):
                validate_splits_and_images(manifests_dir, raw_root, check_files=True)

            # Path traversal rejected
            test_rows[0]["relative_path"] = "../escape.jpg"
            with (manifests_dir / "test.csv").open("w", encoding="utf-8", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(test_rows[0].keys()))
                writer.writeheader()
                writer.writerows(test_rows)
            with self.assertRaises(SplitIntegrityError):
                validate_splits_and_images(manifests_dir, raw_root, check_files=False)

    def test_train_only_class_weights_on_actual_v2_1_counts(self) -> None:
        counts = {"POTHOLE": 1048, "WASTE": 1050, "STREETLIGHT": 163, "OTHER": 840}
        samples: list[ManifestSample] = []
        idx = 0
        for cat, cnt in counts.items():
            for _ in range(cnt):
                idx += 1
                samples.append(
                    ManifestSample(
                        record_id=f"r{idx}",
                        source_id="src",
                        relative_path=f"src/{idx}.jpg",
                        split="train",
                        category=cat,
                        label_idx=CLASS_TO_IDX[cat],
                    )
                )
        info = compute_train_class_weights(samples, power=1.0, max_weight=6.0)
        self.assertEqual(info["computed_from_split"], "train_only")
        self.assertEqual(info["train_total"], 3101)
        w = info["weights_by_class"]
        self.assertGreater(w["STREETLIGHT"], w["OTHER"])
        self.assertGreater(w["OTHER"], w["POTHOLE"])
        self.assertAlmostEqual(sum(info["weights_ordered"]) / 4.0, 1.0, places=4)


class TransformsAndEarlyStopperTests(unittest.TestCase):
    def test_letterbox_preserves_aspect_ratio(self) -> None:
        self.assertEqual(compute_letterbox_dimensions(400, 200, 224), (224, 112, 0, 56))
        self.assertEqual(compute_letterbox_dimensions(200, 400, 224), (112, 224, 56, 0))
        self.assertEqual(compute_letterbox_dimensions(300, 300, 224), (224, 224, 0, 0))
        with self.assertRaises(ValueError):
            compute_letterbox_dimensions(0, 100, 224)

    def test_preprocessing_metadata_contract(self) -> None:
        cfg = load_classification_config(DEFAULT_CONFIG_PATH)
        meta = build_preprocessing_metadata(cfg)
        self.assertEqual(meta["input_shape"], [1, 3, 224, 224])
        self.assertEqual(meta["eval_augmentation"], "none")
        self.assertEqual(meta["train_only_augmentation"]["vertical_flip_prob"], 0.0)
        self.assertEqual(meta["normalize"]["mean"], [0.485, 0.456, 0.406])

    def test_early_stopper_and_state_roundtrip(self) -> None:
        es = EarlyStopper(patience=2, min_delta=1e-4)
        self.assertEqual(es.step(0.60, 1), (True, False))
        self.assertEqual(es.step(0.60, 2), (False, False))
        restored = EarlyStopper.from_state_dict(es.state_dict())
        self.assertEqual(restored.best_epoch, 1)
        self.assertEqual(restored.step(0.59, 3), (False, True))


class MetricsCalibrationAndContractTests(unittest.TestCase):
    def test_classification_metrics_and_calibration(self) -> None:
        # 8 samples: 2 per class, 1 error on STREETLIGHT -> OTHER
        y_true = [0, 0, 1, 1, 2, 2, 3, 3]
        y_pred = [0, 0, 1, 1, 2, 3, 3, 3]
        m = compute_classification_metrics(y_true, y_pred)
        self.assertAlmostEqual(m["accuracy"], 7 / 8, places=5)
        self.assertAlmostEqual(m["balanced_accuracy"], (1.0 + 1.0 + 0.5 + 1.0) / 4.0, places=5)
        self.assertEqual(m["confusion_matrix"][2][3], 1)
        self.assertEqual(m["per_class"]["STREETLIGHT"]["recall"], 0.5)

        # Overconfident logits with one confident wrong prediction -> T > 1 should reduce NLL
        logits = [
            [6.0, 0.0, 0.0, 0.0],
            [5.0, 0.0, 0.0, 0.0],
            [0.0, 6.0, 0.0, 0.0],
            [0.0, 5.0, 0.0, 0.0],
            [0.0, 0.0, 6.0, 0.0],
            [0.0, 0.0, 0.0, 6.0],  # wrong confident prediction
            [0.0, 0.0, 0.0, 5.0],
            [0.0, 0.0, 0.0, 6.0],
        ]
        fit = fit_temperature_scaling(logits, y_true)
        self.assertGreater(fit["temperature"], 1.0)
        self.assertLessEqual(fit["val_nll_after"], fit["val_nll_before"])

        cal_probs = apply_temperature_to_logits(logits, fit["temperature"])
        cal = compute_calibration_and_uncertainty(y_true, cal_probs, n_bins=5)
        self.assertEqual(sum(b["count"] for b in cal["reliability_bins"]), len(y_true))
        self.assertGreaterEqual(cal["ece"], 0.0)
        self.assertGreaterEqual(cal["brier_score"], 0.0)

        thr = tune_confidence_threshold(y_true, cal_probs, target_selective_accuracy=0.85)
        self.assertEqual(thr["tuned_on_split"], "validation_only")
        self.assertIn("recommended_confidence_threshold", thr)

        samples = [
            ManifestSample(
                record_id=f"rec_{i}",
                source_id="src_a" if i < 4 else "src_b",
                relative_path=f"src/{i}.jpg",
                split="val",
                category=CANONICAL_CLASS_ORDER[yt],
                label_idx=yt,
            )
            for i, yt in enumerate(y_true)
        ]
        src_m = compute_source_metrics(samples, y_pred)
        self.assertEqual(src_m["src_a"]["accuracy"], 1.0)
        self.assertEqual(src_m["src_b"]["support"], 4)

        miscls = extract_misclassifications(samples, y_pred, cal_probs, top_k=10)
        self.assertEqual(len(miscls), 1)
        self.assertEqual(miscls[0]["true_category"], "STREETLIGHT")
        self.assertEqual(miscls[0]["predicted_category"], "OTHER")

    def test_civic_signal_inference_contract_non_rejection(self) -> None:
        # Confident POTHOLE -> report category, no manual review forced, never auto-rejects
        p1 = format_prediction_for_contract(
            [0.92, 0.03, 0.02, 0.03],
            model_version="efficientnet_b0_cls_v1",
            confidence_threshold=0.65,
        )
        self.assertEqual(p1["predictedCategory"]["code"], "POTHOLE")
        self.assertTrue(p1["isReportCategory"])
        self.assertFalse(p1["requiresManualReview"])
        self.assertFalse(p1["autoRejectReport"])

        # Low-confidence POTHOLE -> requires manual review, NEVER auto-rejects
        p2 = format_prediction_for_contract(
            [0.45, 0.30, 0.15, 0.10],
            model_version="efficientnet_b0_cls_v1",
            confidence_threshold=0.65,
        )
        self.assertTrue(p2["requiresManualReview"])
        self.assertFalse(p2["autoRejectReport"])

        # Confident OTHER -> model-only, ALWAYS requires manual review, NEVER auto-rejects
        p3 = format_prediction_for_contract(
            [0.02, 0.02, 0.01, 0.95],
            model_version="efficientnet_b0_cls_v1",
            confidence_threshold=0.65,
        )
        self.assertEqual(p3["predictedCategory"]["code"], "OTHER")
        self.assertFalse(p3["isReportCategory"])
        self.assertTrue(p3["requiresManualReview"])
        self.assertFalse(p3["autoRejectReport"])


class ExportParityAndCLITests(unittest.TestCase):
    def test_verify_logit_parity_pass_fail_finite_and_routing_agreement(self) -> None:
        # 1. Passing parity matching observed ORT_ENABLE_EXTENDED drift (~0.00021267 < 0.001)
        pt = [[2.0, 0.1, -0.5, 0.3], [-0.2, 1.8, 0.4, -0.1], [-0.4, -0.2, 0.0, 2.2]]
        ox_ok = [
            [2.00021267, 0.0999, -0.5001, 0.3001],
            [-0.2001, 1.8002, 0.3999, -0.1002],
            [-0.4001, -0.2001, 0.0001, 2.1999],
        ]
        res_ok = verify_logit_parity(
            pt,
            ox_ok,
            max_abs_diff_tol=1e-3,
            prob_abs_diff_tol=1e-3,
            temperature=1.90588,
            confidence_threshold=0.40,
        )
        self.assertTrue(res_ok["passed"])
        self.assertTrue(res_ok["all_finite"])
        self.assertEqual(res_ok["argmax_agreement_rate"], 1.0)
        self.assertEqual(res_ok["manual_review_routing_agreement_rate"], 1.0)
        self.assertEqual(res_ok["other_class_agreement_rate"], 1.0)
        self.assertEqual(res_ok["routing_mismatch_count"], 0)

        # 2. Reproduces ORT_ENABLE_ALL failure (0.00124383 > 0.001 tolerance)
        ox_all_drift = [
            [2.00124383, 0.1, -0.5, 0.3],
            [-0.2, 1.8, 0.4, -0.1],
            [-0.4, -0.2, 0.0, 2.2],
        ]
        res_drift = verify_logit_parity(
            pt,
            ox_all_drift,
            max_abs_diff_tol=1e-3,
            prob_abs_diff_tol=1e-3,
            temperature=1.90588,
            confidence_threshold=0.40,
        )
        self.assertFalse(res_drift["passed"])
        self.assertTrue(res_drift["all_finite"])
        self.assertGreater(res_drift["max_logit_abs_diff"], 0.001)

        # 3. Argmax flip fails parity
        ox_bad = [[0.1, 2.0, -0.5, 0.3], [-0.2, 1.8, 0.4, -0.1], [-0.4, -0.2, 0.0, 2.2]]
        res_bad = verify_logit_parity(pt, ox_bad, max_abs_diff_tol=1e-3, prob_abs_diff_tol=1e-3)
        self.assertFalse(res_bad["passed"])
        self.assertLess(res_bad["argmax_agreement_rate"], 1.0)

        # 4. Non-finite values (NaN / Inf) fail parity cleanly
        for bad_val in (float("nan"), float("inf"), float("-inf")):
            ox_nf = [[bad_val, 0.1, -0.5, 0.3], [-0.2, 1.8, 0.4, -0.1], [-0.4, -0.2, 0.0, 2.2]]
            res_nf = verify_logit_parity(pt, ox_nf, max_abs_diff_tol=1e-3, prob_abs_diff_tol=1e-3)
            self.assertFalse(res_nf["passed"])
            self.assertFalse(res_nf["all_finite"])
            self.assertEqual(res_nf["non_finite_onnx_count"], 1)

        # 5. Confidence-threshold routing disagreement fails even when logit diff <= 0.001
        # Construct logits right on the 0.40 calibrated confidence boundary for POTHOLE.
        # softmax([0.693147, 0, 0, 0]) = [2/5, 1/5, 1/5, 1/5] = [0.4, 0.2, 0.2, 0.2]
        pt_boundary = [[0.6935, 0.0, 0.0, 0.0]]  # conf > 0.40 -> requiresManualReview=False
        ox_boundary = [[0.6928, 0.0, 0.0, 0.0]]  # diff=0.0007 <= 0.001, but conf < 0.40 -> requiresManualReview=True
        res_route = verify_logit_parity(
            pt_boundary,
            ox_boundary,
            max_abs_diff_tol=1e-3,
            prob_abs_diff_tol=1e-3,
            temperature=1.0,
            confidence_threshold=0.40,
        )
        self.assertFalse(res_route["passed"])
        self.assertEqual(res_route["argmax_agreement_rate"], 1.0)
        self.assertEqual(res_route["routing_mismatch_count"], 1)
        self.assertEqual(res_route["manual_review_routing_agreement_rate"], 0.0)

    def test_export_bundle_without_fabricated_metrics_and_with_completed_metrics(self) -> None:
        cfg = load_classification_config(DEFAULT_CONFIG_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_root, manifests_dir = _create_synthetic_dataset(root)
            bundle = validate_splits_and_images(manifests_dir, raw_root, check_files=True)
            art_dir = root / "artifacts"

            out = export_artifact_bundle(
                art_dir,
                cfg,
                bundle,
                evaluation_metrics=None,
                export_onnx=False,
                git_commit="testcommit",
            )
            for fname in (
                "class_mapping.json",
                "preprocessing.json",
                "dataset_manifest_checksums.json",
                "evaluation_metrics.json",
                "model_metadata.json",
                "MODEL_CARD.md",
            ):
                self.assertIn(fname, out["written_files"])
                self.assertTrue((art_dir / fname).is_file())
            self.assertTrue((art_dir / "artifact_checksums.sha256").is_file())

            eval_stub = json.loads((art_dir / "evaluation_metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(eval_stub["status"], "pending_colab_execution")

            cmap = build_class_mapping_artifact(cfg)
            self.assertFalse(cmap["auto_reject_on_other_or_low_confidence"])
            self.assertEqual(cmap["class_to_idx"], CLASS_TO_IDX)

            card_pending = (art_dir / "MODEL_CARD.md").read_text(encoding="utf-8")
            self.assertIn("Pending actual GPU training", card_pending)
            self.assertIn("STREETLIGHT", card_pending)

            # Render with completed synthetic evaluation metrics + parity report
            dummy_cls = compute_classification_metrics([0, 1, 2, 3], [0, 1, 2, 3])
            dummy_cal = compute_calibration_and_uncertainty(
                [0, 1, 2, 3],
                [[0.9, 0.05, 0.025, 0.025], [0.05, 0.9, 0.025, 0.025], [0.025, 0.05, 0.9, 0.025], [0.025, 0.025, 0.05, 0.9]],
            )
            completed_eval = {
                "status": "completed",
                "validation_calibration_fit": {"temperature": 1.05},
                "validation_threshold_tuning": {
                    "recommended_confidence_threshold": 0.65,
                    "selected_operating_point": {"selective_accuracy": 1.0, "coverage": 1.0},
                },
                "validation": {"classification": dummy_cls, "calibration_calibrated": dummy_cal, "by_source": {}},
                "test": {"classification": dummy_cls, "calibration_calibrated": dummy_cal, "by_source": {}},
            }
            card_done = render_model_card_md(
                cfg,
                bundle.summary,
                evaluation_metrics=completed_eval,
                onnx_parity={
                    "passed": True,
                    "all_finite": True,
                    "execution_provider": "CPUExecutionProvider",
                    "graph_optimization_level": "ORT_ENABLE_EXTENDED",
                    "input_source": "full_validation_split",
                    "sample_count": 664,
                    "temperature": 1.90588,
                    "confidence_threshold": 0.4,
                    "max_logit_abs_diff": 0.00021267,
                    "mean_logit_abs_diff": 0.00001714,
                    "max_prob_abs_diff": 0.00003283,
                    "argmax_agreement_rate": 1.0,
                    "manual_review_routing_agreement_rate": 1.0,
                    "other_class_agreement_rate": 1.0,
                    "tolerances": {"max_abs_diff_tol": 1e-3, "prob_abs_diff_tol": 1e-3},
                    "runtime_versions": {"onnxruntime": "1.32.0", "torch": "2.6.0", "numpy": "2.1.0"},
                },
                manifest_checksums=bundle.manifest_checksums,
            )
            self.assertIn("Held-Out Test Split", card_done)
            self.assertIn("Parity passed", card_done)
            self.assertIn("ORT_ENABLE_EXTENDED", card_done)
            self.assertIn("Manual-review routing agreement rate", card_done)
            self.assertIn("onnxruntime=1.32.0", card_done)
            self.assertIn("Moroccan", card_done)

            # Verify existing evaluation_metrics.json is preserved verbatim on re-export
            sentinel_eval = dict(completed_eval, sentinel="do_not_overwrite")
            (art_dir / "evaluation_metrics.json").write_text(json.dumps(sentinel_eval), encoding="utf-8")
            export_artifact_bundle(
                art_dir,
                cfg,
                bundle,
                evaluation_metrics=sentinel_eval,
                export_onnx=False,
                git_commit="testcommit",
            )
            preserved = json.loads((art_dir / "evaluation_metrics.json").read_text(encoding="utf-8"))
            self.assertEqual(preserved, sentinel_eval)
            meta = json.loads((art_dir / "model_metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["inference_runtime_contract"]["graph_optimization_level"], "ORT_ENABLE_EXTENDED")
            self.assertEqual(meta["inference_runtime_contract"]["execution_provider"], "CPUExecutionProvider")

    def test_cli_non_torch_subcommands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_root, manifests_dir = _create_synthetic_dataset(root)
            scratch = root / "scratch"
            art_dir = root / "artifacts"
            val_json = root / "val_report.json"

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc1 = cli_main(
                    [
                        "validate-manifests",
                        "--manifests-dir",
                        str(manifests_dir),
                        "--image-root",
                        str(raw_root),
                        "--output-json",
                        str(val_json),
                    ]
                )
                rc2 = cli_main(
                    [
                        "stage-data",
                        "--manifests-dir",
                        str(manifests_dir),
                        "--raw-root",
                        str(raw_root),
                        "--scratch-root",
                        str(scratch),
                    ]
                )
                rc3 = cli_main(
                    [
                        "render-model-card",
                        "--manifests-dir",
                        str(manifests_dir),
                        "--image-root",
                        str(scratch),
                        "--artifact-dir",
                        str(art_dir),
                    ]
                )

            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)
            self.assertEqual(rc3, 0)
            self.assertTrue(val_json.is_file())
            self.assertTrue((art_dir / "MODEL_CARD.md").is_file())


if __name__ == "__main__":
    unittest.main()

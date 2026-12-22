"""Command-line interface for CivicSignal Issue #20 EfficientNet-B0 classification pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from . import CANONICAL_CLASS_ORDER
from .config import ClassificationConfig, DEFAULT_CONFIG_PATH, load_classification_config
from .dataset import (
    compute_train_class_weights,
    stage_selected_images_to_scratch,
    validate_splits_and_images,
)
from .export import export_artifact_bundle, run_pytorch_onnx_parity_check
from .metrics import (
    apply_temperature_to_logits,
    compute_calibration_and_uncertainty,
    compute_classification_metrics,
    compute_source_metrics,
    extract_misclassifications,
    fit_temperature_scaling,
    tune_confidence_threshold,
)
from .model import build_efficientnet_b0, set_reproducible_seed
from .plots import (
    plot_confusion_matrix,
    plot_misclassifications_grid,
    plot_reliability_diagram,
    plot_training_curves,
)
from .trainer import predict_split, train_efficientnet_b0


def _load_json_if_exists(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    return data if isinstance(data, dict) else None


def _load_trained_model(checkpoint_path: Path, config: ClassificationConfig) -> Any:
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch is required to load a trained checkpoint. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    if not checkpoint_path.is_file():
        raise FileNotFoundError(f"Checkpoint not found: {checkpoint_path}")
    blob = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    model = build_efficientnet_b0(config, pretrained=False)
    state = blob["model_state_dict"] if isinstance(blob, dict) and "model_state_dict" in blob else blob
    model.load_state_dict(state)
    model.eval()
    return model


def _cmd_validate_manifests(args: argparse.Namespace) -> int:
    config = load_classification_config(Path(args.config) if args.config else None)
    manifests_dir = Path(args.manifests_dir or config.default_manifests_dir)
    image_root = Path(args.image_root or config.default_raw_root)

    bundle = validate_splits_and_images(
        manifests_dir,
        image_root,
        check_files=not args.skip_file_check,
        verify_decode=args.verify_decode,
    )
    weights = compute_train_class_weights(
        bundle.train,
        power=config.class_weight_power,
        max_weight=config.max_class_weight,
    )
    report = {
        "manifests_dir": str(manifests_dir),
        "image_root": str(image_root),
        "summary": bundle.summary,
        "train_class_weights": weights,
        "manifest_checksums": bundle.manifest_checksums,
    }
    if args.output_json:
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


def _cmd_stage_data(args: argparse.Namespace) -> int:
    config = load_classification_config(Path(args.config) if args.config else None)
    manifests_dir = Path(args.manifests_dir or config.default_manifests_dir)
    raw_root = Path(args.raw_root or config.default_raw_root)
    scratch_root = Path(args.scratch_root)

    bundle = validate_splits_and_images(manifests_dir, raw_root, check_files=True, verify_decode=False)
    stats = stage_selected_images_to_scratch(bundle, raw_root, scratch_root)
    print(json.dumps(stats, indent=2))
    return 0


def _cmd_train(args: argparse.Namespace) -> int:
    config = load_classification_config(Path(args.config) if args.config else None)
    if args.stage1_epochs is not None:
        config.stage1_epochs = int(args.stage1_epochs)
    if args.stage2_epochs is not None:
        config.stage2_epochs = int(args.stage2_epochs)
    if args.batch_size is not None:
        config.batch_size = int(args.batch_size)
    if args.num_workers is not None:
        config.num_workers = int(args.num_workers)

    manifests_dir = Path(args.manifests_dir or config.default_manifests_dir)
    image_root = Path(args.image_root or config.default_raw_root)
    artifact_dir = Path(args.artifact_dir or config.default_artifact_dir)

    bundle = validate_splits_and_images(
        manifests_dir,
        image_root,
        check_files=True,
        verify_decode=args.verify_decode,
    )
    summary = train_efficientnet_b0(
        bundle,
        image_root,
        artifact_dir,
        config,
        resume=not args.no_resume,
        pretrained=not args.no_pretrained,
        device_name=args.device,
    )
    summary_path = artifact_dir / "training_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


def _evaluate_one_split(
    split_name: str,
    samples: Sequence[Any],
    pred_out: dict[str, Any],
    *,
    temperature: float,
    confidence_threshold: float,
    calibration_bins: int,
    top_k_errors: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    y_true = pred_out["y_true"]
    y_pred = pred_out["y_pred"]
    raw_probs = pred_out["probs"]
    cal_probs = apply_temperature_to_logits(pred_out["logits"], temperature)

    cls_metrics = compute_classification_metrics(y_true, y_pred, classes=CANONICAL_CLASS_ORDER)
    cal_raw = compute_calibration_and_uncertainty(y_true, raw_probs, n_bins=calibration_bins)
    cal_scaled = compute_calibration_and_uncertainty(y_true, cal_probs, n_bins=calibration_bins)
    source_metrics = compute_source_metrics(samples, y_pred, classes=CANONICAL_CLASS_ORDER)
    miscls = extract_misclassifications(
        samples,
        y_pred,
        cal_probs,
        top_k=top_k_errors,
        classes=CANONICAL_CLASS_ORDER,
    )

    accepted = 0
    accepted_correct = 0
    for yt, yp, row in zip(y_true, y_pred, cal_probs):
        conf = float(row[int(yp)])
        if conf >= confidence_threshold:
            accepted += 1
            if int(yp) == int(yt):
                accepted_correct += 1
    n = len(y_true)
    op_point = {
        "threshold": round(confidence_threshold, 4),
        "coverage": round(accepted / max(1, n), 6),
        "manual_review_rate": round(1.0 - (accepted / max(1, n)), 6),
        "selective_accuracy": round(accepted_correct / accepted, 6) if accepted > 0 else None,
    }

    report = {
        "split": split_name,
        "classification": cls_metrics,
        "calibration_raw": cal_raw,
        "calibration_calibrated": cal_scaled,
        "operating_point_at_selected_threshold": op_point,
        "by_source": source_metrics,
        "misclassification_count": sum(1 for yt, yp in zip(y_true, y_pred) if yt != yp),
        "latency": pred_out["latency"],
    }
    return report, miscls


def _cmd_evaluate(args: argparse.Namespace) -> int:
    config = load_classification_config(Path(args.config) if args.config else None)
    if args.batch_size is not None:
        config.batch_size = int(args.batch_size)
    if args.num_workers is not None:
        config.num_workers = int(args.num_workers)

    set_reproducible_seed(config.seed)
    manifests_dir = Path(args.manifests_dir or config.default_manifests_dir)
    image_root = Path(args.image_root or config.default_raw_root)
    artifact_dir = Path(args.artifact_dir or config.default_artifact_dir)
    checkpoint_path = Path(args.checkpoint) if args.checkpoint else (artifact_dir / "best_model.pt")

    bundle = validate_splits_and_images(manifests_dir, image_root, check_files=True, verify_decode=False)
    model = _load_trained_model(checkpoint_path, config)

    # Step 1: Evaluate strictly on VALIDATION split first.
    val_pred = predict_split(model, bundle.val, image_root, config, device_name=args.device)
    if config.fit_temperature_scaling and not args.no_temperature_scaling:
        cal_fit = fit_temperature_scaling(val_pred["logits"], val_pred["y_true"])
        temperature = float(cal_fit["temperature"])
    else:
        cal_fit = {"temperature": 1.0, "val_nll_before": None, "val_nll_after": None}
        temperature = 1.0

    val_cal_probs = apply_temperature_to_logits(val_pred["logits"], temperature)
    thr_fit = tune_confidence_threshold(
        val_pred["y_true"],
        val_cal_probs,
        target_selective_accuracy=config.target_selective_accuracy,
        default_threshold=config.default_confidence_threshold,
    )
    selected_threshold = float(thr_fit["recommended_confidence_threshold"])

    val_report, val_miscls = _evaluate_one_split(
        "val",
        bundle.val,
        val_pred,
        temperature=temperature,
        confidence_threshold=selected_threshold,
        calibration_bins=config.calibration_bins,
        top_k_errors=args.top_k_errors,
    )

    # Step 2: Parameters are now LOCKED. Evaluate the untouched held-out TEST split once.
    test_report: dict[str, Any] | None = None
    test_miscls: list[dict[str, Any]] = []
    if not args.val_only:
        test_pred = predict_split(model, bundle.test, image_root, config, device_name=args.device)
        test_report, test_miscls = _evaluate_one_split(
            "test",
            bundle.test,
            test_pred,
            temperature=temperature,
            confidence_threshold=selected_threshold,
            calibration_bins=config.calibration_bins,
            top_k_errors=args.top_k_errors,
        )

    eval_payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "model_version": config.model_version,
        "dataset_version": config.dataset_version,
        "checkpoint": str(checkpoint_path),
        "status": "completed",
        "validation_calibration_fit": cal_fit,
        "validation_threshold_tuning": thr_fit,
        "validation": val_report,
        "test": test_report,
    }

    artifact_dir.mkdir(parents=True, exist_ok=True)
    eval_path = artifact_dir / "evaluation_metrics.json"
    eval_path.write_text(json.dumps(eval_payload, indent=2) + "\n", encoding="utf-8")
    (artifact_dir / "misclassifications_val.json").write_text(
        json.dumps(val_miscls, indent=2) + "\n", encoding="utf-8"
    )
    if test_report is not None:
        (artifact_dir / "misclassifications_test.json").write_text(
            json.dumps(test_miscls, indent=2) + "\n", encoding="utf-8"
        )

    generated_plots: dict[str, Any] = {}
    if not args.no_plots:
        plots_dir = artifact_dir / "plots"
        history_path = artifact_dir / "training_history.json"
        if history_path.is_file():
            history = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(history, list) and history:
                generated_plots.update(plot_training_curves(history, plots_dir))
        generated_plots["confusion_matrix_val"] = plot_confusion_matrix(
            val_report["classification"]["confusion_matrix"],
            plots_dir / "confusion_matrix_val.png",
            title=f"{config.model_version} — Validation Confusion Matrix",
        )
        generated_plots["reliability_val"] = plot_reliability_diagram(
            val_report["calibration_calibrated"],
            plots_dir / "reliability_val.png",
            title=f"{config.model_version} — Validation Calibration (T={temperature:.2f})",
        )
        if val_miscls:
            generated_plots["misclassifications_val"] = plot_misclassifications_grid(
                val_miscls,
                image_root,
                plots_dir / "misclassifications_val.png",
                title=f"{config.model_version} — Top Validation Misclassifications",
            )
        if test_report is not None:
            generated_plots["confusion_matrix_test"] = plot_confusion_matrix(
                test_report["classification"]["confusion_matrix"],
                plots_dir / "confusion_matrix_test.png",
                title=f"{config.model_version} — Held-Out Test Confusion Matrix",
            )
            generated_plots["reliability_test"] = plot_reliability_diagram(
                test_report["calibration_calibrated"],
                plots_dir / "reliability_test.png",
                title=f"{config.model_version} — Held-Out Test Calibration (T={temperature:.2f})",
            )
            if test_miscls:
                generated_plots["misclassifications_test"] = plot_misclassifications_grid(
                    test_miscls,
                    image_root,
                    plots_dir / "misclassifications_test.png",
                    title=f"{config.model_version} — Top Held-Out Test Misclassifications",
                )

    summary_out = {
        "evaluation_metrics_path": str(eval_path),
        "temperature": temperature,
        "recommended_confidence_threshold": selected_threshold,
        "val_macro_f1": val_report["classification"]["macro_f1"],
        "val_balanced_accuracy": val_report["classification"]["balanced_accuracy"],
        "test_macro_f1": test_report["classification"]["macro_f1"] if test_report else None,
        "test_balanced_accuracy": test_report["classification"]["balanced_accuracy"] if test_report else None,
        "plots": generated_plots,
    }
    print(json.dumps(summary_out, indent=2))
    return 0


def _extract_eval_calibration_and_threshold(
    eval_metrics: dict[str, Any] | None,
    config: ClassificationConfig,
) -> tuple[float, float]:
    temperature = 1.0
    threshold = config.default_confidence_threshold
    if isinstance(eval_metrics, dict):
        cal_fit = eval_metrics.get("validation_calibration_fit") or {}
        if cal_fit.get("temperature") is not None:
            temperature = float(cal_fit["temperature"])
        thr_fit = eval_metrics.get("validation_threshold_tuning") or {}
        if thr_fit.get("recommended_confidence_threshold") is not None:
            threshold = float(thr_fit["recommended_confidence_threshold"])
    return temperature, threshold


def _cmd_export(args: argparse.Namespace) -> int:
    config = load_classification_config(Path(args.config) if args.config else None)
    if args.batch_size is not None:
        config.batch_size = int(args.batch_size)
    if args.num_workers is not None:
        config.num_workers = int(args.num_workers)
    manifests_dir = Path(args.manifests_dir or config.default_manifests_dir)
    image_root = Path(args.image_root or config.default_raw_root)
    artifact_dir = Path(args.artifact_dir or config.default_artifact_dir)
    checkpoint_path = Path(args.checkpoint) if args.checkpoint else (artifact_dir / "best_model.pt")

    bundle = validate_splits_and_images(
        manifests_dir,
        image_root,
        check_files=not args.skip_file_check,
        verify_decode=False,
    )
    model = _load_trained_model(checkpoint_path, config)
    training_summary = _load_json_if_exists(artifact_dir / "training_summary.json")
    evaluation_metrics = _load_json_if_exists(artifact_dir / "evaluation_metrics.json")

    # Verify ONNX parity across the FULL validation split (e.g., all 664 images) unless file checks skipped.
    val_samples = None if args.skip_file_check else bundle.val
    val_image_root = None if args.skip_file_check else image_root

    result = export_artifact_bundle(
        artifact_dir,
        config,
        bundle,
        checkpoint_path=checkpoint_path,
        model=model,
        training_summary=training_summary,
        evaluation_metrics=evaluation_metrics,
        val_samples=val_samples,
        image_root=val_image_root,
        export_onnx=True,
    )
    print(json.dumps(result, indent=2))
    parity = result.get("onnx_parity")
    if isinstance(parity, dict) and not parity.get("passed", False):
        print("ERROR: PyTorch vs ONNX numerical/routing parity check failed!", file=sys.stderr)
        return 1
    return 0


def _cmd_verify_onnx(args: argparse.Namespace) -> int:
    config = load_classification_config(Path(args.config) if args.config else None)
    if args.batch_size is not None:
        config.batch_size = int(args.batch_size)
    if args.num_workers is not None:
        config.num_workers = int(args.num_workers)
    artifact_dir = Path(args.artifact_dir or config.default_artifact_dir)
    checkpoint_path = Path(args.checkpoint) if args.checkpoint else (artifact_dir / "best_model.pt")
    onnx_path = Path(args.onnx_path) if args.onnx_path else (artifact_dir / "model.onnx")

    model = _load_trained_model(checkpoint_path, config)
    eval_metrics = _load_json_if_exists(artifact_dir / "evaluation_metrics.json")
    temperature, confidence_threshold = _extract_eval_calibration_and_threshold(eval_metrics, config)

    val_samples = None
    image_root = None
    if args.manifests_dir and args.image_root:
        bundle = validate_splits_and_images(
            Path(args.manifests_dir),
            Path(args.image_root),
            check_files=True,
            verify_decode=False,
        )
        val_samples = bundle.val
        image_root = Path(args.image_root)

    parity = run_pytorch_onnx_parity_check(
        model,
        onnx_path,
        config,
        val_samples=val_samples,
        image_root=image_root,
        temperature=temperature,
        confidence_threshold=confidence_threshold,
        num_random_samples=args.num_samples,
    )
    print(json.dumps(parity, indent=2))
    return 0 if parity.get("passed") else 1


def _cmd_render_model_card(args: argparse.Namespace) -> int:
    config = load_classification_config(Path(args.config) if args.config else None)
    manifests_dir = Path(args.manifests_dir or config.default_manifests_dir)
    image_root = Path(args.image_root or config.default_raw_root)
    artifact_dir = Path(args.artifact_dir or config.default_artifact_dir)

    bundle = validate_splits_and_images(
        manifests_dir,
        image_root,
        check_files=not args.skip_file_check,
        verify_decode=False,
    )
    training_summary = _load_json_if_exists(artifact_dir / "training_summary.json")
    evaluation_metrics = _load_json_if_exists(artifact_dir / "evaluation_metrics.json")

    result = export_artifact_bundle(
        artifact_dir,
        config,
        bundle,
        training_summary=training_summary,
        evaluation_metrics=evaluation_metrics,
        export_onnx=False,
    )
    print(json.dumps(result, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m classification",
        description="CivicSignal Issue #20 EfficientNet-B0 image classification pipeline.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate-manifests", help="Validate existing v2_1_clean split manifests read-only.")
    p_val.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    p_val.add_argument("--manifests-dir", default=None)
    p_val.add_argument("--image-root", default=None)
    p_val.add_argument("--skip-file-check", action="store_true")
    p_val.add_argument("--verify-decode", action="store_true")
    p_val.add_argument("--output-json", default=None)
    p_val.set_defaults(func=_cmd_validate_manifests)

    p_stage = sub.add_parser("stage-data", help="Copy only selected manifest images to fast local scratch storage.")
    p_stage.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    p_stage.add_argument("--manifests-dir", default=None)
    p_stage.add_argument("--raw-root", default=None)
    p_stage.add_argument("--scratch-root", required=True)
    p_stage.set_defaults(func=_cmd_stage_data)

    p_train = sub.add_parser("train", help="Run two-stage EfficientNet-B0 transfer learning.")
    p_train.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    p_train.add_argument("--manifests-dir", default=None)
    p_train.add_argument("--image-root", default=None)
    p_train.add_argument("--artifact-dir", default=None)
    p_train.add_argument("--stage1-epochs", type=int, default=None)
    p_train.add_argument("--stage2-epochs", type=int, default=None)
    p_train.add_argument("--batch-size", type=int, default=None)
    p_train.add_argument("--num-workers", type=int, default=None)
    p_train.add_argument("--device", default=None)
    p_train.add_argument("--no-resume", action="store_true")
    p_train.add_argument("--no-pretrained", action="store_true")
    p_train.add_argument("--verify-decode", action="store_true")
    p_train.set_defaults(func=_cmd_train)

    p_eval = sub.add_parser("evaluate", help="Tune calibration/threshold on val, then evaluate held-out test once.")
    p_eval.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    p_eval.add_argument("--manifests-dir", default=None)
    p_eval.add_argument("--image-root", default=None)
    p_eval.add_argument("--artifact-dir", default=None)
    p_eval.add_argument("--checkpoint", default=None)
    p_eval.add_argument("--batch-size", type=int, default=None)
    p_eval.add_argument("--num-workers", type=int, default=None)
    p_eval.add_argument("--device", default=None)
    p_eval.add_argument("--top-k-errors", type=int, default=50)
    p_eval.add_argument("--no-temperature-scaling", action="store_true")
    p_eval.add_argument("--val-only", action="store_true")
    p_eval.add_argument("--no-plots", action="store_true")
    p_eval.set_defaults(func=_cmd_evaluate)

    p_exp = sub.add_parser("export", help="Export ONNX model, verify full-validation PyTorch/ONNX parity (ORT_ENABLE_EXTENDED), and write all 8 artifacts.")
    p_exp.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    p_exp.add_argument("--manifests-dir", default=None)
    p_exp.add_argument("--image-root", default=None)
    p_exp.add_argument("--artifact-dir", default=None)
    p_exp.add_argument("--checkpoint", default=None)
    p_exp.add_argument("--batch-size", type=int, default=None)
    p_exp.add_argument("--num-workers", type=int, default=None)
    p_exp.add_argument("--skip-file-check", action="store_true")
    p_exp.set_defaults(func=_cmd_export)

    p_ver = sub.add_parser("verify-onnx", help="Verify numerical & routing parity between best_model.pt and model.onnx.")
    p_ver.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    p_ver.add_argument("--manifests-dir", default=None)
    p_ver.add_argument("--image-root", default=None)
    p_ver.add_argument("--artifact-dir", default=None)
    p_ver.add_argument("--checkpoint", default=None)
    p_ver.add_argument("--onnx-path", default=None)
    p_ver.add_argument("--batch-size", type=int, default=None)
    p_ver.add_argument("--num-workers", type=int, default=None)
    p_ver.add_argument("--num-samples", type=int, default=8)
    p_ver.set_defaults(func=_cmd_verify_onnx)

    p_card = sub.add_parser("render-model-card", help="Render metadata JSON artifacts and MODEL_CARD.md without PyTorch.")
    p_card.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    p_card.add_argument("--manifests-dir", default=None)
    p_card.add_argument("--image-root", default=None)
    p_card.add_argument("--artifact-dir", default=None)
    p_card.add_argument("--skip-file-check", action="store_true")
    p_card.set_defaults(func=_cmd_render_model_card)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))

"""Model artifact export, ONNX conversion, numerical parity verification, and Model Card rendering.

Pure-Python helpers (class mapping, parity math, metadata, checksums, and Model Card rendering)
have zero external ML dependencies so they run cleanly in minimal CI environments.
PyTorch / ONNX / ONNX Runtime imports are lazy inside GPU/Colab export functions.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import inspect
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Sequence

from . import (
    CANONICAL_CLASS_ORDER,
    CLASS_TO_IDX,
    IDX_TO_CLASS,
    MODEL_ONLY_CATEGORIES,
    REPORT_CATEGORIES,
)
from .config import ClassificationConfig
from .dataset import SplitBundle
from .metrics import apply_temperature_to_logits
from .transforms import build_preprocessing_metadata


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def _detect_git_commit() -> str | None:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        ).strip()
        return out or None
    except Exception:  # noqa: BLE001
        return None


def build_class_mapping_artifact(config: ClassificationConfig) -> dict[str, Any]:
    """Build deterministic class-to-index and CivicSignal routing metadata."""
    classes_info = []
    for idx, code in enumerate(config.classes):
        is_report = code in REPORT_CATEGORIES
        classes_info.append(
            {
                "index": idx,
                "code": code,
                "is_report_category": is_report,
                "auto_reject_report": False,
                "routing_policy": (
                    "map_to_report_category_if_confident_else_manual_review"
                    if is_report
                    else "model_only_always_route_to_staff_manual_review"
                ),
            }
        )

    return {
        "schema_version": "1.0.0",
        "model_version": config.model_version,
        "canonical_order": list(CANONICAL_CLASS_ORDER),
        "class_to_idx": dict(CLASS_TO_IDX),
        "idx_to_class": {str(k): v for k, v in IDX_TO_CLASS.items()},
        "report_categories": sorted(REPORT_CATEGORIES),
        "model_only_categories": sorted(MODEL_ONLY_CATEGORIES),
        "auto_reject_on_other_or_low_confidence": False,
        "classes": classes_info,
    }


def verify_logit_parity(
    pytorch_logits: Sequence[Sequence[float]],
    onnx_logits: Sequence[Sequence[float]],
    *,
    max_abs_diff_tol: float = 1e-3,
    prob_abs_diff_tol: float = 1e-3,
    temperature: float = 1.0,
) -> dict[str, Any]:
    """Pure-Python numerical parity check between PyTorch and ONNX model outputs."""
    if not pytorch_logits or len(pytorch_logits) != len(onnx_logits):
        raise ValueError(
            f"Logit batch length mismatch: pytorch={len(pytorch_logits)}, onnx={len(onnx_logits)}"
        )

    n = len(pytorch_logits)
    num_classes = len(pytorch_logits[0])
    max_logit_diff = 0.0
    sum_logit_diff = 0.0
    total_elements = 0

    for pt_row, ox_row in zip(pytorch_logits, onnx_logits):
        if len(pt_row) != num_classes or len(ox_row) != num_classes:
            raise ValueError("Inconsistent class dimension across logit rows")
        for a, b in zip(pt_row, ox_row):
            diff = abs(float(a) - float(b))
            max_logit_diff = max(max_logit_diff, diff)
            sum_logit_diff += diff
            total_elements += 1

    pt_probs = apply_temperature_to_logits(pytorch_logits, temperature)
    ox_probs = apply_temperature_to_logits(onnx_logits, temperature)

    max_prob_diff = 0.0
    argmax_matches = 0
    for pt_p, ox_p in zip(pt_probs, ox_probs):
        for a, b in zip(pt_p, ox_p):
            max_prob_diff = max(max_prob_diff, abs(a - b))
        pt_top = max(range(num_classes), key=lambda i: pt_p[i])
        ox_top = max(range(num_classes), key=lambda i: ox_p[i])
        if pt_top == ox_top:
            argmax_matches += 1

    argmax_rate = argmax_matches / n
    passed = (
        max_logit_diff <= max_abs_diff_tol
        and max_prob_diff <= prob_abs_diff_tol
        and argmax_matches == n
    )
    return {
        "passed": passed,
        "sample_count": n,
        "num_classes": num_classes,
        "temperature": round(float(temperature), 6),
        "max_logit_abs_diff": round(max_logit_diff, 8),
        "mean_logit_abs_diff": round(sum_logit_diff / max(1, total_elements), 8),
        "max_prob_abs_diff": round(max_prob_diff, 8),
        "argmax_agreement_rate": round(argmax_rate, 6),
        "tolerances": {
            "max_abs_diff_tol": max_abs_diff_tol,
            "prob_abs_diff_tol": prob_abs_diff_tol,
        },
    }


def export_onnx_model(
    model: Any,
    onnx_path: Path,
    config: ClassificationConfig,
) -> dict[str, Any]:
    """Export trained EfficientNet-B0 PyTorch model to ONNX with dynamic batch axis."""
    try:
        import torch  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch is required to export ONNX models. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    onnx_path.parent.mkdir(parents=True, exist_ok=True)
    model_cpu = model.to("cpu")
    model_cpu.eval()

    torch.manual_seed(config.seed)
    dummy_input = torch.randn(2, 3, config.image_size, config.image_size, dtype=torch.float32)

    export_kwargs: dict[str, Any] = {
        "input_names": ["pixel_values"],
        "output_names": ["logits"],
        "dynamic_axes": {
            "pixel_values": {0: "batch_size"},
            "logits": {0: "batch_size"},
        },
        "opset_version": config.onnx_opset,
        "do_constant_folding": True,
    }
    # Force stable TorchScript ONNX exporter on PyTorch >= 2.5 where dynamo=True became default.
    sig = inspect.signature(torch.onnx.export)
    if "dynamo" in sig.parameters:
        export_kwargs["dynamo"] = False

    with torch.no_grad():
        torch.onnx.export(model_cpu, dummy_input, str(onnx_path), **export_kwargs)

    onnx_checker_passed: bool | None = None
    try:
        import onnx  # type: ignore[import-not-found]

        proto = onnx.load(str(onnx_path))
        onnx.checker.check_model(proto)
        onnx_checker_passed = True
    except ImportError:
        onnx_checker_passed = None

    return {
        "onnx_path": str(onnx_path),
        "opset_version": config.onnx_opset,
        "input_name": "pixel_values",
        "output_name": "logits",
        "dynamic_batch_axis": True,
        "file_size_bytes": onnx_path.stat().st_size,
        "sha256": _sha256_file(onnx_path),
        "onnx_checker_passed": onnx_checker_passed,
    }


def run_pytorch_onnx_parity_check(
    model: Any,
    onnx_path: Path,
    config: ClassificationConfig,
    *,
    sample_tensors: Any | None = None,
    temperature: float = 1.0,
    num_random_samples: int = 8,
) -> dict[str, Any]:
    """Verify numerical agreement between CPU PyTorch inference and ONNX Runtime."""
    try:
        import numpy as np  # type: ignore[import-not-found]
        import onnxruntime as ort  # type: ignore[import-not-found]
        import torch  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "torch, numpy, and onnxruntime are required to verify PyTorch/ONNX parity. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    model_cpu = model.to("cpu")
    model_cpu.eval()

    if sample_tensors is not None:
        inputs_pt = sample_tensors.to("cpu", dtype=torch.float32)
        input_source = "real_validation_images"
    else:
        torch.manual_seed(config.seed)
        inputs_pt = torch.randn(
            num_random_samples, 3, config.image_size, config.image_size, dtype=torch.float32
        )
        input_source = "deterministic_synthetic_batch"

    with torch.no_grad():
        pt_logits = model_cpu(inputs_pt).float().cpu().numpy().tolist()

    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    ox_outputs = session.run(None, {input_name: inputs_pt.numpy().astype(np.float32)})
    ox_logits = ox_outputs[0].tolist()

    report = verify_logit_parity(
        pt_logits,
        ox_logits,
        max_abs_diff_tol=config.onnx_max_abs_diff_tol,
        prob_abs_diff_tol=config.onnx_prob_abs_diff_tol,
        temperature=temperature,
    )
    report["input_source"] = input_source
    report["onnxruntime_version"] = getattr(ort, "__version__", "unknown")
    report["execution_provider"] = "CPUExecutionProvider"
    return report


def build_model_metadata_artifact(
    config: ClassificationConfig,
    bundle: SplitBundle,
    *,
    training_summary: dict[str, Any] | None = None,
    evaluation_metrics: dict[str, Any] | None = None,
    onnx_export_info: dict[str, Any] | None = None,
    onnx_parity: dict[str, Any] | None = None,
    git_commit: str | None = None,
) -> dict[str, Any]:
    """Assemble versioned model_metadata.json aligned with CivicSignal API contracts."""
    temperature = 1.0
    recommended_threshold = config.default_confidence_threshold
    if isinstance(evaluation_metrics, dict):
        cal_fit = evaluation_metrics.get("validation_calibration_fit") or {}
        if "temperature" in cal_fit:
            temperature = float(cal_fit["temperature"])
        thr_fit = evaluation_metrics.get("validation_threshold_tuning") or {}
        if "recommended_confidence_threshold" in thr_fit:
            recommended_threshold = float(thr_fit["recommended_confidence_threshold"])

    return {
        "schema_version": "1.0.0",
        "model_version": config.model_version,
        "task": "urban_incident_image_classification",
        "architecture": config.architecture,
        "pretrained_weights": config.pretrained_weights,
        "dataset_version": config.dataset_version,
        "seed": config.seed,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "git_commit": git_commit if git_commit is not None else _detect_git_commit(),
        "inference_contract": {
            "event_schema_reference": "docs/API-CONTRACTS.md (AIAnalysisCompleted)",
            "output_fields": {
                "predictedCategory": {"code": "string", "confidence": "float [0, 1]"},
                "modelVersion": config.model_version,
            },
            "canonical_classes": list(config.classes),
            "report_categories": sorted(REPORT_CATEGORIES),
            "model_only_categories": sorted(MODEL_ONLY_CATEGORIES),
            "temperature_scaling": round(temperature, 6),
            "recommended_confidence_threshold": round(recommended_threshold, 4),
            "uncertain_or_other_action": "route_to_staff_manual_validation",
            "auto_reject_citizen_report": False,
            "severity_included": False,
        },
        "training_hyperparameters": {
            "image_size": config.image_size,
            "preserve_aspect_ratio": config.preserve_aspect_ratio,
            "batch_size": config.batch_size,
            "dropout": config.dropout,
            "weight_decay": config.weight_decay,
            "label_smoothing": config.label_smoothing,
            "class_weight_power": config.class_weight_power,
            "max_class_weight": config.max_class_weight,
            "use_amp": config.use_amp,
            "stage1_epochs": config.stage1_epochs,
            "stage1_lr": config.stage1_lr,
            "stage2_epochs": config.stage2_epochs,
            "stage2_backbone_lr": config.stage2_backbone_lr,
            "stage2_head_lr": config.stage2_head_lr,
            "stage2_unfreeze_all": config.stage2_unfreeze_all,
            "early_stopping_metric": "val_macro_f1",
            "early_stopping_patience": config.early_stopping_patience,
        },
        "dataset_summary": bundle.summary,
        "dataset_provenance_notes": config.dataset_provenance_notes,
        "dataset_limitations": config.dataset_limitations,
        "source_licenses": config.source_licenses,
        "training_summary": training_summary,
        "onnx_export": onnx_export_info,
        "onnx_parity": onnx_parity,
    }


def _format_metrics_table(split_metrics: dict[str, Any]) -> list[str]:
    lines = [
        f"- **Support:** {split_metrics.get('support')}",
        f"- **Accuracy:** {split_metrics.get('accuracy'):.4f}",
        f"- **Balanced accuracy:** {split_metrics.get('balanced_accuracy'):.4f}",
        f"- **Macro precision / recall / F1:** {split_metrics.get('macro_precision'):.4f} / {split_metrics.get('macro_recall'):.4f} / {split_metrics.get('macro_f1'):.4f}",
        f"- **Weighted precision / recall / F1:** {split_metrics.get('weighted_precision'):.4f} / {split_metrics.get('weighted_recall'):.4f} / {split_metrics.get('weighted_f1'):.4f}",
        "",
        "| Category | Support | Precision | Recall | F1 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    per_class = split_metrics.get("per_class", {})
    for cat in CANONICAL_CLASS_ORDER:
        row = per_class.get(cat, {})
        lines.append(
            f"| `{cat}` | {row.get('support', 0)} | {row.get('precision', 0.0):.4f} | "
            f"{row.get('recall', 0.0):.4f} | {row.get('f1', 0.0):.4f} |"
        )
    return lines


def render_model_card_md(
    config: ClassificationConfig,
    bundle_summary: dict[str, Any],
    *,
    evaluation_metrics: dict[str, Any] | None = None,
    onnx_parity: dict[str, Any] | None = None,
    manifest_checksums: dict[str, str] | None = None,
    training_summary: dict[str, Any] | None = None,
) -> str:
    """Render an honest, reproducible MODEL_CARD.md without ever inventing metrics."""
    lines: list[str] = [
        f"# CivicSignal Model Card — `{config.model_version}`",
        "",
        "## 1. Model Overview",
        "",
        f"- **Task:** Urban incident image classification (4 classes: `{', '.join(config.classes)}`)",
        f"- **Architecture:** `torchvision.models.{config.architecture}` (pretrained `{config.pretrained_weights}`)",
        f"- **Input resolution:** `{config.image_size}x{config.image_size}` RGB, aspect-ratio-preserving letterbox (`fill={list(config.pad_fill_rgb)}`), ImageNet normalization",
        f"- **Dataset version:** `{config.dataset_version}` (fixed `seed={config.seed}`, splits consumed read-only)",
        "- **Scope:** Classification baseline only (Issue #20). Severity estimation is deferred to Issue #21 and no unverified severity annotations are used.",
        "",
        "## 2. Intended Use & CivicSignal Contract Policy",
        "",
        "- Produces `predictedCategory: { code, confidence }` and `modelVersion` aligned with `docs/API-CONTRACTS.md` (`AIAnalysisCompleted`).",
        "- `OTHER` is a **model-only** category (`is_report_category = false`), never a `Report` category in `report-service`.",
        "- Low-confidence predictions or `OTHER` predictions route to municipal staff manual validation (`AWAITING_VALIDATION`).",
        "- **Non-rejection invariant:** Uncertain or `OTHER` predictions **never** automatically reject a citizen report.",
        "",
        "## 3. Dataset Composition, Provenance & Licenses",
        "",
        f"Total selected images: **{bundle_summary.get('total_images', 0)}**",
        "",
        "| Category | Train | Validation | Test |",
        "| --- | ---: | ---: | ---: |",
    ]
    split_by_cat = bundle_summary.get("split_by_category", {})
    for cat in CANONICAL_CLASS_ORDER:
        tr = split_by_cat.get("train", {}).get(cat, 0)
        va = split_by_cat.get("val", {}).get(cat, 0)
        te = split_by_cat.get("test", {}).get(cat, 0)
        lines.append(f"| `{cat}` | {tr} | {va} | {te} |")

    if config.dataset_provenance_notes:
        lines.extend(["", "### Provenance Notes", ""])
        for note in config.dataset_provenance_notes:
            lines.append(f"- {note}")

    if config.source_licenses:
        lines.extend(
            [
                "",
                "### Source Licenses & Attribution",
                "",
                "| Source ID | Upstream | License Status | Attribution |",
                "| --- | --- | --- | --- |",
            ]
        )
        for src in config.source_licenses:
            lines.append(
                f"| `{src.get('source_id', '')}` | {src.get('upstream', '')} | "
                f"{src.get('license', '')} | {src.get('attribution', '')} |"
            )

    lines.extend(["", "## 4. Known Limitations & Bias Warnings", ""])
    if config.dataset_limitations:
        for lim in config.dataset_limitations:
            lines.append(f"- {lim}")
    else:
        lines.append("- Monitor per-source and minority-class recall before production rollout.")

    lines.extend(
        [
            "",
            "## 5. Training Configuration",
            "",
            f"- **Two-stage transfer learning:** Stage 1 frozen backbone (`{config.stage1_epochs}` epochs, `lr={config.stage1_lr}`), Stage 2 fine-tuning (`{config.stage2_epochs}` epochs, `backbone_lr={config.stage2_backbone_lr}`, `head_lr={config.stage2_head_lr}`).",
            f"- **Optimizer / Scheduler:** `AdamW` (`weight_decay={config.weight_decay}`) + `CosineAnnealingLR`.",
            f"- **Loss:** Class-weighted `CrossEntropyLoss` computed **exclusively from training split counts** (`power={config.class_weight_power}`, `max_weight={config.max_class_weight}`).",
            f"- **Model selection & early stopping:** Validation macro F1 (`patience={config.early_stopping_patience}`). Validation and test splits are never augmented or oversampled.",
        ]
    )
    if training_summary:
        lines.append(
            f"- **Training run result:** completed `{training_summary.get('epochs_completed')}` epochs on `{training_summary.get('device')}` "
            f"(best validation macro F1 = `{training_summary.get('best_val_macro_f1')}` at epoch `{training_summary.get('best_epoch')}`)."
        )

    lines.extend(["", "## 6. Evaluation Results", ""])
    if evaluation_metrics and evaluation_metrics.get("status") == "completed":
        val_m = evaluation_metrics.get("validation", {}).get("classification", {})
        test_m = evaluation_metrics.get("test", {}).get("classification", {})
        val_cal = evaluation_metrics.get("validation", {}).get("calibration_calibrated", {})
        test_cal = evaluation_metrics.get("test", {}).get("calibration_calibrated", {})
        cal_fit = evaluation_metrics.get("validation_calibration_fit", {})
        thr_fit = evaluation_metrics.get("validation_threshold_tuning", {})

        lines.append("### Validation Split (used for model selection, temperature scaling & threshold tuning)")
        lines.append("")
        lines.extend(_format_metrics_table(val_m))
        if val_cal:
            lines.append("")
            lines.append(
                f"- **Validation calibration (T={cal_fit.get('temperature', 1.0)}):** "
                f"ECE={val_cal.get('ece'):.4f}, MCE={val_cal.get('mce'):.4f}, "
                f"Brier={val_cal.get('brier_score'):.4f}, NLL={val_cal.get('nll'):.4f}"
            )
        if thr_fit:
            lines.append(
                f"- **Validation-selected confidence threshold:** `{thr_fit.get('recommended_confidence_threshold')}` "
                f"(selective accuracy={thr_fit.get('selected_operating_point', {}).get('selective_accuracy')}, "
                f"coverage={thr_fit.get('selected_operating_point', {}).get('coverage')})"
            )

        lines.extend(["", "### Held-Out Test Split (evaluated once after locking parameters)", ""])
        lines.extend(_format_metrics_table(test_m))
        if test_cal:
            lines.append("")
            lines.append(
                f"- **Test calibration (using validation T={cal_fit.get('temperature', 1.0)}):** "
                f"ECE={test_cal.get('ece'):.4f}, MCE={test_cal.get('mce'):.4f}, "
                f"Brier={test_cal.get('brier_score'):.4f}, NLL={test_cal.get('nll'):.4f}"
            )

        test_sources = evaluation_metrics.get("test", {}).get("by_source", {})
        if test_sources:
            lines.extend(
                [
                    "",
                    "### Held-Out Test Source-Specific Breakdown",
                    "",
                    "| Source ID | Support | Accuracy | Balanced Acc | Present-Classes Macro F1 |",
                    "| --- | ---: | ---: | ---: | ---: |",
                ]
            )
            for sid, sm in test_sources.items():
                lines.append(
                    f"| `{sid}` | {sm.get('support', 0)} | {sm.get('accuracy', 0.0):.4f} | "
                    f"{sm.get('balanced_accuracy', 0.0):.4f} | {sm.get('present_classes_macro_f1', 0.0):.4f} |"
                )
    else:
        lines.append(
            "_Pending actual GPU training and evaluation in Google Colab. No training or evaluation metrics have been fabricated._"
        )

    lines.extend(["", "## 7. ONNX Export & Numerical Parity", ""])
    if onnx_parity:
        lines.append(f"- **Parity passed:** `{onnx_parity.get('passed')}`")
        lines.append(f"- **Sample count / source:** `{onnx_parity.get('sample_count')}` (`{onnx_parity.get('input_source', 'provided')}`)")
        lines.append(f"- **Max abs logit diff:** `{onnx_parity.get('max_logit_abs_diff')}` (tol `{onnx_parity.get('tolerances', {}).get('max_abs_diff_tol')}`)")
        lines.append(f"- **Max abs probability diff:** `{onnx_parity.get('max_prob_abs_diff')}` (tol `{onnx_parity.get('tolerances', {}).get('prob_abs_diff_tol')}`)")
        lines.append(f"- **Argmax agreement rate:** `{onnx_parity.get('argmax_agreement_rate')}`")
    else:
        lines.append("_Pending ONNX export and PyTorch vs ONNX Runtime verification in Google Colab._")

    if manifest_checksums:
        lines.extend(["", "## 8. Dataset Manifest SHA-256 Checksums", ""])
        for fname in sorted(manifest_checksums.keys()):
            lines.append(f"- `{fname}`: `{manifest_checksums[fname]}`")

    lines.append("")
    return "\n".join(lines)


def write_artifact_checksums(artifact_dir: Path, filenames: Sequence[str]) -> Path:
    """Write deterministic SHA-256 manifest for all present exported artifacts."""
    out_path = artifact_dir / "artifact_checksums.sha256"
    lines: list[str] = []
    for name in sorted(set(filenames)):
        target = artifact_dir / name
        if target.is_file():
            lines.append(f"{_sha256_file(target)}  {name}")
    out_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return out_path


def export_artifact_bundle(
    artifact_dir: Path,
    config: ClassificationConfig,
    bundle: SplitBundle,
    *,
    checkpoint_path: Path | None = None,
    model: Any | None = None,
    training_summary: dict[str, Any] | None = None,
    evaluation_metrics: dict[str, Any] | None = None,
    sample_tensors: Any | None = None,
    export_onnx: bool = True,
    git_commit: str | None = None,
) -> dict[str, Any]:
    """Write the complete versioned CivicSignal classification artifact bundle."""
    artifact_dir.mkdir(parents=True, exist_ok=True)
    written_files: list[str] = []

    # 1. PyTorch checkpoint
    best_pt_target = artifact_dir / "best_model.pt"
    if checkpoint_path is not None and checkpoint_path.is_file():
        if checkpoint_path.resolve() != best_pt_target.resolve():
            shutil.copy2(checkpoint_path, best_pt_target)
        written_files.append("best_model.pt")
    elif best_pt_target.is_file():
        written_files.append("best_model.pt")

    # 2. ONNX export + PyTorch vs ONNX numerical parity check
    onnx_export_info: dict[str, Any] | None = None
    onnx_parity: dict[str, Any] | None = None
    if export_onnx and model is not None:
        onnx_path = artifact_dir / "model.onnx"
        onnx_export_info = export_onnx_model(model, onnx_path, config)
        temperature = 1.0
        if isinstance(evaluation_metrics, dict):
            temperature = float(
                (evaluation_metrics.get("validation_calibration_fit") or {}).get("temperature", 1.0)
            )
        onnx_parity = run_pytorch_onnx_parity_check(
            model,
            onnx_path,
            config,
            sample_tensors=sample_tensors,
            temperature=temperature,
        )
        written_files.append("model.onnx")

    # 3. Class mapping JSON
    class_map_path = artifact_dir / "class_mapping.json"
    class_map_path.write_text(
        json.dumps(build_class_mapping_artifact(config), indent=2) + "\n",
        encoding="utf-8",
    )
    written_files.append("class_mapping.json")

    # 4. Preprocessing metadata JSON
    preproc_path = artifact_dir / "preprocessing.json"
    preproc_path.write_text(
        json.dumps(build_preprocessing_metadata(config), indent=2) + "\n",
        encoding="utf-8",
    )
    written_files.append("preprocessing.json")

    # 5. Dataset manifest checksums JSON
    checksums_payload = {
        "schema_version": "1.0.0",
        "dataset_version": config.dataset_version,
        "seed": config.seed,
        "manifest_sha256": dict(sorted(bundle.manifest_checksums.items())),
        "dataset_summary": bundle.summary,
    }
    manifest_cs_path = artifact_dir / "dataset_manifest_checksums.json"
    manifest_cs_path.write_text(
        json.dumps(checksums_payload, indent=2) + "\n",
        encoding="utf-8",
    )
    written_files.append("dataset_manifest_checksums.json")

    # 6. Evaluation metrics JSON (never fabricate numbers)
    eval_payload = (
        evaluation_metrics
        if evaluation_metrics is not None
        else {
            "schema_version": "1.0.0",
            "model_version": config.model_version,
            "status": "pending_colab_execution",
            "note": "No metrics invented. Run `python -m classification evaluate` after training.",
        }
    )
    eval_path = artifact_dir / "evaluation_metrics.json"
    eval_path.write_text(json.dumps(eval_payload, indent=2) + "\n", encoding="utf-8")
    written_files.append("evaluation_metrics.json")

    # 7. Model version metadata JSON
    metadata = build_model_metadata_artifact(
        config,
        bundle,
        training_summary=training_summary,
        evaluation_metrics=evaluation_metrics,
        onnx_export_info=onnx_export_info,
        onnx_parity=onnx_parity,
        git_commit=git_commit,
    )
    meta_path = artifact_dir / "model_metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    written_files.append("model_metadata.json")

    # 8. Model card Markdown
    card_md = render_model_card_md(
        config,
        bundle.summary,
        evaluation_metrics=evaluation_metrics,
        onnx_parity=onnx_parity,
        manifest_checksums=bundle.manifest_checksums,
        training_summary=training_summary,
    )
    card_path = artifact_dir / "MODEL_CARD.md"
    card_path.write_text(card_md, encoding="utf-8")
    written_files.append("MODEL_CARD.md")

    # 9. Checksums manifest for the exported bundle
    cs_file = write_artifact_checksums(artifact_dir, written_files)

    return {
        "artifact_dir": str(artifact_dir),
        "written_files": written_files,
        "checksums_file": str(cs_file),
        "onnx_export": onnx_export_info,
        "onnx_parity": onnx_parity,
    }

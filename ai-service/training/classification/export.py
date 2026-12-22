"""Model artifact export, ONNX conversion, numerical parity verification, and Model Card rendering.

Pure-Python helpers (class mapping, parity math, metadata, checksums, and Model Card rendering)
have zero external ML dependencies so they run cleanly in minimal CI environments.
PyTorch / ONNX / ONNX Runtime imports are lazy inside GPU/Colab export functions.

ONNX Runtime parity & runtime contract:
- Explicitly configures ``CPUExecutionProvider`` and ``ORT_ENABLE_EXTENDED``.
- Preserves both numerical tolerances of ``0.001`` (logits and calibrated probabilities).
- Enforces finite-value checks and 100% agreement on argmax, ``OTHER`` routing, and
  validation-selected confidence-threshold manual-review routing across the full validation split.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import inspect
import json
import math
import platform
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
from .config import ClassificationConfig, SAFE_ORT_OPTIMIZATION_LEVELS
from .dataset import ManifestSample, SplitBundle, build_torch_dataset
from .metrics import apply_temperature_to_logits, format_prediction_for_contract
from .transforms import build_eval_transform, build_preprocessing_metadata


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


def resolve_ort_graph_optimization_level(ort_module: Any, level_name: str) -> Any:
    """Map validated ONNX Runtime graph optimization level name to enum value."""
    if level_name not in SAFE_ORT_OPTIMIZATION_LEVELS:
        raise ValueError(
            f"Unsupported or unsafe ONNX Runtime graph optimization level: {level_name!r}. "
            f"Allowed: {SAFE_ORT_OPTIMIZATION_LEVELS}"
        )
    return getattr(ort_module.GraphOptimizationLevel, level_name)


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
    confidence_threshold: float | None = None,
    classes: tuple[str, ...] = CANONICAL_CLASS_ORDER,
    model_version: str = "efficientnet_b0_cls_v1",
) -> dict[str, Any]:
    """Pure-Python numerical, finite-value, and routing parity verifier between PyTorch and ONNX."""
    if not pytorch_logits or len(pytorch_logits) != len(onnx_logits):
        raise ValueError(
            f"Logit batch length mismatch: pytorch={len(pytorch_logits)}, onnx={len(onnx_logits)}"
        )

    n = len(pytorch_logits)
    num_classes = len(pytorch_logits[0])
    if num_classes != len(classes):
        raise ValueError(f"Expected {len(classes)} class logits per row, got {num_classes}")

    non_finite_pt = 0
    non_finite_ox = 0
    max_logit_diff = 0.0
    sum_logit_diff = 0.0
    total_elements = 0

    for pt_row, ox_row in zip(pytorch_logits, onnx_logits):
        if len(pt_row) != num_classes or len(ox_row) != num_classes:
            raise ValueError("Inconsistent class dimension across logit rows")
        for a, b in zip(pt_row, ox_row):
            fa = float(a)
            fb = float(b)
            pt_ok = math.isfinite(fa)
            ox_ok = math.isfinite(fb)
            if not pt_ok:
                non_finite_pt += 1
            if not ox_ok:
                non_finite_ox += 1
            if pt_ok and ox_ok:
                diff = abs(fa - fb)
                max_logit_diff = max(max_logit_diff, diff)
                sum_logit_diff += diff
                total_elements += 1

    all_finite = (non_finite_pt == 0) and (non_finite_ox == 0)
    effective_threshold = 0.60 if confidence_threshold is None else float(confidence_threshold)

    if not all_finite:
        return {
            "passed": False,
            "all_finite": False,
            "non_finite_pytorch_count": non_finite_pt,
            "non_finite_onnx_count": non_finite_ox,
            "sample_count": n,
            "num_classes": num_classes,
            "temperature": round(float(temperature), 6),
            "confidence_threshold": round(effective_threshold, 4),
            "max_logit_abs_diff": None,
            "mean_logit_abs_diff": None,
            "max_prob_abs_diff": None,
            "argmax_agreement_rate": 0.0,
            "manual_review_routing_agreement_rate": 0.0,
            "other_class_agreement_rate": 0.0,
            "threshold_pass_agreement_rate": 0.0,
            "routing_mismatch_count": n,
            "tolerances": {
                "max_abs_diff_tol": max_abs_diff_tol,
                "prob_abs_diff_tol": prob_abs_diff_tol,
            },
        }

    pt_probs = apply_temperature_to_logits(pytorch_logits, temperature)
    ox_probs = apply_temperature_to_logits(onnx_logits, temperature)

    max_prob_diff = 0.0
    argmax_matches = 0
    routing_matches = 0
    other_matches = 0
    threshold_matches = 0

    for pt_p, ox_p in zip(pt_probs, ox_probs):
        if not all(math.isfinite(x) for x in pt_p) or not all(math.isfinite(x) for x in ox_p):
            all_finite = False
            continue
        for a, b in zip(pt_p, ox_p):
            max_prob_diff = max(max_prob_diff, abs(a - b))

        pt_top = max(range(num_classes), key=lambda i: pt_p[i])
        ox_top = max(range(num_classes), key=lambda i: ox_p[i])
        if pt_top == ox_top:
            argmax_matches += 1

        pt_contract = format_prediction_for_contract(
            pt_p,
            model_version=model_version,
            confidence_threshold=effective_threshold,
            classes=classes,
        )
        ox_contract = format_prediction_for_contract(
            ox_p,
            model_version=model_version,
            confidence_threshold=effective_threshold,
            classes=classes,
        )
        if pt_contract["requiresManualReview"] == ox_contract["requiresManualReview"]:
            routing_matches += 1
        if (pt_contract["predictedCategory"]["code"] == "OTHER") == (
            ox_contract["predictedCategory"]["code"] == "OTHER"
        ):
            other_matches += 1
        if (pt_contract["predictedCategory"]["confidence"] >= effective_threshold) == (
            ox_contract["predictedCategory"]["confidence"] >= effective_threshold
        ):
            threshold_matches += 1

    argmax_rate = argmax_matches / n
    routing_rate = routing_matches / n
    other_rate = other_matches / n
    threshold_rate = threshold_matches / n
    routing_mismatches = n - routing_matches

    passed = (
        all_finite
        and max_logit_diff <= max_abs_diff_tol
        and max_prob_diff <= prob_abs_diff_tol
        and argmax_matches == n
        and routing_mismatches == 0
        and other_matches == n
    )
    return {
        "passed": passed,
        "all_finite": all_finite,
        "non_finite_pytorch_count": non_finite_pt,
        "non_finite_onnx_count": non_finite_ox,
        "sample_count": n,
        "num_classes": num_classes,
        "temperature": round(float(temperature), 6),
        "confidence_threshold": round(effective_threshold, 4),
        "max_logit_abs_diff": round(max_logit_diff, 8),
        "mean_logit_abs_diff": round(sum_logit_diff / max(1, total_elements), 8),
        "max_prob_abs_diff": round(max_prob_diff, 8),
        "argmax_agreement_rate": round(argmax_rate, 6),
        "manual_review_routing_agreement_rate": round(routing_rate, 6),
        "other_class_agreement_rate": round(other_rate, 6),
        "threshold_pass_agreement_rate": round(threshold_rate, 6),
        "routing_mismatch_count": int(routing_mismatches),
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
    onnx_version: str | None = None
    try:
        import onnx  # type: ignore[import-not-found]

        onnx_version = getattr(onnx, "__version__", None)
        proto = onnx.load(str(onnx_path))
        onnx.checker.check_model(proto)
        onnx_checker_passed = True
    except ImportError:
        onnx_checker_passed = None

    return {
        "onnx_path": str(onnx_path),
        "opset_version": config.onnx_opset,
        "execution_provider": config.onnx_execution_provider,
        "graph_optimization_level": config.onnx_graph_optimization_level,
        "input_name": "pixel_values",
        "output_name": "logits",
        "dynamic_batch_axis": True,
        "file_size_bytes": onnx_path.stat().st_size,
        "sha256": _sha256_file(onnx_path),
        "onnx_checker_passed": onnx_checker_passed,
        "onnx_version": onnx_version,
    }


def run_pytorch_onnx_parity_check(
    model: Any,
    onnx_path: Path,
    config: ClassificationConfig,
    *,
    sample_tensors: Any | None = None,
    val_samples: Sequence[ManifestSample] | None = None,
    image_root: Path | None = None,
    temperature: float = 1.0,
    confidence_threshold: float | None = None,
    num_random_samples: int = 8,
) -> dict[str, Any]:
    """Verify numerical and routing agreement between CPU PyTorch and ONNX Runtime.

    Explicitly configures ``CPUExecutionProvider`` and ``config.onnx_graph_optimization_level``
    (default ``ORT_ENABLE_EXTENDED``) to match production FastAPI inference.
    When ``val_samples`` and ``image_root`` are provided, streams the entire validation split
    in batches so parity is verified on all validation images (e.g. 664/664).
    """
    try:
        import numpy as np  # type: ignore[import-not-found]
        import onnxruntime as ort  # type: ignore[import-not-found]
        import torch  # type: ignore[import-not-found]
        from torch.utils.data import DataLoader  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "torch, numpy, and onnxruntime are required to verify PyTorch/ONNX parity. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    model_cpu = model.to("cpu")
    model_cpu.eval()

    sess_options = ort.SessionOptions()
    sess_options.graph_optimization_level = resolve_ort_graph_optimization_level(
        ort, config.onnx_graph_optimization_level
    )
    session = ort.InferenceSession(
        str(onnx_path),
        sess_options=sess_options,
        providers=[config.onnx_execution_provider],
    )
    input_name = session.get_inputs()[0].name

    pt_logits: list[list[float]] = []
    ox_logits: list[list[float]] = []

    if val_samples and image_root is not None:
        ds = build_torch_dataset(val_samples, image_root, build_eval_transform(config))
        loader = DataLoader(
            ds,
            batch_size=config.batch_size,
            shuffle=False,
            num_workers=config.num_workers,
            pin_memory=False,
        )
        with torch.no_grad():
            for batch_images, _, _ in loader:
                batch_cpu = batch_images.to("cpu", dtype=torch.float32)
                pt_batch = model_cpu(batch_cpu).float().cpu().numpy().tolist()
                ox_batch = session.run(None, {input_name: batch_cpu.numpy().astype(np.float32)})[0].tolist()
                pt_logits.extend(pt_batch)
                ox_logits.extend(ox_batch)
        input_source = "full_validation_split"
    elif sample_tensors is not None:
        inputs_pt = sample_tensors.to("cpu", dtype=torch.float32)
        with torch.no_grad():
            pt_logits = model_cpu(inputs_pt).float().cpu().numpy().tolist()
        ox_logits = session.run(None, {input_name: inputs_pt.numpy().astype(np.float32)})[0].tolist()
        input_source = "provided_validation_tensors"
    else:
        torch.manual_seed(config.seed)
        inputs_pt = torch.randn(
            num_random_samples, 3, config.image_size, config.image_size, dtype=torch.float32
        )
        with torch.no_grad():
            pt_logits = model_cpu(inputs_pt).float().cpu().numpy().tolist()
        ox_logits = session.run(None, {input_name: inputs_pt.numpy().astype(np.float32)})[0].tolist()
        input_source = "deterministic_synthetic_batch"

    eff_threshold = (
        config.default_confidence_threshold if confidence_threshold is None else float(confidence_threshold)
    )
    report = verify_logit_parity(
        pt_logits,
        ox_logits,
        max_abs_diff_tol=config.onnx_max_abs_diff_tol,
        prob_abs_diff_tol=config.onnx_prob_abs_diff_tol,
        temperature=temperature,
        confidence_threshold=eff_threshold,
        classes=config.classes,
        model_version=config.model_version,
    )

    onnx_version: str | None = None
    try:
        import onnx  # type: ignore[import-not-found]

        onnx_version = getattr(onnx, "__version__", None)
    except ImportError:
        onnx_version = None

    report["input_source"] = input_source
    report["execution_provider"] = config.onnx_execution_provider
    report["graph_optimization_level"] = config.onnx_graph_optimization_level
    report["onnxruntime_version"] = getattr(ort, "__version__", "unknown")
    report["runtime_versions"] = {
        "python": platform.python_version(),
        "torch": getattr(torch, "__version__", "unknown"),
        "numpy": getattr(np, "__version__", "unknown"),
        "onnxruntime": getattr(ort, "__version__", "unknown"),
        "onnx": onnx_version,
    }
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
        if "temperature" in cal_fit and cal_fit["temperature"] is not None:
            temperature = float(cal_fit["temperature"])
        thr_fit = evaluation_metrics.get("validation_threshold_tuning") or {}
        if "recommended_confidence_threshold" in thr_fit and thr_fit["recommended_confidence_threshold"] is not None:
            recommended_threshold = float(thr_fit["recommended_confidence_threshold"])

    return {
        "schema_version": "1.1.0",
        "model_version": config.model_version,
        "task": "urban_incident_image_classification",
        "architecture": config.architecture,
        "pretrained_weights": config.pretrained_weights,
        "dataset_version": config.dataset_version,
        "seed": config.seed,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "git_commit": git_commit if git_commit is not None else _detect_git_commit(),
        "inference_runtime_contract": {
            "execution_provider": config.onnx_execution_provider,
            "graph_optimization_level": config.onnx_graph_optimization_level,
            "onnx_opset": config.onnx_opset,
            "input_name": "pixel_values",
            "output_name": "logits",
            "tolerances": {
                "max_abs_diff_tol": config.onnx_max_abs_diff_tol,
                "prob_abs_diff_tol": config.onnx_prob_abs_diff_tol,
            },
        },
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


def _fmt_float(val: Any) -> str:
    return f"{float(val):.4f}" if isinstance(val, (int, float)) and math.isfinite(float(val)) else "N/A"


def _format_metrics_table(split_metrics: dict[str, Any]) -> list[str]:
    if not split_metrics:
        return ["_Metrics not recorded for this split._"]
    lines = [
        f"- **Support:** {split_metrics.get('support')}",
        f"- **Accuracy:** {_fmt_float(split_metrics.get('accuracy'))}",
        f"- **Balanced accuracy:** {_fmt_float(split_metrics.get('balanced_accuracy'))}",
        f"- **Macro precision / recall / F1:** {_fmt_float(split_metrics.get('macro_precision'))} / {_fmt_float(split_metrics.get('macro_recall'))} / {_fmt_float(split_metrics.get('macro_f1'))}",
        f"- **Weighted precision / recall / F1:** {_fmt_float(split_metrics.get('weighted_precision'))} / {_fmt_float(split_metrics.get('weighted_recall'))} / {_fmt_float(split_metrics.get('weighted_f1'))}",
        "",
        "| Category | Support | Precision | Recall | F1 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    per_class = split_metrics.get("per_class", {})
    for cat in CANONICAL_CLASS_ORDER:
        row = per_class.get(cat, {})
        lines.append(
            f"| `{cat}` | {row.get('support', 0)} | {_fmt_float(row.get('precision'))} | "
            f"{_fmt_float(row.get('recall'))} | {_fmt_float(row.get('f1'))} |"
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
        f"- **ONNX Runtime contract:** `{config.onnx_execution_provider}` with `{config.onnx_graph_optimization_level}` (opset `{config.onnx_opset}`)",
        "- **Scope:** Classification baseline only (Issue #20). Severity estimation is deferred to Issue #21 and no unverified severity annotations are used.",
        "",
        "## 2. Intended Use & CivicSignal Contract Policy",
        "",
        "- Produces `predictedCategory: { code, confidence }` and `modelVersion` aligned with `docs/API-CONTRACTS.md` (`AIAnalysisCompleted`).",
        "- `OTHER` is a **model-only** category (`is_report_category = false`), never a `Report` category in `report-service`.",
        "- Low-confidence predictions or `OTHER` predictions route to municipal staff manual validation (`AWAITING_VALIDATION`).",
        "- **Non-rejection invariant:** Uncertain or `OTHER` predictions **never** automatically reject a citizen report.",
        "- **Domain validation gate:** This model has **not** yet been validated on real Moroccan citizen submissions; independent Moroccan urban image validation is required prior to production deployment.",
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
        lines.append(f"- **All outputs finite:** `{onnx_parity.get('all_finite')}`")
        lines.append(
            f"- **Execution provider / Graph optimization level:** "
            f"`{onnx_parity.get('execution_provider', config.onnx_execution_provider)}` / "
            f"`{onnx_parity.get('graph_optimization_level', config.onnx_graph_optimization_level)}`"
        )
        lines.append(
            f"- **Sample count / source:** `{onnx_parity.get('sample_count')}` (`{onnx_parity.get('input_source', 'provided')}`)"
        )
        lines.append(
            f"- **Max / Mean abs logit diff:** `{onnx_parity.get('max_logit_abs_diff')}` / "
            f"`{onnx_parity.get('mean_logit_abs_diff')}` (tol `{onnx_parity.get('tolerances', {}).get('max_abs_diff_tol')}`)"
        )
        lines.append(
            f"- **Max abs probability diff:** `{onnx_parity.get('max_prob_abs_diff')}` "
            f"(tol `{onnx_parity.get('tolerances', {}).get('prob_abs_diff_tol')}`)"
        )
        lines.append(f"- **Argmax agreement rate:** `{onnx_parity.get('argmax_agreement_rate')}`")
        lines.append(
            f"- **Manual-review routing agreement rate** (`T={onnx_parity.get('temperature')}`, "
            f"`threshold={onnx_parity.get('confidence_threshold')}`): `{onnx_parity.get('manual_review_routing_agreement_rate')}`"
        )
        lines.append(f"- **OTHER class routing agreement rate:** `{onnx_parity.get('other_class_agreement_rate')}`")
        rt_versions = onnx_parity.get("runtime_versions") or {}
        if rt_versions:
            parts = ", ".join(f"{k}={v}" for k, v in rt_versions.items() if v is not None)
            lines.append(f"- **Runtime versions:** `{parts}`")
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
    val_samples: Sequence[ManifestSample] | None = None,
    image_root: Path | None = None,
    export_onnx: bool = True,
    git_commit: str | None = None,
) -> dict[str, Any]:
    """Write the complete versioned CivicSignal classification artifact bundle.

    Preserves existing ``best_model.pt`` and existing ``evaluation_metrics.json`` verbatim
    when re-exporting without retraining or re-evaluating the held-out test set.
    """
    artifact_dir.mkdir(parents=True, exist_ok=True)
    written_files: list[str] = []

    # 1. PyTorch checkpoint (never overwrite best_model.pt when exporting in-place)
    best_pt_target = artifact_dir / "best_model.pt"
    if checkpoint_path is not None and checkpoint_path.is_file():
        if checkpoint_path.resolve() != best_pt_target.resolve():
            shutil.copy2(checkpoint_path, best_pt_target)
        written_files.append("best_model.pt")
    elif best_pt_target.is_file():
        written_files.append("best_model.pt")

    # Extract calibrated temperature and validation-selected threshold from existing evaluation_metrics
    temperature = 1.0
    confidence_threshold = config.default_confidence_threshold
    if isinstance(evaluation_metrics, dict):
        cal_fit = evaluation_metrics.get("validation_calibration_fit") or {}
        if cal_fit.get("temperature") is not None:
            temperature = float(cal_fit["temperature"])
        thr_fit = evaluation_metrics.get("validation_threshold_tuning") or {}
        if thr_fit.get("recommended_confidence_threshold") is not None:
            confidence_threshold = float(thr_fit["recommended_confidence_threshold"])

    # 2. ONNX export + PyTorch vs ONNX numerical & routing parity check (ORT_ENABLE_EXTENDED)
    onnx_export_info: dict[str, Any] | None = None
    onnx_parity: dict[str, Any] | None = None
    if export_onnx and model is not None:
        onnx_path = artifact_dir / "model.onnx"
        onnx_export_info = export_onnx_model(model, onnx_path, config)
        onnx_parity = run_pytorch_onnx_parity_check(
            model,
            onnx_path,
            config,
            sample_tensors=sample_tensors,
            val_samples=val_samples,
            image_root=image_root,
            temperature=temperature,
            confidence_threshold=confidence_threshold,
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

    # 6. Evaluation metrics JSON (preserve existing file untouched when already present; never fabricate)
    eval_path = artifact_dir / "evaluation_metrics.json"
    if not eval_path.is_file():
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

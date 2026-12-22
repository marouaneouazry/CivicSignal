"""Configuration dataclasses and loaders for EfficientNet-B0 classification (Issue #20)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import CANONICAL_CLASS_ORDER

CONFIG_DIR = Path(__file__).resolve().parent / "configs"
DEFAULT_CONFIG_PATH = CONFIG_DIR / "efficientnet_b0_v1.json"

IMAGENET_MEAN: tuple[float, float, float] = (0.485, 0.456, 0.406)
IMAGENET_STD: tuple[float, float, float] = (0.229, 0.224, 0.225)
IMAGENET_PAD_FILL_RGB: tuple[int, int, int] = (124, 116, 104)
SAFE_ORT_OPTIMIZATION_LEVELS: tuple[str, ...] = (
    "ORT_DISABLE_ALL",
    "ORT_ENABLE_BASIC",
    "ORT_ENABLE_EXTENDED",
)


@dataclass
class ClassificationConfig:
    """Reproducible training, evaluation, and export settings for EfficientNet-B0."""

    model_version: str = "efficientnet_b0_cls_v1"
    architecture: str = "efficientnet_b0"
    pretrained_weights: str = "IMAGENET1K_V1"
    dataset_version: str = "v2_1_clean"
    seed: int = 42
    classes: tuple[str, ...] = CANONICAL_CLASS_ORDER

    # Preprocessing (224x224 aspect-ratio-preserving letterbox + ImageNet norm)
    image_size: int = 224
    preserve_aspect_ratio: bool = True
    pad_fill_rgb: tuple[int, int, int] = IMAGENET_PAD_FILL_RGB
    imagenet_mean: tuple[float, float, float] = IMAGENET_MEAN
    imagenet_std: tuple[float, float, float] = IMAGENET_STD

    # Training-only augmentations (NEVER applied to val or test)
    aug_hflip_prob: float = 0.5
    aug_rotation_deg: float = 10.0
    aug_translate_frac: float = 0.05
    aug_scale_min: float = 0.90
    aug_scale_max: float = 1.10
    aug_color_brightness: float = 0.20
    aug_color_contrast: float = 0.20
    aug_color_saturation: float = 0.15
    aug_color_hue: float = 0.03

    # Optimization & two-stage transfer learning
    batch_size: int = 32
    num_workers: int = 2
    dropout: float = 0.25
    weight_decay: float = 1e-4
    label_smoothing: float = 0.0
    class_weight_power: float = 1.0
    max_class_weight: float = 6.0
    use_amp: bool = True
    grad_clip_norm: float = 1.0

    # Stage 1: frozen feature extractor (train classifier head only)
    stage1_epochs: int = 5
    stage1_lr: float = 1e-3

    # Stage 2: fine-tuning with lower learning rate
    stage2_epochs: int = 20
    stage2_backbone_lr: float = 1e-4
    stage2_head_lr: float = 3e-4
    stage2_unfreeze_all: bool = True

    # Early stopping on validation macro F1
    early_stopping_patience: int = 6
    early_stopping_min_delta: float = 1e-4

    # Calibration & validation-only threshold tuning
    calibration_bins: int = 10
    target_selective_accuracy: float = 0.85
    default_confidence_threshold: float = 0.60
    fit_temperature_scaling: bool = True

    # ONNX export & parity verification (shared with FastAPI CPU inference)
    onnx_opset: int = 17
    onnx_execution_provider: str = "CPUExecutionProvider"
    onnx_graph_optimization_level: str = "ORT_ENABLE_EXTENDED"
    onnx_max_abs_diff_tol: float = 1e-3
    onnx_prob_abs_diff_tol: float = 1e-3

    # Default Google Drive paths (overridable via CLI)
    default_raw_root: str = "/content/drive/MyDrive/CivicSignal/datasets/raw"
    default_manifests_dir: str = "/content/drive/MyDrive/CivicSignal/datasets/v2_1_clean"
    default_artifact_dir: str = "/content/drive/MyDrive/CivicSignal/models/classification/v1"

    # Provenance notes embedded into metadata and model card
    dataset_provenance_notes: list[str] = field(default_factory=list)
    dataset_limitations: list[str] = field(default_factory=list)
    source_licenses: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["classes"] = list(self.classes)
        payload["pad_fill_rgb"] = list(self.pad_fill_rgb)
        payload["imagenet_mean"] = list(self.imagenet_mean)
        payload["imagenet_std"] = list(self.imagenet_std)
        return payload


def load_classification_config(path: Path | None = None) -> ClassificationConfig:
    """Load and validate a JSON classification config."""
    cfg_path = path or DEFAULT_CONFIG_PATH
    with cfg_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object in {cfg_path}")

    classes = tuple(payload.get("classes", CANONICAL_CLASS_ORDER))
    if classes != CANONICAL_CLASS_ORDER:
        raise ValueError(
            f"classes must match canonical order {CANONICAL_CLASS_ORDER} (got {classes})"
        )
    if int(payload.get("image_size", 224)) != 224:
        raise ValueError("Issue #20 baseline requires 224x224 input resolution for EfficientNet-B0")
    if float(payload.get("stage2_backbone_lr", 1e-4)) >= float(payload.get("stage1_lr", 1e-3)):
        raise ValueError("stage2_backbone_lr must be strictly lower than stage1_lr")
    ort_opt_level = str(payload.get("onnx_graph_optimization_level", "ORT_ENABLE_EXTENDED"))
    if ort_opt_level not in SAFE_ORT_OPTIMIZATION_LEVELS:
        raise ValueError(
            f"onnx_graph_optimization_level must be one of {SAFE_ORT_OPTIMIZATION_LEVELS} "
            f"(got {ort_opt_level!r}; ORT_ENABLE_ALL is disallowed due to EfficientNet-B0 parity drift)"
        )

    return ClassificationConfig(
        model_version=str(payload.get("model_version", "efficientnet_b0_cls_v1")),
        architecture=str(payload.get("architecture", "efficientnet_b0")),
        pretrained_weights=str(payload.get("pretrained_weights", "IMAGENET1K_V1")),
        dataset_version=str(payload.get("dataset_version", "v2_1_clean")),
        seed=int(payload.get("seed", 42)),
        classes=classes,
        image_size=int(payload.get("image_size", 224)),
        preserve_aspect_ratio=bool(payload.get("preserve_aspect_ratio", True)),
        pad_fill_rgb=tuple(int(v) for v in payload.get("pad_fill_rgb", IMAGENET_PAD_FILL_RGB)),  # type: ignore[arg-type]
        imagenet_mean=tuple(float(v) for v in payload.get("imagenet_mean", IMAGENET_MEAN)),  # type: ignore[arg-type]
        imagenet_std=tuple(float(v) for v in payload.get("imagenet_std", IMAGENET_STD)),  # type: ignore[arg-type]
        aug_hflip_prob=float(payload.get("aug_hflip_prob", 0.5)),
        aug_rotation_deg=float(payload.get("aug_rotation_deg", 10.0)),
        aug_translate_frac=float(payload.get("aug_translate_frac", 0.05)),
        aug_scale_min=float(payload.get("aug_scale_min", 0.90)),
        aug_scale_max=float(payload.get("aug_scale_max", 1.10)),
        aug_color_brightness=float(payload.get("aug_color_brightness", 0.20)),
        aug_color_contrast=float(payload.get("aug_color_contrast", 0.20)),
        aug_color_saturation=float(payload.get("aug_color_saturation", 0.15)),
        aug_color_hue=float(payload.get("aug_color_hue", 0.03)),
        batch_size=int(payload.get("batch_size", 32)),
        num_workers=int(payload.get("num_workers", 2)),
        dropout=float(payload.get("dropout", 0.25)),
        weight_decay=float(payload.get("weight_decay", 1e-4)),
        label_smoothing=float(payload.get("label_smoothing", 0.0)),
        class_weight_power=float(payload.get("class_weight_power", 1.0)),
        max_class_weight=float(payload.get("max_class_weight", 6.0)),
        use_amp=bool(payload.get("use_amp", True)),
        grad_clip_norm=float(payload.get("grad_clip_norm", 1.0)),
        stage1_epochs=int(payload.get("stage1_epochs", 5)),
        stage1_lr=float(payload.get("stage1_lr", 1e-3)),
        stage2_epochs=int(payload.get("stage2_epochs", 20)),
        stage2_backbone_lr=float(payload.get("stage2_backbone_lr", 1e-4)),
        stage2_head_lr=float(payload.get("stage2_head_lr", 3e-4)),
        stage2_unfreeze_all=bool(payload.get("stage2_unfreeze_all", True)),
        early_stopping_patience=int(payload.get("early_stopping_patience", 6)),
        early_stopping_min_delta=float(payload.get("early_stopping_min_delta", 1e-4)),
        calibration_bins=int(payload.get("calibration_bins", 10)),
        target_selective_accuracy=float(payload.get("target_selective_accuracy", 0.85)),
        default_confidence_threshold=float(payload.get("default_confidence_threshold", 0.60)),
        fit_temperature_scaling=bool(payload.get("fit_temperature_scaling", True)),
        onnx_opset=int(payload.get("onnx_opset", 17)),
        onnx_execution_provider=str(payload.get("onnx_execution_provider", "CPUExecutionProvider")),
        onnx_graph_optimization_level=ort_opt_level,
        onnx_max_abs_diff_tol=float(payload.get("onnx_max_abs_diff_tol", 1e-3)),
        onnx_prob_abs_diff_tol=float(payload.get("onnx_prob_abs_diff_tol", 1e-3)),
        default_raw_root=str(
            payload.get("default_raw_root", "/content/drive/MyDrive/CivicSignal/datasets/raw")
        ),
        default_manifests_dir=str(
            payload.get(
                "default_manifests_dir",
                "/content/drive/MyDrive/CivicSignal/datasets/v2_1_clean",
            )
        ),
        default_artifact_dir=str(
            payload.get(
                "default_artifact_dir",
                "/content/drive/MyDrive/CivicSignal/models/classification/v1",
            )
        ),
        dataset_provenance_notes=list(payload.get("dataset_provenance_notes", [])),
        dataset_limitations=list(payload.get("dataset_limitations", [])),
        source_licenses=list(payload.get("source_licenses", [])),
    )

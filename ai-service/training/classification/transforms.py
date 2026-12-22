"""ImageNet-compatible 224x224 preprocessing and training-only augmentations.

Uses aspect-ratio-preserving letterbox resizing (ResizePadToSquare) filled with
the ImageNet RGB mean (124, 116, 104) so padded borders normalize to ~0.0 and
streetlights/potholes are never geometrically squashed.
"""

from __future__ import annotations

from typing import Any

from .config import ClassificationConfig


def compute_letterbox_dimensions(width: int, height: int, target_size: int) -> tuple[int, int, int, int]:
    """Return ``(resized_w, resized_h, pad_left, pad_top)`` preserving exact aspect ratio."""
    if width <= 0 or height <= 0 or target_size <= 0:
        raise ValueError(f"Invalid dimensions: width={width}, height={height}, target={target_size}")
    scale = target_size / float(max(width, height))
    new_w = max(1, min(target_size, int(round(width * scale))))
    new_h = max(1, min(target_size, int(round(height * scale))))
    pad_left = (target_size - new_w) // 2
    pad_top = (target_size - new_h) // 2
    return new_w, new_h, pad_left, pad_top


class ResizePadToSquare:
    """Aspect-ratio-preserving resize + center pad to ``(size, size)``."""

    def __init__(self, size: int = 224, fill: tuple[int, int, int] = (124, 116, 104)) -> None:
        self.size = int(size)
        self.fill = tuple(int(c) for c in fill)

    def __call__(self, img: Any) -> Any:
        try:
            from PIL import Image  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("Pillow is required for ResizePadToSquare") from exc

        rgb = img.convert("RGB")
        w, h = rgb.size
        new_w, new_h, pad_left, pad_top = compute_letterbox_dimensions(w, h, self.size)
        resized = rgb.resize((new_w, new_h), Image.Resampling.BILINEAR)
        canvas = Image.new("RGB", (self.size, self.size), self.fill)
        canvas.paste(resized, (pad_left, pad_top))
        return canvas


def build_train_transform(config: ClassificationConfig) -> Any:
    """Build training-only torchvision transform pipeline (never used for val/test)."""
    try:
        from torchvision import transforms  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "torchvision is required to build training transforms. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    ops: list[Any] = []
    if config.preserve_aspect_ratio:
        ops.append(ResizePadToSquare(config.image_size, fill=config.pad_fill_rgb))
    else:
        ops.append(transforms.Resize((config.image_size, config.image_size)))

    ops.extend(
        [
            transforms.RandomHorizontalFlip(p=config.aug_hflip_prob),
            transforms.RandomAffine(
                degrees=config.aug_rotation_deg,
                translate=(config.aug_translate_frac, config.aug_translate_frac),
                scale=(config.aug_scale_min, config.aug_scale_max),
                fill=list(config.pad_fill_rgb),
            ),
            transforms.ColorJitter(
                brightness=config.aug_color_brightness,
                contrast=config.aug_color_contrast,
                saturation=config.aug_color_saturation,
                hue=config.aug_color_hue,
            ),
            transforms.ToTensor(),
            transforms.Normalize(mean=list(config.imagenet_mean), std=list(config.imagenet_std)),
        ]
    )
    return transforms.Compose(ops)


def build_eval_transform(config: ClassificationConfig) -> Any:
    """Build deterministic validation/test/inference transform (ZERO augmentation)."""
    try:
        from torchvision import transforms  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "torchvision is required to build evaluation transforms. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    ops: list[Any] = []
    if config.preserve_aspect_ratio:
        ops.append(ResizePadToSquare(config.image_size, fill=config.pad_fill_rgb))
    else:
        ops.append(transforms.Resize((config.image_size, config.image_size)))

    ops.extend(
        [
            transforms.ToTensor(),
            transforms.Normalize(mean=list(config.imagenet_mean), std=list(config.imagenet_std)),
        ]
    )
    return transforms.Compose(ops)


def build_preprocessing_metadata(config: ClassificationConfig) -> dict[str, Any]:
    """Return versioned, serving-compatible preprocessing contract metadata."""
    return {
        "schema_version": "1.0.0",
        "model_version": config.model_version,
        "input_name": "pixel_values",
        "input_layout": "NCHW",
        "input_dtype": "float32",
        "input_shape": [1, 3, config.image_size, config.image_size],
        "color_space": "RGB",
        "exif_auto_orient": True,
        "resize_strategy": "aspect_preserving_letterbox" if config.preserve_aspect_ratio else "direct_resize",
        "target_size": [config.image_size, config.image_size],
        "interpolation": "bilinear",
        "pad_fill_rgb": list(config.pad_fill_rgb),
        "rescale_factor": 1.0 / 255.0,
        "normalize": {
            "mean": list(config.imagenet_mean),
            "std": list(config.imagenet_std),
            "reference": "ImageNet-1K",
        },
        "eval_augmentation": "none",
        "train_only_augmentation": {
            "horizontal_flip_prob": config.aug_hflip_prob,
            "vertical_flip_prob": 0.0,
            "rotation_degrees": config.aug_rotation_deg,
            "translate_fraction": config.aug_translate_frac,
            "scale_range": [config.aug_scale_min, config.aug_scale_max],
            "color_jitter": {
                "brightness": config.aug_color_brightness,
                "contrast": config.aug_color_contrast,
                "saturation": config.aug_color_saturation,
                "hue": config.aug_color_hue,
            },
        },
    }

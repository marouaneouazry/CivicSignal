"""Exact training-evaluation image preprocessing and input validation for CPU ONNX inference.

Reproduces ``ai-service/training/classification/transforms.py`` deterministically without PyTorch:
- Enforces JPEG / PNG / WebP format, MIME consistency, 5 MiB byte ceiling, and 25M pixel limit.
- Applies EXIF auto-orientation (``ImageOps.exif_transpose``) and RGB conversion.
- Performs aspect-ratio-preserving letterbox resize to ``224x224`` with ``PIL.Image.Resampling.BILINEAR``
  and ImageNet RGB mean fill ``(124, 116, 104)`` (read from ``preprocessing.json``).
- Rescales to ``[0, 1]`` float32, converts to NCHW layout, and normalizes with ImageNet mean/std.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from .errors import AIProblemError

ALLOWED_PIL_FORMATS: dict[str, str] = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}

ALLOWED_MIME_TO_FORMAT: dict[str, str] = {
    "image/jpeg": "JPEG",
    "image/jpg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
}


@dataclass(frozen=True)
class PreprocessingSpec:
    """Validated preprocessing contract loaded from exported ``preprocessing.json``."""

    image_size: int
    preserve_aspect_ratio: bool
    pad_fill_rgb: tuple[int, int, int]
    mean: tuple[float, float, float]
    std: tuple[float, float, float]
    exif_auto_orient: bool = True

    @classmethod
    def from_artifact_dict(cls, payload: dict[str, Any]) -> PreprocessingSpec:
        if not isinstance(payload, dict):
            raise ValueError("preprocessing.json must contain a JSON object")

        layout = str(payload.get("input_layout", "")).upper()
        color_space = str(payload.get("color_space", "")).upper()
        target_size = payload.get("target_size")
        resize_strategy = str(payload.get("resize_strategy", ""))
        if layout != "NCHW":
            raise ValueError(f"Unsupported input_layout in preprocessing.json: {layout!r} (expected NCHW)")
        if color_space != "RGB":
            raise ValueError(f"Unsupported color_space in preprocessing.json: {color_space!r} (expected RGB)")
        if not isinstance(target_size, list) or target_size != [224, 224]:
            raise ValueError(f"Unsupported target_size in preprocessing.json: {target_size!r} (expected [224, 224])")
        if resize_strategy not in {"aspect_preserving_letterbox", "direct_resize"}:
            raise ValueError(f"Unsupported resize_strategy in preprocessing.json: {resize_strategy!r}")

        pad_fill = payload.get("pad_fill_rgb")
        if not isinstance(pad_fill, list) or len(pad_fill) != 3:
            raise ValueError("preprocessing.json missing 3-channel pad_fill_rgb")

        norm = payload.get("normalize")
        if not isinstance(norm, dict):
            raise ValueError("preprocessing.json missing normalize object")
        mean = norm.get("mean")
        std = norm.get("std")
        if not isinstance(mean, list) or len(mean) != 3 or not isinstance(std, list) or len(std) != 3:
            raise ValueError("preprocessing.json normalize.mean and normalize.std must have length 3")
        if any(float(s) <= 0.0 for s in std):
            raise ValueError("preprocessing.json normalize.std entries must be strictly positive")

        return cls(
            image_size=int(target_size[0]),
            preserve_aspect_ratio=(resize_strategy == "aspect_preserving_letterbox"),
            pad_fill_rgb=(int(pad_fill[0]), int(pad_fill[1]), int(pad_fill[2])),
            mean=(float(mean[0]), float(mean[1]), float(mean[2])),
            std=(float(std[0]), float(std[1]), float(std[2])),
            exif_auto_orient=bool(payload.get("exif_auto_orient", True)),
        )


def compute_letterbox_dimensions(width: int, height: int, target_size: int) -> tuple[int, int, int, int]:
    """Return ``(resized_w, resized_h, pad_left, pad_top)`` identical to training transforms."""
    if width <= 0 or height <= 0 or target_size <= 0:
        raise ValueError(f"Invalid image dimensions: {width}x{height} -> {target_size}")
    scale = target_size / float(max(width, height))
    new_w = max(1, min(target_size, int(round(width * scale))))
    new_h = max(1, min(target_size, int(round(height * scale))))
    pad_left = (target_size - new_w) // 2
    pad_top = (target_size - new_h) // 2
    return new_w, new_h, pad_left, pad_top


def decode_and_preprocess_image(
    raw_bytes: bytes,
    spec: PreprocessingSpec,
    *,
    max_image_bytes: int,
    max_image_pixels: int,
    declared_content_type: str | None = None,
    field_name: str = "photos",
) -> tuple[np.ndarray, dict[str, Any]]:
    """Validate raw image bytes and convert to CHW float32 tensor matching training eval transforms."""
    if not raw_bytes:
        raise AIProblemError(
            status=400,
            code="CORRUPT_IMAGE",
            title="Empty image payload",
            detail="Image payload is empty.",
            violations=[{"field": field_name, "code": "EMPTY_IMAGE", "message": "Image data is empty."}],
        )
    if len(raw_bytes) > max_image_bytes:
        raise AIProblemError(
            status=413,
            code="IMAGE_TOO_LARGE",
            title="Image exceeds maximum size",
            detail=f"Image exceeds the maximum allowed size of {max_image_bytes} bytes.",
            violations=[{"field": field_name, "code": "IMAGE_TOO_LARGE", "message": "Image exceeds 5 MiB limit."}],
        )

    expected_format: str | None = None
    if declared_content_type is not None and declared_content_type.strip():
        clean_mime = declared_content_type.split(";", 1)[0].strip().lower()
        if clean_mime != "application/octet-stream":
            expected_format = ALLOWED_MIME_TO_FORMAT.get(clean_mime)
            if expected_format is None:
                raise AIProblemError(
                    status=415,
                    code="UNSUPPORTED_MEDIA_TYPE",
                    title="Unsupported image media type",
                    detail="Allowed image types are JPEG, PNG, and WebP.",
                    violations=[
                        {
                            "field": field_name,
                            "code": "UNSUPPORTED_MEDIA_TYPE",
                            "message": "Allowed image types are image/jpeg, image/png, and image/webp.",
                        }
                    ],
                )

    prev_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max_image_pixels
    try:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as raw_im:
                fmt = (raw_im.format or "").upper()
                if fmt not in ALLOWED_PIL_FORMATS:
                    raise AIProblemError(
                        status=415,
                        code="UNSUPPORTED_MEDIA_TYPE",
                        title="Unsupported image format",
                        detail="Image bytes must be encoded as JPEG, PNG, or WebP.",
                        violations=[
                            {
                                "field": field_name,
                                "code": "UNSUPPORTED_IMAGE_FORMAT",
                                "message": "Only JPEG, PNG, and WebP images are supported.",
                            }
                        ],
                    )
                if expected_format is not None and fmt != expected_format:
                    raise AIProblemError(
                        status=415,
                        code="UNSUPPORTED_MEDIA_TYPE",
                        title="Image content type mismatch",
                        detail="Image bytes do not match the declared media type.",
                        violations=[
                            {
                                "field": field_name,
                                "code": "MEDIA_TYPE_MISMATCH",
                                "message": "Image data does not match declared Content-Type.",
                            }
                        ],
                    )

                orig_w, orig_h = raw_im.size
                if orig_w < 1 or orig_h < 1 or (orig_w * orig_h) > max_image_pixels:
                    raise AIProblemError(
                        status=400,
                        code="CORRUPT_IMAGE",
                        title="Invalid image dimensions",
                        detail="Image dimensions are invalid or exceed the maximum pixel limit.",
                        violations=[
                            {
                                "field": field_name,
                                "code": "INVALID_DIMENSIONS",
                                "message": "Image exceeds maximum allowed pixel count.",
                            }
                        ],
                    )

                if getattr(raw_im, "is_animated", False) and getattr(raw_im, "n_frames", 1) > 1:
                    raise AIProblemError(
                        status=400,
                        code="CORRUPT_IMAGE",
                        title="Animated images are not supported",
                        detail="Only single-frame JPEG, PNG, and WebP images are accepted.",
                        violations=[
                            {
                                "field": field_name,
                                "code": "ANIMATED_IMAGE_NOT_ALLOWED",
                                "message": "Multi-frame/animated images are not supported.",
                            }
                        ],
                    )

                raw_im.load()
                oriented = ImageOps.exif_transpose(raw_im) if spec.exif_auto_orient else raw_im
                rgb = oriented.convert("RGB")
                oriented_w, oriented_h = rgb.size
        except AIProblemError:
            raise
        except Image.DecompressionBombError as exc:
            raise AIProblemError(
                status=413,
                code="IMAGE_TOO_LARGE",
                title="Image exceeds maximum pixel count",
                detail="Image exceeds the maximum safe decoded pixel limit.",
            ) from exc
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise AIProblemError(
                status=400,
                code="CORRUPT_IMAGE",
                title="Corrupted or unreadable image",
                detail="The uploaded image could not be decoded safely.",
                violations=[
                    {"field": field_name, "code": "CORRUPT_IMAGE", "message": "Image is damaged or unreadable."}
                ],
            ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev_limit

    if spec.preserve_aspect_ratio:
        new_w, new_h, pad_left, pad_top = compute_letterbox_dimensions(oriented_w, oriented_h, spec.image_size)
        resized = rgb.resize((new_w, new_h), Image.Resampling.BILINEAR)
        canvas = Image.new("RGB", (spec.image_size, spec.image_size), spec.pad_fill_rgb)
        canvas.paste(resized, (pad_left, pad_top))
    else:
        canvas = rgb.resize((spec.image_size, spec.image_size), Image.Resampling.BILINEAR)

    arr = np.asarray(canvas, dtype=np.float32) / np.float32(255.0)  # (H, W, 3)
    mean_arr = np.asarray(spec.mean, dtype=np.float32).reshape(1, 1, 3)
    std_arr = np.asarray(spec.std, dtype=np.float32).reshape(1, 1, 3)
    normalized = (arr - mean_arr) / std_arr
    chw = np.transpose(normalized, (2, 0, 1)).astype(np.float32, copy=False)  # (3, 224, 224)

    if chw.shape != (3, spec.image_size, spec.image_size) or not bool(np.all(np.isfinite(chw))):
        raise AIProblemError(
            status=500,
            code="INFERENCE_ERROR",
            title="Image preprocessing failed",
            detail="Preprocessed image tensor was invalid or non-finite.",
        )

    info = {
        "detectedContentType": ALLOWED_PIL_FORMATS[fmt],
        "width": int(oriented_w),
        "height": int(oriented_h),
        "sizeBytes": len(raw_bytes),
    }
    return chw, info

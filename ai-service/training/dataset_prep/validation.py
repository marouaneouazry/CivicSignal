"""Image file validation, visual quality checks, and streetlight fault plausibility warnings."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from .config import normalize_label
from .image_backend import DecodedImageStats, EXTENSION_TO_FORMAT, decode_image_stats, detect_magic_format
from .models import ImageRecord, PipelineConfig, ValidationInfo

NON_PHYSICAL_LIGHT_LABELS: frozenset[str] = frozenset(
    {"not working", "not_working", "notworking", "off"}
)


def _has_only_non_physical_light_labels(raw_labels: Iterable[str] | None) -> bool:
    if not raw_labels:
        return False
    normalized = [normalize_label(lbl) for lbl in raw_labels if lbl]
    return bool(normalized) and all(lbl in NON_PHYSICAL_LIGHT_LABELS for lbl in normalized)


def _validate_image_detailed(
    path: Path,
    config: PipelineConfig,
    *,
    category: str | None = None,
    raw_labels: Iterable[str] | None = None,
    require_pillow: bool = True,
) -> tuple[ValidationInfo, DecodedImageStats | None]:
    """Validate an image and return ``(ValidationInfo, DecodedImageStats | None)``."""
    info = ValidationInfo(extension=path.suffix.lower() or None)
    if not path.exists() or not path.is_file():
        info.rejection_reasons.append("file_missing")
        return info, None

    size_bytes = path.stat().st_size
    info.size_bytes = size_bytes
    if size_bytes == 0:
        info.rejection_reasons.append("file_empty")
        return info, None

    info.exceeds_upload_limit = size_bytes > config.upload_limit_bytes
    if info.exceeds_upload_limit:
        info.warnings.append("exceeds_5mib_upload_limit")
    if size_bytes > config.max_file_bytes:
        info.rejection_reasons.append("file_too_large")
        return info, None

    try:
        magic_fmt = detect_magic_format(path)
    except OSError:
        info.rejection_reasons.append("file_unreadable")
        return info, None

    info.detected_format = magic_fmt
    if magic_fmt is None:
        info.rejection_reasons.append("unrecognized_magic_bytes")
        return info, None

    if magic_fmt not in config.allowed_formats:
        info.rejection_reasons.append(f"unsupported_format:{magic_fmt}")
        return info, None

    expected_from_ext = EXTENSION_TO_FORMAT.get(info.extension or "")
    if expected_from_ext and expected_from_ext != magic_fmt:
        info.warnings.append(f"extension_mismatch:{expected_from_ext}_vs_{magic_fmt}")

    try:
        decoded = decode_image_stats(path, require_pillow=require_pillow)
    except RuntimeError as exc:
        info.rejection_reasons.append(f"decoder_unavailable:{exc}")
        return info, None
    except Exception as exc:  # noqa: BLE001 - corrupt/truncated/decompression bomb
        info.rejection_reasons.append(f"decode_failed:{type(exc).__name__}")
        return info, None

    info.width = decoded.width
    info.height = decoded.height
    info.mode = decoded.mode
    info.decoder = decoded.decoder
    if decoded.detected_format:
        info.detected_format = decoded.detected_format
    if decoded.height > 0:
        info.aspect_ratio = round(decoded.width / decoded.height, 4)

    info.mean_brightness = decoded.mean_brightness
    info.std_contrast = decoded.std_contrast
    info.sharpness_score = decoded.sharpness_score

    if decoded.width < config.min_dimension or decoded.height < config.min_dimension:
        info.rejection_reasons.append("resolution_too_low")
    if decoded.width > config.max_dimension or decoded.height > config.max_dimension:
        info.rejection_reasons.append("resolution_too_high")
    if info.aspect_ratio is not None:
        if (
            info.aspect_ratio < config.min_aspect_ratio
            or info.aspect_ratio > config.max_aspect_ratio
        ):
            info.rejection_reasons.append("extreme_aspect_ratio")

    if decoded.mode in ("1", "L", "LA"):
        info.warnings.append("grayscale_image")
    if decoded.mode in ("RGBA", "LA", "PA"):
        info.warnings.append("has_alpha_channel")

    if decoded.mean_brightness < config.min_brightness_reject:
        info.rejection_reasons.append("too_dark_pitch_black")
    elif decoded.mean_brightness < config.min_brightness_warn:
        if category == "STREETLIGHT":
            info.warnings.append("low_brightness_night_streetlight")
            if _has_only_non_physical_light_labels(raw_labels):
                info.warnings.append("streetlight_dark_needs_fault_verification")
        else:
            info.warnings.append("low_brightness")

    # Daytime photos with a non-physical 'Not Working'/'off' label do NOT prove malfunction.
    if (
        category == "STREETLIGHT"
        and _has_only_non_physical_light_labels(raw_labels)
        and decoded.mean_brightness >= config.streetlight_daytime_brightness_warn
    ):
        info.warnings.append("streetlight_daytime_off_needs_fault_verification")

    if decoded.mean_brightness > config.max_brightness_reject:
        info.rejection_reasons.append("too_bright_overexposed")
    elif decoded.mean_brightness > config.max_brightness_warn:
        info.warnings.append("high_brightness")

    if decoded.std_contrast < config.min_contrast_reject:
        info.rejection_reasons.append("near_constant_image")

    if decoded.sharpness_score < config.blur_warn_threshold:
        info.is_blurry = True
        info.warnings.append("low_sharpness_blur")
    if (
        config.blur_reject_threshold is not None
        and decoded.sharpness_score < config.blur_reject_threshold
    ):
        info.rejection_reasons.append("too_blurry")

    info.is_valid = len(info.rejection_reasons) == 0
    return info, decoded


def validate_image_file(
    path: Path,
    config: PipelineConfig,
    *,
    category: str | None = None,
    raw_labels: Iterable[str] | None = None,
    require_pillow: bool = True,
) -> tuple[ValidationInfo, str | None]:
    """Validate a single image file and return ``(ValidationInfo, dhash)``."""
    info, decoded = _validate_image_detailed(
        path,
        config,
        category=category,
        raw_labels=raw_labels,
        require_pillow=require_pillow,
    )
    return info, (decoded.dhash if decoded is not None else None)


def validate_records(
    records: Iterable[ImageRecord],
    raw_root: Path,
    config: PipelineConfig,
    *,
    require_pillow: bool = True,
) -> list[ImageRecord]:
    """Run image validation and perceptual signature extraction in place."""
    updated: list[ImageRecord] = []
    for record in records:
        image_path = raw_root / record.relative_path
        info, decoded = _validate_image_detailed(
            image_path,
            config,
            category=record.category,
            raw_labels=record.raw_labels,
            require_pillow=require_pillow,
        )
        record.validation = asdict(info)
        if decoded is not None:
            record.dhash = decoded.dhash
            record.vhash = decoded.vhash
            record.ahash = decoded.ahash
            record.thumb_hex = decoded.thumb_hex
        if not info.is_valid:
            record.split = "excluded"
            record.exclusion_reason = f"validation_failed:{','.join(info.rejection_reasons)}"
        updated.append(record)
    return updated

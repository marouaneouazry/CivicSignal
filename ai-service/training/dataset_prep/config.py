"""Configuration loading helpers for dataset preparation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import CANONICAL_CATEGORIES, PipelineConfig, SourceSpec

CONFIG_DIR = Path(__file__).resolve().parent / "configs"
DEFAULT_SOURCES_PATH = CONFIG_DIR / "sources.json"
DEFAULT_MAPPING_PATH = CONFIG_DIR / "class_mapping.json"
DEFAULT_PIPELINE_PATH = CONFIG_DIR / "pipeline.json"
DEFAULT_PIPELINE_V2_PATH = CONFIG_DIR / "pipeline_v2.json"
DEFAULT_PIPELINE_V2_1_PATH = CONFIG_DIR / "pipeline_v2_1.json"


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def load_sources(
    path: Path | None = None,
    *,
    include_disabled: bool = True,
) -> dict[str, SourceSpec]:
    """Load dataset source specifications keyed by source_id."""
    config_path = path or DEFAULT_SOURCES_PATH
    payload = _read_json(config_path)
    sources: dict[str, SourceSpec] = {}
    for entry in payload.get("sources", []):
        enabled = bool(entry.get("enabled", True))
        if not include_disabled and not enabled:
            continue
        spec = SourceSpec(
            source_id=entry["source_id"],
            display_name=entry["display_name"],
            url=entry["url"],
            platform=entry["platform"],
            annotation_format=entry.get("annotation_format", "auto"),
            auth_required=bool(entry.get("auth_required", False)),
            auth_instructions=entry.get("auth_instructions", ""),
            env_vars=tuple(entry.get("env_vars", [])),
            enabled=enabled,
            priority_tier=int(entry.get("priority_tier", 1)),
            selective_acquisition=bool(entry.get("selective_acquisition", False)),
            max_samples_recommended=(
                None
                if entry.get("max_samples_recommended") is None
                else int(entry["max_samples_recommended"])
            ),
            no_augmentation=bool(entry.get("no_augmentation", False)),
            exclude_path_patterns=tuple(entry.get("exclude_path_patterns", [])),
            quarantined_categories=tuple(entry.get("quarantined_categories", [])),
            quarantined_raw_labels=tuple(entry.get("quarantined_raw_labels", [])),
            license_name=entry.get("license_name", "pending_verification"),
            license_url=entry.get("license_url"),
            license_verified=bool(entry.get("license_verified", False)),
            license_notes=entry.get("license_notes", ""),
            repo_license_name=entry.get("repo_license_name"),
            archive_url=entry.get("archive_url"),
            roboflow_workspace=entry.get("roboflow_workspace"),
            roboflow_project=entry.get("roboflow_project"),
            roboflow_version=entry.get("roboflow_version"),
            roboflow_export_format=entry.get("roboflow_export_format", "coco"),
            kaggle_dataset=entry.get("kaggle_dataset"),
            hf_dataset=entry.get("hf_dataset"),
            skip_unlabeled_test_splits=bool(entry.get("skip_unlabeled_test_splits", True)),
            skip_reason=entry.get("skip_reason"),
            notes=entry.get("notes", ""),
        )
        if spec.source_id in sources:
            raise ValueError(f"Duplicate source_id in {config_path}: {spec.source_id}")
        sources[spec.source_id] = spec
    return sources


def load_class_mapping(path: Path | None = None) -> dict[str, Any]:
    """Load and validate canonical class definitions and per-source mappings."""
    config_path = path or DEFAULT_MAPPING_PATH
    payload = _read_json(config_path)
    classes = payload.get("classes", {})
    for category in CANONICAL_CATEGORIES:
        if category not in classes:
            raise ValueError(f"Missing canonical class '{category}' in {config_path}")
    if classes["OTHER"].get("is_report_category") is not False:
        raise ValueError("OTHER must always have is_report_category=false (model-only class)")
    if classes["OTHER"].get("auto_reject_report") is not False:
        raise ValueError("OTHER must never enable automatic citizen report rejection")
    return payload


def load_pipeline_config(path: Path | None = None) -> PipelineConfig:
    """Load and validate pipeline thresholds and split configuration."""
    config_path = path or DEFAULT_PIPELINE_PATH
    payload = _read_json(config_path)
    ratios = payload.get("split_ratios", {"train": 0.70, "val": 0.15, "test": 0.15})
    ratio_sum = sum(float(v) for v in ratios.values())
    if set(ratios.keys()) != {"train", "val", "test"}:
        raise ValueError("split_ratios must define exactly train, val and test")
    if abs(ratio_sum - 1.0) > 1e-6:
        raise ValueError(f"split_ratios must sum to 1.0 (got {ratio_sum})")
    if any(float(v) <= 0.0 for v in ratios.values()):
        raise ValueError("Each split ratio must be strictly positive")

    return PipelineConfig(
        dataset_version=str(payload.get("dataset_version", "v1")),
        seed=int(payload.get("seed", 42)),
        split_ratios={k: float(v) for k, v in ratios.items()},
        target_counts={k: int(v) for k, v in payload.get("target_counts", {}).items()},
        apply_target_caps=bool(payload.get("apply_target_caps", True)),
        drop_exact_duplicates=bool(payload.get("drop_exact_duplicates", True)),
        drop_near_duplicates=bool(payload.get("drop_near_duplicates", False)),
        drop_augmented_in_eval=bool(payload.get("drop_augmented_in_eval", True)),
        exclude_uncertain_augmentations=bool(payload.get("exclude_uncertain_augmentations", False)),
        apply_quarantine_rules=bool(payload.get("apply_quarantine_rules", False)),
        quarantine_conflicting_duplicates=bool(payload.get("quarantine_conflicting_duplicates", True)),
        quarantine_ambiguous_streetlight_not_working=bool(
            payload.get("quarantine_ambiguous_streetlight_not_working", False)
        ),
        streetlight_daytime_brightness_warn=float(
            payload.get("streetlight_daytime_brightness_warn", 115.0)
        ),
        source_bias_warning_threshold=float(payload.get("source_bias_warning_threshold", 0.75)),
        upload_limit_bytes=int(payload.get("upload_limit_bytes", 5 * 1024 * 1024)),
        max_file_bytes=int(payload.get("max_file_bytes", 50 * 1024 * 1024)),
        min_dimension=int(payload.get("min_dimension", 128)),
        max_dimension=int(payload.get("max_dimension", 12000)),
        min_aspect_ratio=float(payload.get("min_aspect_ratio", 0.25)),
        max_aspect_ratio=float(payload.get("max_aspect_ratio", 4.0)),
        allowed_formats=tuple(payload.get("allowed_formats", ("JPEG", "PNG", "WEBP"))),
        min_brightness_reject=float(payload.get("min_brightness_reject", 5.0)),
        min_brightness_warn=float(payload.get("min_brightness_warn", 20.0)),
        max_brightness_reject=float(payload.get("max_brightness_reject", 250.0)),
        max_brightness_warn=float(payload.get("max_brightness_warn", 240.0)),
        min_contrast_reject=float(payload.get("min_contrast_reject", 3.0)),
        blur_warn_threshold=float(payload.get("blur_warn_threshold", 15.0)),
        blur_reject_threshold=(
            None
            if payload.get("blur_reject_threshold") is None
            else float(payload["blur_reject_threshold"])
        ),
        dhash_hamming_threshold=int(payload.get("dhash_hamming_threshold", 4)),
        vhash_hamming_threshold=int(payload.get("vhash_hamming_threshold", 4)),
        ahash_hamming_threshold=int(payload.get("ahash_hamming_threshold", 6)),
        near_dup_min_aspect_similarity=float(payload.get("near_dup_min_aspect_similarity", 0.85)),
        near_dup_max_thumb_mad=float(payload.get("near_dup_max_thumb_mad", 12.0)),
        near_dup_min_thumb_corr=float(payload.get("near_dup_min_thumb_corr", 0.92)),
        max_near_dup_cluster_size=int(payload.get("max_near_dup_cluster_size", 25)),
        multi_target_policy=str(payload.get("multi_target_policy", "exclude_for_review")),
        include_background_as_other=bool(payload.get("include_background_as_other", False)),
        enforce_readiness_gate=bool(payload.get("enforce_readiness_gate", False)),
        required_categories=tuple(payload.get("required_categories", CANONICAL_CATEGORIES)),
        min_independent_groups_per_class=int(payload.get("min_independent_groups_per_class", 20)),
        min_train_per_class=int(payload.get("min_train_per_class", 10)),
        min_val_per_class=int(payload.get("min_val_per_class", 2)),
        min_test_per_class=int(payload.get("min_test_per_class", 2)),
    )


def normalize_label(label: str) -> str:
    """Normalize a raw source label for deterministic case-insensitive lookup."""
    return " ".join(label.strip().lower().replace("-", "_").split())

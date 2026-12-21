"""Deterministic manifest serialization, checksums, and provenance metadata."""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION, __version__
from .models import ImageRecord, PipelineConfig, SPLIT_NAMES, SourceSpec

MANIFEST_CSV_FIELDS: tuple[str, ...] = (
    "record_id",
    "source_id",
    "relative_path",
    "filename",
    "source_split",
    "split",
    "exclusion_reason",
    "category",
    "is_report_category",
    "hard_negative_subtype",
    "label_status",
    "has_target_conflict",
    "conflict_categories",
    "annotation_qa_status",
    "annotation_qa_reason",
    "annotation_qa_reviewed_by",
    "bbox_count",
    "raw_labels",
    "unmapped_raw_labels",
    "source_severity_raw",
    "source_severity_hint",
    "severity_label",
    "severity_verification_status",
    "severity_agreement_status",
    "severity_reviewed_by",
    "incident_group_id",
    "sequence_group_key",
    "base_stem",
    "is_augmented_variant",
    "augmentation_provenance",
    "sha256",
    "dhash",
    "vhash",
    "ahash",
    "exact_dup_cluster_id",
    "is_exact_duplicate_non_canonical",
    "near_dup_cluster_id",
    "near_dup_anchor_id",
    "is_near_duplicate_non_canonical",
    "is_valid",
    "width",
    "height",
    "size_bytes",
    "exceeds_upload_limit",
    "detected_format",
    "mean_brightness",
    "std_contrast",
    "sharpness_score",
    "is_blurry",
    "decoder",
    "validation_warnings",
    "validation_rejections",
)


def _assert_safe_relative_path(rel_path: str) -> None:
    p = Path(rel_path)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"Manifest path must be relative without '..': {rel_path!r}")


def write_records_jsonl(records: list[ImageRecord], path: Path) -> Path:
    """Write records sorted by ``record_id`` to a deterministic JSONL file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(records, key=lambda r: r.record_id)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for rec in ordered:
            _assert_safe_relative_path(rec.relative_path)
            handle.write(json.dumps(rec.to_dict(), sort_keys=True, ensure_ascii=False))
            handle.write("\n")
    return path


def read_records_jsonl(path: Path) -> list[ImageRecord]:
    """Load ``ImageRecord`` objects from a JSONL manifest."""
    records: list[ImageRecord] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if not stripped:
                continue
            records.append(ImageRecord.from_dict(json.loads(stripped)))
    return records


def _record_to_csv_row(rec: ImageRecord) -> dict[str, Any]:
    val = rec.validation or {}
    bbox_count = sum(1 for a in rec.annotations if a.get("bbox_xywh") is not None)
    return {
        "record_id": rec.record_id,
        "source_id": rec.source_id,
        "relative_path": rec.relative_path,
        "filename": rec.filename,
        "source_split": rec.source_split or "",
        "split": rec.split,
        "exclusion_reason": rec.exclusion_reason or "",
        "category": rec.category or "",
        "is_report_category": "" if rec.is_report_category is None else str(rec.is_report_category).lower(),
        "hard_negative_subtype": rec.hard_negative_subtype or "",
        "label_status": rec.label_status,
        "has_target_conflict": str(rec.has_target_conflict).lower(),
        "conflict_categories": ";".join(rec.conflict_categories),
        "annotation_qa_status": rec.annotation_qa_status,
        "annotation_qa_reason": rec.annotation_qa_reason or "",
        "annotation_qa_reviewed_by": rec.annotation_qa_reviewed_by or "",
        "bbox_count": bbox_count,
        "raw_labels": ";".join(rec.raw_labels),
        "unmapped_raw_labels": ";".join(rec.unmapped_raw_labels),
        "source_severity_raw": ";".join(rec.source_severity_raw),
        "source_severity_hint": rec.source_severity_hint or "",
        "severity_label": rec.severity_label or "",
        "severity_verification_status": rec.severity_verification_status,
        "severity_agreement_status": rec.severity_agreement_status or "",
        "severity_reviewed_by": ";".join(rec.severity_reviewed_by),
        "incident_group_id": rec.incident_group_id or "",
        "sequence_group_key": rec.sequence_group_key or "",
        "base_stem": rec.base_stem or "",
        "is_augmented_variant": str(rec.is_augmented_variant).lower(),
        "augmentation_provenance": rec.augmentation_provenance,
        "sha256": rec.sha256 or "",
        "dhash": rec.dhash or "",
        "vhash": rec.vhash or "",
        "ahash": rec.ahash or "",
        "exact_dup_cluster_id": rec.exact_dup_cluster_id or "",
        "is_exact_duplicate_non_canonical": str(rec.is_exact_duplicate_non_canonical).lower(),
        "near_dup_cluster_id": rec.near_dup_cluster_id or "",
        "near_dup_anchor_id": rec.near_dup_anchor_id or "",
        "is_near_duplicate_non_canonical": str(rec.is_near_duplicate_non_canonical).lower(),
        "is_valid": str(bool(val.get("is_valid"))).lower(),
        "width": "" if val.get("width") is None else val["width"],
        "height": "" if val.get("height") is None else val["height"],
        "size_bytes": "" if val.get("size_bytes") is None else val["size_bytes"],
        "exceeds_upload_limit": str(bool(val.get("exceeds_upload_limit"))).lower(),
        "detected_format": val.get("detected_format") or "",
        "mean_brightness": "" if val.get("mean_brightness") is None else val["mean_brightness"],
        "std_contrast": "" if val.get("std_contrast") is None else val["std_contrast"],
        "sharpness_score": "" if val.get("sharpness_score") is None else val["sharpness_score"],
        "is_blurry": str(bool(val.get("is_blurry"))).lower(),
        "decoder": val.get("decoder") or "",
        "validation_warnings": ";".join(val.get("warnings") or []),
        "validation_rejections": ";".join(val.get("rejection_reasons") or []),
    }


def write_records_csv(records: list[ImageRecord], path: Path) -> Path:
    """Write a flat deterministic CSV manifest sorted by ``record_id``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(records, key=lambda r: r.record_id)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_CSV_FIELDS)
        writer.writeheader()
        for rec in ordered:
            _assert_safe_relative_path(rec.relative_path)
            writer.writerow(_record_to_csv_row(rec))
    return path


def write_all_manifests(
    records: list[ImageRecord],
    output_dir: Path,
    config: PipelineConfig,
    sources: dict[str, SourceSpec],
) -> dict[str, Path]:
    """Write full, per-split, conflict, quarantined, metadata and checksum files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    written["manifest_all_jsonl"] = write_records_jsonl(records, output_dir / "manifest_all.jsonl")
    written["manifest_all_csv"] = write_records_csv(records, output_dir / "manifest_all.csv")

    for split_name in SPLIT_NAMES:
        subset = [r for r in records if r.split == split_name]
        written[f"split_{split_name}_csv"] = write_records_csv(subset, output_dir / f"{split_name}.csv")
        written[f"split_{split_name}_jsonl"] = write_records_jsonl(
            subset, output_dir / f"{split_name}.jsonl"
        )

    conflicts = [r for r in records if r.has_target_conflict]
    written["conflicts_csv"] = write_records_csv(conflicts, output_dir / "multi_target_conflicts.csv")

    quarantined = [r for r in records if r.split == "quarantined"]
    written["quarantined_csv"] = write_records_csv(quarantined, output_dir / "quarantined.csv")

    meta_path = output_dir / "run_metadata.json"
    meta = {
        "schema_version": SCHEMA_VERSION,
        "pipeline_version": __version__,
        "dataset_version": config.dataset_version,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "config": asdict(config),
        "sources": {
            sid: {
                "display_name": spec.display_name,
                "enabled": spec.enabled,
                "priority_tier": spec.priority_tier,
                "no_augmentation": spec.no_augmentation,
                "quarantined_categories": list(spec.quarantined_categories),
                "url": spec.url,
                "archive_url": spec.archive_url,
                "license_name": spec.license_name,
                "license_verified": spec.license_verified,
            }
            for sid, spec in sorted(sources.items())
        },
        "total_records": len(records),
        "notes": [
            "All relative_path values are relative to the operator's raw dataset root.",
            "OTHER is a model-only class and NOT a Report category.",
            "Quarantined records remain excluded from train/val/test until human QA review; uncertain examples are never automatically relabeled as OTHER.",
            "source_severity_hint values are unverified; only severity_label with severity_verification_status='human_verified' is supervised ground truth.",
        ],
    }
    with meta_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(meta, handle, indent=2, sort_keys=True, ensure_ascii=False)
        handle.write("\n")
    written["run_metadata_json"] = meta_path

    checksum_path = output_dir / "manifests_checksums.sha256"
    checksum_lines: list[str] = []
    for key in sorted(written.keys()):
        if key == "run_metadata_json":
            continue
        file_path = written[key]
        digest = hashlib.sha256(file_path.read_bytes()).hexdigest()
        checksum_lines.append(f"{digest}  {file_path.name}")
    checksum_path.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")
    written["checksums"] = checksum_path
    return written

"""Source inventory and license-verification reporting."""

from __future__ import annotations

import csv
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION
from .image_backend import IMAGE_EXTENSIONS
from .models import SourceSpec

ANNOTATION_EXTENSIONS: frozenset[str] = frozenset({".json", ".xml", ".txt", ".csv", ".yaml", ".yml"})


def _scan_source_dir(source_dir: Path) -> dict[str, Any]:
    if not source_dir.exists() or not source_dir.is_dir():
        return {
            "status": "not_downloaded",
            "local_dir_exists": False,
            "image_file_count": 0,
            "annotation_file_count": 0,
            "other_file_count": 0,
            "total_bytes": 0,
        }

    image_count = 0
    annotation_count = 0
    other_count = 0
    total_bytes = 0
    for item in source_dir.rglob("*"):
        if not item.is_file():
            continue
        ext = item.suffix.lower()
        size = item.stat().st_size
        total_bytes += size
        if ext in IMAGE_EXTENSIONS:
            image_count += 1
        elif ext in ANNOTATION_EXTENSIONS:
            annotation_count += 1
        else:
            other_count += 1

    status = "present" if (image_count > 0 or annotation_count > 0) else "empty_directory"
    return {
        "status": status,
        "local_dir_exists": True,
        "image_file_count": image_count,
        "annotation_file_count": annotation_count,
        "other_file_count": other_count,
        "total_bytes": total_bytes,
    }


def inspect_roboflow_export_provenance(source_dir: Path) -> dict[str, Any]:
    """Inspect ``README.roboflow.txt`` / ``README.dataset.txt`` when present.

    Verifies whether Roboflow applied augmentations during export without relying
    solely on manual config flags.
    """
    result: dict[str, Any] = {
        "readme_found": False,
        "export_augmentation_status": "unknown",  # verified_no_augmentation | source_applied_augmentations | unknown
        "export_version_text": None,
        "augmentation_summary": None,
    }
    if not source_dir.is_dir():
        return result

    candidates = sorted(source_dir.rglob("README.roboflow.txt")) + sorted(
        source_dir.rglob("README.dataset.txt")
    )
    if not candidates:
        return result

    combined_parts: list[str] = []
    for path in candidates[:4]:
        try:
            combined_parts.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    text = "\n".join(combined_parts)
    if not text.strip():
        return result

    result["readme_found"] = True
    ver_match = re.search(r"dataset/(\d+)|version\s+(\d+)|-\s*v(\d+)\b", text, re.IGNORECASE)
    if ver_match:
        result["export_version_text"] = next(g for g in ver_match.groups() if g is not None)

    low = text.lower()
    if "no image augmentation techniques were applied" in low or "no augmentation" in low:
        result["export_augmentation_status"] = "verified_no_augmentation"
        result["augmentation_summary"] = "No image augmentation techniques were applied."
    elif "the following augmentation was applied" in low:
        result["export_augmentation_status"] = "source_applied_augmentations"
        aug_match = re.search(
            r"(the following augmentation was applied[^\n]*)",
            text,
            re.IGNORECASE,
        )
        result["augmentation_summary"] = aug_match.group(1).strip() if aug_match else "Augmentations applied"
    return result


def is_source_dir_populated(source_dir: Path) -> bool:
    """Return True only when ``source_dir`` contains at least one image or annotation file."""
    return _scan_source_dir(source_dir)["status"] == "present"


def check_credentials_status(spec: SourceSpec) -> dict[str, Any]:
    """Check whether required environment variables are set (never exposes values)."""
    if not spec.auth_required or not spec.env_vars:
        return {"auth_required": spec.auth_required, "configured": True, "missing_env_vars": []}
    missing = [name for name in spec.env_vars if not os.environ.get(name)]
    return {
        "auth_required": True,
        "configured": len(missing) == 0,
        "missing_env_vars": missing,
    }


def build_source_inventory(
    sources: dict[str, SourceSpec],
    raw_root: Path,
) -> dict[str, Any]:
    """Inspect ``raw_root`` and assemble an honest source inventory report."""
    entries: list[dict[str, Any]] = []
    unverified_licenses: list[str] = []
    missing_sources: list[str] = []
    disabled_sources: list[str] = []
    enabled_present_count = 0
    enabled_count = 0

    for source_id in sorted(sources.keys()):
        spec = sources[source_id]
        source_dir = raw_root / source_id
        scan = _scan_source_dir(source_dir)
        rf_prov = inspect_roboflow_export_provenance(source_dir)
        creds = check_credentials_status(spec)

        if not spec.enabled:
            disabled_sources.append(source_id)
            effective_status = "disabled_present" if scan["status"] == "present" else "disabled"
        else:
            enabled_count += 1
            effective_status = scan["status"]
            if not spec.license_verified:
                unverified_licenses.append(source_id)
            if scan["status"] == "present":
                enabled_present_count += 1
            else:
                missing_sources.append(source_id)

        entries.append(
            {
                "source_id": spec.source_id,
                "display_name": spec.display_name,
                "enabled": spec.enabled,
                "priority_tier": spec.priority_tier,
                "selective_acquisition": spec.selective_acquisition,
                "no_augmentation": spec.no_augmentation,
                "roboflow_export_provenance": rf_prov,
                "quarantined_categories": list(spec.quarantined_categories),
                "url": spec.url,
                "archive_url": spec.archive_url,
                "platform": spec.platform,
                "annotation_format": spec.annotation_format,
                "license_name": spec.license_name,
                "license_verified": spec.license_verified,
                "repo_license_name": spec.repo_license_name,
                "license_notes": spec.license_notes,
                "auth_required": spec.auth_required,
                "env_vars": list(spec.env_vars),
                "credentials_configured": creds["configured"],
                "missing_env_vars": creds["missing_env_vars"],
                "auth_instructions": spec.auth_instructions,
                "skip_reason": spec.skip_reason,
                "relative_dir": spec.source_id,
                **scan,
                "status": effective_status,
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_count": enabled_count,
        "total_registered_sources": len(entries),
        "present_source_count": enabled_present_count,
        "missing_sources": missing_sources,
        "disabled_sources": disabled_sources,
        "unverified_licenses": unverified_licenses,
        "sources": entries,
    }


def write_source_inventory(inventory: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    """Write ``source_inventory.json`` and ``source_inventory.csv``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "source_inventory.json"
    csv_path = output_dir / "source_inventory.csv"

    with json_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(inventory, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    fieldnames = [
        "source_id",
        "display_name",
        "enabled",
        "priority_tier",
        "selective_acquisition",
        "no_augmentation",
        "platform",
        "status",
        "image_file_count",
        "annotation_file_count",
        "total_bytes",
        "license_verified",
        "license_name",
        "auth_required",
        "credentials_configured",
        "missing_env_vars",
        "url",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in inventory["sources"]:
            writer.writerow(
                {
                    "source_id": row["source_id"],
                    "display_name": row["display_name"],
                    "enabled": row["enabled"],
                    "priority_tier": row["priority_tier"],
                    "selective_acquisition": row["selective_acquisition"],
                    "no_augmentation": row["no_augmentation"],
                    "platform": row["platform"],
                    "status": row["status"],
                    "image_file_count": row["image_file_count"],
                    "annotation_file_count": row["annotation_file_count"],
                    "total_bytes": row["total_bytes"],
                    "license_verified": row["license_verified"],
                    "license_name": row["license_name"],
                    "auth_required": row["auth_required"],
                    "credentials_configured": row["credentials_configured"],
                    "missing_env_vars": ";".join(row["missing_env_vars"]),
                    "url": row["url"],
                }
            )
    return json_path, csv_path

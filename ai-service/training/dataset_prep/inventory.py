"""Source inventory and license-verification reporting."""

from __future__ import annotations

import csv
import json
import os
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

    for source_id in sorted(sources.keys()):
        spec = sources[source_id]
        scan = _scan_source_dir(raw_root / source_id)
        creds = check_credentials_status(spec)
        if not spec.license_verified:
            unverified_licenses.append(source_id)
        if scan["status"] != "present":
            missing_sources.append(source_id)

        entries.append(
            {
                "source_id": spec.source_id,
                "display_name": spec.display_name,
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
                "relative_dir": spec.source_id,
                **scan,
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_count": len(entries),
        "present_source_count": len(entries) - len(missing_sources),
        "missing_sources": missing_sources,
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

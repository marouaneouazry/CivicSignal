"""Safe, credential-aware dataset acquisition helpers (Roboflow, Kaggle, HTTP/manual).

Never logs, writes or echoes secret values. Never bypasses authentication or
anti-bot checks. When credentials or optional download packages are missing,
returns a structured ``blocked_manual_action`` status with clear instructions.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .inventory import check_credentials_status
from .models import SourceSpec


@dataclass(frozen=True)
class AcquisitionResult:
    """Outcome of attempting to acquire one dataset source."""

    source_id: str
    status: str  # "downloaded" | "already_present" | "dry_run" | "blocked_manual_action" | "error"
    message: str
    target_dir: str
    action_required: str | None = None
    timestamp: str = ""


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _acquire_roboflow(
    spec: SourceSpec,
    target_dir: Path,
    *,
    version_override: int | None = None,
    export_format: str | None = None,
) -> AcquisitionResult:
    creds = check_credentials_status(spec)
    if not creds["configured"]:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=f"Missing required environment variable(s): {', '.join(creds['missing_env_vars'])}",
            target_dir=spec.source_id,
            action_required=spec.auth_instructions,
            timestamp=_now_utc(),
        )
    version = version_override or spec.roboflow_version
    if version is None:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message="Roboflow dataset version number is not set.",
            target_dir=spec.source_id,
            action_required=(
                f"Open {spec.url}, confirm the license and latest clean (unaugmented) version "
                f"number, and pass --roboflow-version {spec.source_id}=<N>."
            ),
            timestamp=_now_utc(),
        )
    try:
        from roboflow import Roboflow  # type: ignore[import-not-found]
    except ImportError:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message="Optional package 'roboflow' is not installed.",
            target_dir=spec.source_id,
            action_required="Install with `pip install roboflow` in Colab and re-run.",
            timestamp=_now_utc(),
        )

    api_key = os.environ["ROBOFLOW_API_KEY"]
    fmt = export_format or spec.roboflow_export_format
    target_dir.mkdir(parents=True, exist_ok=True)
    rf = Roboflow(api_key=api_key)
    project = rf.workspace(spec.roboflow_workspace).project(spec.roboflow_project)
    project.version(int(version)).download(fmt, location=str(target_dir), overwrite=True)
    return AcquisitionResult(
        source_id=spec.source_id,
        status="downloaded",
        message=f"Downloaded Roboflow version {version} in '{fmt}' format.",
        target_dir=spec.source_id,
        timestamp=_now_utc(),
    )


def _acquire_kaggle(spec: SourceSpec, target_dir: Path) -> AcquisitionResult:
    creds = check_credentials_status(spec)
    kaggle_json = Path.home() / ".kaggle" / "kaggle.json"
    if not creds["configured"] and not kaggle_json.exists():
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=(
                f"Missing Kaggle credentials ({', '.join(creds['missing_env_vars'])} "
                "and ~/.kaggle/kaggle.json not found)."
            ),
            target_dir=spec.source_id,
            action_required=spec.auth_instructions,
            timestamp=_now_utc(),
        )
    kaggle_bin = shutil.which("kaggle")
    if kaggle_bin is None:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message="Kaggle CLI ('kaggle') is not installed or not on PATH.",
            target_dir=spec.source_id,
            action_required="Install with `pip install kaggle` in Colab and re-run.",
            timestamp=_now_utc(),
        )
    if not spec.kaggle_dataset:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="error",
            message="kaggle_dataset slug is missing in sources.json.",
            target_dir=spec.source_id,
            timestamp=_now_utc(),
        )
    target_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        kaggle_bin,
        "datasets",
        "download",
        "-d",
        spec.kaggle_dataset,
        "-p",
        str(target_dir),
        "--unzip",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=f"Kaggle CLI exited with code {proc.returncode}.",
            target_dir=spec.source_id,
            action_required=(
                f"Verify credentials and accept dataset rules at {spec.url}. "
                f"CLI stderr snippet: {(proc.stderr or '').strip()[:300]}"
            ),
            timestamp=_now_utc(),
        )
    return AcquisitionResult(
        source_id=spec.source_id,
        status="downloaded",
        message=f"Downloaded and unzipped Kaggle dataset '{spec.kaggle_dataset}'.",
        target_dir=spec.source_id,
        timestamp=_now_utc(),
    )


def acquire_source(
    spec: SourceSpec,
    raw_root: Path,
    *,
    dry_run: bool = False,
    overwrite: bool = False,
    version_override: int | None = None,
    export_format: str | None = None,
) -> AcquisitionResult:
    """Acquire one dataset source into ``raw_root / spec.source_id``."""
    target_dir = raw_root / spec.source_id
    if target_dir.exists() and any(target_dir.iterdir()) and not overwrite:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="already_present",
            message="Target directory already contains files; skipped (pass --overwrite to replace).",
            target_dir=spec.source_id,
            timestamp=_now_utc(),
        )

    if dry_run:
        creds = check_credentials_status(spec)
        note = "credentials configured" if creds["configured"] else (
            f"missing env vars: {', '.join(creds['missing_env_vars'])}"
        )
        return AcquisitionResult(
            source_id=spec.source_id,
            status="dry_run",
            message=f"Would acquire via {spec.platform} ({note}).",
            target_dir=spec.source_id,
            action_required=None if creds["configured"] else spec.auth_instructions,
            timestamp=_now_utc(),
        )

    if spec.platform == "roboflow":
        return _acquire_roboflow(
            spec,
            target_dir,
            version_override=version_override,
            export_format=export_format,
        )
    if spec.platform == "kaggle":
        return _acquire_kaggle(spec, target_dir)
    if spec.platform == "manual_or_http":
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=(
                "Manual download recommended due to large archive size and "
                "upstream license verification."
            ),
            target_dir=spec.source_id,
            action_required=spec.auth_instructions,
            timestamp=_now_utc(),
        )

    return AcquisitionResult(
        source_id=spec.source_id,
        status="error",
        message=f"Unsupported acquisition platform: {spec.platform}",
        target_dir=spec.source_id,
        timestamp=_now_utc(),
    )


def write_acquisition_log(results: list[AcquisitionResult], output_path: Path) -> Path:
    """Persist structured acquisition outcomes (without any credential values)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "generated_at": _now_utc(),
        "results": [asdict(r) for r in results],
    }
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return output_path

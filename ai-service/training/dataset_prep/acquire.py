"""Safe, credential-aware dataset acquisition helpers (Roboflow, Kaggle, Hugging Face selective, manual).

Never logs, writes or echoes secret values. Never bypasses authentication or
anti-bot checks. Preserves previously downloaded raw datasets unless ``--overwrite``
is explicitly requested.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .inventory import check_credentials_status, is_source_dir_populated
from .models import SourceSpec


@dataclass(frozen=True)
class AcquisitionResult:
    """Outcome of attempting to acquire one dataset source."""

    source_id: str
    status: str  # "downloaded" | "already_present" | "dry_run" | "skipped_disabled" | "blocked_manual_action" | "error"
    message: str
    target_dir: str
    action_required: str | None = None
    timestamp: str = ""


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _scrub_secrets(text: str, secrets: tuple[str | None, ...]) -> str:
    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned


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
                f"Open {spec.url}, confirm the license and latest non-augmented version "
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
    try:
        rf = Roboflow(api_key=api_key)
        project = rf.workspace(spec.roboflow_workspace).project(spec.roboflow_project)
        project.version(int(version)).download(fmt, location=str(target_dir), overwrite=True)
    except Exception as exc:  # noqa: BLE001 - network, auth, or version errors
        safe_detail = _scrub_secrets(f"{type(exc).__name__}: {exc}", (api_key,))[:300]
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=f"Roboflow download failed ({safe_detail}).",
            target_dir=spec.source_id,
            action_required=(
                f"Verify ROBOFLOW_API_KEY and version {version} at {spec.url}, "
                "or export manually into the target directory."
            ),
            timestamp=_now_utc(),
        )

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
    secrets = (os.environ.get("KAGGLE_KEY"), os.environ.get("KAGGLE_USERNAME"))
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        safe_err = _scrub_secrets(str(exc), secrets)[:300]
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=f"Failed to invoke Kaggle CLI: {safe_err}",
            target_dir=spec.source_id,
            action_required=spec.auth_instructions,
            timestamp=_now_utc(),
        )

    if proc.returncode != 0:
        stderr_snippet = _scrub_secrets((proc.stderr or "").strip(), secrets)[:300]
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=f"Kaggle CLI exited with code {proc.returncode}.",
            target_dir=spec.source_id,
            action_required=(
                f"Verify credentials and accept dataset rules at {spec.url}. "
                f"CLI stderr snippet: {stderr_snippet}"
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


def _acquire_huggingface_selective(
    spec: SourceSpec,
    target_dir: Path,
    *,
    max_samples: int | None = None,
) -> AcquisitionResult:
    """Stream a bounded hard-negative subset from a gated Hugging Face dataset."""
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
    if not spec.hf_dataset:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="error",
            message="hf_dataset slug is missing in sources.json.",
            target_dir=spec.source_id,
            timestamp=_now_utc(),
        )
    try:
        from datasets import load_dataset  # type: ignore[import-not-found]
    except ImportError:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message="Optional package 'datasets' is not installed.",
            target_dir=spec.source_id,
            action_required="Install with `pip install datasets huggingface_hub` in Colab and re-run.",
            timestamp=_now_utc(),
        )

    cap = max_samples or spec.max_samples_recommended or 300
    token = os.environ.get("HF_TOKEN")
    images_dir = target_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[str, str]] = []
    try:
        stream = load_dataset(spec.hf_dataset, split="train", streaming=True, token=token)
        saved = 0
        for idx, example in enumerate(stream):
            if saved >= cap:
                break
            img = example.get("image")
            if img is None or not hasattr(img, "save"):
                continue
            fname = f"mapillary_{idx:06d}.jpg"
            out_img = images_dir / fname
            img.convert("RGB").save(out_img, format="JPEG", quality=92)
            rows.append((f"images/{fname}", "clean_urban_scene"))
            saved += 1
    except Exception as exc:  # noqa: BLE001
        safe_detail = _scrub_secrets(f"{type(exc).__name__}: {exc}", (token,))[:300]
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=f"Hugging Face selective streaming failed ({safe_detail}).",
            target_dir=spec.source_id,
            action_required=spec.auth_instructions,
            timestamp=_now_utc(),
        )

    csv_path = target_dir / "annotations.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["filename", "class"])
        writer.writerows(rows)

    return AcquisitionResult(
        source_id=spec.source_id,
        status="downloaded",
        message=f"Streamed {len(rows)} selective hard-negative samples from '{spec.hf_dataset}'.",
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
    max_samples: int | None = None,
) -> AcquisitionResult:
    """Acquire one dataset source into ``raw_root / spec.source_id``."""
    if not spec.enabled:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="skipped_disabled",
            message=spec.skip_reason or "Source is disabled in sources.json (existing files preserved).",
            target_dir=spec.source_id,
            timestamp=_now_utc(),
        )

    target_dir = raw_root / spec.source_id
    if is_source_dir_populated(target_dir) and not overwrite:
        return AcquisitionResult(
            source_id=spec.source_id,
            status="already_present",
            message=(
                "Target directory already contains image/annotation files; "
                "preserved (pass --overwrite to replace)."
            ),
            target_dir=spec.source_id,
            timestamp=_now_utc(),
        )

    if dry_run:
        creds = check_credentials_status(spec)
        kaggle_json = Path.home() / ".kaggle" / "kaggle.json"
        creds_ready = creds["configured"] or (spec.platform == "kaggle" and kaggle_json.exists())
        notes: list[str] = []
        actions: list[str] = []

        if creds_ready:
            notes.append("credentials configured")
        else:
            notes.append(f"missing env vars: {', '.join(creds['missing_env_vars'])}")
            if spec.auth_instructions:
                actions.append(spec.auth_instructions)

        if spec.platform == "roboflow" and (version_override or spec.roboflow_version) is None:
            notes.append("version number not set")
            actions.append(
                f"Pass --roboflow-version {spec.source_id}=<N> after verifying a non-augmented version at {spec.url}."
            )
        elif spec.platform == "roboflow":
            ver = version_override or spec.roboflow_version
            notes.append(f"version={ver}")

        if spec.platform in ("manual_or_http", "mendeley_or_manual", "manual_registration"):
            notes.append("manual download/registration required")
            if spec.auth_instructions:
                actions.append(spec.auth_instructions)

        if spec.selective_acquisition:
            cap = max_samples or spec.max_samples_recommended
            notes.append(f"selective cap={cap}")

        return AcquisitionResult(
            source_id=spec.source_id,
            status="dry_run",
            message=f"Would acquire via {spec.platform} ({'; '.join(notes)}).",
            target_dir=spec.source_id,
            action_required=" ".join(actions) if actions else None,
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
    if spec.platform == "huggingface_selective":
        return _acquire_huggingface_selective(spec, target_dir, max_samples=max_samples)
    if spec.platform in ("manual_or_http", "mendeley_or_manual", "manual_registration"):
        return AcquisitionResult(
            source_id=spec.source_id,
            status="blocked_manual_action",
            message=(
                f"Manual download or portal registration required ({spec.platform}); "
                "never bypasses upstream terms or access controls."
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

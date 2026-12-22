"""Runtime configuration and invariants for CivicSignal FastAPI CPU classification inference."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

CANONICAL_CLASS_ORDER: tuple[str, ...] = ("POTHOLE", "WASTE", "STREETLIGHT", "OTHER")
CLASS_TO_IDX: dict[str, int] = {label: idx for idx, label in enumerate(CANONICAL_CLASS_ORDER)}
IDX_TO_CLASS: dict[int, str] = {idx: label for idx, label in enumerate(CANONICAL_CLASS_ORDER)}
REPORT_CATEGORIES: frozenset[str] = frozenset({"POTHOLE", "WASTE", "STREETLIGHT"})
MODEL_ONLY_CATEGORIES: frozenset[str] = frozenset({"OTHER"})

# Explicitly shared with Issue #20 ONNX export verification contract.
REQUIRED_EXECUTION_PROVIDER = "CPUExecutionProvider"
REQUIRED_GRAPH_OPTIMIZATION_LEVEL = "ORT_ENABLE_EXTENDED"

DEFAULT_MAX_IMAGES_PER_REQUEST = 5
DEFAULT_MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MiB (API-CONTRACTS.md & PhotoValidator.java)
DEFAULT_MAX_TOTAL_UPLOAD_BYTES = 26 * 1024 * 1024  # 26 MiB (API-CONTRACTS.md)
DEFAULT_MAX_IMAGE_PIXELS = 25_000_000  # 25M pixels (PhotoValidator.java)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, *, minimum: int = 0) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    val = int(raw.strip())
    if val < minimum:
        raise ValueError(f"Environment variable {name} must be >= {minimum} (got {val})")
    return val


def _env_float(name: str, default: float, *, minimum: float = 0.1) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    val = float(raw.strip())
    if val < minimum:
        raise ValueError(f"Environment variable {name} must be >= {minimum} (got {val})")
    return val


@dataclass(frozen=True)
class AISettings:
    """Externalized runtime settings for local CPU ONNX inference and private MinIO access."""

    model_dir: Path | None = None
    verify_checksums: bool = True
    fail_fast_on_missing_model: bool = False
    ort_intra_op_threads: int = 0
    ort_inter_op_threads: int = 0

    max_images_per_request: int = DEFAULT_MAX_IMAGES_PER_REQUEST
    max_image_bytes: int = DEFAULT_MAX_IMAGE_BYTES
    max_total_upload_bytes: int = DEFAULT_MAX_TOTAL_UPLOAD_BYTES
    max_image_pixels: int = DEFAULT_MAX_IMAGE_PIXELS

    # Private MinIO photo reader settings (read-only; credentials never logged or returned)
    minio_enabled: bool = False
    minio_endpoint: str = "http://127.0.0.1:9000"
    minio_bucket: str = "civicsignal-report-photos"
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_region: str = "us-east-1"
    minio_timeout_seconds: float = 10.0


def load_settings() -> AISettings:
    """Load AISettings from environment variables without exposing secrets."""
    raw_model_dir = (os.environ.get("AI_MODEL_DIR") or "").strip()
    model_dir: Path | None = Path(raw_model_dir) if raw_model_dir else None

    max_imgs = min(
        DEFAULT_MAX_IMAGES_PER_REQUEST,
        _env_int("AI_MAX_IMAGES_PER_REQUEST", DEFAULT_MAX_IMAGES_PER_REQUEST, minimum=1),
    )

    return AISettings(
        model_dir=model_dir,
        verify_checksums=_env_bool("AI_VERIFY_CHECKSUMS", True),
        fail_fast_on_missing_model=_env_bool("AI_FAIL_FAST_ON_MISSING_MODEL", False),
        ort_intra_op_threads=_env_int("AI_ORT_INTRA_OP_THREADS", 0, minimum=0),
        ort_inter_op_threads=_env_int("AI_ORT_INTER_OP_THREADS", 0, minimum=0),
        max_images_per_request=max_imgs,
        max_image_bytes=_env_int("AI_MAX_IMAGE_BYTES", DEFAULT_MAX_IMAGE_BYTES, minimum=1024),
        max_total_upload_bytes=_env_int(
            "AI_MAX_TOTAL_UPLOAD_BYTES", DEFAULT_MAX_TOTAL_UPLOAD_BYTES, minimum=1024
        ),
        max_image_pixels=_env_int("AI_MAX_IMAGE_PIXELS", DEFAULT_MAX_IMAGE_PIXELS, minimum=1024),
        minio_enabled=_env_bool("AI_MINIO_ENABLED", False),
        minio_endpoint=(os.environ.get("AI_MINIO_ENDPOINT") or "http://127.0.0.1:9000").strip().rstrip("/"),
        minio_bucket=(os.environ.get("AI_MINIO_BUCKET") or "civicsignal-report-photos").strip(),
        minio_access_key=(os.environ.get("AI_MINIO_ACCESS_KEY") or "").strip(),
        minio_secret_key=(os.environ.get("AI_MINIO_SECRET_KEY") or "").strip(),
        minio_region=(os.environ.get("AI_MINIO_REGION") or "us-east-1").strip(),
        minio_timeout_seconds=_env_float("AI_MINIO_TIMEOUT_SECONDS", 10.0, minimum=0.5),
    )

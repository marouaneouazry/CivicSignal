"""Runtime configuration and invariants for CivicSignal FastAPI hybrid AI inference."""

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

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
EXTERNAL_PROCESSING_MODES: frozenset[str] = frozenset({"MANUAL_APPROVAL", "ACADEMIC_AUTO"})
DEFAULT_EXTERNAL_PROCESSING_MODE = "MANUAL_APPROVAL"


def normalize_external_processing_mode(raw: str | None) -> str:
    """Normalize AI_EXTERNAL_PROCESSING_MODE, failing safe to MANUAL_APPROVAL."""
    if not isinstance(raw, str) or not raw.strip():
        return DEFAULT_EXTERNAL_PROCESSING_MODE
    candidate = raw.strip().upper()
    if candidate in EXTERNAL_PROCESSING_MODES:
        return candidate
    return DEFAULT_EXTERNAL_PROCESSING_MODE


DEFAULT_COST_CATALOG_PATH = (
    Path(__file__).resolve().parent / "catalogs" / "morocco_indicative_unit_prices_demo.json"
)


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
    """Externalized runtime settings for local ONNX classification, optional Gemini severity, cost, and worker."""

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

    # Optional replaceable Gemini severity provider (DISABLED by default; API key never logged)
    gemini_enabled: bool = False
    gemini_api_key: str = ""
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_timeout_seconds: float = 20.0
    gemini_max_retries: int = 2
    gemini_max_image_edge: int = 1024

    # Local indicative MAD repair cost catalog
    cost_catalog_path: Path = DEFAULT_COST_CATALOG_PATH
    cost_allow_demo_fallback: bool = True

    # Opt-in RabbitMQ asynchronous worker settings (Issue #23; never auto-started by FastAPI)
    rabbitmq_host: str = "127.0.0.1"
    rabbitmq_port: int = 5672
    rabbitmq_user: str = ""
    rabbitmq_password: str = ""
    rabbitmq_vhost: str = "/"
    worker_queue: str = "civicsignal.ai.events"
    worker_retry_prefix: str = "ai"
    worker_state_db: Path | None = None
    worker_job_timeout_seconds: float = 45.0
    # Fail-closed gate: async worker never sends citizen reports to external Gemini unless explicitly enabled
    # AND the event itself carries explicit external-processing approval for a non-sensitive/reviewed fixture
    # (or matches an operator-supplied cryptographic manifest of approved synthetic fixtures).
    worker_allow_external_gemini: bool = False
    external_processing_mode: str = DEFAULT_EXTERNAL_PROCESSING_MODE
    approved_synthetic_manifest_file: Path | None = None

    # Issue #22: Duplicate report detection (PostGIS nearby lookup + SHA-256 + optional Gemini multimodal comparison)
    # External Gemini duplicate comparison is DISABLED by default and enforces dual-report approval.
    duplicate_detection_enabled: bool = True
    duplicate_radius_meters: float = 100.0
    duplicate_time_window_days: int = 30
    duplicate_max_candidates: int = 3
    duplicate_gemini_enabled: bool = False
    report_service_url: str = ""
    workflow_service_url: str = ""
    ai_workload_private_jwk_file: Path | None = None
    report_timeout_seconds: float = 10.0
    workflow_timeout_seconds: float = 10.0


def derive_worker_retry_prefix(worker_queue: str, explicit_prefix: str | None = None) -> str:
    """Resolve the RabbitMQ retry routing prefix matching the configured worker queue lane.

    Ensures isolated queues such as ``civicsignal.ai-analysis.events`` retry via
    ``ai-analysis.2`` / ``ai-analysis.3`` instead of routing back into historical ``ai.*`` queues.
    """
    cleaned_explicit = (explicit_prefix or "").strip()
    if cleaned_explicit:
        return cleaned_explicit
    q = (worker_queue or "").strip()
    if q.startswith("civicsignal.") and q.endswith(".events"):
        lane = q[len("civicsignal.") : -len(".events")].strip()
        if lane:
            return lane
    return "ai"


def load_settings() -> AISettings:
    """Load AISettings from environment variables without exposing secrets."""
    raw_model_dir = (os.environ.get("AI_MODEL_DIR") or "").strip()
    model_dir: Path | None = Path(raw_model_dir) if raw_model_dir else None

    raw_catalog = (os.environ.get("AI_COST_CATALOG_PATH") or "").strip()
    cost_catalog_path = Path(raw_catalog) if raw_catalog else DEFAULT_COST_CATALOG_PATH

    raw_state_db = (os.environ.get("AI_WORKER_STATE_DB") or "").strip()
    worker_state_db: Path | None = Path(raw_state_db) if raw_state_db else None

    raw_jwk_file = (os.environ.get("AI_WORKLOAD_PRIVATE_JWK_FILE") or "").strip()
    ai_workload_private_jwk_file: Path | None = Path(raw_jwk_file) if raw_jwk_file else None

    raw_manifest = (os.environ.get("AI_APPROVED_SYNTHETIC_MANIFEST_FILE") or "").strip()
    approved_synthetic_manifest_file: Path | None = Path(raw_manifest) if raw_manifest else None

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
        gemini_enabled=_env_bool("GEMINI_ENABLED", False),
        gemini_api_key=(os.environ.get("GEMINI_API_KEY") or "").strip(),
        gemini_model=(os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip(),
        gemini_timeout_seconds=_env_float("GEMINI_TIMEOUT_SECONDS", 20.0, minimum=1.0),
        gemini_max_retries=_env_int("GEMINI_MAX_RETRIES", 2, minimum=0),
        gemini_max_image_edge=_env_int("GEMINI_MAX_IMAGE_EDGE", 1024, minimum=224),
        cost_catalog_path=cost_catalog_path,
        cost_allow_demo_fallback=_env_bool("AI_COST_ALLOW_DEMO_FALLBACK", True),
        rabbitmq_host=(os.environ.get("AI_RABBITMQ_HOST") or "127.0.0.1").strip(),
        rabbitmq_port=_env_int("AI_RABBITMQ_PORT", 5672, minimum=1),
        rabbitmq_user=(os.environ.get("AI_RABBITMQ_USER") or os.environ.get("RABBITMQ_USER") or "").strip(),
        rabbitmq_password=(os.environ.get("AI_RABBITMQ_PASSWORD") or os.environ.get("RABBITMQ_PASSWORD") or "").strip(),
        rabbitmq_vhost=(os.environ.get("AI_RABBITMQ_VHOST") or os.environ.get("RABBITMQ_VHOST") or "/").strip(),
        worker_queue=(worker_queue := (os.environ.get("AI_WORKER_QUEUE") or "civicsignal.ai.events").strip()),
        worker_retry_prefix=derive_worker_retry_prefix(
            worker_queue, os.environ.get("AI_WORKER_RETRY_PREFIX")
        ),
        worker_state_db=worker_state_db,
        worker_job_timeout_seconds=_env_float("AI_WORKER_JOB_TIMEOUT_SECONDS", 45.0, minimum=5.0),
        worker_allow_external_gemini=_env_bool("AI_WORKER_ALLOW_EXTERNAL_GEMINI", False),
        external_processing_mode=normalize_external_processing_mode(os.environ.get("AI_EXTERNAL_PROCESSING_MODE")),
        approved_synthetic_manifest_file=approved_synthetic_manifest_file,
        duplicate_detection_enabled=_env_bool("DUPLICATE_DETECTION_ENABLED", True),
        duplicate_radius_meters=min(5000.0, _env_float("DUPLICATE_RADIUS_METERS", 100.0, minimum=1.0)),
        duplicate_time_window_days=min(365, _env_int("DUPLICATE_TIME_WINDOW_DAYS", 30, minimum=1)),
        duplicate_max_candidates=min(10, _env_int("DUPLICATE_MAX_CANDIDATES", 3, minimum=1)),
        duplicate_gemini_enabled=_env_bool("DUPLICATE_GEMINI_ENABLED", False),
        report_service_url=(os.environ.get("AI_REPORT_URL") or "").strip().rstrip("/"),
        workflow_service_url=(os.environ.get("AI_WORKFLOW_URL") or "").strip().rstrip("/"),
        ai_workload_private_jwk_file=ai_workload_private_jwk_file,
        report_timeout_seconds=_env_float("AI_REPORT_TIMEOUT_SECONDS", 10.0, minimum=0.5),
        workflow_timeout_seconds=_env_float("AI_WORKFLOW_TIMEOUT_SECONDS", 10.0, minimum=0.5),
    )

"""CivicSignal AI FastAPI application — local CPU ONNX classification inference (Issue #22).

Endpoints:
- ``GET /ai/health``: Liveness check (returns exact ``{"status": "ok", "service": "ai-service"}``).
- ``GET /ai/ready``: Readiness probe (200 only when ONNX model & checksums are loaded and verified; 503 otherwise).
- ``GET /ai/models``: Model version, canonical classes, calibration temperature, confidence threshold, runtime config,
  severity fallback status, and documented limitations.
- ``POST /ai/classify``: Internal classification from 1..5 validated private MinIO object keys.
- ``POST /ai/classify/upload``: Internal/local classification from 1..5 uploaded JPEG/PNG/WebP images.

Strictly separate from ``ai-service/training/`` and does NOT consume RabbitMQ (Issue #23) or predict severity (Issue #21).
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .errors import AIProblemError, problem_response
from .model_runtime import ClassificationModelRuntime
from .schemas import ClassifyByKeysRequest, ClassifyResponse, ReadinessResponse
from .settings import (
    AISettings,
    CANONICAL_CLASS_ORDER,
    MODEL_ONLY_CATEGORIES,
    REPORT_CATEGORIES,
    REQUIRED_EXECUTION_PROVIDER,
    REQUIRED_GRAPH_OPTIMIZATION_LEVEL,
    load_settings,
)
from .storage import MinioPhotoReader, PhotoObjectReader, validate_report_object_key


def _safe_filename(upload: UploadFile, index: int) -> str:
    raw = (upload.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not raw or raw in {".", ".."} or len(raw) > 255 or any(ord(c) < 32 for c in raw):
        return f"photo_{index}"
    return raw


def create_app(
    settings: AISettings | None = None,
    *,
    photo_reader: PhotoObjectReader | None = None,
) -> FastAPI:
    """Create a configured CivicSignal AI FastAPI instance with startup ONNX loading."""
    cfg = settings or load_settings()
    runtime = ClassificationModelRuntime(cfg)
    reader: PhotoObjectReader = photo_reader if photo_reader is not None else MinioPhotoReader(cfg)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        runtime.load_startup_bundle()
        yield

    application = FastAPI(
        title="CivicSignal AI",
        version="0.2.0",
        lifespan=lifespan,
    )
    application.state.settings = cfg
    application.state.runtime = runtime
    application.state.photo_reader = reader

    @application.exception_handler(AIProblemError)
    async def handle_problem_error(request: Request, exc: AIProblemError) -> JSONResponse:
        return problem_response(
            request=request,
            status=exc.status,
            code=exc.code,
            title=exc.title,
            detail=exc.detail,
            violations=exc.violations,
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        violations: list[dict[str, str]] = []
        for err in exc.errors():
            loc = ".".join(str(p) for p in err.get("loc", []) if p != "body") or "request"
            violations.append(
                {
                    "field": loc,
                    "code": "INVALID_FIELD",
                    "message": str(err.get("msg", "Invalid value")),
                }
            )
        return problem_response(
            request=request,
            status=400,
            code="INVALID_REQUEST",
            title="Invalid request payload",
            detail="One or more request fields failed validation.",
            violations=violations,
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, _exc: Exception) -> JSONResponse:
        return problem_response(
            request=request,
            status=500,
            code="INFERENCE_ERROR",
            title="Unexpected internal error",
            detail="An unexpected error occurred while processing the AI request.",
        )

    @application.get("/ai/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "ai-service"}

    @application.get("/ai/ready", tags=["health"], response_model=ReadinessResponse)
    def readiness(request: Request) -> ReadinessResponse | JSONResponse:
        if not runtime.is_ready or runtime.metadata is None:
            return problem_response(
                request=request,
                status=503,
                code=runtime.load_error_code or "MODEL_NOT_READY",
                title="AI classification model is not ready",
                detail=runtime.load_error_detail or "Classification ONNX artifacts are not loaded.",
                extra={"ready": False, "service": "ai-service"},
            )
        meta = runtime.metadata
        minio_ready = (
            reader.is_configured if isinstance(reader, MinioPhotoReader) else True
        )
        return ReadinessResponse(
            modelVersion=meta.model_version,
            executionProvider=meta.execution_provider,
            graphOptimizationLevel=meta.graph_optimization_level,
            checksumsVerified=meta.checksums_verified,
            minioConfigured=minio_ready,
        )

    @application.get("/ai/models", tags=["models"])
    def models_info() -> dict[str, Any]:
        minio_ready = reader.is_configured if isinstance(reader, MinioPhotoReader) else True
        if not runtime.is_ready or runtime.metadata is None:
            return {
                "service": "ai-service",
                "ready": False,
                "classification": {
                    "loaded": False,
                    "errorCode": runtime.load_error_code or "MODEL_NOT_READY",
                    "executionProvider": REQUIRED_EXECUTION_PROVIDER,
                    "graphOptimizationLevel": REQUIRED_GRAPH_OPTIMIZATION_LEVEL,
                    "canonicalClasses": list(CANONICAL_CLASS_ORDER),
                    "reportCategories": sorted(REPORT_CATEGORIES),
                    "modelOnlyCategories": sorted(MODEL_ONLY_CATEGORIES),
                    "autoRejectReport": False,
                },
                "severity": {
                    "available": False,
                    "status": "MANUAL_REVIEW_REQUIRED",
                    "reason": "SEVERITY_MODEL_NOT_IMPLEMENTED",
                },
                "storage": {"privateMinioConfigured": minio_ready},
            }

        meta = runtime.metadata
        return {
            "service": "ai-service",
            "ready": True,
            "classification": {
                "loaded": True,
                "modelVersion": meta.model_version,
                "architecture": meta.architecture,
                "datasetVersion": meta.dataset_version,
                "canonicalClasses": list(meta.classes),
                "reportCategories": sorted(REPORT_CATEGORIES),
                "modelOnlyCategories": sorted(MODEL_ONLY_CATEGORIES),
                "temperatureScaling": round(meta.temperature, 6),
                "confidenceThreshold": round(meta.confidence_threshold, 4),
                "autoRejectReport": False,
                "executionProvider": meta.execution_provider,
                "graphOptimizationLevel": meta.graph_optimization_level,
                "onnxruntimeVersion": meta.onnxruntime_version,
                "checksumsVerified": meta.checksums_verified,
                "preprocessing": {
                    "inputSize": [meta.preprocessing.image_size, meta.preprocessing.image_size],
                    "preserveAspectRatio": meta.preprocessing.preserve_aspect_ratio,
                    "exifAutoOrient": meta.preprocessing.exif_auto_orient,
                    "padFillRgb": list(meta.preprocessing.pad_fill_rgb),
                    "mean": list(meta.preprocessing.mean),
                    "std": list(meta.preprocessing.std),
                },
                "onnxParity": meta.onnx_parity,
                "limitations": meta.dataset_limitations,
            },
            "severity": {
                "available": False,
                "status": "MANUAL_REVIEW_REQUIRED",
                "reason": "SEVERITY_MODEL_NOT_IMPLEMENTED",
            },
            "storage": {"privateMinioConfigured": minio_ready},
        }

    @application.post("/ai/classify", tags=["classification"], response_model=ClassifyResponse)
    def classify_by_keys(payload: ClassifyByKeysRequest) -> dict[str, Any]:
        if not runtime.is_ready:
            raise AIProblemError(
                status=503,
                code="MODEL_UNAVAILABLE",
                title="Classification model is not ready",
                detail="The classification ONNX model bundle is not loaded or failed verification.",
            )

        report_id_str = str(payload.reportId) if payload.reportId is not None else None
        if len(payload.imageKeys) > cfg.max_images_per_request:
            raise AIProblemError(
                status=400,
                code="INVALID_IMAGE_COUNT",
                title="Too many image keys",
                detail=f"At most {cfg.max_images_per_request} image keys are allowed per request.",
            )

        seen_keys: set[str] = set()
        validated_keys: list[str] = []
        for key in payload.imageKeys:
            clean = validate_report_object_key(key, expected_report_id=report_id_str)
            if clean in seen_keys:
                raise AIProblemError(
                    status=400,
                    code="INVALID_IMAGE_KEY",
                    title="Duplicate image key",
                    detail="Each imageKey in a classification request must be unique.",
                    violations=[{"field": "imageKeys", "code": "DUPLICATE_IMAGE_KEY", "message": "Duplicate image key."}],
                )
            seen_keys.add(clean)
            validated_keys.append(clean)

        images: list[tuple[bytes, str | None, str]] = []
        total_bytes = 0
        for key in validated_keys:
            raw_bytes, content_type = reader.fetch_photo(key, max_bytes=cfg.max_image_bytes)
            total_bytes += len(raw_bytes)
            if total_bytes > cfg.max_total_upload_bytes:
                raise AIProblemError(
                    status=413,
                    code="PAYLOAD_TOO_LARGE",
                    title="Combined image payload exceeds maximum size",
                    detail="Combined report photos exceed the 26 MiB payload limit.",
                )
            images.append((raw_bytes, content_type, key))

        return runtime.predict_images(images, report_id=report_id_str)

    @application.post("/ai/classify/upload", tags=["classification"], response_model=ClassifyResponse)
    async def classify_upload(
        photos: list[UploadFile] = File(..., description="1 to 5 JPEG, PNG, or WebP report photos (max 5 MiB each)."),
        reportId: str | None = Form(default=None),
    ) -> dict[str, Any]:
        if not runtime.is_ready:
            raise AIProblemError(
                status=503,
                code="MODEL_UNAVAILABLE",
                title="Classification model is not ready",
                detail="The classification ONNX model bundle is not loaded or failed verification.",
            )

        if not photos or len(photos) > cfg.max_images_per_request:
            raise AIProblemError(
                status=400,
                code="INVALID_IMAGE_COUNT",
                title="Invalid number of uploaded photos",
                detail=f"Upload between 1 and {cfg.max_images_per_request} images.",
                violations=[
                    {
                        "field": "photos",
                        "code": "INVALID_IMAGE_COUNT",
                        "message": f"Select between 1 and {cfg.max_images_per_request} images.",
                    }
                ],
            )

        images: list[tuple[bytes, str | None, str]] = []
        total_bytes = 0
        for idx, upload in enumerate(photos):
            # Read at most max_image_bytes + 1 to enforce 5 MiB limit without unbounded memory buffering.
            raw_bytes = await upload.read(cfg.max_image_bytes + 1)
            await upload.close()
            if len(raw_bytes) > cfg.max_image_bytes:
                raise AIProblemError(
                    status=413,
                    code="IMAGE_TOO_LARGE",
                    title="Uploaded image exceeds maximum size",
                    detail=f"Each uploaded image must be at most {cfg.max_image_bytes} bytes (5 MiB).",
                    violations=[
                        {
                            "field": f"photos[{idx}]",
                            "code": "IMAGE_TOO_LARGE",
                            "message": "Image exceeds 5 MiB limit.",
                        }
                    ],
                )
            total_bytes += len(raw_bytes)
            if total_bytes > cfg.max_total_upload_bytes:
                raise AIProblemError(
                    status=413,
                    code="PAYLOAD_TOO_LARGE",
                    title="Combined upload exceeds maximum size",
                    detail="Total uploaded images exceed the 26 MiB limit.",
                )
            images.append((raw_bytes, upload.content_type, _safe_filename(upload, idx)))

        clean_report_id = (reportId or "").strip() or None
        return runtime.predict_images(images, report_id=clean_report_id)

    return application


app = create_app()

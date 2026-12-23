"""CivicSignal AI FastAPI application — hybrid CPU ONNX classification + optional Gemini severity + MAD cost.

Endpoints:
- ``GET /ai/health``: Liveness check (returns exact ``{"status": "ok", "service": "ai-service"}``).
- ``GET /ai/ready``: Readiness probe (200 only when ONNX model & checksums are loaded and verified; 503 otherwise).
- ``GET /ai/models``: Model version, canonical classes, calibration temperature, confidence threshold, runtime config,
  optional Gemini severity provider status, cost catalog metadata, and documented limitations.
- ``POST /ai/classify``: Internal classification from 1..5 validated private MinIO object keys (with optional
  ``citizenCategoryCode`` disagreement check, optional Gemini severity, and optional MAD cost estimate).
- ``POST /ai/classify/upload``: Internal/local classification from 1..5 uploaded JPEG/PNG/WebP images.
- ``POST /ai/severity``: Internal optional Gemini-assisted severity + indicative MAD cost assessment.
- ``POST /ai/cost-estimate``: Indicative MAD repair cost estimation backed by configurable local catalog.

Strictly separate from ``ai-service/training/``. Does NOT auto-start the Issue #23 RabbitMQ worker.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .anonymizer import (
    PRIVACY_LIMITATIONS_NOTICE,
    allowed_approval_bases_for_mode,
)
from .cost_estimation import CostCatalog, LocalCostEstimator
from .duplicates import (
    GeminiDuplicateComparator,
    build_category_comparison,
    compare_exact_image_hashes,
    compute_image_sha256_hashes,
    compute_text_jaccard_similarity,
)
from .errors import AIProblemError, problem_response
from .model_runtime import ClassificationModelRuntime
from .schemas import (
    ClassifyByKeysRequest,
    ClassifyResponse,
    CostEstimateRequest,
    DuplicateComparisonRequest,
    ReadinessResponse,
    SeverityAssessmentRequest,
)
from .settings import (
    AISettings,
    CANONICAL_CLASS_ORDER,
    MODEL_ONLY_CATEGORIES,
    REPORT_CATEGORIES,
    REQUIRED_EXECUTION_PROVIDER,
    REQUIRED_GRAPH_OPTIMIZATION_LEVEL,
    load_settings,
)
from .severity import GeminiSeverityProvider, SeverityProvider
from .storage import MinioPhotoReader, PhotoObjectReader, validate_report_object_key


def _safe_filename(upload: UploadFile, index: int) -> str:
    raw = (upload.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not raw or raw in {".", ".."} or len(raw) > 255 or any(ord(c) < 32 for c in raw):
        return f"photo_{index}"
    return raw


def _attach_hybrid_assessments(
    result: dict[str, Any],
    *,
    raw_images: list[bytes],
    description: str | None,
    include_severity: bool,
    include_cost: bool,
    external_processing_approved: bool,
    external_approval_basis: str | None,
    severity_provider: SeverityProvider,
    cost_estimator: LocalCostEstimator,
) -> dict[str, Any]:
    """Attach optional Gemini severity and local MAD cost estimate without ever altering classification."""
    if not include_severity and not include_cost:
        return result

    severity_assessment = severity_provider.assess(
        images_bytes=raw_images,
        predicted_category=result["predictedCategory"]["code"],
        classification_confidence=result["predictedCategory"]["confidence"],
        citizen_category_code=result.get("citizenCategoryCode"),
        description=description,
        external_processing_approved=external_processing_approved,
        external_approval_basis=external_approval_basis,
    )
    result["severityAssessment"] = severity_assessment

    if severity_assessment.get("severity") in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
        result["predictedSeverity"] = {
            "level": severity_assessment["severity"],
            "confidence": None,  # Gemini is NOT empirically calibrated probability
            "calibrated": False,
            "provider": str(severity_assessment.get("provider") or "gemini"),
        }
        result["severityFallback"] = None
        reasons = [r for r in result["routing"]["manualReviewReasons"] if r != "SEVERITY_MODEL_UNAVAILABLE"]
        if "TEMPORARY_ASSISTED_SEVERITY_PROVIDER" not in reasons:
            reasons.append("TEMPORARY_ASSISTED_SEVERITY_PROVIDER")
        result["routing"]["manualReviewReasons"] = reasons
    else:
        result["predictedSeverity"] = None
        fallback_reason = str(severity_assessment.get("status") or "SEVERITY_UNAVAILABLE")
        result["severityFallback"] = {
            "available": False,
            "status": "MANUAL_REVIEW_REQUIRED",
            "reason": fallback_reason,
            "requiresManualReview": True,
        }
        if (
            fallback_reason == "EXTERNAL_PROCESSING_NOT_APPROVED"
            and "EXTERNAL_SEVERITY_PRIVACY_GATE" not in result["routing"]["manualReviewReasons"]
        ):
            result["routing"]["manualReviewReasons"].append("EXTERNAL_SEVERITY_PRIVACY_GATE")

    if include_cost:
        result["costEstimate"] = cost_estimator.estimate(
            intervention_type=severity_assessment.get("interventionType"),
            proposed_materials=severity_assessment.get("proposedMaterials"),
            missing_information=severity_assessment.get("missingInformation"),
            category_code=result["predictedCategory"]["code"],
        )

    # Non-rejection & human-in-the-loop invariants remain strictly enforced.
    result["routing"]["requiresManualReview"] = True
    result["routing"]["autoRejectReport"] = False
    return result


def create_app(
    settings: AISettings | None = None,
    *,
    photo_reader: PhotoObjectReader | None = None,
    severity_provider: SeverityProvider | None = None,
    cost_estimator: LocalCostEstimator | None = None,
    duplicate_comparator: GeminiDuplicateComparator | None = None,
) -> FastAPI:
    """Create a configured CivicSignal AI FastAPI instance with startup ONNX loading."""
    cfg = settings or load_settings()
    runtime = ClassificationModelRuntime(cfg)
    reader: PhotoObjectReader = photo_reader if photo_reader is not None else MinioPhotoReader(cfg)
    sev_provider: SeverityProvider = (
        severity_provider if severity_provider is not None else GeminiSeverityProvider(cfg)
    )
    dup_comparator: GeminiDuplicateComparator = (
        duplicate_comparator if duplicate_comparator is not None else GeminiDuplicateComparator(cfg)
    )
    if cost_estimator is not None:
        estimator = cost_estimator
    else:
        loaded_catalog: CostCatalog | None = None
        if cfg.cost_catalog_path.is_file():
            try:
                loaded_catalog = CostCatalog.load(cfg.cost_catalog_path)
            except (OSError, ValueError):
                loaded_catalog = None
        estimator = LocalCostEstimator(loaded_catalog, allow_demo_fallback=cfg.cost_allow_demo_fallback)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        runtime.load_startup_bundle()
        yield

    application = FastAPI(
        title="CivicSignal AI",
        version="0.3.0",
        lifespan=lifespan,
    )
    application.state.settings = cfg
    application.state.runtime = runtime
    application.state.photo_reader = reader
    application.state.severity_provider = sev_provider
    application.state.cost_estimator = estimator
    application.state.duplicate_comparator = dup_comparator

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
        minio_ready = reader.is_configured if isinstance(reader, MinioPhotoReader) else True
        return ReadinessResponse(
            modelVersion=meta.model_version,
            executionProvider=meta.execution_provider,
            graphOptimizationLevel=meta.graph_optimization_level,
            checksumsVerified=meta.checksums_verified,
            severityAvailable=sev_provider.is_enabled,
            severityProvider=sev_provider.provider_name if sev_provider.is_enabled else "none",
            costCatalogVersion=estimator.catalog.catalog_version if estimator.catalog else None,
            minioConfigured=minio_ready,
        )

    @application.get("/ai/models", tags=["models"])
    def models_info() -> dict[str, Any]:
        minio_ready = reader.is_configured if isinstance(reader, MinioPhotoReader) else True
        allowed_bases = sorted(allowed_approval_bases_for_mode(cfg.external_processing_mode))
        sev_block = {
            "available": sev_provider.is_enabled,
            "provider": sev_provider.provider_name if sev_provider.is_enabled else "none",
            "model": getattr(sev_provider, "model_name", None) if sev_provider.is_enabled else None,
            "externalProcessingMode": cfg.external_processing_mode,
            "isTemporaryAssistedProvider": True,
            "calibratedProbability": False,
            "issue21DedicatedModelPending": True,
            "externalApprovalRequired": True,
            "allowedApprovalBases": allowed_bases,
            "privacyLimitations": PRIVACY_LIMITATIONS_NOTICE,
            "status": "ASSISTED_PROVIDER_ENABLED" if sev_provider.is_enabled else "MANUAL_REVIEW_REQUIRED",
            "reason": (
                "Optional temporary Gemini severity provider enabled; manual review still required."
                if sev_provider.is_enabled
                else "SEVERITY_MODEL_NOT_IMPLEMENTED"
            ),
        }
        cost_block = {
            "available": estimator.catalog is not None,
            "currency": estimator.catalog.currency if estimator.catalog else "MAD",
            "catalogVersion": estimator.catalog.catalog_version if estimator.catalog else None,
            "catalogType": estimator.catalog.catalog_type if estimator.catalog else "UNAVAILABLE",
            "isDemonstrationEstimate": estimator.catalog.is_demonstration if estimator.catalog else True,
            "authoritativeMarketPrices": estimator.catalog.authoritative_market_prices if estimator.catalog else False,
            "approvedBudget": False,
        }
        dup_block = {
            "enabled": cfg.duplicate_detection_enabled,
            "radiusMeters": cfg.duplicate_radius_meters,
            "timeWindowDays": cfg.duplicate_time_window_days,
            "maxCandidates": cfg.duplicate_max_candidates,
            "exactImageHashing": "SHA-256",
            "geminiComparisonEnabled": dup_comparator.is_enabled,
            "geminiModel": dup_comparator.model_name if dup_comparator.is_enabled else None,
            "dualReportApprovalRequired": True,
            "externalProcessingMode": cfg.external_processing_mode,
            "allowedApprovalBases": allowed_bases,
            "calibratedProbability": False,
            "requiresManualReview": True,
            "autoMergeOrReject": False,
        }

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
                "severity": sev_block,
                "costEstimation": cost_block,
                "duplicateDetection": dup_block,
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
            "severity": sev_block,
            "costEstimation": cost_block,
            "duplicateDetection": dup_block,
            "storage": {"privateMinioConfigured": minio_ready},
        }

    def _load_validated_minio_images(
        image_keys: list[str], report_id_str: str | None
    ) -> tuple[list[tuple[bytes, str | None, str]], list[bytes]]:
        if len(image_keys) > cfg.max_images_per_request:
            raise AIProblemError(
                status=400,
                code="INVALID_IMAGE_COUNT",
                title="Too many image keys",
                detail=f"At most {cfg.max_images_per_request} image keys are allowed per request.",
            )
        seen_keys: set[str] = set()
        validated_keys: list[str] = []
        for key in image_keys:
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
        raw_list: list[bytes] = []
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
            raw_list.append(raw_bytes)
        return images, raw_list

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
        images, raw_list = _load_validated_minio_images(payload.imageKeys, report_id_str)
        result = runtime.predict_images(
            images,
            report_id=report_id_str,
            citizen_category_code=payload.citizenCategoryCode,
        )
        return _attach_hybrid_assessments(
            result,
            raw_images=raw_list,
            description=payload.description,
            include_severity=payload.includeSeverity,
            include_cost=payload.includeCostEstimate,
            external_processing_approved=payload.externalProcessingApproved,
            external_approval_basis=payload.externalProcessingApprovalBasis,
            severity_provider=sev_provider,
            cost_estimator=estimator,
        )

    @application.post("/ai/classify/upload", tags=["classification"], response_model=ClassifyResponse)
    async def classify_upload(
        photos: list[UploadFile] = File(..., description="1 to 5 JPEG, PNG, or WebP report photos (max 5 MiB each)."),
        reportId: str | None = Form(default=None),
        citizenCategoryCode: str | None = Form(default=None),
        description: str | None = Form(default=None),
        includeSeverity: bool = Form(default=False),
        includeCostEstimate: bool = Form(default=False),
        externalProcessingApproved: bool = Form(default=False),
        externalProcessingApprovalBasis: str | None = Form(default=None),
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
        raw_list: list[bytes] = []
        total_bytes = 0
        for idx, upload in enumerate(photos):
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
            raw_list.append(raw_bytes)

        clean_report_id = (reportId or "").strip() or None
        result = runtime.predict_images(
            images,
            report_id=clean_report_id,
            citizen_category_code=citizenCategoryCode,
        )
        return _attach_hybrid_assessments(
            result,
            raw_images=raw_list,
            description=description,
            include_severity=includeSeverity,
            include_cost=includeCostEstimate,
            external_processing_approved=externalProcessingApproved,
            external_approval_basis=externalProcessingApprovalBasis,
            severity_provider=sev_provider,
            cost_estimator=estimator,
        )

    @application.post("/ai/severity", tags=["severity"])
    def assess_severity(payload: SeverityAssessmentRequest) -> dict[str, Any]:
        report_id_str = str(payload.reportId) if payload.reportId is not None else None
        _, raw_list = _load_validated_minio_images(payload.imageKeys, report_id_str)
        assessment = sev_provider.assess(
            images_bytes=raw_list,
            predicted_category=payload.predictedCategory,
            classification_confidence=payload.classificationConfidence,
            citizen_category_code=payload.citizenCategoryCode,
            description=payload.description,
            external_processing_approved=payload.externalProcessingApproved,
            external_approval_basis=payload.externalProcessingApprovalBasis,
        )
        cost = (
            estimator.estimate(
                intervention_type=assessment.get("interventionType"),
                proposed_materials=assessment.get("proposedMaterials"),
                missing_information=assessment.get("missingInformation"),
                category_code=payload.predictedCategory,
            )
            if payload.includeCostEstimate
            else None
        )
        return {
            "reportId": report_id_str,
            "predictedCategory": {
                "code": payload.predictedCategory,
                "confidence": payload.classificationConfidence,
            },
            "severityAssessment": assessment,
            "costEstimate": cost,
        }

    @application.post("/ai/cost-estimate", tags=["cost"])
    def cost_estimate(payload: CostEstimateRequest) -> dict[str, Any]:
        est = estimator.estimate(
            intervention_type=payload.interventionType,
            proposed_materials=payload.proposedMaterials,
            missing_information=payload.missingInformation,
            category_code=payload.categoryCode,
        )
        if payload.reportId is not None:
            est["reportId"] = str(payload.reportId)
        return est

    @application.post("/ai/similarity", tags=["duplicates"])
    def compare_similarity(payload: DuplicateComparisonRequest) -> dict[str, Any]:
        if payload.sourceReportId == payload.candidateReportId:
            raise AIProblemError(
                status=400,
                code="INVALID_REQUEST",
                title="Self-comparison is not allowed",
                detail="sourceReportId and candidateReportId must reference distinct reports.",
            )
        src_raw: list[bytes] = []
        cand_raw: list[bytes] = []
        if payload.sourceImageKeys:
            _, src_raw = _load_validated_minio_images(payload.sourceImageKeys, str(payload.sourceReportId))
        if payload.candidateImageKeys:
            _, cand_raw = _load_validated_minio_images(payload.candidateImageKeys, str(payload.candidateReportId))

        hash_evidence = compare_exact_image_hashes(
            compute_image_sha256_hashes(src_raw),
            compute_image_sha256_hashes(cand_raw),
        )
        cat_cmp = build_category_comparison(
            source_citizen_category=payload.sourceCategoryCode,
            source_predicted_category=None,
            candidate_category=payload.candidateCategoryCode,
            candidate_citizen_category=payload.candidateCategoryCode,
        )
        text_sim = compute_text_jaccard_similarity(payload.sourceDescription, payload.candidateDescription)
        gemini_cmp = dup_comparator.compare(
            source_images=src_raw,
            candidate_images=cand_raw,
            source_description=payload.sourceDescription,
            candidate_description=payload.candidateDescription,
            source_category=payload.sourceCategoryCode,
            candidate_category=payload.candidateCategoryCode,
            distance_meters=payload.distanceMeters,
            time_difference_seconds=payload.timeDifferenceSeconds,
            exact_image_match=hash_evidence["exactImageMatch"],
            source_external_approved=payload.sourceExternalProcessingApproved,
            source_approval_basis=payload.sourceExternalProcessingApprovalBasis,
            candidate_external_approved=payload.candidateExternalProcessingApproved,
            candidate_approval_basis=payload.candidateExternalProcessingApprovalBasis,
        )
        return {
            "sourceReportId": str(payload.sourceReportId),
            "candidateReportId": str(payload.candidateReportId),
            "distanceMeters": round(payload.distanceMeters, 2),
            "timeDifferenceSeconds": payload.timeDifferenceSeconds,
            "categoryComparison": cat_cmp,
            "exactImageMatch": hash_evidence["exactImageMatch"],
            "matchedHashCount": hash_evidence["matchedHashCount"],
            "exactImageEvidence": hash_evidence,
            "textSimilarity": text_sim,
            "geminiAssessment": gemini_cmp.get("assessment"),
            "geminiStatus": gemini_cmp.get("status"),
            "geminiComparison": gemini_cmp,
            "modelVersion": cfg.gemini_model if gemini_cmp.get("status") == "ASSESSED" else "local_postgis_sha256_v1",
            "requiresManualReview": True,
        }

    return application


app = create_app()

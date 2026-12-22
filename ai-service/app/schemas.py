"""Pydantic schemas for CivicSignal hybrid AI HTTP endpoints."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

CategoryCode = Literal["POTHOLE", "WASTE", "STREETLIGHT", "OTHER"]
SeverityCode = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
ExternalApprovalBasis = Literal["SYNTHETIC_FIXTURE", "MANUALLY_REVIEWED_NON_SENSITIVE"]


class ClassifyByKeysRequest(BaseModel):
    """Internal classification request using private MinIO report photo object keys."""

    reportId: UUID | None = Field(
        default=None,
        description="Optional report UUID; when provided, every imageKey must match reports/{reportId}/...",
    )
    imageKeys: list[str] = Field(
        ...,
        min_length=1,
        max_length=5,
        description="1 to 5 unique private MinIO object keys for the report.",
    )
    citizenCategoryCode: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=1000)
    includeSeverity: bool = False
    includeCostEstimate: bool = False
    externalProcessingApproved: bool = Field(
        default=False,
        description=(
            "Explicit opt-in approval required before external Gemini processing (fail-closed default: false). "
            "Approve only non-sensitive synthetic or manually reviewed fixtures."
        ),
    )
    externalProcessingApprovalBasis: ExternalApprovalBasis | None = Field(
        default=None,
        description="Required when externalProcessingApproved=true: SYNTHETIC_FIXTURE or MANUALLY_REVIEWED_NON_SENSITIVE.",
    )


class SeverityAssessmentRequest(BaseModel):
    """Internal request for optional Gemini-assisted severity & indicative MAD cost estimation."""

    reportId: UUID | None = None
    imageKeys: list[str] = Field(..., min_length=1, max_length=5)
    predictedCategory: CategoryCode
    classificationConfidence: float = Field(..., ge=0.0, le=1.0)
    citizenCategoryCode: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=1000)
    includeCostEstimate: bool = True
    externalProcessingApproved: bool = Field(
        default=False,
        description="Explicit opt-in approval required before external Gemini processing (fail-closed default: false).",
    )
    externalProcessingApprovalBasis: ExternalApprovalBasis | None = Field(
        default=None,
        description="Required when externalProcessingApproved=true: SYNTHETIC_FIXTURE or MANUALLY_REVIEWED_NON_SENSITIVE.",
    )


class CostEstimateRequest(BaseModel):
    """Request for local indicative MAD repair cost estimation (API-CONTRACTS.md /ai/cost-estimate)."""

    reportId: UUID | None = None
    interventionType: str | None = Field(default=None, max_length=64)
    categoryCode: CategoryCode | None = None
    proposedMaterials: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    missingInformation: list[str] = Field(default_factory=list, max_length=15)


class DuplicateComparisonRequest(BaseModel):
    """Internal request for duplicate comparison between a source report and a candidate report (/ai/similarity)."""

    sourceReportId: UUID
    candidateReportId: UUID
    sourceImageKeys: list[str] = Field(default_factory=list, max_length=5)
    candidateImageKeys: list[str] = Field(default_factory=list, max_length=5)
    sourceDescription: str | None = Field(default=None, max_length=1000)
    candidateDescription: str | None = Field(default=None, max_length=1000)
    sourceCategoryCode: str | None = Field(default=None, max_length=64)
    candidateCategoryCode: str | None = Field(default=None, max_length=64)
    distanceMeters: float = Field(..., ge=0.0, le=50000.0)
    timeDifferenceSeconds: int = Field(default=0, ge=0)
    sourceExternalProcessingApproved: bool = False
    sourceExternalProcessingApprovalBasis: ExternalApprovalBasis | None = None
    candidateExternalProcessingApproved: bool = False
    candidateExternalProcessingApprovalBasis: ExternalApprovalBasis | None = None


class PredictedCategory(BaseModel):
    code: CategoryCode
    confidence: float = Field(..., ge=0.0, le=1.0)


class PredictedSeverity(BaseModel):
    level: SeverityCode
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    calibrated: bool = False
    provider: str = "gemini"


class CategoryDisagreement(BaseModel):
    hasCitizenSelection: bool
    citizenCategoryCode: str | None = None
    predictedCategoryCode: CategoryCode
    classificationConfidence: float = Field(..., ge=0.0, le=1.0)
    disagreement: bool
    disagreementType: Literal["NONE", "NO_CITIZEN_SELECTION", "MODEL_PREDICTED_OTHER", "CATEGORY_MISMATCH"]
    meetsConfidenceThreshold: bool


class SeverityFallback(BaseModel):
    """Contract-compatible manual-review fallback while Issue #21 severity estimation is separate."""

    available: Literal[False] = False
    status: Literal["MANUAL_REVIEW_REQUIRED"] = "MANUAL_REVIEW_REQUIRED"
    reason: str = "SEVERITY_MODEL_NOT_IMPLEMENTED"
    requiresManualReview: Literal[True] = True


class ClassificationRouting(BaseModel):
    isReportCategory: bool
    confidenceThreshold: float = Field(..., gt=0.0, le=1.0)
    meetsConfidenceThreshold: bool
    photoDisagreement: bool
    classificationRequiresManualReview: bool
    requiresManualReview: bool
    manualReviewReasons: list[str]
    autoRejectReport: Literal[False] = False
    suggestedWorkflowAction: Literal["AWAITING_VALIDATION"] = "AWAITING_VALIDATION"


class PerImageClassification(BaseModel):
    imageIndex: int
    imageRef: str
    detectedContentType: str
    width: int
    height: int
    sizeBytes: int
    predictedCategory: PredictedCategory
    probabilities: dict[CategoryCode, float]
    isReportCategory: bool
    meetsConfidenceThreshold: bool
    requiresManualReview: bool


class ClassifyResponse(BaseModel):
    """Classification response aligned with CivicSignal API-CONTRACTS.md."""

    reportId: str | None = None
    modelVersion: str
    citizenCategoryCode: str | None = None
    predictedCategory: PredictedCategory
    categoryDisagreement: CategoryDisagreement | None = None
    predictedSeverity: PredictedSeverity | None = None
    severityFallback: SeverityFallback | None = None
    severityAssessment: dict[str, Any] | None = None
    costEstimate: dict[str, Any] | None = None
    probabilities: dict[CategoryCode, float]
    routing: ClassificationRouting
    aggregationMethod: Literal["mean_calibrated_probabilities"] = "mean_calibrated_probabilities"
    imageCount: int = Field(..., ge=1, le=5)
    perImagePredictions: list[PerImageClassification]
    inferenceLatencyMs: float = Field(..., ge=0.0)
    runtime: dict[str, str | float]


class ReadinessResponse(BaseModel):
    status: Literal["ready"] = "ready"
    service: Literal["ai-service"] = "ai-service"
    ready: Literal[True] = True
    modelVersion: str
    executionProvider: str
    graphOptimizationLevel: str
    checksumsVerified: bool
    severityAvailable: bool = False
    severityProvider: str = "none"
    costCatalogVersion: str | None = None
    minioConfigured: bool

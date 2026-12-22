"""Pydantic schemas for CivicSignal internal AI classification HTTP endpoints."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

CategoryCode = Literal["POTHOLE", "WASTE", "STREETLIGHT", "OTHER"]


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


class PredictedCategory(BaseModel):
    code: CategoryCode
    confidence: float = Field(..., ge=0.0, le=1.0)


class SeverityFallback(BaseModel):
    """Contract-compatible manual-review fallback while Issue #21 severity estimation is separate."""

    available: Literal[False] = False
    status: Literal["MANUAL_REVIEW_REQUIRED"] = "MANUAL_REVIEW_REQUIRED"
    reason: Literal["SEVERITY_MODEL_NOT_IMPLEMENTED"] = "SEVERITY_MODEL_NOT_IMPLEMENTED"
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
    predictedCategory: PredictedCategory
    predictedSeverity: None = None
    severityFallback: SeverityFallback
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
    severityAvailable: Literal[False] = False
    minioConfigured: bool

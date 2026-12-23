"""RabbitMQ v1 event parsing and builders for CivicSignal Issue #23 AI worker.

Strict contract compliance:
- Validates inbound ``ReportCreated`` v1 envelope & payload (including optional ``citizenCategoryCode``).
- Produces deterministic UUIDv5 ``eventId`` per ``(sourceEventId, modelVersion)`` for safe replay/idempotency.
- NEVER invents severity when unavailable (emits ``predictedSeverity: null`` + structured fallback).
- NEVER invents fake embedding references (emits ``imageEmbeddingReference: null`` while Issue #22 is separate).
- Preserves ``autoRejectReport: false`` and ``OTHER`` model-only rules.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from dataclasses import dataclass
from typing import Any

AI_EVENT_NAMESPACE = uuid.UUID("7f31a752-9d2c-44a4-a7be-7a1bb10cc201")
MAX_ATTEMPTS = 3


class InvalidEventError(ValueError):
    """Raised when an inbound AMQP message violates the v1 ReportCreated contract."""


@dataclass(frozen=True)
class ParsedReportCreated:
    event_id: str
    report_id: str
    correlation_id: str
    user_id: str
    image_keys: tuple[str, ...]
    description: str
    citizen_category_code: str | None
    attempt: int
    raw_body: bytes
    latitude: float = 0.0
    longitude: float = 0.0
    created_at: str = ""
    external_processing_approved: bool = False
    external_approval_basis: str | None = None


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise InvalidEventError(msg)


def _require_uuid(obj: dict[str, Any], key: str) -> str:
    val = obj.get(key)
    _require(isinstance(val, str) and bool(val.strip()), f"Missing or blank UUID field: {key}")
    parsed = uuid.UUID(val)
    _require(str(parsed).lower() == val.lower(), f"Non-canonical UUID field: {key}")
    return str(parsed)


def _require_nonblank_str(obj: dict[str, Any], key: str) -> str:
    val = obj.get(key)
    _require(isinstance(val, str) and bool(val.strip()), f"Missing or blank string field: {key}")
    return val


def parse_report_created_message(
    *,
    body: bytes,
    content_type: str | None,
    delivery_mode: int | None,
    message_id: str | None,
    headers: dict[str, Any] | None,
    exchange: str,
    routing_key: str,
) -> ParsedReportCreated:
    """Parse and strictly validate an inbound ``ReportCreated`` AMQP delivery."""
    _require(content_type == "application/json", "Unsupported AMQP content_type")
    _require(delivery_mode == 2, "AMQP delivery_mode must be persistent (2)")
    _require(0 < len(body) <= 1_000_000, "Invalid message body size")

    try:
        root = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidEventError("Malformed JSON body") from exc
    _require(isinstance(root, dict), "Envelope must be JSON object")

    event_id = _require_uuid(root, "eventId")
    correlation_id = _require_uuid(root, "correlationId")
    if root.get("causationId") is not None:
        _require_uuid(root, "causationId")
    _require(message_id is not None and event_id.lower() == message_id.lower(), "message_id must match eventId")
    _require(root.get("schemaVersion") == 1, "Only schemaVersion=1 is supported")
    _require(root.get("eventType") == "ReportCreated", "AI consumer accepts only ReportCreated")
    _require(root.get("producer") == "report-service", "Unexpected producer for ReportCreated")
    _require_nonblank_str(root, "occurredAt")

    data = root.get("data")
    _require(isinstance(data, dict), "Envelope data must be an object")
    report_id = _require_uuid(data, "reportId")
    user_id = _require_uuid(data, "userId")
    description = _require_nonblank_str(data, "description")
    _require(len(description) <= 1000, "Description exceeds 1000 characters")
    created_at = _require_nonblank_str(data, "createdAt")
    raw_lat = data.get("latitude")
    raw_lon = data.get("longitude")
    _require(isinstance(raw_lat, (int, float)) and not isinstance(raw_lat, bool) and -90.0 <= float(raw_lat) <= 90.0, "Invalid latitude")
    _require(isinstance(raw_lon, (int, float)) and not isinstance(raw_lon, bool) and -180.0 <= float(raw_lon) <= 180.0, "Invalid longitude")
    latitude = float(raw_lat)
    longitude = float(raw_lon)

    keys = data.get("imageKeys")
    _require(isinstance(keys, list) and 1 <= len(keys) <= 5, "imageKeys must contain 1 to 5 items")
    seen: set[str] = set()
    clean_keys: list[str] = []
    for k in keys:
        _require(isinstance(k, str) and bool(k.strip()) and k not in seen, "Duplicate or invalid imageKey")
        seen.add(k)
        clean_keys.append(k)

    raw_cat = data.get("citizenCategoryCode")
    if raw_cat is None:
        raw_cat = data.get("categoryCode")
    citizen_cat = str(raw_cat).strip().upper() if isinstance(raw_cat, str) and raw_cat.strip() else None

    raw_ext_approved = data.get("externalProcessingApproved")
    external_approved = raw_ext_approved is True
    raw_ext_basis = data.get("externalProcessingApprovalBasis")
    external_basis = (
        str(raw_ext_basis).strip().upper()
        if isinstance(raw_ext_basis, str) and raw_ext_basis.strip()
        else None
    )

    raw_attempt = (headers or {}).get("civicsignal-attempt")
    attempt = 1 if raw_attempt is None else int(raw_attempt)
    _require(1 <= attempt <= MAX_ATTEMPTS, f"Attempt out of range: {attempt}")
    if exchange == "civicsignal.events":
        _require(attempt == 1 and routing_key == "report.created", "Invalid initial exchange/routing key")
    else:
        _require(
            exchange == "civicsignal.retry.return"
            and routing_key in {"ai", "ai-analysis"}
            and attempt >= 2,
            "Invalid retry return exchange/routing key",
        )

    return ParsedReportCreated(
        event_id=event_id,
        report_id=report_id,
        correlation_id=correlation_id,
        user_id=user_id,
        image_keys=tuple(clean_keys),
        description=description,
        citizen_category_code=citizen_cat,
        attempt=attempt,
        raw_body=body,
        latitude=latitude,
        longitude=longitude,
        created_at=created_at,
        external_processing_approved=external_approved,
        external_approval_basis=external_basis,
    )


def deterministic_result_event_id(source_event_id: str, model_version: str, event_type: str) -> str:
    """Allocate one stable UUIDv5 per logical analysis outcome for idempotent retries."""
    return str(uuid.uuid5(AI_EVENT_NAMESPACE, f"{event_type}:{source_event_id}:{model_version}"))


def build_analysis_completed_envelope(
    *,
    source_event: ParsedReportCreated,
    classification_result: dict[str, Any],
    severity_assessment: dict[str, Any] | None = None,
    cost_estimate: dict[str, Any] | None = None,
    duplicate_result: dict[str, Any] | None = None,
    content_hashes: dict[str, Any] | None = None,
    reassessment: bool = False,
    approval_id: str | None = None,
    external_processing_mode: str | None = None,
) -> dict[str, Any]:
    """Build a validated v1 ``AIAnalysisCompleted`` event envelope without inventing severity."""
    model_version = str(classification_result["modelVersion"])
    event_id = deterministic_result_event_id(source_event.event_id, model_version, "AIAnalysisCompleted")
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Never invent severity; emit explicit null when severity is unavailable/disabled.
    predicted_severity: dict[str, Any] | None = None
    if isinstance(severity_assessment, dict) and severity_assessment.get("severity") in {
        "LOW",
        "MEDIUM",
        "HIGH",
        "CRITICAL",
    }:
        predicted_severity = {
            "level": severity_assessment["severity"],
            "confidence": None,  # Gemini is NOT empirically calibrated probability
            "calibrated": False,
            "provider": str(severity_assessment.get("provider") or "gemini"),
        }

    routing = dict(classification_result.get("routing") or {})
    reasons = list(routing.get("manualReviewReasons") or [])
    if predicted_severity is not None and "SEVERITY_MODEL_UNAVAILABLE" in reasons:
        reasons = [r for r in reasons if r != "SEVERITY_MODEL_UNAVAILABLE"]
        reasons.append("TEMPORARY_ASSISTED_SEVERITY_PROVIDER")
    elif predicted_severity is None:
        if (
            isinstance(severity_assessment, dict)
            and severity_assessment.get("status") == "EXTERNAL_PROCESSING_NOT_APPROVED"
            and "EXTERNAL_SEVERITY_PRIVACY_GATE" not in reasons
        ):
            reasons.append("EXTERNAL_SEVERITY_PRIVACY_GATE")
        if "SEVERITY_MODEL_UNAVAILABLE" not in reasons:
            reasons.append("SEVERITY_MODEL_UNAVAILABLE")

    dup_possible = bool((duplicate_result or {}).get("possibleDuplicate", False))
    dup_similar = list((duplicate_result or {}).get("similarReports") or [])
    dup_candidates = list((duplicate_result or {}).get("duplicateCandidates") or [])
    if dup_possible and "POSSIBLE_DUPLICATE_DETECTED" not in reasons:
        reasons.append("POSSIBLE_DUPLICATE_DETECTED")

    data: dict[str, Any] = {
        "reportId": source_event.report_id,
        "predictedCategory": classification_result["predictedCategory"],
        "predictedSeverity": predicted_severity,
        "imageEmbeddingReference": None,  # Issue #22 uses PostGIS + SHA-256 + Gemini (no EfficientNet embeddings)
        "possibleDuplicate": dup_possible,
        "similarReports": dup_similar,
        "modelVersion": model_version,
        # Additive hybrid AI fields (additionalProperties=true in v1 schema)
        "citizenCategoryCode": source_event.citizen_category_code,
        "categoryDisagreement": classification_result.get("categoryDisagreement"),
        "severityAssessment": severity_assessment,
        "costEstimate": cost_estimate,
        "duplicateCandidates": dup_candidates,
        "duplicateDetectionStatus": (duplicate_result or {}).get("status", "SKIPPED"),
        "requiresManualReview": True,
        "manualReviewReasons": list(dict.fromkeys(reasons)),
        "autoRejectReport": False,
    }
    if isinstance(content_hashes, dict):
        data["contentHashes"] = content_hashes
    if reassessment:
        data["reassessment"] = True
        if approval_id:
            data["approvalId"] = approval_id
    if isinstance(external_processing_mode, str) and external_processing_mode.strip():
        data["externalProcessingMode"] = external_processing_mode.strip().upper()

    return {
        "eventId": event_id,
        "eventType": "AIAnalysisCompleted",
        "schemaVersion": 1,
        "occurredAt": now_utc,
        "producer": "ai-service",
        "correlationId": source_event.correlation_id,
        "causationId": source_event.event_id,
        "data": data,
    }


def build_analysis_failed_envelope(
    *,
    source_event: ParsedReportCreated,
    reason: str,
    attempts: int,
) -> dict[str, Any]:
    """Build a validated v1 ``AIAnalysisFailed`` event envelope when bounded retries exhaust."""
    bounded_attempts = max(1, min(MAX_ATTEMPTS, int(attempts)))
    event_id = deterministic_result_event_id(source_event.event_id, "failed", "AIAnalysisFailed")
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    clean_reason = (reason or "AI analysis failed").strip()[:500]
    return {
        "eventId": event_id,
        "eventType": "AIAnalysisFailed",
        "schemaVersion": 1,
        "occurredAt": now_utc,
        "producer": "ai-service",
        "correlationId": source_event.correlation_id,
        "causationId": source_event.event_id,
        "data": {
            "reportId": source_event.report_id,
            "reason": clean_reason,
            "attempts": bounded_attempts,
        },
    }

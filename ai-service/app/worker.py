"""Opt-in asynchronous RabbitMQ AI worker for CivicSignal Issue #23.

Design & reliability guarantees:
- NEVER auto-started by FastAPI/Uvicorn and NEVER touches the persistent RabbitMQ backlog during tests.
- Consumes strictly ``ReportCreated`` events from ``civicsignal.ai.events`` (or a configurable disposable test queue).
- Loads private report photos from MinIO with strict key/reportId validation.
- Runs local CPU EfficientNet-B0 ONNX classification (``CPUExecutionProvider``, ``ORT_ENABLE_EXTENDED``).
- Compares prediction against ``citizenCategoryCode`` without overwriting or auto-rejecting.
- Optionally invokes Gemini Flash severity assessment (disabled by default; fails safely to manual review).
- Calculates local indicative MAD repair costs when supported by evidence.
- Publishes validated v1 ``AIAnalysisCompleted`` (with nullable severity — never invented!) or ``AIAnalysisFailed``
  using publisher confirms (``confirm_delivery``).
- Enforces durable/SQLite idempotency by ``eventId``, bounded 3 total attempts (``civicsignal.retry`` ``ai.2``/``ai.3``),
  explicit manual ``basic_ack`` / ``basic_reject(requeue=False)`` for DLQ routing, and wall-clock timeout handling.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .anonymizer import (
    ALLOWED_EXTERNAL_APPROVAL_BASES,
    ApprovedSyntheticFixtureRegistry,
    allowed_approval_bases_for_mode,
    compute_description_sha256,
)
from .cost_estimation import CostCatalog, LocalCostEstimator
from .duplicates import (
    DuplicateDetectionService,
    GeminiDuplicateComparator,
    ReportNearbyClient,
    sign_ai_workload_jwt,
)
from .errors import AIProblemError
from .events import (
    InvalidEventError,
    MAX_ATTEMPTS,
    ParsedReportCreated,
    build_analysis_completed_envelope,
    build_analysis_failed_envelope,
    parse_report_created_message,
)
from .model_runtime import ClassificationModelRuntime
from .settings import AISettings, load_settings
from .severity import (
    GeminiSeverityProvider,
    SeverityProvider,
    build_unavailable_severity_assessment,
)
from .storage import MinioPhotoReader, PhotoObjectReader, validate_report_object_key

import httpx

LOG = logging.getLogger("civicsignal.ai.worker")


@dataclass(frozen=True)
class LedgerRecord:
    event_id: str
    body_hash: str
    attempt: int
    disposition: str
    result_routing_key: str | None
    result_body: str | None


class EventLedger:
    """SQLite-backed idempotent delivery attempt & cached-result ledger (supports ``:memory:``)."""

    def __init__(self, db_path: Path | None = None) -> None:
        target = str(db_path) if db_path is not None else ":memory:"
        if db_path is not None:
            db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(target, check_same_thread=False)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_delivery_attempts (
                event_id TEXT PRIMARY KEY,
                body_hash TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                disposition TEXT NOT NULL,
                result_routing_key TEXT,
                result_body TEXT,
                updated_at REAL NOT NULL
            )
            """
        )
        self._conn.commit()

    def get(self, event_id: str) -> LedgerRecord | None:
        row = self._conn.execute(
            """
            SELECT event_id, body_hash, attempt, disposition, result_routing_key, result_body
            FROM ai_delivery_attempts WHERE event_id = ?
            """,
            (event_id,),
        ).fetchone()
        if row is None:
            return None
        return LedgerRecord(*row)

    def claim(self, event_id: str, body_hash: str, attempt: int) -> None:
        self._conn.execute(
            """
            INSERT INTO ai_delivery_attempts(event_id, body_hash, attempt, disposition, updated_at)
            VALUES (?, ?, ?, 'RUNNING', ?)
            ON CONFLICT(event_id) DO UPDATE SET
                attempt = excluded.attempt,
                disposition = 'RUNNING',
                updated_at = excluded.updated_at
            """,
            (event_id, body_hash, int(attempt), time.time()),
        )
        self._conn.commit()

    def mark(
        self,
        event_id: str,
        disposition: str,
        *,
        result_routing_key: str | None = None,
        result_body: str | None = None,
    ) -> None:
        self._conn.execute(
            """
            UPDATE ai_delivery_attempts
            SET disposition = ?,
                result_routing_key = COALESCE(?, result_routing_key),
                result_body = COALESCE(?, result_body),
                updated_at = ?
            WHERE event_id = ?
            """,
            (disposition, result_routing_key, result_body, time.time(), event_id),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


class MessageBrokerChannel(Protocol):
    """Minimal AMQP channel abstraction (satisfied by real pika adapter and unit-test fakes)."""

    def get_one(self, queue: str) -> dict[str, Any] | None: ...

    def publish(
        self,
        *,
        exchange: str,
        routing_key: str,
        body: bytes,
        message_id: str,
        attempt: int,
    ) -> None: ...

    def ack(self, delivery_tag: int) -> None: ...

    def reject(self, delivery_tag: int, *, requeue: bool = False) -> None: ...


class PikaBrokerChannel:
    """Real RabbitMQ channel using pika with publisher confirms enabled."""

    def __init__(self, settings: AISettings) -> None:
        import pika

        creds = pika.PlainCredentials(settings.rabbitmq_user, settings.rabbitmq_password)
        params = pika.ConnectionParameters(
            host=settings.rabbitmq_host,
            port=settings.rabbitmq_port,
            virtual_host=settings.rabbitmq_vhost,
            credentials=creds,
            blocked_connection_timeout=10,
            socket_timeout=10,
        )
        self._connection = pika.BlockingConnection(params)
        self._channel = self._connection.channel()
        self._channel.confirm_delivery()

    def get_one(self, queue: str) -> dict[str, Any] | None:
        method, props, body = self._channel.basic_get(queue=queue, auto_ack=False)
        if method is None:
            return None
        return {
            "delivery_tag": method.delivery_tag,
            "exchange": method.exchange,
            "routing_key": method.routing_key,
            "content_type": props.content_type,
            "delivery_mode": props.delivery_mode,
            "message_id": props.message_id,
            "headers": dict(props.headers or {}),
            "body": body,
        }

    def publish(
        self,
        *,
        exchange: str,
        routing_key: str,
        body: bytes,
        message_id: str,
        attempt: int,
    ) -> None:
        import pika

        props = pika.BasicProperties(
            content_type="application/json",
            delivery_mode=2,
            message_id=message_id,
            headers={"civicsignal-attempt": int(attempt)},
        )
        self._channel.basic_publish(
            exchange=exchange,
            routing_key=routing_key,
            body=body,
            properties=props,
            mandatory=True,
        )

    def ack(self, delivery_tag: int) -> None:
        self._channel.basic_ack(delivery_tag=delivery_tag, multiple=False)

    def reject(self, delivery_tag: int, *, requeue: bool = False) -> None:
        self._channel.basic_reject(delivery_tag=delivery_tag, requeue=requeue)

    def close(self) -> None:
        try:
            self._connection.close()
        except Exception:  # noqa: BLE001
            pass


class WorkflowReassessmentReader(Protocol):
    """Source of operator-approved external AI reassessment tasks (HTTP client or unit-test fake)."""

    def fetch_pending(self, *, limit: int = 5) -> dict[str, Any]: ...


class WorkflowReassessmentClient:
    """RS256 machine-authenticated HTTP client polling Workflow for operator-approved reassessments."""

    def __init__(self, settings: AISettings) -> None:
        self._settings = settings

    @property
    def is_configured(self) -> bool:
        return bool(
            self._settings.workflow_service_url
            and self._settings.ai_workload_private_jwk_file is not None
            and self._settings.ai_workload_private_jwk_file.is_file()
        )

    def fetch_pending(self, *, limit: int = 5) -> dict[str, Any]:
        if not self.is_configured or self._settings.ai_workload_private_jwk_file is None:
            return {"tasks": [], "approvedCandidates": {}}
        token = sign_ai_workload_jwt(
            self._settings.ai_workload_private_jwk_file,
            scope="workflow:ai-reassessment",
            audience="civicsignal-workflow-ai",
        )
        resp = httpx.get(
            f"{self._settings.workflow_service_url}/internal/workflow/external-ai-requests/pending",
            params={"limit": str(max(1, min(20, int(limit))))},
            headers={"Authorization": f"Bearer {token}"},
            timeout=self._settings.workflow_timeout_seconds,
        )
        resp.raise_for_status()
        body = resp.json()
        return body if isinstance(body, dict) else {"tasks": [], "approvedCandidates": {}}


class AIAnalysisWorker:
    """Processes ``ReportCreated`` messages with bounded retries, idempotency, and safe fallbacks."""

    def __init__(
        self,
        *,
        settings: AISettings,
        runtime: ClassificationModelRuntime,
        photo_reader: PhotoObjectReader,
        severity_provider: SeverityProvider,
        cost_estimator: LocalCostEstimator,
        ledger: EventLedger,
        duplicate_service: DuplicateDetectionService | None = None,
        approved_registry: ApprovedSyntheticFixtureRegistry | None = None,
    ) -> None:
        self._settings = settings
        self._runtime = runtime
        self._photo_reader = photo_reader
        self._severity = severity_provider
        self._cost = cost_estimator
        self._ledger = ledger
        self._duplicates = duplicate_service
        self._approved_registry = approved_registry

    def _run_analysis_pipeline(self, event: ParsedReportCreated) -> dict[str, Any]:
        images: list[tuple[bytes, str | None, str]] = []
        raw_bytes_list: list[bytes] = []
        total_bytes = 0
        for key in event.image_keys:
            clean = validate_report_object_key(key, expected_report_id=event.report_id)
            raw_bytes, content_type = self._photo_reader.fetch_photo(
                clean, max_bytes=self._settings.max_image_bytes
            )
            total_bytes += len(raw_bytes)
            if total_bytes > self._settings.max_total_upload_bytes:
                raise AIProblemError(
                    status=413,
                    code="PAYLOAD_TOO_LARGE",
                    title="Combined images exceed limit",
                    detail="Combined report images exceed 26 MiB limit.",
                )
            images.append((raw_bytes, content_type, clean))
            raw_bytes_list.append(raw_bytes)

        classification = self._runtime.predict_images(
            images,
            report_id=event.report_id,
            citizen_category_code=event.citizen_category_code,
        )

        source_hashes = [hashlib.sha256(raw).hexdigest() for raw in raw_bytes_list if raw]
        content_hashes = {
            "photoSha256s": sorted(source_hashes),
            "descriptionSha256": compute_description_sha256(event.description),
        }

        # Optional Gemini severity assessment: strictly fail-closed unless the active worker policy
        # permits external Gemini AND either:
        # (a) the event itself carries explicit approval with a basis allowed by AI_EXTERNAL_PROCESSING_MODE
        #     (in MANUAL_APPROVAL: SYNTHETIC_FIXTURE / MANUALLY_REVIEWED_NON_SENSITIVE;
        #      in ACADEMIC_AUTO: also ACADEMIC_TEST_PARTICIPANT_CONSENT from informed test participants), OR
        # (b) EVERY uploaded photo SHA-256 AND the exact normalized description match an operator-supplied
        #     approved synthetic fixture manifest. Declined or unapproved submissions fail closed while
        #     preserving local EfficientNet classification and manual severity fallback.
        allowed_bases = allowed_approval_bases_for_mode(self._settings.external_processing_mode)
        allow_external = False
        approval_basis: str | None = None
        if (
            self._settings.worker_allow_external_gemini
            or self._settings.external_processing_mode == "ACADEMIC_AUTO"
        ):
            if (
                event.external_processing_approved is True
                and event.external_approval_basis in allowed_bases
            ):
                allow_external = True
                approval_basis = event.external_approval_basis
            elif self._approved_registry is not None and self._settings.worker_allow_external_gemini:
                allow_external, approval_basis = self._approved_registry.match(source_hashes, event.description)
        severity_assessment = self._severity.assess(
            images_bytes=raw_bytes_list,
            predicted_category=classification["predictedCategory"]["code"],
            classification_confidence=classification["predictedCategory"]["confidence"],
            citizen_category_code=event.citizen_category_code,
            description=event.description,
            external_processing_approved=allow_external,
            external_approval_basis=approval_basis if allow_external else None,
        )

        # Indicative MAD cost estimation (only when supported by evidence; safe unavailable fallback)
        cost_estimate = self._cost.estimate(
            intervention_type=severity_assessment.get("interventionType"),
            proposed_materials=severity_assessment.get("proposedMaterials"),
            missing_information=severity_assessment.get("missingInformation"),
            category_code=classification["predictedCategory"]["code"],
        )

        # Issue #22 duplicate detection: completely isolated so any failure NEVER blocks report processing!
        duplicate_result: dict[str, Any] = {
            "enabled": self._settings.duplicate_detection_enabled,
            "possibleDuplicate": False,
            "similarReports": [],
            "duplicateCandidates": [],
            "status": "SKIPPED",
        }
        if self._duplicates is not None and self._settings.duplicate_detection_enabled:
            try:
                duplicate_result = self._duplicates.detect_for_report(
                    report_id=event.report_id,
                    latitude=event.latitude,
                    longitude=event.longitude,
                    created_at=event.created_at,
                    source_images=raw_bytes_list,
                    source_description=event.description,
                    source_citizen_category=event.citizen_category_code,
                    source_predicted_category=classification["predictedCategory"]["code"],
                    source_external_approved=allow_external,
                    source_approval_basis=approval_basis if allow_external else None,
                )
            except Exception as exc:  # noqa: BLE001
                LOG.warning(
                    "Duplicate detection failed for report %s (%s); preserving classification/severity/cost.",
                    event.report_id,
                    type(exc).__name__,
                )
                duplicate_result = {
                    "enabled": True,
                    "possibleDuplicate": False,
                    "similarReports": [],
                    "duplicateCandidates": [],
                    "status": "FAILED_SAFELY",
                }

        return build_analysis_completed_envelope(
            source_event=event,
            classification_result=classification,
            severity_assessment=severity_assessment,
            cost_estimate=cost_estimate,
            duplicate_result=duplicate_result,
            content_hashes=content_hashes,
            external_processing_mode=self._settings.external_processing_mode,
        )

    def _run_approved_reassessment_pipeline(
        self,
        *,
        task: dict[str, Any],
        approved_candidates: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        """Run hash-verified authorized Gemini reassessment without altering EfficientNet or weakening privacy."""
        report_id = str(task["reportId"])
        approval_id = str(task["approvalId"])
        request_event_id = str(task.get("requestEventId") or approval_id)
        approval_basis = str(task.get("approvalBasis") or "").strip().upper()
        approved_photos = sorted(
            str(h).strip().lower()
            for h in (task.get("approvedPhotoSha256s") or [])
            if isinstance(h, str) and len(h.strip()) == 64
        )
        approved_desc_hash = str(task.get("approvedDescriptionSha256") or "").strip().lower()
        description = str(task.get("description") or "")
        image_keys = tuple(str(k) for k in (task.get("imageKeys") or []) if isinstance(k, str) and k.strip())
        citizen_cat = task.get("citizenCategoryCode")

        synthetic_event = ParsedReportCreated(
            event_id=request_event_id,
            report_id=report_id,
            correlation_id=report_id,
            user_id=str(task.get("userId") or report_id),
            image_keys=image_keys,
            description=description,
            citizen_category_code=str(citizen_cat).strip().upper() if isinstance(citizen_cat, str) and citizen_cat.strip() else None,
            attempt=1,
            raw_body=b"{}",
            latitude=float(task.get("latitude", 0.0)),
            longitude=float(task.get("longitude", 0.0)),
            created_at=str(task.get("createdAt") or ""),
            external_processing_approved=True,
            external_approval_basis=approval_basis,
        )

        images: list[tuple[bytes, str | None, str]] = []
        raw_bytes_list: list[bytes] = []
        total_bytes = 0
        for key in image_keys:
            clean = validate_report_object_key(key, expected_report_id=report_id)
            raw_bytes, content_type = self._photo_reader.fetch_photo(clean, max_bytes=self._settings.max_image_bytes)
            total_bytes += len(raw_bytes)
            if total_bytes > self._settings.max_total_upload_bytes:
                raise AIProblemError(
                    status=413,
                    code="PAYLOAD_TOO_LARGE",
                    title="Combined images exceed limit",
                    detail="Combined report images exceed 26 MiB limit.",
                )
            images.append((raw_bytes, content_type, clean))
            raw_bytes_list.append(raw_bytes)

        classification = self._runtime.predict_images(
            images,
            report_id=report_id,
            citizen_category_code=synthetic_event.citizen_category_code,
        )

        live_photo_hashes = sorted(hashlib.sha256(raw).hexdigest() for raw in raw_bytes_list if raw)
        live_desc_hash = compute_description_sha256(description)
        content_hashes = {
            "photoSha256s": live_photo_hashes,
            "descriptionSha256": live_desc_hash,
        }

        hashes_match = (
            bool(approved_photos)
            and live_photo_hashes == approved_photos
            and len(approved_desc_hash) == 64
            and live_desc_hash == approved_desc_hash
            and approval_basis in ALLOWED_EXTERNAL_APPROVAL_BASES
        )

        if not hashes_match:
            LOG.warning(
                "External AI approval invalidated for report %s (approvalId=%s): live content hashes differ from reviewed hashes.",
                report_id,
                approval_id,
            )
            severity_assessment = build_unavailable_severity_assessment(
                status="APPROVAL_INVALIDATED_CONTENT_CHANGED",
                diagnostic_code="APPROVAL_INVALIDATED_CONTENT_CHANGED",
                failure_stage="privacy_gate",
                reason=(
                    "Le contenu du signalement a été modifié après son approbation ; l’autorisation d’analyse externe "
                    "a été invalidée automatiquement. Une nouvelle revue manuelle est requise."
                ),
                provider="gemini",
                model=self._settings.gemini_model,
                missing_information=[
                    "Revoir les photographies et la description actuelles avant toute nouvelle approbation."
                ],
                external_processing_approved=False,
                external_approval_basis=None,
            )
            cost_estimate = self._cost.estimate(
                intervention_type="INSPECTION_ONLY",
                proposed_materials=[],
                missing_information=severity_assessment.get("missingInformation"),
                category_code=classification["predictedCategory"]["code"],
            )
            return build_analysis_completed_envelope(
                source_event=synthetic_event,
                classification_result=classification,
                severity_assessment=severity_assessment,
                cost_estimate=cost_estimate,
                duplicate_result={"enabled": False, "possibleDuplicate": False, "similarReports": [], "duplicateCandidates": [], "status": "SKIPPED"},
                content_hashes=content_hashes,
                reassessment=True,
                approval_id=approval_id,
                external_processing_mode=self._settings.external_processing_mode,
            )

        allow_external = bool(self._settings.worker_allow_external_gemini)
        severity_assessment = self._severity.assess(
            images_bytes=raw_bytes_list,
            predicted_category=classification["predictedCategory"]["code"],
            classification_confidence=classification["predictedCategory"]["confidence"],
            citizen_category_code=synthetic_event.citizen_category_code,
            description=description,
            external_processing_approved=allow_external,
            external_approval_basis=approval_basis if allow_external else None,
        )
        cost_estimate = self._cost.estimate(
            intervention_type=severity_assessment.get("interventionType"),
            proposed_materials=severity_assessment.get("proposedMaterials"),
            missing_information=severity_assessment.get("missingInformation"),
            category_code=classification["predictedCategory"]["code"],
        )

        duplicate_result: dict[str, Any] = {
            "enabled": self._settings.duplicate_detection_enabled,
            "possibleDuplicate": False,
            "similarReports": [],
            "duplicateCandidates": [],
            "status": "SKIPPED",
        }
        if self._duplicates is not None and self._settings.duplicate_detection_enabled:
            try:
                duplicate_result = self._duplicates.detect_for_report(
                    report_id=report_id,
                    latitude=synthetic_event.latitude,
                    longitude=synthetic_event.longitude,
                    created_at=synthetic_event.created_at,
                    source_images=raw_bytes_list,
                    source_description=description,
                    source_citizen_category=synthetic_event.citizen_category_code,
                    source_predicted_category=classification["predictedCategory"]["code"],
                    source_external_approved=allow_external,
                    source_approval_basis=approval_basis if allow_external else None,
                    extra_approved_candidates=approved_candidates,
                )
            except Exception as exc:  # noqa: BLE001
                LOG.warning(
                    "Duplicate detection failed during reassessment for report %s (%s); preserving severity/cost.",
                    report_id,
                    type(exc).__name__,
                )
                duplicate_result = {
                    "enabled": True,
                    "possibleDuplicate": False,
                    "similarReports": [],
                    "duplicateCandidates": [],
                    "status": "FAILED_SAFELY",
                }

        return build_analysis_completed_envelope(
            source_event=synthetic_event,
            classification_result=classification,
            severity_assessment=severity_assessment,
            cost_estimate=cost_estimate,
            duplicate_result=duplicate_result,
            content_hashes=content_hashes,
            reassessment=True,
            approval_id=approval_id,
            external_processing_mode=self._settings.external_processing_mode,
        )

    def poll_reassessment_once(
        self,
        channel: MessageBrokerChannel,
        reader: WorkflowReassessmentReader,
        *,
        limit: int = 5,
    ) -> str | None:
        """Poll Workflow for operator-approved reassessment tasks and publish v1 AIAnalysisCompleted."""
        payload = reader.fetch_pending(limit=limit)
        tasks = payload.get("tasks") or []
        approved_candidates = payload.get("approvedCandidates") or {}
        if not tasks:
            return None

        for task in tasks:
            req_id = str(task.get("requestEventId") or task.get("approvalId") or "").strip()
            if not req_id:
                continue
            ledger_key = f"reassess:{req_id}"
            prior = self._ledger.get(ledger_key)
            if prior is not None and prior.disposition == "DONE":
                continue

            body_hash = hashlib.sha256(json.dumps(task, sort_keys=True).encode("utf-8")).hexdigest()
            self._ledger.claim(ledger_key, body_hash, 1)
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    fut = pool.submit(
                        self._run_approved_reassessment_pipeline,
                        task=task,
                        approved_candidates=approved_candidates,
                    )
                    completed_env = fut.result(timeout=self._settings.worker_job_timeout_seconds)
                payload_bytes = json.dumps(completed_env, separators=(",", ":")).encode("utf-8")
                channel.publish(
                    exchange="civicsignal.events",
                    routing_key="ai.analysis.completed",
                    body=payload_bytes,
                    message_id=completed_env["eventId"],
                    attempt=1,
                )
                self._ledger.mark(
                    ledger_key,
                    "DONE",
                    result_routing_key="ai.analysis.completed",
                    result_body=payload_bytes.decode("utf-8"),
                )
                return "REASSESSMENT_DONE"
            except Exception as exc:  # noqa: BLE001
                LOG.warning("Approved reassessment failed for request %s (%s).", req_id, type(exc).__name__)
                self._ledger.mark(ledger_key, "FAILED")
                return "REASSESSMENT_FAILED"
        return None

    def _run_with_timeout(self, event: ParsedReportCreated) -> dict[str, Any]:
        with ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(self._run_analysis_pipeline, event)
            try:
                return fut.result(timeout=self._settings.worker_job_timeout_seconds)
            except FutureTimeoutError as exc:
                raise TimeoutError("AI analysis exceeded worker job timeout") from exc

    def _retry_or_dead(
        self,
        channel: MessageBrokerChannel,
        delivery_tag: int,
        event: ParsedReportCreated,
        reason: str,
        *,
        permanent: bool = False,
    ) -> str:
        if permanent or event.attempt >= MAX_ATTEMPTS:
            failed_env = build_analysis_failed_envelope(
                source_event=event,
                reason=reason,
                attempts=event.attempt,
            )
            failed_bytes = json.dumps(failed_env, separators=(",", ":")).encode("utf-8")
            channel.publish(
                exchange="civicsignal.events",
                routing_key="ai.analysis.failed",
                body=failed_bytes,
                message_id=failed_env["eventId"],
                attempt=1,
            )
            self._ledger.mark(
                event.event_id,
                "DEAD",
                result_routing_key="ai.analysis.failed",
                result_body=failed_bytes.decode("utf-8"),
            )
            channel.reject(delivery_tag, requeue=False)
            return "DEAD"

        next_attempt = event.attempt + 1
        self._ledger.mark(event.event_id, "RETRY")
        retry_prefix = (self._settings.worker_retry_prefix or "ai").strip() or "ai"
        channel.publish(
            exchange="civicsignal.retry",
            routing_key=f"{retry_prefix}.{next_attempt}",
            body=event.raw_body,
            message_id=event.event_id,
            attempt=next_attempt,
        )
        channel.ack(delivery_tag)
        return "RETRY"

    def poll_once(self, channel: MessageBrokerChannel, *, queue: str | None = None) -> str | None:
        """Consume and process at most one message. Returns outcome or ``None`` if queue empty."""
        msg = channel.get_one(queue or self._settings.worker_queue)
        if msg is None:
            return None

        tag = int(msg["delivery_tag"])
        try:
            event = parse_report_created_message(
                body=msg["body"],
                content_type=msg["content_type"],
                delivery_mode=msg["delivery_mode"],
                message_id=msg["message_id"],
                headers=msg["headers"],
                exchange=msg["exchange"],
                routing_key=msg["routing_key"],
            )
        except InvalidEventError:
            channel.reject(tag, requeue=False)
            return "REJECTED_MALFORMED"

        body_hash = hashlib.sha256(event.raw_body).hexdigest()
        prior = self._ledger.get(event.event_id)

        if prior is not None:
            if prior.body_hash != body_hash:
                channel.reject(tag, requeue=False)
                return "REJECTED_HASH_MISMATCH"
            if prior.disposition == "DONE":
                # Idempotent replay: ack duplicate delivery without re-running models or duplicating effects.
                channel.ack(tag)
                return "REPLAYED_DONE"
            if prior.disposition == "DEAD":
                channel.reject(tag, requeue=False)
                return "REJECTED_ALREADY_DEAD"
            if event.attempt < prior.attempt:
                channel.ack(tag)
                return "REPLAYED_STALE_ATTEMPT"
            if event.attempt > prior.attempt + 1:
                channel.reject(tag, requeue=False)
                return "REJECTED_INVALID_ATTEMPT"
            if event.attempt == prior.attempt and prior.disposition == "RUNNING":
                # Ambiguous crashed attempt -> retry or dead-letter within 3-attempt ceiling.
                return self._retry_or_dead(channel, tag, event, "Previous attempt crashed before completion")
        elif event.attempt != 1:
            channel.reject(tag, requeue=False)
            return "REJECTED_INVALID_FIRST_ATTEMPT"

        # Claim attempt BEFORE invoking inference or storage.
        self._ledger.claim(event.event_id, body_hash, event.attempt)

        try:
            completed_env = self._run_with_timeout(event)
            payload_bytes = json.dumps(completed_env, separators=(",", ":")).encode("utf-8")
            channel.publish(
                exchange="civicsignal.events",
                routing_key="ai.analysis.completed",
                body=payload_bytes,
                message_id=completed_env["eventId"],
                attempt=1,
            )
            self._ledger.mark(
                event.event_id,
                "DONE",
                result_routing_key="ai.analysis.completed",
                result_body=payload_bytes.decode("utf-8"),
            )
            channel.ack(tag)
            return "DONE"
        except AIProblemError as exc:
            # 4xx image/key/format errors are permanent (retrying will not fix a corrupt upload).
            is_permanent = 400 <= exc.status < 500
            return self._retry_or_dead(channel, tag, event, exc.code, permanent=is_permanent)
        except TimeoutError:
            return self._retry_or_dead(channel, tag, event, "ANALYSIS_TIMEOUT", permanent=False)
        except Exception:  # noqa: BLE001
            return self._retry_or_dead(channel, tag, event, "TRANSIENT_AI_ERROR", permanent=False)


def run_worker_forever(poll_interval_seconds: float = 1.0) -> None:
    """Explicit CLI entry point (`python -m app.worker`). Never started automatically by FastAPI."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    if not settings.rabbitmq_user or not settings.rabbitmq_password:
        raise RuntimeError("Configure AI_RABBITMQ_USER and AI_RABBITMQ_PASSWORD before starting the AI worker.")
    runtime = ClassificationModelRuntime(settings)
    runtime.load_startup_bundle()
    if not runtime.is_ready:
        raise RuntimeError(f"Classification ONNX bundle is not ready: {runtime.load_error_detail}")

    catalog = CostCatalog.load(settings.cost_catalog_path) if settings.cost_catalog_path.is_file() else None
    approved_registry = ApprovedSyntheticFixtureRegistry.from_file(settings.approved_synthetic_manifest_file)
    photo_reader = MinioPhotoReader(settings)
    nearby_client = ReportNearbyClient(settings)
    reassessment_client = WorkflowReassessmentClient(settings)
    dup_service = (
        DuplicateDetectionService(
            settings=settings,
            nearby_reader=nearby_client,
            photo_reader=photo_reader,
            comparator=GeminiDuplicateComparator(settings),
            approved_registry=approved_registry,
        )
        if settings.duplicate_detection_enabled and nearby_client.is_configured
        else None
    )
    worker = AIAnalysisWorker(
        settings=settings,
        runtime=runtime,
        photo_reader=photo_reader,
        severity_provider=GeminiSeverityProvider(settings),
        cost_estimator=LocalCostEstimator(catalog, allow_demo_fallback=settings.cost_allow_demo_fallback),
        ledger=EventLedger(settings.worker_state_db),
        duplicate_service=dup_service,
        approved_registry=approved_registry,
    )

    LOG.info(
        "Starting CivicSignal AI worker on queue '%s' (retry_prefix=%s, mode=%s, model=%s, gemini_enabled=%s, duplicate_gemini_enabled=%s, approved_fixtures=%d, workflow_reassessment=%s)",
        settings.worker_queue,
        settings.worker_retry_prefix,
        settings.external_processing_mode,
        runtime.metadata.model_version if runtime.metadata else "unknown",
        settings.gemini_enabled,
        settings.duplicate_gemini_enabled,
        len(approved_registry),
        reassessment_client.is_configured,
    )
    channel = PikaBrokerChannel(settings)
    try:
        while True:
            outcome = worker.poll_once(channel)
            if outcome is not None:
                LOG.info("Processed message with outcome=%s", outcome)
                continue
            if reassessment_client.is_configured:
                try:
                    re_outcome = worker.poll_reassessment_once(channel, reassessment_client)
                    if re_outcome is not None:
                        LOG.info("Processed approved reassessment with outcome=%s", re_outcome)
                        continue
                except Exception as exc:  # noqa: BLE001
                    LOG.warning("Workflow reassessment poll failed (%s).", type(exc).__name__)
            time.sleep(poll_interval_seconds)
    except KeyboardInterrupt:
        LOG.info("AI worker interrupted; shutting down cleanly.")
    finally:
        channel.close()


if __name__ == "__main__":
    run_worker_forever()

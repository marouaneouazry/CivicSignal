"""ONNX CPU model bundle loader, checksum verifier, and calibrated multi-photo inference runtime.

Design invariants:
- Runs strictly on CPU via ``onnxruntime`` (zero PyTorch, GPU, Gemini, or external API dependencies).
- Explicitly pins ``CPUExecutionProvider`` and ``ORT_ENABLE_EXTENDED`` to match Issue #20 export parity.
- Verifies ``artifact_checksums.sha256`` and schema/model compatibility before marking ready.
- Applies calibration ``temperature`` and validation-selected ``confidenceThreshold`` from ``model_metadata.json``.
- Preserves canonical category order ``("POTHOLE", "WASTE", "STREETLIGHT", "OTHER")``.
- ``OTHER`` is strictly model-only; uncertain or ``OTHER`` predictions route to manual review and NEVER auto-reject.
- Never fabricates severity predictions; exposes a contract-compatible manual-review fallback while Issue #21 is separate.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import onnxruntime as ort

from .errors import AIProblemError
from .preprocessing import PreprocessingSpec, decode_and_preprocess_image
from .settings import (
    AISettings,
    CANONICAL_CLASS_ORDER,
    CLASS_TO_IDX,
    MODEL_ONLY_CATEGORIES,
    REPORT_CATEGORIES,
    REQUIRED_EXECUTION_PROVIDER,
    REQUIRED_GRAPH_OPTIMIZATION_LEVEL,
)

REQUIRED_ARTIFACT_FILES: tuple[str, ...] = (
    "model.onnx",
    "class_mapping.json",
    "preprocessing.json",
    "model_metadata.json",
)
CHECKSUMS_FILENAME = "artifact_checksums.sha256"


class ArtifactValidationError(RuntimeError):
    """Raised when model artifacts are missing, corrupted, checksum-mismatched, or incompatible."""


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_artifact_checksums(model_dir: Path, required_files: Sequence[str] = REQUIRED_ARTIFACT_FILES) -> dict[str, str]:
    """Verify SHA-256 digests listed in ``artifact_checksums.sha256``."""
    checksums_path = model_dir / CHECKSUMS_FILENAME
    if not checksums_path.is_file():
        raise ArtifactValidationError(f"Missing required checksum manifest: {CHECKSUMS_FILENAME}")

    verified: dict[str, str] = {}
    for line_no, raw_line in enumerate(checksums_path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) != 2:
            raise ArtifactValidationError(f"Malformed checksum entry at line {line_no}")
        expected_hash, filename = parts[0].strip().lower(), parts[1].strip()
        if len(expected_hash) != 64 or any(c not in "0123456789abcdef" for c in expected_hash):
            raise ArtifactValidationError(f"Invalid SHA-256 digest format at line {line_no}")
        rel = Path(filename)
        if rel.is_absolute() or ".." in rel.parts or len(rel.parts) != 1:
            raise ArtifactValidationError(f"Unsafe filename in checksum manifest: {filename!r}")
        target = model_dir / filename
        if not target.is_file():
            raise ArtifactValidationError(f"Checksum manifest references missing file: {filename}")
        actual_hash = _sha256_file(target)
        if actual_hash != expected_hash:
            raise ArtifactValidationError(f"SHA-256 checksum mismatch for artifact: {filename}")
        verified[filename] = actual_hash

    missing_from_manifest = [f for f in required_files if f not in verified]
    if missing_from_manifest:
        raise ArtifactValidationError(
            f"Checksum manifest does not cover required artifact(s): {', '.join(missing_from_manifest)}"
        )
    return verified


def _load_json_object(path: Path, name: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ArtifactValidationError(f"Could not parse {name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ArtifactValidationError(f"{name} must contain a JSON object")
    return data


def evaluate_category_disagreement(
    *,
    citizen_category_code: str | None,
    predicted_category_code: str,
    confidence: float,
    confidence_threshold: float,
) -> dict[str, Any]:
    """Compare citizen-selected category against EfficientNet prediction without overwriting either."""
    clean_citizen = (citizen_category_code or "").strip().upper() or None
    if clean_citizen is None:
        return {
            "hasCitizenSelection": False,
            "citizenCategoryCode": None,
            "predictedCategoryCode": predicted_category_code,
            "classificationConfidence": round(float(confidence), 6),
            "disagreement": False,
            "disagreementType": "NO_CITIZEN_SELECTION",
            "meetsConfidenceThreshold": float(confidence) >= float(confidence_threshold),
        }
    if predicted_category_code == "OTHER":
        return {
            "hasCitizenSelection": True,
            "citizenCategoryCode": clean_citizen,
            "predictedCategoryCode": predicted_category_code,
            "classificationConfidence": round(float(confidence), 6),
            "disagreement": True,
            "disagreementType": "MODEL_PREDICTED_OTHER",
            "meetsConfidenceThreshold": float(confidence) >= float(confidence_threshold),
        }
    disagrees = clean_citizen != predicted_category_code
    return {
        "hasCitizenSelection": True,
        "citizenCategoryCode": clean_citizen,
        "predictedCategoryCode": predicted_category_code,
        "classificationConfidence": round(float(confidence), 6),
        "disagreement": disagrees,
        "disagreementType": "CATEGORY_MISMATCH" if disagrees else "NONE",
        "meetsConfidenceThreshold": float(confidence) >= float(confidence_threshold),
    }


def _softmax_temperature(logits: np.ndarray, temperature: float) -> np.ndarray:
    """Numerically stable row-wise softmax with scalar temperature T > 0."""
    scaled = logits.astype(np.float64) / float(temperature)
    shifted = scaled - np.max(scaled, axis=1, keepdims=True)
    exps = np.exp(shifted)
    probs = exps / np.sum(exps, axis=1, keepdims=True)
    return probs


@dataclass(frozen=True)
class LoadedBundleMetadata:
    model_version: str
    architecture: str
    dataset_version: str
    classes: tuple[str, ...]
    temperature: float
    confidence_threshold: float
    preprocessing: PreprocessingSpec
    checksums_verified: bool
    verified_hashes: dict[str, str]
    execution_provider: str
    graph_optimization_level: str
    onnxruntime_version: str
    input_name: str
    output_name: str
    onnx_parity: dict[str, Any] | None
    dataset_limitations: list[str]
    source_licenses: list[dict[str, str]]
    dataset_provenance_notes: list[str]


class ClassificationModelRuntime:
    """Thread-safe ONNX Runtime CPU classifier loaded once at application startup."""

    def __init__(self, settings: AISettings) -> None:
        self._settings = settings
        self._session: ort.InferenceSession | None = None
        self._meta: LoadedBundleMetadata | None = None
        self._load_error_code: str | None = None
        self._load_error_detail: str | None = None

    @property
    def is_ready(self) -> bool:
        return self._session is not None and self._meta is not None

    @property
    def metadata(self) -> LoadedBundleMetadata | None:
        return self._meta

    @property
    def load_error_code(self) -> str | None:
        return self._load_error_code

    @property
    def load_error_detail(self) -> str | None:
        return self._load_error_detail

    def load_startup_bundle(self) -> None:
        """Load, checksum-verify, validate, and warmup the ONNX classification bundle once."""
        self._session = None
        self._meta = None
        self._load_error_code = None
        self._load_error_detail = None

        model_dir = self._settings.model_dir
        if model_dir is None:
            self._load_error_code = "MODEL_DIR_NOT_CONFIGURED"
            self._load_error_detail = "AI_MODEL_DIR is not configured; classification inference is not ready."
            if self._settings.fail_fast_on_missing_model:
                raise ArtifactValidationError(self._load_error_detail)
            return

        try:
            self._load_from_directory(model_dir)
        except ArtifactValidationError as exc:
            self._load_error_code = "MODEL_ARTIFACT_INVALID"
            self._load_error_detail = str(exc)
            if self._settings.fail_fast_on_missing_model:
                raise
        except Exception as exc:  # noqa: BLE001
            self._load_error_code = "MODEL_LOAD_FAILED"
            self._load_error_detail = "Failed to initialize ONNX Runtime CPU inference session."
            if self._settings.fail_fast_on_missing_model:
                raise ArtifactValidationError(self._load_error_detail) from exc

    def _load_from_directory(self, model_dir: Path) -> None:
        if not model_dir.is_dir():
            raise ArtifactValidationError("Configured model artifact directory does not exist.")

        missing = [fname for fname in REQUIRED_ARTIFACT_FILES if not (model_dir / fname).is_file()]
        if missing:
            raise ArtifactValidationError(f"Missing required artifact file(s): {', '.join(missing)}")

        verified_hashes: dict[str, str] = {}
        if self._settings.verify_checksums:
            verified_hashes = verify_artifact_checksums(model_dir, REQUIRED_ARTIFACT_FILES)

        class_map = _load_json_object(model_dir / "class_mapping.json", "class_mapping.json")
        preproc_raw = _load_json_object(model_dir / "preprocessing.json", "preprocessing.json")
        meta_raw = _load_json_object(model_dir / "model_metadata.json", "model_metadata.json")

        # Validate canonical class order & non-rejection policy
        canonical = tuple(class_map.get("canonical_order") or ())
        if canonical != CANONICAL_CLASS_ORDER:
            raise ArtifactValidationError(
                f"class_mapping.json canonical_order mismatch (expected {CANONICAL_CLASS_ORDER})"
            )
        if class_map.get("class_to_idx") != CLASS_TO_IDX:
            raise ArtifactValidationError("class_mapping.json class_to_idx does not match canonical indices")
        if class_map.get("auto_reject_on_other_or_low_confidence") is not False:
            raise ArtifactValidationError("class_mapping.json must enforce auto_reject_on_other_or_low_confidence=false")
        if "OTHER" not in set(class_map.get("model_only_categories") or []):
            raise ArtifactValidationError("class_mapping.json must mark OTHER as model-only")
        if "OTHER" in set(class_map.get("report_categories") or []):
            raise ArtifactValidationError("class_mapping.json must not include OTHER in report_categories")

        # Validate preprocessing contract
        try:
            preproc_spec = PreprocessingSpec.from_artifact_dict(preproc_raw)
        except ValueError as exc:
            raise ArtifactValidationError(str(exc)) from exc

        # Validate model metadata & runtime contract
        model_version = str(meta_raw.get("model_version") or "").strip()
        if not model_version:
            raise ArtifactValidationError("model_metadata.json missing non-empty model_version")
        if str(class_map.get("model_version") or "").strip() not in {"", model_version}:
            raise ArtifactValidationError("model_version mismatch between model_metadata.json and class_mapping.json")
        if str(preproc_raw.get("model_version") or "").strip() not in {"", model_version}:
            raise ArtifactValidationError("model_version mismatch between model_metadata.json and preprocessing.json")

        runtime_contract = meta_raw.get("inference_runtime_contract")
        if isinstance(runtime_contract, dict):
            ep = str(runtime_contract.get("execution_provider") or REQUIRED_EXECUTION_PROVIDER)
            opt_lvl = str(runtime_contract.get("graph_optimization_level") or REQUIRED_GRAPH_OPTIMIZATION_LEVEL)
            if ep != REQUIRED_EXECUTION_PROVIDER:
                raise ArtifactValidationError(
                    f"Unsupported execution_provider in model_metadata.json: {ep!r}"
                )
            if opt_lvl == "ORT_ENABLE_ALL":
                raise ArtifactValidationError(
                    "Artifact metadata specifies disallowed ORT_ENABLE_ALL optimization level"
                )

        inf_contract = meta_raw.get("inference_contract")
        if not isinstance(inf_contract, dict):
            raise ArtifactValidationError("model_metadata.json missing inference_contract object")
        if inf_contract.get("auto_reject_citizen_report") is not False:
            raise ArtifactValidationError("model_metadata.json must enforce auto_reject_citizen_report=false")

        raw_temp = inf_contract.get("temperature_scaling")
        raw_thr = inf_contract.get("recommended_confidence_threshold")
        if raw_temp is None or not isinstance(raw_temp, (int, float)) or not math.isfinite(float(raw_temp)) or float(raw_temp) <= 0.0:
            raise ArtifactValidationError("model_metadata.json missing valid positive temperature_scaling")
        if (
            raw_thr is None
            or not isinstance(raw_thr, (int, float))
            or not math.isfinite(float(raw_thr))
            or not (0.0 < float(raw_thr) <= 1.0)
        ):
            raise ArtifactValidationError(
                "model_metadata.json missing valid validation-selected recommended_confidence_threshold in (0, 1]"
            )
        temperature = float(raw_temp)
        confidence_threshold = float(raw_thr)

        # Build ONNX Runtime CPU session with explicit ORT_ENABLE_EXTENDED & CPUExecutionProvider
        sess_options = ort.SessionOptions()
        sess_options.graph_optimization_level = getattr(
            ort.GraphOptimizationLevel, REQUIRED_GRAPH_OPTIMIZATION_LEVEL
        )
        if self._settings.ort_intra_op_threads > 0:
            sess_options.intra_op_num_threads = self._settings.ort_intra_op_threads
        if self._settings.ort_inter_op_threads > 0:
            sess_options.inter_op_num_threads = self._settings.ort_inter_op_threads

        onnx_path = model_dir / "model.onnx"
        session = ort.InferenceSession(
            str(onnx_path),
            sess_options=sess_options,
            providers=[REQUIRED_EXECUTION_PROVIDER],
        )

        # Verify active execution provider and input/output tensor contracts
        active_providers = session.get_providers()
        if REQUIRED_EXECUTION_PROVIDER not in active_providers:
            raise ArtifactValidationError("ONNX Runtime failed to activate CPUExecutionProvider")

        inputs = session.get_inputs()
        outputs = session.get_outputs()
        if len(inputs) != 1 or len(outputs) != 1:
            raise ArtifactValidationError("ONNX model must expose exactly 1 input tensor and 1 output tensor")

        in_meta = inputs[0]
        out_meta = outputs[0]
        in_shape = list(in_meta.shape)
        out_shape = list(out_meta.shape)
        if len(in_shape) != 4 or in_shape[1:] != [3, preproc_spec.image_size, preproc_spec.image_size]:
            raise ArtifactValidationError(
                f"ONNX input shape {in_shape} incompatible with [B, 3, {preproc_spec.image_size}, {preproc_spec.image_size}]"
            )
        if len(out_shape) != 2 or out_shape[1] != len(CANONICAL_CLASS_ORDER):
            raise ArtifactValidationError(
                f"ONNX output shape {out_shape} incompatible with [B, {len(CANONICAL_CLASS_ORDER)}]"
            )

        # Warmup smoke inference to verify finite logits at startup
        dummy = np.zeros((1, 3, preproc_spec.image_size, preproc_spec.image_size), dtype=np.float32)
        warmup_out = session.run([out_meta.name], {in_meta.name: dummy})[0]
        if warmup_out.shape != (1, len(CANONICAL_CLASS_ORDER)) or not bool(np.all(np.isfinite(warmup_out))):
            raise ArtifactValidationError("ONNX model produced invalid or non-finite logits during startup check")

        limitations = list(meta_raw.get("dataset_limitations") or [])
        moroccan_note = (
            "Model has not yet been validated on independent Moroccan citizen urban photographs; "
            "independent local validation is required before production deployment."
        )
        if not any("moroccan" in item.lower() for item in limitations):
            limitations.append(moroccan_note)

        self._session = session
        self._meta = LoadedBundleMetadata(
            model_version=model_version,
            architecture=str(meta_raw.get("architecture") or "efficientnet_b0"),
            dataset_version=str(meta_raw.get("dataset_version") or "unknown"),
            classes=CANONICAL_CLASS_ORDER,
            temperature=temperature,
            confidence_threshold=confidence_threshold,
            preprocessing=preproc_spec,
            checksums_verified=self._settings.verify_checksums,
            verified_hashes=verified_hashes,
            execution_provider=REQUIRED_EXECUTION_PROVIDER,
            graph_optimization_level=REQUIRED_GRAPH_OPTIMIZATION_LEVEL,
            onnxruntime_version=str(getattr(ort, "__version__", "unknown")),
            input_name=in_meta.name,
            output_name=out_meta.name,
            onnx_parity=meta_raw.get("onnx_parity") if isinstance(meta_raw.get("onnx_parity"), dict) else None,
            dataset_limitations=limitations,
            source_licenses=list(meta_raw.get("source_licenses") or []),
            dataset_provenance_notes=list(meta_raw.get("dataset_provenance_notes") or []),
        )

    def predict_images(
        self,
        images: Sequence[tuple[bytes, str | None, str]],
        *,
        report_id: str | None = None,
        citizen_category_code: str | None = None,
    ) -> dict[str, Any]:
        """Validate, preprocess, and classify 1..5 images using CPU ONNX Runtime.

        Args:
            images: sequence of ``(raw_bytes, declared_content_type, image_ref)``.
            report_id: optional UUID string echoed in response.
        """
        if not self.is_ready or self._session is None or self._meta is None:
            raise AIProblemError(
                status=503,
                code="MODEL_UNAVAILABLE",
                title="Classification model is not ready",
                detail="The classification ONNX model bundle is not loaded or failed verification.",
            )

        if not images or len(images) > self._settings.max_images_per_request:
            raise AIProblemError(
                status=400,
                code="INVALID_IMAGE_COUNT",
                title="Invalid number of images",
                detail=f"Provide between 1 and {self._settings.max_images_per_request} images per classification request.",
                violations=[
                    {
                        "field": "photos",
                        "code": "INVALID_IMAGE_COUNT",
                        "message": f"Between 1 and {self._settings.max_images_per_request} images are required.",
                    }
                ],
            )

        meta = self._meta
        tensors: list[np.ndarray] = []
        image_infos: list[dict[str, Any]] = []
        for idx, (raw_bytes, content_type, _) in enumerate(images):
            chw, info = decode_and_preprocess_image(
                raw_bytes,
                meta.preprocessing,
                max_image_bytes=self._settings.max_image_bytes,
                max_image_pixels=self._settings.max_image_pixels,
                declared_content_type=content_type,
                field_name=f"photos[{idx}]",
            )
            tensors.append(chw)
            image_infos.append(info)

        batch = np.stack(tensors, axis=0).astype(np.float32, copy=False)

        t0 = time.perf_counter()
        try:
            logits = self._session.run([meta.output_name], {meta.input_name: batch})[0]
        except Exception as exc:  # noqa: BLE001
            raise AIProblemError(
                status=500,
                code="INFERENCE_ERROR",
                title="Model inference failed",
                detail="CPU ONNX Runtime failed while executing classification inference.",
            ) from exc
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        if logits.shape != (len(images), len(CANONICAL_CLASS_ORDER)) or not bool(np.all(np.isfinite(logits))):
            raise AIProblemError(
                status=500,
                code="INFERENCE_ERROR",
                title="Non-finite model output",
                detail="Model produced invalid or non-finite logits.",
            )

        probs = _softmax_temperature(logits, meta.temperature)
        if not bool(np.all(np.isfinite(probs))):
            raise AIProblemError(
                status=500,
                code="INFERENCE_ERROR",
                title="Non-finite calibrated probabilities",
                detail="Probability calibration produced invalid values.",
            )

        per_image_predictions: list[dict[str, Any]] = []
        confident_report_classes: set[str] = set()

        for idx, ((_, _, image_ref), info, row_probs) in enumerate(zip(images, image_infos, probs)):
            top_idx = int(np.argmax(row_probs))
            top_code = CANONICAL_CLASS_ORDER[top_idx]
            top_conf = max(0.0, min(1.0, float(row_probs[top_idx])))
            is_report = top_code in REPORT_CATEGORIES
            meets_thr = top_conf >= meta.confidence_threshold
            if is_report and meets_thr:
                confident_report_classes.add(top_code)

            per_image_predictions.append(
                {
                    "imageIndex": idx,
                    "imageRef": image_ref,
                    "detectedContentType": info["detectedContentType"],
                    "width": info["width"],
                    "height": info["height"],
                    "sizeBytes": info["sizeBytes"],
                    "predictedCategory": {
                        "code": top_code,
                        "confidence": round(top_conf, 6),
                    },
                    "probabilities": {
                        cat: round(float(row_probs[c_i]), 6) for c_i, cat in enumerate(CANONICAL_CLASS_ORDER)
                    },
                    "isReportCategory": is_report,
                    "meetsConfidenceThreshold": meets_thr,
                    "requiresManualReview": (not is_report) or (not meets_thr),
                }
            )

        # Deterministic, order-invariant multi-photo aggregation: mean of calibrated probabilities.
        agg_probs = np.mean(probs, axis=0)
        agg_probs = agg_probs / float(np.sum(agg_probs))
        agg_top_idx = int(np.argmax(agg_probs))
        agg_code = CANONICAL_CLASS_ORDER[agg_top_idx]
        agg_conf = max(0.0, min(1.0, float(agg_probs[agg_top_idx])))

        is_report_cat = agg_code in REPORT_CATEGORIES
        meets_threshold = agg_conf >= meta.confidence_threshold
        photo_disagreement = len(confident_report_classes) > 1
        disagreement_info = evaluate_category_disagreement(
            citizen_category_code=citizen_category_code,
            predicted_category_code=agg_code,
            confidence=agg_conf,
            confidence_threshold=meta.confidence_threshold,
        )

        manual_review_reasons: list[str] = []
        if not is_report_cat:
            manual_review_reasons.append("OTHER_MODEL_ONLY_CATEGORY")
        if not meets_threshold:
            manual_review_reasons.append("LOW_CONFIDENCE")
        if photo_disagreement:
            manual_review_reasons.append("MULTI_PHOTO_DISAGREEMENT")
        if disagreement_info["disagreement"]:
            manual_review_reasons.append("CATEGORY_DISAGREEMENT")

        classification_requires_review = bool(manual_review_reasons)
        # Missing severity model (Issue #21 is separate) ALWAYS requires manual staff review
        # via a contract-compatible fallback — NEVER fabricate a severity prediction.
        manual_review_reasons.append("SEVERITY_MODEL_UNAVAILABLE")

        return {
            "reportId": report_id,
            "modelVersion": meta.model_version,
            "citizenCategoryCode": disagreement_info["citizenCategoryCode"],
            "predictedCategory": {
                "code": agg_code,
                "confidence": round(agg_conf, 6),
            },
            "categoryDisagreement": disagreement_info,
            "predictedSeverity": None,
            "severityFallback": {
                "available": False,
                "status": "MANUAL_REVIEW_REQUIRED",
                "reason": "SEVERITY_MODEL_NOT_IMPLEMENTED",
                "requiresManualReview": True,
            },
            "probabilities": {
                cat: round(float(agg_probs[c_i]), 6) for c_i, cat in enumerate(CANONICAL_CLASS_ORDER)
            },
            "routing": {
                "isReportCategory": is_report_cat,
                "confidenceThreshold": round(meta.confidence_threshold, 4),
                "meetsConfidenceThreshold": meets_threshold,
                "photoDisagreement": photo_disagreement,
                "classificationRequiresManualReview": classification_requires_review,
                "requiresManualReview": True,
                "manualReviewReasons": manual_review_reasons,
                "autoRejectReport": False,
                "suggestedWorkflowAction": "AWAITING_VALIDATION",
            },
            "aggregationMethod": "mean_calibrated_probabilities",
            "imageCount": len(images),
            "perImagePredictions": per_image_predictions,
            "inferenceLatencyMs": latency_ms,
            "runtime": {
                "executionProvider": meta.execution_provider,
                "graphOptimizationLevel": meta.graph_optimization_level,
                "onnxruntimeVersion": meta.onnxruntime_version,
                "temperatureScaling": round(meta.temperature, 6),
            },
        }

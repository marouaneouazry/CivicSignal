"""Automated tests for CivicSignal Issue #22 FastAPI CPU ONNX classification inference.

Uses a disposable real ONNX opset-17 model synthesized in-memory (no committed weights,
no PyTorch or external API dependencies) executed through real ``onnxruntime.InferenceSession``
with ``CPUExecutionProvider`` and ``ORT_ENABLE_EXTENDED``.
"""

from __future__ import annotations

import hashlib
import http.server
import io
import json
import math
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

AI_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(AI_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_SERVICE_ROOT))

from app.main import create_app  # noqa: E402
from app.model_runtime import ArtifactValidationError, ClassificationModelRuntime  # noqa: E402
from app.preprocessing import PreprocessingSpec, decode_and_preprocess_image  # noqa: E402
from app.settings import AISettings, CANONICAL_CLASS_ORDER, CLASS_TO_IDX  # noqa: E402
from app.storage import build_s3v4_get_headers, validate_report_object_key  # noqa: E402


# ---------------------------------------------------------------------------
# Minimal pure-Python ONNX opset-17 ModelProto builder (no torch/onnx needed)
# Graph: pixel_values [B,3,224,224] -> GlobalAveragePool -> Flatten -> Gemm -> logits [B,4]
# ---------------------------------------------------------------------------

def _pb_varint(value: int) -> bytes:
    if value < 0:
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _pb_field_varint(field_num: int, value: int) -> bytes:
    return _pb_varint((field_num << 3) | 0) + _pb_varint(value)


def _pb_field_bytes(field_num: int, payload: bytes) -> bytes:
    return _pb_varint((field_num << 3) | 2) + _pb_varint(len(payload)) + payload


def _pb_field_str(field_num: int, text: str) -> bytes:
    return _pb_field_bytes(field_num, text.encode("utf-8"))


def _onnx_tensor_proto(name: str, dims: list[int], values: list[float]) -> bytes:
    raw = struct.pack(f"<{len(values)}f", *values)
    parts = [
        *(_pb_field_varint(1, d) for d in dims),  # dims
        _pb_field_varint(2, 1),  # data_type = FLOAT (1)
        _pb_field_str(8, name),  # name
        _pb_field_bytes(9, raw),  # raw_data
    ]
    return b"".join(parts)


def _onnx_value_info(name: str, dims: list[int | str]) -> bytes:
    dim_msgs = []
    for d in dims:
        if isinstance(d, str):
            dim_msgs.append(_pb_field_bytes(1, _pb_field_str(2, d)))
        else:
            dim_msgs.append(_pb_field_bytes(1, _pb_field_varint(1, d)))
    shape_proto = b"".join(dim_msgs)
    tensor_type = _pb_field_varint(1, 1) + _pb_field_bytes(2, shape_proto)  # elem_type=FLOAT
    type_proto = _pb_field_bytes(1, tensor_type)
    return _pb_field_str(1, name) + _pb_field_bytes(2, type_proto)


def _onnx_attr_int(name: str, val: int) -> bytes:
    # AttributeProto: name=1, i=3, type=20 (INT=2)
    return _pb_field_str(1, name) + _pb_field_varint(3, val) + _pb_field_varint(20, 2)


def _onnx_node(op_type: str, inputs: list[str], outputs: list[str], attrs: list[bytes] | None = None) -> bytes:
    parts = [
        *(_pb_field_str(1, inp) for inp in inputs),
        *(_pb_field_str(2, out) for out in outputs),
        _pb_field_str(4, op_type),
        *(_pb_field_bytes(5, a) for a in (attrs or [])),
    ]
    return b"".join(parts)


def build_disposable_onnx_bytes(
    weights_4x3: list[float] | None = None,
    bias_4: list[float] | None = None,
) -> bytes:
    """Build a valid ONNX opset-17 binary model mapping ImageNet-normalized RGB means to 4 logits."""
    # Default weights:
    #   Red channel strong -> POTHOLE (idx 0)
    #   Green channel strong -> WASTE (idx 1)
    #   Blue channel strong -> STREETLIGHT (idx 2)
    #   Neutral/gray (~0 normalized) -> OTHER (idx 3) via bias
    w = weights_4x3 or [
        3.0, -1.0, -1.0,  # POTHOLE
        -1.0, 3.0, -1.0,  # WASTE
        -1.0, -1.0, 3.0,  # STREETLIGHT
        -0.5, -0.5, -0.5,  # OTHER
    ]
    b = bias_4 or [0.0, 0.0, 0.0, 1.5]

    n1 = _onnx_node("GlobalAveragePool", ["pixel_values"], ["gap_out"])
    n2 = _onnx_node("Flatten", ["gap_out"], ["flat_out"], attrs=[_onnx_attr_int("axis", 1)])
    n3 = _onnx_node("Gemm", ["flat_out", "W", "B"], ["logits"], attrs=[_onnx_attr_int("transB", 1)])

    init_w = _onnx_tensor_proto("W", [4, 3], w)
    init_b = _onnx_tensor_proto("B", [4], b)
    inp = _onnx_value_info("pixel_values", ["batch_size", 3, 224, 224])
    out = _onnx_value_info("logits", ["batch_size", 4])

    graph = b"".join(
        [
            _pb_field_bytes(1, n1),
            _pb_field_bytes(1, n2),
            _pb_field_bytes(1, n3),
            _pb_field_str(2, "civicsignal_test_classifier"),
            _pb_field_bytes(5, init_w),
            _pb_field_bytes(5, init_b),
            _pb_field_bytes(11, inp),
            _pb_field_bytes(12, out),
        ]
    )
    opset = _pb_field_str(1, "") + _pb_field_varint(2, 17)
    model = (
        _pb_field_varint(1, 8)  # ir_version = 8
        + _pb_field_bytes(7, graph)
        + _pb_field_bytes(8, opset)
    )
    return model


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def create_disposable_bundle(
    root: Path,
    *,
    temperature: float = 1.90588,
    confidence_threshold: float = 0.40,
    bias_4: list[float] | None = None,
    weights_4x3: list[float] | None = None,
    metadata_overrides: dict[str, Any] | None = None,
) -> Path:
    """Create a complete checksum-verified disposable classification artifact bundle."""
    bundle_dir = root / "bundle_v1"
    bundle_dir.mkdir(parents=True, exist_ok=True)

    onnx_bytes = build_disposable_onnx_bytes(weights_4x3=weights_4x3, bias_4=bias_4)
    (bundle_dir / "model.onnx").write_bytes(onnx_bytes)

    class_mapping = {
        "schema_version": "1.0.0",
        "model_version": "efficientnet_b0_cls_v1",
        "canonical_order": list(CANONICAL_CLASS_ORDER),
        "class_to_idx": dict(CLASS_TO_IDX),
        "idx_to_class": {str(i): c for i, c in enumerate(CANONICAL_CLASS_ORDER)},
        "report_categories": ["POTHOLE", "STREETLIGHT", "WASTE"],
        "model_only_categories": ["OTHER"],
        "auto_reject_on_other_or_low_confidence": False,
    }
    (bundle_dir / "class_mapping.json").write_text(json.dumps(class_mapping, indent=2), encoding="utf-8")

    preprocessing = {
        "schema_version": "1.0.0",
        "model_version": "efficientnet_b0_cls_v1",
        "input_name": "pixel_values",
        "input_layout": "NCHW",
        "input_dtype": "float32",
        "input_shape": [1, 3, 224, 224],
        "color_space": "RGB",
        "exif_auto_orient": True,
        "resize_strategy": "aspect_preserving_letterbox",
        "target_size": [224, 224],
        "interpolation": "bilinear",
        "pad_fill_rgb": [124, 116, 104],
        "rescale_factor": 1.0 / 255.0,
        "normalize": {
            "mean": [0.485, 0.456, 0.406],
            "std": [0.229, 0.224, 0.225],
            "reference": "ImageNet-1K",
        },
        "eval_augmentation": "none",
    }
    (bundle_dir / "preprocessing.json").write_text(json.dumps(preprocessing, indent=2), encoding="utf-8")

    metadata: dict[str, Any] = {
        "schema_version": "1.1.0",
        "model_version": "efficientnet_b0_cls_v1",
        "architecture": "efficientnet_b0",
        "dataset_version": "v2_1_clean",
        "inference_runtime_contract": {
            "execution_provider": "CPUExecutionProvider",
            "graph_optimization_level": "ORT_ENABLE_EXTENDED",
            "onnx_opset": 17,
        },
        "inference_contract": {
            "canonical_classes": list(CANONICAL_CLASS_ORDER),
            "temperature_scaling": temperature,
            "recommended_confidence_threshold": confidence_threshold,
            "auto_reject_citizen_report": False,
            "severity_included": False,
        },
        "dataset_limitations": [
            "STREETLIGHT test set contains only 35 single-source images.",
            "WASTE carries dataset source-bias warnings.",
        ],
        "onnx_parity": {
            "passed": True,
            "execution_provider": "CPUExecutionProvider",
            "graph_optimization_level": "ORT_ENABLE_EXTENDED",
            "sample_count": 664,
        },
    }
    if metadata_overrides:
        metadata.update(metadata_overrides)
    (bundle_dir / "model_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    checksum_lines = []
    for fname in sorted(("model.onnx", "class_mapping.json", "preprocessing.json", "model_metadata.json")):
        digest = _sha256_bytes((bundle_dir / fname).read_bytes())
        checksum_lines.append(f"{digest}  {fname}")
    (bundle_dir / "artifact_checksums.sha256").write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")
    return bundle_dir


def _make_image_bytes(
    rgb: tuple[int, int, int],
    *,
    size: tuple[int, int] = (320, 180),
    fmt: str = "JPEG",
    exif_orientation: int | None = None,
) -> bytes:
    im = Image.new("RGB", size, rgb)
    buf = io.BytesIO()
    save_kwargs: dict[str, Any] = {}
    if exif_orientation is not None and fmt == "JPEG":
        exif = Image.Exif()
        exif[274] = exif_orientation  # Orientation tag
        save_kwargs["exif"] = exif.tobytes()
    im.save(buf, format=fmt, **save_kwargs)
    return buf.getvalue()


class PreprocessingTests(unittest.TestCase):
    def test_exif_orientation_and_letterbox_padding_exact_parity(self) -> None:
        spec = PreprocessingSpec(
            image_size=224,
            preserve_aspect_ratio=True,
            pad_fill_rgb=(124, 116, 104),
            mean=(0.485, 0.456, 0.406),
            std=(0.229, 0.224, 0.225),
            exif_auto_orient=True,
        )
        # 400x200 landscape JPEG with EXIF Orientation=6 (90° CW -> becomes 200x400 portrait)
        jpg = _make_image_bytes((220, 30, 30), size=(400, 200), fmt="JPEG", exif_orientation=6)
        chw, info = decode_and_preprocess_image(
            jpg,
            spec,
            max_image_bytes=5 * 1024 * 1024,
            max_image_pixels=25_000_000,
            declared_content_type="image/jpeg",
        )
        self.assertEqual(chw.shape, (3, 224, 224))
        self.assertEqual(chw.dtype, np.float32)
        # EXIF rotated 400x200 -> 200x400 portrait!
        self.assertEqual((info["width"], info["height"]), (200, 400))
        # Left padded column (x=0) should be filled with ImageNet RGB mean (124, 116, 104) -> normalized ~0.0!
        self.assertAlmostEqual(float(chw[0, 112, 0]), (124 / 255.0 - 0.485) / 0.229, places=4)
        self.assertAlmostEqual(float(chw[1, 112, 0]), (116 / 255.0 - 0.456) / 0.224, places=4)
        self.assertAlmostEqual(float(chw[2, 112, 0]), (104 / 255.0 - 0.406) / 0.225, places=4)


class ArtifactLoadingAndReadinessTests(unittest.TestCase):
    def test_missing_model_dir_keeps_health_200_and_ready_503(self) -> None:
        app = create_app(AISettings(model_dir=None, fail_fast_on_missing_model=False))
        with TestClient(app) as client:
            h = client.get("/ai/health")
            self.assertEqual(h.status_code, 200)
            self.assertEqual(h.json(), {"status": "ok", "service": "ai-service"})

            r = client.get("/ai/ready")
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.headers["content-type"], "application/problem+json")
            self.assertFalse(r.json()["ready"])
            self.assertEqual(r.json()["code"], "MODEL_DIR_NOT_CONFIGURED")

            m = client.get("/ai/models")
            self.assertEqual(m.status_code, 200)
            self.assertFalse(m.json()["ready"])
            self.assertFalse(m.json()["severity"]["available"])

            c = client.post(
                "/ai/classify/upload",
                files=[("photos", ("a.jpg", _make_image_bytes((200, 10, 10)), "image/jpeg"))],
            )
            self.assertEqual(c.status_code, 503)
            self.assertEqual(c.json()["code"], "MODEL_UNAVAILABLE")

    def test_checksum_tampering_rejected_and_fail_fast_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp))
            # Tamper with model_metadata.json after checksum generation
            meta_path = bdir / "model_metadata.json"
            meta_path.write_text(meta_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")

            # Degraded mode -> ready returns 503 with MODEL_ARTIFACT_INVALID
            app = create_app(AISettings(model_dir=bdir, verify_checksums=True, fail_fast_on_missing_model=False))
            with TestClient(app) as client:
                self.assertEqual(client.get("/ai/health").status_code, 200)
                r = client.get("/ai/ready")
                self.assertEqual(r.status_code, 503)
                self.assertEqual(r.json()["code"], "MODEL_ARTIFACT_INVALID")

            # Fail-fast mode -> startup raises ArtifactValidationError
            rt = ClassificationModelRuntime(
                AISettings(model_dir=bdir, verify_checksums=True, fail_fast_on_missing_model=True)
            )
            with self.assertRaises(ArtifactValidationError):
                rt.load_startup_bundle()

    def test_non_finite_model_output_rejected_at_startup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp), bias_4=[float("nan"), 0.0, 0.0, 0.0])
            rt = ClassificationModelRuntime(
                AISettings(model_dir=bdir, verify_checksums=True, fail_fast_on_missing_model=True)
            )
            with self.assertRaises(ArtifactValidationError):
                rt.load_startup_bundle()

    def test_ort_enable_all_metadata_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(
                Path(tmp),
                metadata_overrides={
                    "inference_runtime_contract": {
                        "execution_provider": "CPUExecutionProvider",
                        "graph_optimization_level": "ORT_ENABLE_ALL",
                        "onnx_opset": 17,
                    }
                },
            )
            rt = ClassificationModelRuntime(
                AISettings(model_dir=bdir, verify_checksums=True, fail_fast_on_missing_model=True)
            )
            with self.assertRaises(ArtifactValidationError):
                rt.load_startup_bundle()


class UploadAndContractInferenceTests(unittest.TestCase):
    def test_ready_models_and_calibrated_classification_across_classes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp), temperature=1.90588, confidence_threshold=0.40)
            app = create_app(AISettings(model_dir=bdir, verify_checksums=True, fail_fast_on_missing_model=True))
            with TestClient(app) as client:
                ready = client.get("/ai/ready")
                self.assertEqual(ready.status_code, 200)
                rj = ready.json()
                self.assertTrue(rj["ready"])
                self.assertEqual(rj["executionProvider"], "CPUExecutionProvider")
                self.assertEqual(rj["graphOptimizationLevel"], "ORT_ENABLE_EXTENDED")
                self.assertTrue(rj["checksumsVerified"])
                self.assertFalse(rj["severityAvailable"])

                models = client.get("/ai/models").json()
                self.assertTrue(models["ready"])
                self.assertEqual(models["classification"]["temperatureScaling"], 1.90588)
                self.assertEqual(models["classification"]["confidenceThreshold"], 0.4)
                self.assertIn("Moroccan", " ".join(models["classification"]["limitations"]))

                # 1. Strong red -> POTHOLE, meets 0.40 threshold, NEVER auto-rejects, severity fallback active
                red_jpg = _make_image_bytes((240, 20, 20), size=(300, 300), fmt="JPEG")
                resp = client.post(
                    "/ai/classify/upload",
                    files=[("photos", ("pothole.jpg", red_jpg, "image/jpeg"))],
                )
                self.assertEqual(resp.status_code, 200)
                body = resp.json()
                self.assertEqual(body["modelVersion"], "efficientnet_b0_cls_v1")
                self.assertEqual(body["predictedCategory"]["code"], "POTHOLE")
                self.assertGreater(body["predictedCategory"]["confidence"], 0.40)
                self.assertIsNone(body["predictedSeverity"])
                self.assertFalse(body["severityFallback"]["available"])
                self.assertEqual(body["severityFallback"]["status"], "MANUAL_REVIEW_REQUIRED")
                self.assertTrue(body["routing"]["isReportCategory"])
                self.assertEqual(body["routing"]["confidenceThreshold"], 0.4)
                self.assertFalse(body["routing"]["classificationRequiresManualReview"])
                self.assertTrue(body["routing"]["requiresManualReview"])  # due to SEVERITY_MODEL_UNAVAILABLE
                self.assertEqual(body["routing"]["manualReviewReasons"], ["SEVERITY_MODEL_UNAVAILABLE"])
                self.assertFalse(body["routing"]["autoRejectReport"])
                self.assertEqual(body["runtime"]["executionProvider"], "CPUExecutionProvider")
                self.assertEqual(body["runtime"]["graphOptimizationLevel"], "ORT_ENABLE_EXTENDED")

                # 2. Neutral ImageNet-mean image -> OTHER (model-only, routes to manual review, never auto-rejects)
                gray_png = _make_image_bytes((124, 116, 104), size=(224, 224), fmt="PNG")
                resp_other = client.post(
                    "/ai/classify/upload",
                    files=[("photos", ("clean.png", gray_png, "image/png"))],
                )
                self.assertEqual(resp_other.status_code, 200)
                other_body = resp_other.json()
                self.assertEqual(other_body["predictedCategory"]["code"], "OTHER")
                self.assertFalse(other_body["routing"]["isReportCategory"])
                self.assertTrue(other_body["routing"]["classificationRequiresManualReview"])
                self.assertIn("OTHER_MODEL_ONLY_CATEGORY", other_body["routing"]["manualReviewReasons"])
                self.assertFalse(other_body["routing"]["autoRejectReport"])

                # 3. Multi-photo disagreement (red=POTHOLE + green=WASTE) -> flags photoDisagreement
                green_webp = _make_image_bytes((20, 240, 20), size=(224, 224), fmt="WEBP")
                resp_multi = client.post(
                    "/ai/classify/upload",
                    files=[
                        ("photos", ("p1.jpg", red_jpg, "image/jpeg")),
                        ("photos", ("p2.webp", green_webp, "image/webp")),
                    ],
                )
                self.assertEqual(resp_multi.status_code, 200)
                multi = resp_multi.json()
                self.assertEqual(multi["imageCount"], 2)
                self.assertTrue(multi["routing"]["photoDisagreement"])
                self.assertTrue(multi["routing"]["classificationRequiresManualReview"])
                self.assertIn("MULTI_PHOTO_DISAGREEMENT", multi["routing"]["manualReviewReasons"])
                self.assertFalse(multi["routing"]["autoRejectReport"])

    def test_metadata_threshold_is_not_hardcoded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Mild reddish image produces calibrated confidence between 0.40 and 0.95
            mild_red = _make_image_bytes((180, 90, 90), size=(224, 224), fmt="JPEG")
            bdir_low = create_disposable_bundle(Path(tmp) / "low", temperature=1.90588, confidence_threshold=0.40)
            bdir_high = create_disposable_bundle(Path(tmp) / "high", temperature=1.90588, confidence_threshold=0.95)

            with TestClient(create_app(AISettings(model_dir=bdir_low, verify_checksums=True, fail_fast_on_missing_model=True))) as c_low:
                body_low = c_low.post(
                    "/ai/classify/upload",
                    files=[("photos", ("pothole.jpg", mild_red, "image/jpeg"))],
                ).json()
                self.assertEqual(body_low["routing"]["confidenceThreshold"], 0.4)
                self.assertTrue(body_low["routing"]["meetsConfidenceThreshold"])

            with TestClient(create_app(AISettings(model_dir=bdir_high, verify_checksums=True, fail_fast_on_missing_model=True))) as c_high:
                body_high = c_high.post(
                    "/ai/classify/upload",
                    files=[("photos", ("pothole.jpg", mild_red, "image/jpeg"))],
                ).json()
                self.assertEqual(body_high["routing"]["confidenceThreshold"], 0.95)
                self.assertFalse(body_high["routing"]["meetsConfidenceThreshold"])
                self.assertIn("LOW_CONFIDENCE", body_high["routing"]["manualReviewReasons"])
                self.assertFalse(body_high["routing"]["autoRejectReport"])

    def test_upload_error_handling_corrupt_unsupported_oversized_and_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp))
            # Use tight 2048-byte max_image_bytes to test 413 cleanly without allocating >5 MiB
            app = create_app(
                AISettings(
                    model_dir=bdir,
                    verify_checksums=True,
                    fail_fast_on_missing_model=True,
                    max_image_bytes=4096,
                )
            )
            with TestClient(app) as client:
                # Corrupted image bytes -> 400 CORRUPT_IMAGE
                r_bad = client.post(
                    "/ai/classify/upload",
                    files=[("photos", ("broken.jpg", b"\xff\xd8\xff\xe0not_valid_jpeg", "image/jpeg"))],
                )
                self.assertEqual(r_bad.status_code, 400)
                self.assertEqual(r_bad.headers["content-type"], "application/problem+json")
                self.assertEqual(r_bad.json()["code"], "CORRUPT_IMAGE")

                # Unsupported media type -> 415 UNSUPPORTED_MEDIA_TYPE
                gif_buf = io.BytesIO()
                Image.new("RGB", (16, 16), (10, 20, 30)).save(gif_buf, format="GIF")
                r_gif = client.post(
                    "/ai/classify/upload",
                    files=[("photos", ("anim.gif", gif_buf.getvalue(), "image/gif"))],
                )
                self.assertEqual(r_gif.status_code, 415)
                self.assertEqual(r_gif.json()["code"], "UNSUPPORTED_MEDIA_TYPE")

                # MIME / magic mismatch (PNG bytes declared as JPEG) -> 415
                png_bytes = _make_image_bytes((10, 20, 30), size=(32, 32), fmt="PNG")
                r_mis = client.post(
                    "/ai/classify/upload",
                    files=[("photos", ("fake.jpg", png_bytes, "image/jpeg"))],
                )
                self.assertEqual(r_mis.status_code, 415)

                # Oversized image (> 4096 bytes) -> 413 IMAGE_TOO_LARGE
                big_payload = b"\xff\xd8\xff\xe0" + (b"\x00" * 5000)
                r_big = client.post(
                    "/ai/classify/upload",
                    files=[("photos", ("huge.jpg", big_payload, "image/jpeg"))],
                )
                self.assertEqual(r_big.status_code, 413)
                self.assertEqual(r_big.json()["code"], "IMAGE_TOO_LARGE")

                # Too many photos (> 5) -> 400 INVALID_IMAGE_COUNT
                small_jpg = _make_image_bytes((240, 10, 10), size=(32, 32), fmt="JPEG")
                r_many = client.post(
                    "/ai/classify/upload",
                    files=[("photos", (f"p{i}.jpg", small_jpg, "image/jpeg")) for i in range(6)],
                )
                self.assertEqual(r_many.status_code, 400)
                self.assertEqual(r_many.json()["code"], "INVALID_IMAGE_COUNT")


class PrivateMinioObjectKeyClassificationTests(unittest.TestCase):
    def test_key_validation_and_s3v4_signature(self) -> None:
        rid = "11111111-1111-4111-8111-111111111111"
        pid = "22222222-2222-4222-8222-222222222222"
        valid_key = f"reports/{rid}/{pid}.jpg"
        self.assertEqual(validate_report_object_key(valid_key, expected_report_id=rid), valid_key)

        url, headers = build_s3v4_get_headers(
            endpoint="http://127.0.0.1:9000",
            bucket="civicsignal-report-photos",
            object_key=valid_key,
            access_key="test-access",
            secret_key="test-secret",
        )
        self.assertEqual(url, f"http://127.0.0.1:9000/civicsignal-report-photos/{valid_key}")
        self.assertTrue(headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=test-access/"))
        self.assertIn("x-amz-date", headers)
        self.assertIn("x-amz-content-sha256", headers)

    def test_classify_by_private_minio_keys_end_to_end(self) -> None:
        rid = "11111111-1111-4111-8111-111111111111"
        pid1 = "22222222-2222-4222-8222-222222222222"
        pid_missing = "33333333-3333-4333-8333-333333333333"
        bucket = "civicsignal-report-photos"
        key1 = f"reports/{rid}/{pid1}.jpg"
        blue_jpg = _make_image_bytes((20, 20, 240), size=(224, 224), fmt="JPEG")
        captured_auth: list[str] = []

        class StubMinioHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                auth = self.headers.get("Authorization", "")
                captured_auth.append(auth)
                if not auth.startswith("AWS4-HMAC-SHA256 Credential=readonly-key/"):
                    self.send_response(403)
                    self.end_headers()
                    return
                if self.path == f"/{bucket}/{key1}":
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(blue_jpg)))
                    self.end_headers()
                    self.wfile.write(blue_jpg)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubMinioHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            with tempfile.TemporaryDirectory() as tmp:
                bdir = create_disposable_bundle(Path(tmp))
                settings = AISettings(
                    model_dir=bdir,
                    verify_checksums=True,
                    fail_fast_on_missing_model=True,
                    minio_enabled=True,
                    minio_endpoint=f"http://127.0.0.1:{port}",
                    minio_bucket=bucket,
                    minio_access_key="readonly-key",
                    minio_secret_key="readonly-secret",
                )
                app = create_app(settings)
                with TestClient(app) as client:
                    # 1. Valid private MinIO key -> STREETLIGHT
                    ok = client.post("/ai/classify", json={"reportId": rid, "imageKeys": [key1]})
                    self.assertEqual(ok.status_code, 200)
                    body = ok.json()
                    self.assertEqual(body["reportId"], rid)
                    self.assertEqual(body["predictedCategory"]["code"], "STREETLIGHT")
                    self.assertIsNone(body["predictedSeverity"])
                    self.assertFalse(body["routing"]["autoRejectReport"])
                    self.assertTrue(captured_auth)

                    # 2. Missing private MinIO object -> 404 STORAGE_OBJECT_NOT_FOUND
                    miss = client.post(
                        "/ai/classify",
                        json={"reportId": rid, "imageKeys": [f"reports/{rid}/{pid_missing}.jpg"]},
                    )
                    self.assertEqual(miss.status_code, 404)
                    self.assertEqual(miss.json()["code"], "STORAGE_OBJECT_NOT_FOUND")

                    # 3. Path traversal / wrong reportId -> 400 INVALID_IMAGE_KEY
                    bad_key = client.post(
                        "/ai/classify",
                        json={"reportId": rid, "imageKeys": ["../secret/photo.jpg"]},
                    )
                    self.assertEqual(bad_key.status_code, 400)
                    self.assertEqual(bad_key.json()["code"], "INVALID_IMAGE_KEY")

                    other_rid = "99999999-9999-4999-8999-999999999999"
                    wrong_owner = client.post(
                        "/ai/classify",
                        json={"reportId": other_rid, "imageKeys": [key1]},
                    )
                    self.assertEqual(wrong_owner.status_code, 400)
                    self.assertEqual(wrong_owner.json()["code"], "INVALID_IMAGE_KEY")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()

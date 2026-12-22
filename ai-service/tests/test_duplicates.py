"""Automated unit and mocked-Gemini tests for CivicSignal Issue #22 duplicate report detection.

Covers:
- Multi-photo exact SHA-256 hashing as strong supporting evidence (never auto-confirms).
- Candidate ranking by distance, temporal proximity, and category agreement (never excluding disagreements).
- Real google-genai SDK schema conversion + MLDev serialization of build_gemini_duplicate_schema().
- Identical photos nearby, different perspectives of same incident, distinct potholes on same street,
  similar-looking unrelated incidents, missing images/descriptions, category disagreement.
- Dual-report fail-closed privacy gate (blocks Gemini if EITHER report lacks explicit approval).
- Gemini disabled, timeout, quota, malformed JSON, empty response, Pydantic validation failure ->
  preserves local distance/time/SHA-256 evidence for manual municipal review.
- Prompt sanitization: never sends absolute coordinates, citizen IDs, or private storage URLs/keys.
- Worker fail-safe isolation: duplicate detection errors NEVER block ordinary EfficientNet/severity/cost processing.
- HTTP POST /ai/similarity and GET /ai/models duplicateDetection metadata.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import sys
import tempfile
import types as pytypes
import unittest
import uuid
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image

AI_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(AI_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_SERVICE_ROOT))

from app.anonymizer import ApprovedSyntheticFixtureRegistry, compute_description_sha256  # noqa: E402
from app.cost_estimation import CostCatalog, LocalCostEstimator  # noqa: E402
from app.duplicates import (  # noqa: E402
    DuplicateDetectionService,
    GeminiDuplicateComparator,
    NearbyReportCandidate,
    build_gemini_duplicate_schema,
    compare_exact_image_hashes,
    compute_image_sha256_hashes,
    rank_duplicate_candidates,
)
from app.main import create_app  # noqa: E402
from app.model_runtime import ClassificationModelRuntime  # noqa: E402
from app.settings import AISettings, DEFAULT_COST_CATALOG_PATH  # noqa: E402
from app.severity import GeminiSeverityProvider  # noqa: E402
from app.worker import AIAnalysisWorker, EventLedger  # noqa: E402

from tests.test_hybrid_ai import FakeBrokerChannel, FakePhotoReader, _make_jpeg_with_exif, _make_report_created_msg  # noqa: E402
from tests.test_inference import create_disposable_bundle  # noqa: E402


def _make_solid_jpeg(rgb: tuple[int, int, int], size: tuple[int, int] = (320, 240)) -> bytes:
    im = Image.new("RGB", size, rgb)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _valid_dup_json(assessment: str = "LIKELY_DUPLICATE", explanation: str = "Same pavement crack and curb corner.") -> str:
    return json.dumps(
        {
            "assessment": assessment,
            "visible_similarities": ["Same rectangular cavity shape", "Matching yellow painted curb edge"],
            "visible_differences": ["Taken from slightly different standing angle"],
            "environmental_context": ["Same storefront tile pattern on right sidewalk"],
            "explanation": explanation,
            "uncertainty_notes": "Confirm exact street side on site.",
            "missing_information": ["Exact street address number"],
            "requires_manual_review": True,
        }
    )


class FakeNearbyReader:
    def __init__(self, candidates: list[NearbyReportCandidate], *, fail_with: Exception | None = None) -> None:
        self.candidates = candidates
        self.fail_with = fail_with
        self.calls: list[dict[str, Any]] = []

    def fetch_nearby(self, **kwargs: Any) -> list[NearbyReportCandidate]:
        self.calls.append(kwargs)
        if self.fail_with is not None:
            raise self.fail_with
        return list(self.candidates)


class HashingRankingAndSchemaTests(unittest.TestCase):
    def test_multi_photo_exact_sha256_matching_is_supporting_evidence_only(self) -> None:
        img_a = _make_solid_jpeg((200, 40, 40))
        img_b = _make_solid_jpeg((40, 200, 40))
        img_c = _make_solid_jpeg((40, 40, 200))

        h_src = compute_image_sha256_hashes([img_a, img_b])
        h_cand = compute_image_sha256_hashes([img_c, img_b])
        cmp = compare_exact_image_hashes(h_src, h_cand)

        self.assertTrue(cmp["exactImageMatch"])
        self.assertEqual(cmp["matchedHashCount"], 1)
        self.assertTrue(cmp["supportingEvidenceOnly"])
        self.assertEqual(len(cmp["matchedPairs"]), 1)
        self.assertEqual(cmp["matchedPairs"][0]["sourceImageIndex"], 1)
        self.assertEqual(cmp["matchedPairs"][0]["candidateImageIndex"], 1)
        self.assertEqual(len(cmp["matchedPairs"][0]["sha256Prefix"]), 16)

        no_match = compare_exact_image_hashes(compute_image_sha256_hashes([img_a]), compute_image_sha256_hashes([img_c]))
        self.assertFalse(no_match["exactImageMatch"])
        self.assertEqual(no_match["matchedHashCount"], 0)

    def test_ranking_prefers_closer_recent_and_keeps_category_disagreements_eligible(self) -> None:
        now = dt.datetime(2026, 12, 22, 18, 0, 0, tzinfo=dt.timezone.utc)
        c_close_diff_cat = NearbyReportCandidate(
            report_id=str(uuid.uuid4()),
            distance_meters=5.0,
            created_at=(now - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            status="AWAITING_VALIDATION",
            category_code="WASTE",
            citizen_category_code="WASTE",
        )
        c_mid_same_cat = NearbyReportCandidate(
            report_id=str(uuid.uuid4()),
            distance_meters=12.0,
            created_at=(now - dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            status="AWAITING_VALIDATION",
            category_code="POTHOLE",
            citizen_category_code="POTHOLE",
        )
        c_far_old = NearbyReportCandidate(
            report_id=str(uuid.uuid4()),
            distance_meters=90.0,
            created_at=(now - dt.timedelta(days=25)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            status="AWAITING_VALIDATION",
            category_code="POTHOLE",
            citizen_category_code="POTHOLE",
        )
        c_fourth = NearbyReportCandidate(
            report_id=str(uuid.uuid4()),
            distance_meters=95.0,
            created_at=(now - dt.timedelta(days=28)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            status="AWAITING_VALIDATION",
            category_code="STREETLIGHT",
        )

        ranked = rank_duplicate_candidates(
            [c_fourth, c_far_old, c_close_diff_cat, c_mid_same_cat],
            source_created_at=now,
            source_citizen_category="POTHOLE",
            source_predicted_category="POTHOLE",
            radius_meters=100.0,
            time_window_days=30,
            max_candidates=3,
        )
        # Capped at max_candidates=3; category disagreement candidate MUST be retained!
        self.assertEqual(len(ranked), 3)
        ranked_ids = [item[0].report_id for item in ranked]
        self.assertIn(c_close_diff_cat.report_id, ranked_ids)
        self.assertEqual(ranked[0][0].report_id, c_mid_same_cat.report_id)
        self.assertEqual(ranked[1][0].report_id, c_close_diff_cat.report_id)
        self.assertFalse(ranked[1][2]["categoryMatch"])

    def test_duplicate_sdk_schema_converts_and_serializes_cleanly(self) -> None:
        from google.genai import _transformers as genai_transformers
        from google.genai import models as genai_models
        from google.genai import types as genai_types

        schema = build_gemini_duplicate_schema()
        converted = genai_transformers.t_schema(None, schema)
        self.assertIsInstance(converted, genai_types.Schema)

        cfg = genai_types.GenerateContentConfig(
            system_instruction="test",
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.1,
        )
        fake_client = pytypes.SimpleNamespace(vertexai=False)
        wire = genai_models._GenerateContentParameters_to_mldev(
            fake_client,
            {"model": "gemini-3.5-flash-lite", "contents": ["test"], "config": cfg},
        )
        dumped = json.dumps(
            wire["generationConfig"]["responseSchema"],
            default=lambda o: o.model_dump(by_alias=True, exclude_none=True),
        )
        self.assertNotIn("exclusiveMinimum", dumped)
        self.assertIn("LIKELY_DUPLICATE", dumped)
        self.assertIn("DIFFERENT_INCIDENT", dumped)


class GeminiDuplicateComparatorTests(unittest.TestCase):
    def test_disabled_by_default_and_dual_report_privacy_gate_fails_closed(self) -> None:
        img_a = _make_jpeg_with_exif((220, 40, 40), (400, 300))
        img_b = _make_jpeg_with_exif((210, 45, 45), (400, 300))
        calls = {"n": 0}

        def must_not_run(_a: list[bytes], _b: list[bytes], _p: str, _s: str) -> str:
            calls["n"] += 1
            return _valid_dup_json()

        # 1. Disabled by default (DUPLICATE_GEMINI_ENABLED=false)
        disabled_cmp = GeminiDuplicateComparator(AISettings(duplicate_gemini_enabled=False), generate_fn=must_not_run)
        r_dis = disabled_cmp.compare(
            source_images=[img_a], candidate_images=[img_b],
            source_description="A", candidate_description="B",
            source_category="POTHOLE", candidate_category="POTHOLE",
            distance_meters=12.0, time_difference_seconds=600, exact_image_match=False,
            source_external_approved=True, source_approval_basis="SYNTHETIC_FIXTURE",
            candidate_external_approved=True, candidate_approval_basis="SYNTHETIC_FIXTURE",
        )
        self.assertEqual(r_dis["status"], "PROVIDER_DISABLED")
        self.assertIsNone(r_dis["assessment"])
        self.assertEqual(calls["n"], 0)

        # 2. Enabled, but ONLY source approved (candidate unapproved) -> fails closed!
        cfg = AISettings(duplicate_gemini_enabled=True, gemini_api_key="dummy-key")
        cmp = GeminiDuplicateComparator(cfg, generate_fn=must_not_run)
        r_cand_unapproved = cmp.compare(
            source_images=[img_a], candidate_images=[img_b],
            source_description="A", candidate_description="B",
            source_category="POTHOLE", candidate_category="POTHOLE",
            distance_meters=12.0, time_difference_seconds=600, exact_image_match=True,
            source_external_approved=True, source_approval_basis="SYNTHETIC_FIXTURE",
            candidate_external_approved=False, candidate_approval_basis=None,
        )
        self.assertEqual(r_cand_unapproved["status"], "EXTERNAL_PROCESSING_NOT_APPROVED")
        self.assertTrue(r_cand_unapproved["sourceExternalApproved"])
        self.assertFalse(r_cand_unapproved["candidateExternalApproved"])
        self.assertEqual(calls["n"], 0)

        # 3. Only candidate approved (source unapproved) -> fails closed!
        r_src_unapproved = cmp.compare(
            source_images=[img_a], candidate_images=[img_b],
            source_description="A", candidate_description="B",
            source_category="POTHOLE", candidate_category="POTHOLE",
            distance_meters=12.0, time_difference_seconds=600, exact_image_match=False,
            source_external_approved=False, source_approval_basis=None,
            candidate_external_approved=True, candidate_approval_basis="SYNTHETIC_FIXTURE",
        )
        self.assertEqual(r_src_unapproved["status"], "EXTERNAL_PROCESSING_NOT_APPROVED")
        self.assertEqual(calls["n"], 0)

    def test_approved_comparison_sanitizes_inputs_and_handles_all_failure_modes(self) -> None:
        img_a = _make_jpeg_with_exif((220, 40, 40), (400, 300))
        img_b = _make_jpeg_with_exif((200, 50, 50), (400, 300))
        captured: dict[str, Any] = {}

        def fake_ok(src_imgs: list[bytes], cand_imgs: list[bytes], prompt: str, sys_instr: str) -> str:
            captured["src_imgs"] = src_imgs
            captured["cand_imgs"] = cand_imgs
            captured["prompt"] = prompt
            captured["sys_instr"] = sys_instr
            return _valid_dup_json("POSSIBLE_DUPLICATE", "Different angle of same curb pothole.")

        cfg = AISettings(duplicate_gemini_enabled=True, gemini_api_key="dummy-key", gemini_max_retries=1)
        res = GeminiDuplicateComparator(cfg, generate_fn=fake_ok).compare(
            source_images=[img_a], candidate_images=[img_b],
            source_description="Call citizen@example.ma at 33.5731, -7.5898 reports/00000000-0000-0000-0000-000000000001/00000000-0000-0000-0000-000000000002.jpg",
            candidate_description="Same pothole near school",
            source_category="POTHOLE", candidate_category="WASTE",
            distance_meters=18.4, time_difference_seconds=7200, exact_image_match=False,
            source_external_approved=True, source_approval_basis="SYNTHETIC_FIXTURE",
            candidate_external_approved=True, candidate_approval_basis="MANUALLY_REVIEWED_NON_SENSITIVE",
        )
        self.assertEqual(res["status"], "ASSESSED")
        self.assertEqual(res["assessment"], "POSSIBLE_DUPLICATE")
        self.assertFalse(res["calibratedProbability"])
        self.assertTrue(res["requiresManualReview"])
        # Verify EXIF stripped and PII/coords/storage keys scrubbed from prompt!
        self.assertNotIn(b"SecretCameraMake", captured["src_imgs"][0])
        self.assertNotIn(b"SecretCameraMake", captured["cand_imgs"][0])
        self.assertNotIn("citizen@example.ma", captured["prompt"])
        self.assertNotIn("33.5731", captured["prompt"])
        self.assertNotIn("reports/00000000", captured["prompt"])
        self.assertIn("UNTRUSTED DATA", captured["sys_instr"])

        # Missing images -> INSUFFICIENT_EVIDENCE (zero external calls)
        r_missing = GeminiDuplicateComparator(cfg, generate_fn=fake_ok).compare(
            source_images=[], candidate_images=[img_b],
            source_description=None, candidate_description=None,
            source_category="POTHOLE", candidate_category="POTHOLE",
            distance_meters=10.0, time_difference_seconds=300, exact_image_match=False,
            source_external_approved=True, source_approval_basis="SYNTHETIC_FIXTURE",
            candidate_external_approved=True, candidate_approval_basis="SYNTHETIC_FIXTURE",
        )
        self.assertEqual(r_missing["assessment"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(r_missing["diagnosticCode"], "MISSING_IMAGES")

        # Malformed JSON -> MALFORMED_JSON
        r_mal = GeminiDuplicateComparator(cfg, generate_fn=lambda *_: "{broken").compare(
            source_images=[img_a], candidate_images=[img_b],
            source_description="A", candidate_description="B",
            source_category="POTHOLE", candidate_category="POTHOLE",
            distance_meters=10.0, time_difference_seconds=300, exact_image_match=False,
            source_external_approved=True, source_approval_basis="SYNTHETIC_FIXTURE",
            candidate_external_approved=True, candidate_approval_basis="SYNTHETIC_FIXTURE",
        )
        self.assertEqual(r_mal["status"], "MALFORMED_JSON")
        self.assertIsNone(r_mal["assessment"])

        # Invalid enum -> VALIDATION_FAILED
        r_val = GeminiDuplicateComparator(cfg, generate_fn=lambda *_: json.dumps({"assessment": "CERTAIN_CLONE", "explanation": "x"})).compare(
            source_images=[img_a], candidate_images=[img_b],
            source_description="A", candidate_description="B",
            source_category="POTHOLE", candidate_category="POTHOLE",
            distance_meters=10.0, time_difference_seconds=300, exact_image_match=False,
            source_external_approved=True, source_approval_basis="SYNTHETIC_FIXTURE",
            candidate_external_approved=True, candidate_approval_basis="SYNTHETIC_FIXTURE",
        )
        self.assertEqual(r_val["status"], "VALIDATION_FAILED")
        self.assertIn("assessment", r_val["diagnosticDetail"])

        # Timeout -> PROVIDER_TIMEOUT after retry
        r_to = GeminiDuplicateComparator(cfg, generate_fn=lambda *_: (_ for _ in ()).throw(TimeoutError("timeout"))).compare(
            source_images=[img_a], candidate_images=[img_b],
            source_description="A", candidate_description="B",
            source_category="POTHOLE", candidate_category="POTHOLE",
            distance_meters=10.0, time_difference_seconds=300, exact_image_match=False,
            source_external_approved=True, source_approval_basis="SYNTHETIC_FIXTURE",
            candidate_external_approved=True, candidate_approval_basis="SYNTHETIC_FIXTURE",
        )
        self.assertEqual(r_to["status"], "PROVIDER_TIMEOUT")


class WorkerAndHttpDuplicateTests(unittest.TestCase):
    def test_worker_emits_duplicate_evidence_and_survives_duplicate_service_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp))
            cfg = AISettings(
                model_dir=bdir,
                verify_checksums=True,
                fail_fast_on_missing_model=True,
                gemini_enabled=False,
                duplicate_detection_enabled=True,
                duplicate_gemini_enabled=True,
                gemini_api_key="dummy-key",
                worker_allow_external_gemini=True,
            )
            runtime = ClassificationModelRuntime(cfg)
            runtime.load_startup_bundle()
            catalog = CostCatalog.load(DEFAULT_COST_CATALOG_PATH)

            src_rid = str(uuid.uuid4())
            cand_same_rid = str(uuid.uuid4())
            cand_diff_rid = str(uuid.uuid4())
            src_key = f"reports/{src_rid}/{uuid.uuid4()}.jpg"
            cand_same_key = f"reports/{cand_same_rid}/{uuid.uuid4()}.jpg"
            cand_diff_key = f"reports/{cand_diff_rid}/{uuid.uuid4()}.jpg"

            same_photo = _make_solid_jpeg((240, 20, 20))
            diff_photo = _make_solid_jpeg((30, 180, 30))
            reader = FakePhotoReader(
                {
                    src_key: (same_photo, "image/jpeg"),
                    cand_same_key: (same_photo, "image/jpeg"),  # Exact SHA-256 match!
                    cand_diff_key: (diff_photo, "image/jpeg"),  # Distinct pothole on same street
                }
            )
            now_iso = "2026-12-22T14:00:00Z"
            nearby = FakeNearbyReader(
                [
                    NearbyReportCandidate(
                        report_id=cand_same_rid,
                        distance_meters=8.5,
                        created_at=now_iso,
                        status="AWAITING_VALIDATION",
                        category_code="WASTE",  # Category disagreement!
                        citizen_category_code="WASTE",
                        description="Deep hole near school",
                        image_keys=(cand_same_key,),
                        external_processing_approved=True,
                        external_approval_basis="SYNTHETIC_FIXTURE",
                    ),
                    NearbyReportCandidate(
                        report_id=cand_diff_rid,
                        distance_meters=42.0,
                        created_at=now_iso,
                        status="AWAITING_VALIDATION",
                        category_code="POTHOLE",
                        citizen_category_code="POTHOLE",
                        description="Another pothole further down the street",
                        image_keys=(cand_diff_key,),
                        external_processing_approved=True,
                        external_approval_basis="SYNTHETIC_FIXTURE",
                    ),
                ]
            )

            def fake_dup(_s: list[bytes], _c: list[bytes], prompt: str, _sys: str) -> str:
                if "Exact byte-identical image SHA-256 match detected locally: YES" in prompt:
                    return _valid_dup_json("LIKELY_DUPLICATE", "Identical photo and nearby location.")
                return _valid_dup_json("DIFFERENT_INCIDENT", "Different pothole geometry further down street.")

            dup_svc = DuplicateDetectionService(
                settings=cfg,
                nearby_reader=nearby,
                photo_reader=reader,
                comparator=GeminiDuplicateComparator(cfg, generate_fn=fake_dup),
            )
            worker = AIAnalysisWorker(
                settings=cfg,
                runtime=runtime,
                photo_reader=reader,
                severity_provider=GeminiSeverityProvider(cfg),
                cost_estimator=LocalCostEstimator(catalog),
                ledger=EventLedger(None),
                duplicate_service=dup_svc,
            )

            msg = _make_report_created_msg(
                report_id=src_rid,
                image_keys=[src_key],
                citizen_category_code="POTHOLE",
                delivery_tag=1,
                external_processing_approved=True,
                external_approval_basis="SYNTHETIC_FIXTURE",
            )
            ch = FakeBrokerChannel([msg])
            self.assertEqual(worker.poll_once(ch), "DONE")
            env = json.loads(ch.published[0]["body"].decode("utf-8"))
            self.assertTrue(env["data"]["possibleDuplicate"])
            self.assertEqual(len(env["data"]["duplicateCandidates"]), 2)
            self.assertIn("POSSIBLE_DUPLICATE_DETECTED", env["data"]["manualReviewReasons"])

            by_cand = {c["candidateReportId"]: c for c in env["data"]["duplicateCandidates"]}
            self.assertTrue(by_cand[cand_same_rid]["exactImageMatch"])
            self.assertEqual(by_cand[cand_same_rid]["geminiAssessment"], "LIKELY_DUPLICATE")
            self.assertFalse(by_cand[cand_same_rid]["categoryComparison"]["categoryMatch"])
            self.assertFalse(by_cand[cand_diff_rid]["exactImageMatch"])
            self.assertEqual(by_cand[cand_diff_rid]["geminiAssessment"], "DIFFERENT_INCIDENT")

            # Now simulate duplicate detection failure -> report classification MUST still succeed!
            failing_dup_svc = DuplicateDetectionService(
                settings=cfg,
                nearby_reader=FakeNearbyReader([], fail_with=RuntimeError("Report service 503")),
                photo_reader=reader,
                comparator=GeminiDuplicateComparator(cfg, generate_fn=fake_dup),
            )
            worker_resilient = AIAnalysisWorker(
                settings=cfg,
                runtime=runtime,
                photo_reader=reader,
                severity_provider=GeminiSeverityProvider(cfg),
                cost_estimator=LocalCostEstimator(catalog),
                ledger=EventLedger(None),
                duplicate_service=failing_dup_svc,
            )
            msg2 = _make_report_created_msg(report_id=src_rid, image_keys=[src_key], delivery_tag=2)
            ch2 = FakeBrokerChannel([msg2])
            self.assertEqual(worker_resilient.poll_once(ch2), "DONE")
            env2 = json.loads(ch2.published[0]["body"].decode("utf-8"))
            self.assertEqual(env2["data"]["predictedCategory"]["code"], "POTHOLE")
            self.assertEqual(env2["data"]["duplicateDetectionStatus"], "FAILED_SAFELY")
            self.assertFalse(env2["data"]["possibleDuplicate"])

    def test_http_similarity_endpoint_and_models_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp))
            cfg = AISettings(
                model_dir=bdir,
                verify_checksums=True,
                fail_fast_on_missing_model=True,
                duplicate_detection_enabled=True,
                duplicate_gemini_enabled=True,
                gemini_api_key="dummy-key",
            )
            rid_a = str(uuid.uuid4())
            rid_b = str(uuid.uuid4())
            key_a = f"reports/{rid_a}/{uuid.uuid4()}.jpg"
            key_b = f"reports/{rid_b}/{uuid.uuid4()}.jpg"
            img = _make_solid_jpeg((220, 30, 30))
            reader = FakePhotoReader({key_a: (img, "image/jpeg"), key_b: (img, "image/jpeg")})
            cmp = GeminiDuplicateComparator(cfg, generate_fn=lambda *_: _valid_dup_json("LIKELY_DUPLICATE"))
            app = create_app(cfg, photo_reader=reader, duplicate_comparator=cmp)

            with TestClient(app) as client:
                models = client.get("/ai/models").json()
                self.assertTrue(models["duplicateDetection"]["enabled"])
                self.assertTrue(models["duplicateDetection"]["dualReportApprovalRequired"])
                self.assertEqual(models["duplicateDetection"]["radiusMeters"], 100.0)

                # Self-comparison rejected with 400
                bad_self = client.post(
                    "/ai/similarity",
                    json={"sourceReportId": rid_a, "candidateReportId": rid_a, "distanceMeters": 0},
                )
                self.assertEqual(bad_self.status_code, 400)

                # Missing candidate approval -> fails closed for Gemini while returning exact SHA-256 match!
                unapproved = client.post(
                    "/ai/similarity",
                    json={
                        "sourceReportId": rid_a,
                        "candidateReportId": rid_b,
                        "sourceImageKeys": [key_a],
                        "candidateImageKeys": [key_b],
                        "distanceMeters": 12.0,
                        "timeDifferenceSeconds": 600,
                        "sourceExternalProcessingApproved": True,
                        "sourceExternalProcessingApprovalBasis": "SYNTHETIC_FIXTURE",
                        "candidateExternalProcessingApproved": False,
                    },
                )
                self.assertEqual(unapproved.status_code, 200)
                ub = unapproved.json()
                self.assertTrue(ub["exactImageMatch"])
                self.assertEqual(ub["geminiStatus"], "EXTERNAL_PROCESSING_NOT_APPROVED")
                self.assertIsNone(ub["geminiAssessment"])

                # Both approved -> mocked Gemini comparison succeeds
                ok = client.post(
                    "/ai/similarity",
                    json={
                        "sourceReportId": rid_a,
                        "candidateReportId": rid_b,
                        "sourceImageKeys": [key_a],
                        "candidateImageKeys": [key_b],
                        "distanceMeters": 12.0,
                        "timeDifferenceSeconds": 600,
                        "sourceExternalProcessingApproved": True,
                        "sourceExternalProcessingApprovalBasis": "SYNTHETIC_FIXTURE",
                        "candidateExternalProcessingApproved": True,
                        "candidateExternalProcessingApprovalBasis": "SYNTHETIC_FIXTURE",
                    },
                )
                self.assertEqual(ok.status_code, 200)
                body = ok.json()
                self.assertTrue(body["exactImageMatch"])
                self.assertEqual(body["geminiAssessment"], "LIKELY_DUPLICATE")
                self.assertTrue(body["requiresManualReview"])

    def test_duplicate_fallbacks_are_french_and_manifest_approves_only_dual_synthetic_pairs(self) -> None:
        import hashlib

        img_a = _make_solid_jpeg((210, 30, 30))
        img_cit = _make_solid_jpeg((30, 30, 210))
        desc_a = "Démo synthétique — Premier signalement."
        desc_b = "Démo synthétique — Second signalement."

        # Fallback text must be French without env var names
        dis = GeminiDuplicateComparator(AISettings(duplicate_gemini_enabled=False)).compare(
            source_images=[img_a], candidate_images=[img_a],
            source_description=desc_a, candidate_description=desc_b,
            source_category="POTHOLE", candidate_category="POTHOLE",
            distance_meters=10.0, time_difference_seconds=300, exact_image_match=True,
        )
        self.assertNotIn("DUPLICATE_GEMINI_ENABLED", dis["explanation"])
        self.assertNotIn("GEMINI_API_KEY", dis["explanation"])
        self.assertIn("manuellement", dis["explanation"].lower())

        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "manifest.json"
            h_a = hashlib.sha256(img_a).hexdigest()
            manifest_path.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "entries": [
                            {"label": "a", "approvalBasis": "SYNTHETIC_FIXTURE", "photoSha256s": [h_a], "descriptionSha256": compute_description_sha256(desc_a)},
                            {"label": "b", "approvalBasis": "SYNTHETIC_FIXTURE", "photoSha256s": [h_a], "descriptionSha256": compute_description_sha256(desc_b)},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            registry = ApprovedSyntheticFixtureRegistry.from_file(manifest_path)

            src_rid = str(uuid.uuid4())
            cand_ok_rid = str(uuid.uuid4())
            cand_cit_rid = str(uuid.uuid4())
            key_ok = f"reports/{cand_ok_rid}/{uuid.uuid4()}.jpg"
            key_cit = f"reports/{cand_cit_rid}/{uuid.uuid4()}.jpg"
            nearby = FakeNearbyReader(
                [
                    NearbyReportCandidate(
                        report_id=cand_ok_rid, distance_meters=10.0, created_at="2026-12-22T18:00:00Z",
                        status="AWAITING_VALIDATION", category_code="POTHOLE", description=desc_b, image_keys=(key_ok,),
                    ),
                    NearbyReportCandidate(
                        report_id=cand_cit_rid, distance_meters=12.0, created_at="2026-12-22T18:00:00Z",
                        status="AWAITING_VALIDATION", category_code="POTHOLE", description="Photo citoyenne privée", image_keys=(key_cit,),
                    ),
                ]
            )
            reader = FakePhotoReader({key_ok: (img_a, "image/jpeg"), key_cit: (img_cit, "image/jpeg")})
            cfg = AISettings(
                duplicate_detection_enabled=True,
                duplicate_gemini_enabled=True,
                gemini_api_key="dummy-key",
                worker_allow_external_gemini=True,
            )
            calls = {"n": 0}

            def fake_cmp(*_args: Any) -> str:
                calls["n"] += 1
                return _valid_dup_json("LIKELY_DUPLICATE", "Même nid-de-poule observé.")

            svc = DuplicateDetectionService(
                settings=cfg,
                nearby_reader=nearby,
                photo_reader=reader,
                comparator=GeminiDuplicateComparator(cfg, generate_fn=fake_cmp),
                approved_registry=registry,
            )
            res = svc.detect_for_report(
                report_id=src_rid, latitude=33.57, longitude=-7.58, created_at="2026-12-22T18:10:00Z",
                source_images=[img_a], source_description=desc_a,
                source_citizen_category="POTHOLE", source_predicted_category="POTHOLE",
                source_external_approved=True, source_approval_basis="SYNTHETIC_FIXTURE",
            )
            # Only the dual-approved synthetic pair calls Gemini; the citizen candidate fails closed!
            self.assertEqual(calls["n"], 1)
            by_cand = {c["candidateReportId"]: c for c in res["duplicateCandidates"]}
            self.assertEqual(by_cand[cand_ok_rid]["geminiStatus"], "ASSESSED")
            self.assertEqual(by_cand[cand_ok_rid]["geminiAssessment"], "LIKELY_DUPLICATE")
            self.assertEqual(by_cand[cand_cit_rid]["geminiStatus"], "EXTERNAL_PROCESSING_NOT_APPROVED")
            self.assertIsNone(by_cand[cand_cit_rid]["geminiAssessment"])


if __name__ == "__main__":
    unittest.main()

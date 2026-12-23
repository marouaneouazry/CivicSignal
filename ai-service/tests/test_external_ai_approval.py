"""Unit tests for operator-approved external Gemini reassessment and cryptographic content-hash validation."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any

AI_SERVICE_ROOT = Path(__file__).resolve().parents[1]
if str(AI_SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(AI_SERVICE_ROOT))

from app.anonymizer import compute_description_sha256  # noqa: E402
from app.cost_estimation import CostCatalog, LocalCostEstimator  # noqa: E402
from app.duplicates import DuplicateDetectionService, GeminiDuplicateComparator, NearbyReportCandidate  # noqa: E402
from app.model_runtime import ClassificationModelRuntime  # noqa: E402
from app.settings import AISettings, DEFAULT_COST_CATALOG_PATH  # noqa: E402
from app.severity import GeminiSeverityProvider  # noqa: E402
from app.worker import AIAnalysisWorker, EventLedger  # noqa: E402

from tests.test_duplicates import FakeNearbyReader, _make_solid_jpeg, _valid_dup_json  # noqa: E402
from tests.test_hybrid_ai import FakeBrokerChannel, FakePhotoReader, _make_report_created_msg, _valid_gemini_json  # noqa: E402
from tests.test_inference import create_disposable_bundle  # noqa: E402


class FakeReassessmentReader:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def fetch_pending(self, *, limit: int = 5) -> dict[str, Any]:
        return self.payload


class ExternalAiApprovalWorkerTests(unittest.TestCase):
    def test_initial_unapproved_emits_content_hashes_and_reassessment_verifies_live_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp))
            cfg = AISettings(
                model_dir=bdir,
                verify_checksums=True,
                fail_fast_on_missing_model=True,
                gemini_enabled=True,
                gemini_api_key="dummy-key",
                gemini_max_retries=0,
                worker_allow_external_gemini=True,
                duplicate_detection_enabled=True,
                duplicate_gemini_enabled=True,
            )
            runtime = ClassificationModelRuntime(cfg)
            runtime.load_startup_bundle()
            catalog = CostCatalog.load(DEFAULT_COST_CATALOG_PATH)

            img_src = _make_solid_jpeg((220, 30, 30))
            img_tampered = _make_solid_jpeg((40, 190, 90))
            img_cand = _make_solid_jpeg((220, 30, 30))
            rid_src = str(uuid.uuid4())
            rid_cand = str(uuid.uuid4())
            key_src = f"reports/{rid_src}/{uuid.uuid4()}.jpg"
            key_cand = f"reports/{rid_cand}/{uuid.uuid4()}.jpg"
            desc_src = "Nid-de-poule profond avenue test."
            desc_cand = "Signalement proche du même nid-de-poule."

            store = {key_src: (img_src, "image/jpeg"), key_cand: (img_cand, "image/jpeg")}
            reader = FakePhotoReader(store)
            nearby = FakeNearbyReader(
                [
                    NearbyReportCandidate(
                        report_id=rid_cand,
                        distance_meters=14.0,
                        created_at="2026-12-23T12:00:00Z",
                        status="AWAITING_VALIDATION",
                        category_code="POTHOLE",
                        description=desc_cand,
                        image_keys=(key_cand,),
                    )
                ]
            )

            sev_calls = {"n": 0}
            dup_calls = {"n": 0}

            def fake_sev(*_args: Any) -> str:
                sev_calls["n"] += 1
                return _valid_gemini_json(severity="HIGH")

            def fake_dup(*_args: Any) -> str:
                dup_calls["n"] += 1
                return _valid_dup_json("LIKELY_DUPLICATE", "Même nid-de-poule.")

            worker = AIAnalysisWorker(
                settings=cfg,
                runtime=runtime,
                photo_reader=reader,
                severity_provider=GeminiSeverityProvider(cfg, generate_fn=fake_sev),
                cost_estimator=LocalCostEstimator(catalog),
                ledger=EventLedger(None),
                duplicate_service=DuplicateDetectionService(
                    settings=cfg,
                    nearby_reader=nearby,
                    photo_reader=reader,
                    comparator=GeminiDuplicateComparator(cfg, generate_fn=fake_dup),
                ),
            )

            # 1. Initial unapproved citizen report -> 0 Gemini calls, emits contentHashes!
            ch = FakeBrokerChannel(
                [_make_report_created_msg(report_id=rid_src, image_keys=[key_src], description=desc_src, delivery_tag=1)]
            )
            self.assertEqual(worker.poll_once(ch), "DONE")
            self.assertEqual(sev_calls["n"], 0)
            self.assertEqual(dup_calls["n"], 0)
            init_env = json.loads(ch.published[0]["body"].decode("utf-8"))
            hashes = init_env["data"]["contentHashes"]
            src_photo_hash = hashlib.sha256(img_src).hexdigest()
            src_desc_hash = compute_description_sha256(desc_src)
            self.assertEqual(hashes["photoSha256s"], [src_photo_hash])
            self.assertEqual(hashes["descriptionSha256"], src_desc_hash)

            # 2. Tampered MinIO photo after approval -> APPROVAL_INVALIDATED_CONTENT_CHANGED (0 Gemini calls!)
            store[key_src] = (img_tampered, "image/jpeg")
            approval_id_bad = str(uuid.uuid4())
            req_bad = str(uuid.uuid4())
            bad_reader = FakeReassessmentReader(
                {
                    "tasks": [
                        {
                            "approvalId": approval_id_bad,
                            "requestEventId": req_bad,
                            "reportId": rid_src,
                            "userId": str(uuid.uuid4()),
                            "approvalBasis": "MANUALLY_REVIEWED_NON_SENSITIVE",
                            "approvedPhotoSha256s": [src_photo_hash],
                            "approvedDescriptionSha256": src_desc_hash,
                            "imageKeys": [key_src],
                            "latitude": 33.57,
                            "longitude": -7.58,
                            "description": desc_src,
                            "citizenCategoryCode": "POTHOLE",
                            "createdAt": "2026-12-23T12:00:00Z",
                        }
                    ],
                    "approvedCandidates": {},
                }
            )
            self.assertEqual(worker.poll_reassessment_once(ch, bad_reader), "REASSESSMENT_DONE")
            self.assertEqual(sev_calls["n"], 0)
            self.assertEqual(dup_calls["n"], 0)
            inv_env = json.loads(ch.published[1]["body"].decode("utf-8"))
            self.assertTrue(inv_env["data"]["reassessment"])
            self.assertEqual(inv_env["data"]["approvalId"], approval_id_bad)
            self.assertEqual(inv_env["data"]["severityAssessment"]["status"], "APPROVAL_INVALIDATED_CONTENT_CHANGED")
            self.assertIsNone(inv_env["data"]["predictedSeverity"])
            self.assertIn("invalidée", inv_env["data"]["severityAssessment"]["justification"].lower())

            # 3. Restore authentic photo + dual-approved candidate -> BOTH Gemini severity & duplicate comparison succeed!
            store[key_src] = (img_src, "image/jpeg")
            approval_id_ok = str(uuid.uuid4())
            req_ok = str(uuid.uuid4())
            cand_photo_hash = hashlib.sha256(img_cand).hexdigest()
            cand_desc_hash = compute_description_sha256(desc_cand)
            ok_reader = FakeReassessmentReader(
                {
                    "tasks": [
                        {
                            "approvalId": approval_id_ok,
                            "requestEventId": req_ok,
                            "reportId": rid_src,
                            "userId": str(uuid.uuid4()),
                            "approvalBasis": "MANUALLY_REVIEWED_NON_SENSITIVE",
                            "approvedPhotoSha256s": [src_photo_hash],
                            "approvedDescriptionSha256": src_desc_hash,
                            "imageKeys": [key_src],
                            "latitude": 33.57,
                            "longitude": -7.58,
                            "description": desc_src,
                            "citizenCategoryCode": "POTHOLE",
                            "createdAt": "2026-12-23T12:00:00Z",
                        }
                    ],
                    "approvedCandidates": {
                        rid_cand: {
                            "approvalBasis": "MANUALLY_REVIEWED_NON_SENSITIVE",
                            "approvedPhotoSha256s": [cand_photo_hash],
                            "approvedDescriptionSha256": cand_desc_hash,
                        }
                    },
                }
            )
            self.assertEqual(worker.poll_reassessment_once(ch, ok_reader), "REASSESSMENT_DONE")
            self.assertEqual(sev_calls["n"], 1)
            self.assertEqual(dup_calls["n"], 1)
            ok_env = json.loads(ch.published[2]["body"].decode("utf-8"))
            self.assertEqual(ok_env["data"]["predictedSeverity"]["level"], "HIGH")
            self.assertTrue(ok_env["data"]["costEstimate"]["available"])
            self.assertEqual(ok_env["data"]["duplicateCandidates"][0]["geminiAssessment"], "LIKELY_DUPLICATE")

            # 4. Idempotent poll for same requestEventId -> skipped (0 extra Gemini calls!)
            self.assertIsNone(worker.poll_reassessment_once(ch, ok_reader))
            self.assertEqual(sev_calls["n"], 1)
            self.assertEqual(dup_calls["n"], 1)

    def test_provider_failure_during_reassessment_returns_clean_french_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp))
            cfg = AISettings(
                model_dir=bdir,
                verify_checksums=True,
                fail_fast_on_missing_model=True,
                gemini_enabled=True,
                gemini_api_key="dummy-key",
                gemini_max_retries=0,
                worker_allow_external_gemini=True,
                duplicate_detection_enabled=False,
            )
            runtime = ClassificationModelRuntime(cfg)
            runtime.load_startup_bundle()
            catalog = CostCatalog.load(DEFAULT_COST_CATALOG_PATH)

            img_src = _make_solid_jpeg((220, 30, 30))
            rid = str(uuid.uuid4())
            key = f"reports/{rid}/{uuid.uuid4()}.jpg"
            desc = "Nid-de-poule approuvé."
            worker = AIAnalysisWorker(
                settings=cfg,
                runtime=runtime,
                photo_reader=FakePhotoReader({key: (img_src, "image/jpeg")}),
                severity_provider=GeminiSeverityProvider(
                    cfg, generate_fn=lambda *_: (_ for _ in ()).throw(RuntimeError("503 Service Unavailable"))
                ),
                cost_estimator=LocalCostEstimator(catalog),
                ledger=EventLedger(None),
            )
            ch = FakeBrokerChannel([])
            reader = FakeReassessmentReader(
                {
                    "tasks": [
                        {
                            "approvalId": str(uuid.uuid4()),
                            "requestEventId": str(uuid.uuid4()),
                            "reportId": rid,
                            "userId": str(uuid.uuid4()),
                            "approvalBasis": "MANUALLY_REVIEWED_NON_SENSITIVE",
                            "approvedPhotoSha256s": [hashlib.sha256(img_src).hexdigest()],
                            "approvedDescriptionSha256": compute_description_sha256(desc),
                            "imageKeys": [key],
                            "latitude": 33.57,
                            "longitude": -7.58,
                            "description": desc,
                            "citizenCategoryCode": "POTHOLE",
                            "createdAt": "2026-12-23T12:00:00Z",
                        }
                    ],
                    "approvedCandidates": {},
                }
            )
            self.assertEqual(worker.poll_reassessment_once(ch, reader), "REASSESSMENT_DONE")
            env = json.loads(ch.published[0]["body"].decode("utf-8"))
            self.assertIsNone(env["data"]["predictedSeverity"])
            self.assertEqual(env["data"]["severityAssessment"]["status"], "PROVIDER_ERROR")
            self.assertFalse(env["data"]["costEstimate"]["available"])
            self.assertNotIn("503", env["data"]["severityAssessment"]["justification"])
            self.assertIn("manuelle", env["data"]["severityAssessment"]["justification"].lower())

    def test_academic_auto_mode_runs_full_pipeline_and_preserves_fail_closed_controls(self) -> None:
        from app.events import parse_report_created_message

        with tempfile.TemporaryDirectory() as tmp:
            bdir = create_disposable_bundle(Path(tmp))
            img_src = _make_solid_jpeg((220, 30, 30))
            img_cand = _make_solid_jpeg((210, 35, 35))
            rid_src = str(uuid.uuid4())
            rid_cand = str(uuid.uuid4())
            key_src = f"reports/{rid_src}/{uuid.uuid4()}.jpg"
            key_cand = f"reports/{rid_cand}/{uuid.uuid4()}.jpg"
            desc_src = "Nid-de-poule profond sur la chaussée."
            desc_cand = "Grand nid-de-poule au même endroit."

            # 1. ACADEMIC_AUTO with informed participant consent -> automatic Gemini severity + MAD cost + dual Gemini duplicates
            auto_cfg = AISettings(
                model_dir=bdir,
                verify_checksums=True,
                fail_fast_on_missing_model=True,
                gemini_enabled=True,
                gemini_api_key="dummy-key",
                gemini_max_retries=0,
                worker_allow_external_gemini=False,  # ACADEMIC_AUTO alone permits consented test reports
                external_processing_mode="ACADEMIC_AUTO",
                duplicate_detection_enabled=True,
                duplicate_gemini_enabled=True,
            )
            runtime = ClassificationModelRuntime(auto_cfg)
            runtime.load_startup_bundle()
            catalog = CostCatalog.load(DEFAULT_COST_CATALOG_PATH)

            sev_calls = {"n": 0}
            dup_calls = {"n": 0}

            def mock_sev(*_args):
                sev_calls["n"] += 1
                return _valid_gemini_json(severity="HIGH")

            def mock_dup(*_args):
                dup_calls["n"] += 1
                return _valid_dup_json("LIKELY_DUPLICATE", "Probable doublon du même incident.")

            nearby_consented = [
                NearbyReportCandidate(
                    report_id=rid_cand,
                    distance_meters=12.0,
                    created_at="2026-12-23T11:55:00Z",
                    status="AWAITING_VALIDATION",
                    category_code="POTHOLE",
                    citizen_category_code="POTHOLE",
                    description=desc_cand,
                    image_keys=(key_cand,),
                    external_processing_approved=True,
                    external_approval_basis="ACADEMIC_TEST_PARTICIPANT_CONSENT",
                )
            ]
            photo_reader = FakePhotoReader({key_src: (img_src, "image/jpeg"), key_cand: (img_cand, "image/jpeg")})
            worker_auto = AIAnalysisWorker(
                settings=auto_cfg,
                runtime=runtime,
                photo_reader=photo_reader,
                severity_provider=GeminiSeverityProvider(auto_cfg, generate_fn=mock_sev),
                cost_estimator=LocalCostEstimator(catalog),
                ledger=EventLedger(None),
                duplicate_service=DuplicateDetectionService(
                    settings=auto_cfg,
                    nearby_reader=FakeNearbyReader(nearby_consented),
                    photo_reader=photo_reader,
                    comparator=GeminiDuplicateComparator(auto_cfg, generate_fn=mock_dup),
                ),
            )

            ev_consented = str(uuid.uuid4())
            msg_consented = _make_report_created_msg(
                event_id=ev_consented,
                report_id=rid_src,
                image_keys=[key_src],
                citizen_category_code="POTHOLE",
                description=desc_src,
                delivery_tag=1,
                external_processing_approved=True,
                external_approval_basis="ACADEMIC_TEST_PARTICIPANT_CONSENT",
            )
            ch_auto = FakeBrokerChannel([msg_consented])
            self.assertEqual(worker_auto.poll_once(ch_auto), "DONE")
            self.assertEqual(sev_calls["n"], 1)
            self.assertEqual(dup_calls["n"], 1)
            env_auto = json.loads(ch_auto.published[0]["body"].decode("utf-8"))
            self.assertEqual(env_auto["data"]["externalProcessingMode"], "ACADEMIC_AUTO")
            self.assertEqual(env_auto["data"]["predictedSeverity"]["level"], "HIGH")
            self.assertEqual(env_auto["data"]["severityAssessment"]["externalApprovalBasis"], "ACADEMIC_TEST_PARTICIPANT_CONSENT")
            self.assertTrue(env_auto["data"]["costEstimate"]["available"])
            self.assertEqual(env_auto["data"]["duplicateCandidates"][0]["geminiAssessment"], "LIKELY_DUPLICATE")
            self.assertTrue(env_auto["data"]["duplicateCandidates"][0]["geminiComparison"]["dualReportApprovalVerified"])

            # 2. ACADEMIC_AUTO with DECLINED participant consent -> stays strictly local-only (0 extra Gemini calls!)
            ev_declined = str(uuid.uuid4())
            msg_declined = _make_report_created_msg(
                event_id=ev_declined,
                report_id=rid_src,
                image_keys=[key_src],
                citizen_category_code="POTHOLE",
                description=desc_src,
                delivery_tag=2,
                external_processing_approved=False,
                external_approval_basis=None,
            )
            ch_declined = FakeBrokerChannel([msg_declined])
            self.assertEqual(worker_auto.poll_once(ch_declined), "DONE")
            self.assertEqual(sev_calls["n"], 1)
            self.assertEqual(dup_calls["n"], 1)
            env_declined = json.loads(ch_declined.published[0]["body"].decode("utf-8"))
            self.assertIsNone(env_declined["data"]["predictedSeverity"])
            self.assertEqual(env_declined["data"]["severityAssessment"]["status"], "EXTERNAL_PROCESSING_NOT_APPROVED")
            self.assertEqual(env_declined["data"]["duplicateCandidates"][0]["geminiStatus"], "EXTERNAL_PROCESSING_NOT_APPROVED")

            # 3. Default MANUAL_APPROVAL mode MUST REJECT ACADEMIC_TEST_PARTICIPANT_CONSENT (fail-closed!)
            manual_cfg = AISettings(
                model_dir=bdir,
                verify_checksums=True,
                fail_fast_on_missing_model=True,
                gemini_enabled=True,
                gemini_api_key="dummy-key",
                gemini_max_retries=0,
                worker_allow_external_gemini=True,
                external_processing_mode="MANUAL_APPROVAL",
                duplicate_detection_enabled=True,
                duplicate_gemini_enabled=True,
            )
            worker_manual = AIAnalysisWorker(
                settings=manual_cfg,
                runtime=runtime,
                photo_reader=photo_reader,
                severity_provider=GeminiSeverityProvider(manual_cfg, generate_fn=mock_sev),
                cost_estimator=LocalCostEstimator(catalog),
                ledger=EventLedger(None),
                duplicate_service=DuplicateDetectionService(
                    settings=manual_cfg,
                    nearby_reader=FakeNearbyReader(nearby_consented),
                    photo_reader=photo_reader,
                    comparator=GeminiDuplicateComparator(manual_cfg, generate_fn=mock_dup),
                ),
            )
            ch_manual = FakeBrokerChannel([msg_consented])
            self.assertEqual(worker_manual.poll_once(ch_manual), "DONE")
            self.assertEqual(sev_calls["n"], 1)
            self.assertEqual(dup_calls["n"], 1)
            env_manual = json.loads(ch_manual.published[0]["body"].decode("utf-8"))
            self.assertEqual(env_manual["data"]["externalProcessingMode"], "MANUAL_APPROVAL")
            self.assertIsNone(env_manual["data"]["predictedSeverity"])
            self.assertEqual(env_manual["data"]["severityAssessment"]["status"], "EXTERNAL_PROCESSING_NOT_APPROVED")
            self.assertEqual(env_manual["data"]["duplicateCandidates"][0]["geminiStatus"], "EXTERNAL_PROCESSING_NOT_APPROVED")

            # 4. Isolated retry return routing key 'ai-analysis' parses cleanly for attempt 2
            parsed_retry = parse_report_created_message(
                body=msg_consented["body"],
                content_type="application/json",
                delivery_mode=2,
                message_id=ev_consented,
                headers={"civicsignal-attempt": 2},
                exchange="civicsignal.retry.return",
                routing_key="ai-analysis",
            )
            self.assertEqual(parsed_retry.attempt, 2)
            self.assertTrue(parsed_retry.external_processing_approved)
            self.assertEqual(parsed_retry.external_approval_basis, "ACADEMIC_TEST_PARTICIPANT_CONSENT")


if __name__ == "__main__":
    unittest.main()

"""Offline contract tests, also run in RabbitMQ CI."""
import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from topology import CONSUMERS, EVENTS, MAX_ATTEMPTS, RETRY_DELAYS_MS

ROOT = Path(__file__).resolve().parent
SCHEMA = json.loads((ROOT / "schemas/v1/event.schema.json").read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def fixture(event_type):
    path = ROOT / "fixtures" / (EVENTS[event_type]["routingKey"] + ".json")
    return json.loads(path.read_text(encoding="utf-8"))


class ContractsTest(unittest.TestCase):
    def test_schema_and_all_fixtures(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.assertEqual(len(EVENTS), 7)
        self.assertEqual(set(SCHEMA["$defs"]), set(EVENTS))
        self.assertEqual(
            {p.stem for p in (ROOT / "fixtures").glob("*.json")},
            {event["routingKey"] for event in EVENTS.values()},
        )
        ids = set()
        for event_type, entry in EVENTS.items():
            with self.subTest(event_type=event_type):
                event = fixture(event_type)
                VALIDATOR.validate(event)
                self.assertEqual(event["eventType"], event_type)
                self.assertEqual(event["producer"], entry["producer"])
                self.assertNotIn(event["eventId"], ids)
                ids.add(event["eventId"])

    def test_exact_subscribers_and_retry_budget(self):
        expected = {
            "report.created": {"ai", "workflow"},
            "ai.analysis.completed": {"workflow", "notification"},
            "ai.analysis.failed": {"workflow"},
            "workflow.validated": {"report", "notification"},
            "workflow.assigned": {"report", "notification"},
            "workflow.status.changed": {"report", "notification"},
            "workflow.duplicates.merged": {"report", "notification"},
        }
        self.assertEqual({e["routingKey"]: set(e["consumers"]) for e in EVENTS.values()}, expected)
        self.assertEqual(set().union(*expected.values()), set(CONSUMERS))
        self.assertEqual(MAX_ATTEMPTS, 3)
        self.assertEqual(set(RETRY_DELAYS_MS), {2, 3})
        self.assertGreater(RETRY_DELAYS_MS[3], RETRY_DELAYS_MS[2])

    def test_required_fields_for_every_event(self):
        for event_type in EVENTS:
            event = fixture(event_type)
            for field in SCHEMA["$defs"][event_type]["required"]:
                invalid = copy.deepcopy(event)
                del invalid["data"][field]
                with self.subTest(event_type=event_type, field=field):
                    self.assertFalse(VALIDATOR.is_valid(invalid))

    def test_bad_envelope_and_payloads(self):
        for key, value in (
            ("eventId", "not-a-uuid"), ("schemaVersion", 2),
            ("eventType", "UnknownEvent"), ("producer", "notification-service"),
            ("occurredAt", "2026-01-01T12:00:00+01:00"),
            ("occurredAt", "2026-99-01T00:00:00Z"),
        ):
            msg = fixture("ReportCreated")
            msg[key] = value
            with self.subTest(field=key, value=value):
                self.assertFalse(VALIDATOR.is_valid(msg))
        for event_type, key, value in (
            ("ReportCreated", "latitude", 91), ("ReportCreated", "imageKeys", []),
            ("ReportCreated", "description", " "), ("AIAnalysisFailed", "attempts", 4),
            ("AIAnalysisCompleted", "predictedSeverity", {"level": "UNKNOWN", "confidence": 2}),
            ("ReportValidated", "workflowRevision", 0),
            ("ReportAssigned", "dueDate", "2026-02-31"),
            ("ReportStatusChanged", "newStatus", "UNKNOWN"),
            ("DuplicatesMerged", "mergedReportIds", []),
        ):
            msg = fixture(event_type)
            msg["data"][key] = value
            with self.subTest(event_type=event_type, field=key):
                self.assertFalse(VALIDATOR.is_valid(msg))

    def test_compatible_optional_fields(self):
        msg = fixture("ReportCreated")
        msg["futureEnvelopeField"] = "optional"
        msg["data"]["futurePayloadField"] = True
        msg["data"]["citizenCategoryCode"] = "POTHOLE"
        VALIDATOR.validate(msg)

    def test_hybrid_ai_nullable_severity_and_uncalibrated_assisted_severity(self):
        # 1. Unavailable severity (null) + null embedding (never invented!)
        no_sev = fixture("AIAnalysisCompleted")
        no_sev["data"]["predictedSeverity"] = None
        no_sev["data"]["imageEmbeddingReference"] = None
        no_sev["data"]["citizenCategoryCode"] = "WASTE"
        no_sev["data"]["requiresManualReview"] = True
        VALIDATOR.validate(no_sev)

        # 2. Gemini assisted severity without calibrated probability (confidence: null)
        assisted = fixture("AIAnalysisCompleted")
        assisted["data"]["predictedSeverity"] = {"level": "HIGH", "confidence": None, "calibrated": False, "provider": "gemini"}
        assisted["data"]["imageEmbeddingReference"] = None
        VALIDATOR.validate(assisted)


if __name__ == "__main__":
    unittest.main()

"""Real broker integration tests against an owned disposable RabbitMQ instance."""
import base64
import hashlib
import json
import time
import unittest

import pika

from test_contracts import fixture
from broker_fixture import connect_disposable
from report_projection_cutover import initialize_fresh, provision, publish, verify_batch
from topology import (
    AI_ANALYSIS, CONSUMERS, EVENTS, EVENT_EXCHANGE, RETRY_EXCHANGE, RETRY_DELAYS_MS,
    PROJECTION_REPLAY_EXCHANGE, REPORT_PROJECTION, declare, declare_lane, dead_queue,
    provision_ai_analysis, queue_name, retry_key, retry_queue,
)


class BrokerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection = connect_disposable(cls.addClassCleanup)
        cls.addClassCleanup(cls.connection.close)
        cls.channel = cls.connection.channel()
        declare(cls.channel)
        declare(cls.channel)  # Same topology may be safely re-run.
        cls.channel.confirm_delivery()

    def count(self, queue):
        return self.channel.queue_declare(queue=queue, passive=True).method.message_count

    def assert_empty(self):
        for consumer in CONSUMERS:
            queues = [queue_name(consumer), dead_queue(consumer)]
            queues.extend(retry_queue(consumer, n) for n in RETRY_DELAYS_MS)
            for queue in queues:
                self.assertEqual(self.count(queue), 0, queue)

    def setUp(self):
        self.assert_empty()

    def tearDown(self):
        self.assert_empty()

    def publish(self, event, exchange, routing_key, attempt=1):
        self.channel.basic_publish(
            exchange=exchange, routing_key=routing_key,
            body=json.dumps(event).encode("utf-8"),
            properties=pika.BasicProperties(
                content_type="application/json", delivery_mode=2,
                message_id=event["eventId"],
                headers={"civicsignal-attempt": attempt},
            ),
            mandatory=True,
        )

    def take(self, queue, timeout=5):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            method, props, body = self.channel.basic_get(queue=queue, auto_ack=False)
            if method is not None:
                return method, props, json.loads(body)
            time.sleep(0.1)
        self.fail(f"No message from {queue} after {timeout}s")

    def ack(self, method):
        self.channel.basic_ack(method.delivery_tag)

    def test_all_seven_routes_exact_fanout(self):
        for event_type, entry in EVENTS.items():
            with self.subTest(event=event_type):
                event = fixture(event_type)
                self.publish(event, EVENT_EXCHANGE, entry["routingKey"])
                for consumer in CONSUMERS:
                    if consumer in entry["consumers"]:
                        method, props, got = self.take(queue_name(consumer))
                        self.assertEqual(got, event)
                        self.assertEqual(props.message_id, event["eventId"])
                        self.assertEqual(props.delivery_mode, 2)
                        self.ack(method)
                    else:
                        self.assertEqual(self.count(queue_name(consumer)), 0)
                self.assert_empty()

    def test_projection_cutover_leaves_legacy_backlog_and_targets_only_the_new_lane(self):
        # All writes in this suite use the owned disposable broker.
        event = fixture("ReportStatusChanged")
        route = EVENTS["ReportStatusChanged"]["routingKey"]
        self.publish(event, EVENT_EXCHANGE, route)
        old_report = queue_name("report")
        new_report = queue_name(REPORT_PROJECTION)
        notification = queue_name("notification")
        self.assertEqual(self.count(old_report), 1)
        self.assertEqual(self.count(notification), 1)
        with self.assertRaises(ValueError):
            initialize_fresh(self.channel)
        provision(self.channel)
        provision(self.channel)
        self.assertEqual(self.count(new_report), 0)

        body = json.dumps(event, indent=2, ensure_ascii=False).encode("utf-8")
        event_id = event["eventId"]
        approved = [{"event_id": event_id, "report_id": event["data"]["reportId"],
                     "revision": event["data"]["workflowRevision"], "routing_key": route,
                     "hash": hashlib.sha256(body).hexdigest()}]
        exported = [{"event_id": event_id, "body_base64": base64.b64encode(body).decode("ascii")}]
        with self.assertRaises(ValueError):
            verify_batch([dict(approved[0], hash="0" * 64)], exported)
        with self.assertRaises(ValueError):
            verify_batch(approved, [*exported, *exported])
        batch = verify_batch(approved, exported)
        publish(self.channel, batch)
        method, properties, received = self.channel.basic_get(new_report, auto_ack=False)
        self.assertEqual(received, body)
        self.assertEqual(properties.message_id, event_id)
        self.assertEqual(properties.delivery_mode, 2)
        self.assertEqual(properties.headers["civicsignal-attempt"], 1)
        self.assertEqual(method.routing_key, route)
        self.ack(method)
        self.assertEqual(self.count(old_report), 1)
        self.assertEqual(self.count(notification), 1)

        self.publish(event, EVENT_EXCHANGE, route)
        self.assertEqual(self.count(new_report), 1)
        self.assertEqual(self.count(old_report), 2)
        self.assertEqual(self.count(notification), 2)
        # Undo synthetic test deliveries only, inside the disposable fixture.
        for queue, count in ((new_report, 1), (old_report, 2), (notification, 2)):
            for _ in range(count):
                method, _, _ = self.take(queue)
                self.ack(method)

    def test_unroutable_events_return_to_confirmed_publisher(self):
        with self.assertRaises(pika.exceptions.UnroutableError):
            self.publish(fixture("ReportCreated"), EVENT_EXCHANGE, "unknown.event")

    def test_permanent_failure_goes_only_to_own_dlq(self):
        event = fixture("AIAnalysisFailed")
        self.publish(event, EVENT_EXCHANGE, EVENTS[event["eventType"]]["routingKey"])
        method, _, _ = self.take(queue_name("workflow"))
        self.channel.basic_reject(method.delivery_tag, requeue=False)
        method, props, got = self.take(dead_queue("workflow"))
        self.assertEqual(got, event)
        self.assertEqual(props.message_id, event["eventId"])
        self.assertEqual(props.headers["x-death"][0]["reason"], "rejected")
        self.ack(method)

    def test_expired_retry_survives_missing_return_binding(self):
        event = fixture("ReportCreated")
        consumer = "workflow"
        self.channel.queue_unbind(queue_name(consumer), "civicsignal.retry.return", consumer)
        try:
            self.publish(event, RETRY_EXCHANGE, retry_key(consumer, 2), 2)
            time.sleep(RETRY_DELAYS_MS[2] / 1000 + 2)
            self.assertEqual(self.count(queue_name(consumer)), 0)
        finally:
            self.channel.queue_bind(queue_name(consumer), "civicsignal.retry.return", consumer)
        method, props, got = self.take(queue_name(consumer), timeout=30)
        self.assertEqual(got, event)
        self.assertEqual(props.message_id, event["eventId"])
        self.ack(method)

    def test_two_delays_then_terminal_dlq_no_cross_consumer_replay(self):
        event = fixture("ReportCreated")
        route = EVENTS[event["eventType"]]["routingKey"]
        self.publish(event, EVENT_EXCHANGE, route)
        # The independent Workflow subscriber succeeds once.
        workflow, _, _ = self.take(queue_name("workflow"))
        self.ack(workflow)
        method, props, got = self.take(queue_name("ai"))
        self.assertEqual(got, event)
        self.assertEqual(props.headers["civicsignal-attempt"], 1)
        for attempt, delay in RETRY_DELAYS_MS.items():
            # Test driver simulates a failed processing attempt; production retry
            # enforcement and durable attempt bookkeeping belong to issue #11.
            start = time.monotonic()
            self.publish(event, RETRY_EXCHANGE, retry_key("ai", attempt), attempt)
            self.ack(method)  # Only after confirmed publish.
            self.assertEqual(self.count(retry_queue("ai", attempt)), 1)
            self.assertEqual(self.count(queue_name("ai")), 0)
            method, props, got = self.take(queue_name("ai"), timeout=delay / 1000 + 10)
            self.assertGreaterEqual(time.monotonic() - start, delay / 1000 - 0.3)
            self.assertEqual(got, event)
            self.assertEqual(props.message_id, event["eventId"])
            self.assertEqual(props.headers["civicsignal-attempt"], attempt)
            self.assertEqual(props.headers["x-death"][0]["queue"], retry_queue("ai", attempt))
            self.assertEqual(props.headers["x-death"][0]["reason"], "expired")
            self.assertEqual(self.count(queue_name("workflow")), 0)
        self.channel.basic_reject(method.delivery_tag, requeue=False)
        method, props, got = self.take(dead_queue("ai"))
        self.assertEqual(got, event)
        self.assertEqual(props.message_id, event["eventId"])
        self.assertEqual(props.headers["civicsignal-attempt"], 3)
        self.assertEqual(props.headers["x-death"][0]["reason"], "rejected")
        self.ack(method)
        self.assert_empty()

    def test_isolated_ai_analysis_lane_keeps_retries_and_dlq_separate_from_legacy_ai(self):
        # Seed a legacy message on civicsignal.ai.events before provisioning the isolated lane.
        legacy_event = fixture("ReportCreated")
        route = EVENTS["ReportCreated"]["routingKey"]
        self.publish(legacy_event, EVENT_EXCHANGE, route)
        wf_msg, _, _ = self.take(queue_name("workflow"))
        self.ack(wf_msg)
        self.assertEqual(self.count(queue_name("ai")), 1)

        provision_ai_analysis(self.channel)
        provision_ai_analysis(self.channel)  # Idempotent
        self.assertEqual(self.count(queue_name(AI_ANALYSIS)), 0)
        self.assertEqual(self.count(queue_name("ai")), 1)  # Legacy untouched

        # New ReportCreated reaches the isolated AI lane; retries and DLQ never cross into legacy ai.*
        new_event = fixture("ReportCreated")
        self.publish(new_event, EVENT_EXCHANGE, route)
        wf2, _, _ = self.take(queue_name("workflow"))
        self.ack(wf2)
        method, props, got = self.take(queue_name(AI_ANALYSIS))
        self.assertEqual(got, new_event)
        self.assertEqual(props.headers["civicsignal-attempt"], 1)

        # Simulate retry tier 2 -> must return ONLY to civicsignal.ai-analysis.events
        self.publish(new_event, RETRY_EXCHANGE, retry_key(AI_ANALYSIS, 2), 2)
        self.ack(method)
        self.assertEqual(self.count(retry_queue(AI_ANALYSIS, 2)), 1)
        self.assertEqual(self.count(retry_queue("ai", 2)), 0)
        method, props, got = self.take(queue_name(AI_ANALYSIS), timeout=RETRY_DELAYS_MS[2] / 1000 + 10)
        self.assertEqual(got, new_event)
        self.assertEqual(props.headers["civicsignal-attempt"], 2)
        self.assertEqual(props.headers["x-death"][0]["queue"], retry_queue(AI_ANALYSIS, 2))

        # Terminal reject -> must dead-letter ONLY to civicsignal.ai-analysis.dlq, never civicsignal.ai.dlq
        self.channel.basic_reject(method.delivery_tag, requeue=False)
        dlq_method, dlq_props, dlq_got = self.take(dead_queue(AI_ANALYSIS))
        self.assertEqual(dlq_got, new_event)
        self.assertEqual(dlq_props.headers["x-death"][0]["reason"], "rejected")
        self.assertEqual(self.count(dead_queue("ai")), 0)
        self.ack(dlq_method)

        # Clean up legacy test messages in the disposable broker
        for _ in range(2):
            m, _, _ = self.take(queue_name("ai"))
            self.ack(m)
        self.assert_empty()


class FreshProjectionTest(unittest.TestCase):
    def setUp(self):
        self.connection = connect_disposable(self.addCleanup)
        self.addCleanup(self.connection.close)
        self.channel = self.connection.channel()

    @staticmethod
    def queues(lane):
        return (queue_name(lane), dead_queue(lane),
                *(retry_queue(lane, attempt) for attempt in RETRY_DELAYS_MS))

    def state(self, queue):
        return self.channel.queue_declare(queue=queue, passive=True).method

    def assert_legacy_empty(self):
        for lane in CONSUMERS:
            for queue in self.queues(lane):
                state = self.state(queue)
                self.assertEqual((state.message_count, state.consumer_count), (0, 0), queue)

    def test_fresh_topology_creates_all_twenty_queues_and_is_idempotent(self):
        initialize_fresh(self.channel)
        initialize_fresh(self.channel)
        queues = [queue for lane in (*CONSUMERS, REPORT_PROJECTION) for queue in self.queues(lane)]
        self.assertEqual(len(set(queues)), 20)
        for queue in queues:
            state = self.state(queue)
            self.assertEqual((state.message_count, state.consumer_count), (0, 0), queue)

    def test_ready_messages_in_each_projection_queue_block_fresh_initialization(self):
        declare(self.channel)
        declare_lane(self.channel, REPORT_PROJECTION)
        self.channel.confirm_delivery()
        for queue in self.queues(REPORT_PROJECTION):
            with self.subTest(queue=queue):
                self.assert_legacy_empty()
                body = ("Keep " + queue).encode()
                props = pika.BasicProperties(message_id=queue, delivery_mode=2)
                self.channel.basic_publish("", queue, body, props, mandatory=True)
                with self.assertRaisesRegex(ValueError, queue + " has 1 ready messages"):
                    initialize_fresh(self.channel)
                self.assertEqual(self.state(queue).message_count, 1)
                method, received_props, received_body = self.channel.basic_get(queue)
                self.assertEqual((received_props.message_id, received_body), (queue, body))
                self.channel.basic_ack(method.delivery_tag)

        with self.assertRaises(pika.exceptions.ChannelClosedByBroker) as missing:
            with self.connection.channel() as probe:
                probe.exchange_declare(exchange=PROJECTION_REPLAY_EXCHANGE, passive=True)
        self.assertEqual(missing.exception.reply_code, 404)
        self.channel.basic_publish(EVENT_EXCHANGE, "workflow.status.changed", b"probe", mandatory=True)
        self.assertEqual(self.state(queue_name("report")).message_count, 1)
        self.assertEqual(self.state(queue_name(REPORT_PROJECTION)).message_count, 0)

    def test_active_consumer_with_no_ready_messages_blocks_initialization(self):
        declare(self.channel)
        declare_lane(self.channel, REPORT_PROJECTION)
        self.assert_legacy_empty()
        for queue in self.queues(REPORT_PROJECTION):
            with self.subTest(queue=queue), self.connection.channel() as consumer:
                consumer.basic_consume(queue, lambda *_: None)
                with self.assertRaisesRegex(ValueError, queue + " has 0 ready messages and 1 active consumers"):
                    initialize_fresh(self.channel)


if __name__ == "__main__":
    unittest.main()

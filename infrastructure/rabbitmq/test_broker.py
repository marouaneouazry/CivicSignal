"""Real broker integration tests; requires a fresh dedicated RabbitMQ instance."""
import json
import os
import time
import unittest

import pika

from test_contracts import fixture
from topology import (
    CONSUMERS, EVENTS, EVENT_EXCHANGE, RETRY_EXCHANGE, RETRY_DELAYS_MS,
    connect, declare, dead_queue, queue_name, retry_key, retry_queue,
)


class BrokerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("RABBITMQ_TEST_ISOLATED") != "1":
            raise RuntimeError("Use a disposable broker; set RABBITMQ_TEST_ISOLATED=1")
        cls.connection = connect()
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
        method, props, got = self.take(queue_name(consumer), timeout=int(os.environ.get("RABBITMQ_DLX_RECOVERY_TIMEOUT", "210")))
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


if __name__ == "__main__":
    unittest.main()

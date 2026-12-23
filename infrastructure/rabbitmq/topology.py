"""Declare only infrastructure; no consumer or business retry implementation."""
import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EVENTS = json.loads((ROOT / "events.json").read_text(encoding="utf-8"))
CONSUMERS = ("ai", "workflow", "report", "notification")
EVENT_EXCHANGE = "civicsignal.events"
RETRY_EXCHANGE = "civicsignal.retry"
RETURN_EXCHANGE = "civicsignal.retry.return"
DEAD_EXCHANGE = "civicsignal.dead"
REPORT_PROJECTION = "report-projection"
AI_ANALYSIS = "ai-analysis"
PROJECTION_REPLAY_EXCHANGE = "civicsignal.report-projection.replay"
ISOLATED_LANES = (REPORT_PROJECTION, AI_ANALYSIS)
MAX_ATTEMPTS = 3
# One initial processing attempt, followed by exactly two eligible retry tiers.
RETRY_DELAYS_MS = {2: 5000, 3: 10000}


def queue_name(consumer):
    return f"civicsignal.{consumer}.events"


def retry_queue(consumer, next_attempt):
    if consumer not in (*CONSUMERS, *ISOLATED_LANES) or next_attempt not in RETRY_DELAYS_MS:
        raise ValueError("Unknown consumer or retry attempt")
    return f"civicsignal.{consumer}.retry.{next_attempt}"


def retry_key(consumer, next_attempt):
    if consumer not in (*CONSUMERS, *ISOLATED_LANES) or next_attempt not in RETRY_DELAYS_MS:
        raise ValueError("Unknown consumer or retry attempt")
    return f"{consumer}.{next_attempt}"


def dead_queue(consumer):
    return f"civicsignal.{consumer}.dlq"


def declare(channel):
    """Idempotent, non-destructive declarations; incompatible existing queues fail."""
    channel.exchange_declare(exchange=EVENT_EXCHANGE, exchange_type="topic", durable=True)
    for exchange in (RETRY_EXCHANGE, RETURN_EXCHANGE, DEAD_EXCHANGE):
        channel.exchange_declare(exchange=exchange, exchange_type="direct", durable=True)

    for consumer in CONSUMERS:
        declare_lane(channel, consumer)

    for event in EVENTS.values():
        for consumer in event["consumers"]:
            channel.queue_bind(queue=queue_name(consumer), exchange=EVENT_EXCHANGE,
                               routing_key=event["routingKey"])


def declare_lane(channel, consumer):
    # Declare DLQ/return destinations before any queues that dead-letter to them.
    channel.queue_declare(queue=dead_queue(consumer), durable=True,
                          arguments={"x-queue-type": "quorum", "x-delivery-limit": -1})
    channel.queue_bind(queue=dead_queue(consumer), exchange=DEAD_EXCHANGE,
                       routing_key=consumer)
    channel.queue_declare(
        queue=queue_name(consumer), durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-strategy": "at-least-once",
            "x-overflow": "reject-publish",
            "x-dead-letter-exchange": DEAD_EXCHANGE,
            "x-dead-letter-routing-key": consumer,
            "x-delivery-limit": -1,
        },
    )
    channel.queue_bind(queue=queue_name(consumer), exchange=RETURN_EXCHANGE,
                       routing_key=consumer)
    for next_attempt, delay in RETRY_DELAYS_MS.items():
        name = retry_queue(consumer, next_attempt)
        channel.queue_declare(
            queue=name, durable=True,
            arguments={
                "x-queue-type": "quorum",
                "x-message-ttl": delay,
                "x-dead-letter-strategy": "at-least-once",
                "x-overflow": "reject-publish",
                "x-dead-letter-exchange": RETURN_EXCHANGE,
                "x-dead-letter-routing-key": consumer,
            },
        )
        channel.queue_bind(queue=name, exchange=RETRY_EXCHANGE,
                           routing_key=retry_key(consumer, next_attempt))


def connect():
    """Credentials are supplied at runtime; never embedded, printed or committed."""
    import pika

    username = os.environ["RABBITMQ_USER"]
    password = os.environ["RABBITMQ_PASSWORD"]
    params = pika.ConnectionParameters(
        host=os.environ.get("RABBITMQ_HOST", "127.0.0.1"),
        port=int(os.environ.get("RABBITMQ_PORT", "5672")),
        virtual_host=os.environ.get("RABBITMQ_VHOST", "/"),
        credentials=pika.PlainCredentials(username, password),
        connection_attempts=15,
        retry_delay=2,
        socket_timeout=5,
        blocked_connection_timeout=10,
    )
    return pika.BlockingConnection(params)


def provision_ai_analysis(channel):
    """Idempotently declare the isolated AI lane (main, retry 2/3, DLQ) without touching legacy civicsignal.ai.* queues."""
    declare_lane(channel, AI_ANALYSIS)
    channel.queue_bind(
        queue=queue_name(AI_ANALYSIS),
        exchange=EVENT_EXCHANGE,
        routing_key=EVENTS["ReportCreated"]["routingKey"],
    )


def provision_isolated_lanes(channel):
    """Declare standard topology plus the isolated report-projection and ai-analysis lanes non-destructively."""
    declare(channel)
    declare_lane(channel, REPORT_PROJECTION)
    channel.exchange_declare(exchange=PROJECTION_REPLAY_EXCHANGE, exchange_type="direct", durable=True)
    for event_name in ("ReportStatusChanged", "ReportValidated", "ReportAssigned"):
        route = EVENTS[event_name]["routingKey"]
        for exchange in (EVENT_EXCHANGE, PROJECTION_REPLAY_EXCHANGE):
            channel.queue_bind(queue=queue_name(REPORT_PROJECTION), exchange=exchange, routing_key=route)
    provision_ai_analysis(channel)


def main():
    parser = argparse.ArgumentParser(description="Declare CivicSignal RabbitMQ topology non-destructively.")
    parser.add_argument(
        "--include-isolated-lanes",
        action="store_true",
        help="Also declare isolated report-projection and ai-analysis lanes without touching legacy queues.",
    )
    args = parser.parse_args()
    connection = connect()
    try:
        channel = connection.channel()
        if args.include_isolated_lanes:
            provision_isolated_lanes(channel)
            print("CivicSignal RabbitMQ topology (including isolated report-projection and ai-analysis lanes) declared.")
        else:
            declare(channel)
            print("CivicSignal RabbitMQ topology declared.")
    finally:
        connection.close()


if __name__ == "__main__":
    main()

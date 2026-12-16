"""Explicit operator primitives. Importing this module never connects or writes."""

import argparse
import base64
import hashlib
import json
import os
from uuid import UUID

import pika

from topology import (
    CONSUMERS, EVENTS, EVENT_EXCHANGE, REPORT_PROJECTION, PROJECTION_REPLAY_EXCHANGE,
    RETRY_DELAYS_MS, connect, dead_queue, declare, declare_lane, queue_name, retry_queue,
)


PROJECTABLE = {
    name: EVENTS[name]["routingKey"]
    for name in ("ReportStatusChanged", "ReportValidated", "ReportAssigned")
}


def plan(inventory):
    """Build a reviewable metadata manifest from a quiescent, classified inventory."""
    report = inventory["databases"]["report_db"]
    workflow = inventory["databases"]["workflow_db"]
    reports = {row["id"] for row in report["reports"]}
    cases = {row["report_id"] for row in workflow["cases"]}
    if reports != cases or any(row["classification"] == "unresolved" for row in inventory["entries"]):
        raise ValueError("Unresolved report, case or queue evidence requires review")
    if any(not row["published_at"] for row in report["outbox"] + workflow["outbox"]):
        raise ValueError("Outbox is not drained at the cutover boundary")
    if any(row["routing_key"] not in PROJECTABLE.values() for row in workflow["outbox"]):
        raise ValueError("Workflow outbox contains an unsupported projection route")
    status_outbox = sorted(
        (row["report_id"], row["revision"], row["old_status"], row["new_status"])
        for row in workflow["outbox"]
        if row["routing_key"] == PROJECTABLE["ReportStatusChanged"]
    )
    status_history = sorted(
        (row["report_id"], row["revision"], row["old_status"], row["new_status"]) for row in workflow["history"]
    )
    latest_status = {report_id: new for report_id, _, _, new in status_history}
    if status_outbox != status_history or latest_status != {row["report_id"]: row["status"] for row in workflow["cases"]}:
        raise ValueError("Workflow status history cannot be reconstructed from the outbox")
    for case in workflow["cases"]:
        validations = [row for row in workflow["outbox"] if row["report_id"] == case["report_id"]
                       and row["routing_key"] == PROJECTABLE["ReportValidated"]]
        if bool(validations) != case["approved"]:
            raise ValueError("Workflow approval cannot be reconstructed from the outbox")
        if validations:
            latest = max(validations, key=lambda row: row["revision"])
            if any(latest[field] != case[field] for field in ("category", "severity", "priority")):
                raise ValueError("Latest approval metadata differs from the Workflow case")
    fields = ("event_id", "report_id", "revision", "routing_key", "hash")
    return [{field: row[field] for field in fields} for row in workflow["outbox"]]


def provision(channel):
    """Declare the new lane on an already initialized vhost during the approved pause."""
    declare_lane(channel, REPORT_PROJECTION)
    channel.exchange_declare(exchange=PROJECTION_REPLAY_EXCHANGE, exchange_type="direct", durable=True)
    for route in PROJECTABLE.values():
        for exchange in (EVENT_EXCHANGE, PROJECTION_REPLAY_EXCHANGE):
            channel.queue_bind(queue=queue_name(REPORT_PROJECTION), exchange=exchange, routing_key=route)


def initialize_fresh(channel):
    """Check ready messages and consumers before provisioning a stopped vhost."""
    for consumer in (*CONSUMERS, REPORT_PROJECTION):
        queues = [queue_name(consumer), dead_queue(consumer)]
        queues.extend(retry_queue(consumer, attempt) for attempt in RETRY_DELAYS_MS)
        for queue in queues:
            # A missing queue closes its probe channel. Only that failure is safe to ignore.
            try:
                with channel.connection.channel() as probe:
                    state = probe.queue_declare(queue=queue, passive=True).method
            except pika.exceptions.ChannelClosedByBroker as error:
                if error.reply_code != 404:
                    raise
                continue
            if state.message_count or state.consumer_count:
                raise ValueError(f"{queue} has {state.message_count} ready messages and {state.consumer_count} "
                                 "active consumers. Use the reviewed cutover procedure.")
    declare(channel)
    provision(channel)


def verify_batch(approved, exported):
    """Read an approved metadata manifest and independent exact-byte outbox export."""
    by_id = {record["event_id"]: record for record in exported}
    expected = {record["event_id"] for record in approved}
    if len(by_id) != len(exported) or len(expected) != len(approved) or set(by_id) != expected:
        raise ValueError("Duplicate, missing or extra replay event")
    batch = []
    facets = set()
    for record in approved:
        event_id = record["event_id"]
        report_id = record["report_id"]
        body = base64.b64decode(by_id[event_id]["body_base64"], validate=True)
        event = json.loads(body)
        revision = record["revision"]
        route = record["routing_key"]
        data = event.get("data", {})
        event_type = event.get("eventType")
        facet = report_id, revision, event_type
        if (len(body) > 1_000_000 or str(UUID(event_id)) != event_id
                or str(UUID(report_id)) != report_id or type(revision) is not int or revision < 1
                or hashlib.sha256(body).hexdigest() != record["hash"]
                or event.get("eventId") != event_id or event.get("correlationId") != report_id
                or event.get("producer") != "workflow-service" or event.get("schemaVersion") != 1
                or data.get("reportId") != report_id or data.get("workflowRevision") != revision
                or PROJECTABLE.get(event_type) != route or facet in facets):
            raise ValueError("Outbox body does not match the approved event metadata")
        facets.add(facet)
        batch.append((report_id, revision, route, event_id, body))
    return sorted(batch)


def publish(channel, batch):
    """Publish only to the new Report lane. Repeating an identical batch is safe."""
    channel.confirm_delivery()
    for _, _, route, event_id, body in batch:
        channel.basic_publish(
            exchange=PROJECTION_REPLAY_EXCHANGE, routing_key=route, body=body,
            properties=pika.BasicProperties(
                content_type="application/json", delivery_mode=2, message_id=event_id,
                headers={"civicsignal-attempt": 1},
            ),
            mandatory=True,
        )


def main():
    parser = argparse.ArgumentParser(description="Initialize an empty projection vhost with all applications and publishers stopped")
    parser.add_argument("--fresh-vhost", required=True)
    args = parser.parse_args()
    if args.fresh_vhost in ("", "/") or args.fresh_vhost != os.environ.get("RABBITMQ_VHOST"):
        parser.error("Use an explicitly named, newly created vhost matching RABBITMQ_VHOST")
    with connect() as connection:
        with connection.channel() as channel:
            initialize_fresh(channel)
    print("Fresh projection topology is ready. Consumer activation is a separate step.")


if __name__ == "__main__":
    main()

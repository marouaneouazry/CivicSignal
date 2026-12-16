"""Read the local incident inventory. This command cannot deliver or publish a message."""

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path

from topology import EVENTS


BROKER = "civicsignal-rabbitmq-1"
POSTGRES = "civicsignal-postgres-1"
SQL = {
    "report_db": """
        SELECT json_build_object(
            'reports', (SELECT coalesce(json_agg(r), '[]') FROM
                (SELECT id, status, category_code, severity, priority FROM report.reports ORDER BY id) r),
            'outbox', (SELECT coalesce(json_agg(o), '[]') FROM
                (SELECT event_id, report_id, routing_key, published_at,
                    encode(sha256(convert_to(body,'UTF8')),'hex') AS hash FROM report.event_outbox) o),
            'projection_schema', to_regclass('report.projection_attempts') IS NOT NULL
        );
    """,
    "workflow_db": """
        SELECT json_build_object(
            'cases', (SELECT coalesce(json_agg(c), '[]') FROM
                (SELECT report_id, status, workflow_revision, category, severity, priority,
                    validated_at IS NOT NULL AS approved FROM workflow.workflow_cases ORDER BY report_id) c),
            'history', (SELECT coalesce(json_agg(h), '[]') FROM
                (SELECT c.report_id, s.revision, s.old_status, s.new_status
                    FROM workflow.status_history s JOIN workflow.workflow_cases c ON c.id=s.case_id
                    ORDER BY c.report_id,s.revision) h),
            'outbox', (SELECT coalesce(json_agg(o), '[]') FROM
                (SELECT event_id, report_id, revision, routing_key, published_at,
                    body::jsonb #>> '{data,oldStatus}' AS old_status,
                    body::jsonb #>> '{data,newStatus}' AS new_status,
                    body::jsonb #>> '{data,category}' AS category,
                    body::jsonb #>> '{data,severity}' AS severity,
                    body::jsonb #>> '{data,priority}' AS priority,
                    encode(sha256(convert_to(body,'UTF8')),'hex') AS hash
                    FROM workflow.event_outbox JOIN workflow.workflow_cases ON workflow_cases.id=case_id) o),
            'delivery', (SELECT coalesce(json_agg(a), '[]') FROM
                (SELECT event_id, body_hash, attempt, disposition FROM workflow.delivery_attempts) a)
        );
    """,
    "notification_db": """
        SELECT json_build_object(
            'notifications', (SELECT count(*) FROM notification.notifications),
            'processed', (SELECT count(*) FROM notification.processed_events),
            'email', (SELECT count(*) FROM notification.email_delivery),
            'delivery', (SELECT coalesce(json_agg(a), '[]') FROM
                (SELECT event_id, body_hash, attempt, disposition FROM notification.delivery_attempts) a)
        );
    """,
}


def run(container, *args, sql=None):
    result = subprocess.run(
        ["docker", "exec", "-i", container, *args], input=sql or "", text=True,
        encoding="utf-8", capture_output=True, timeout=90,
    )
    if result.returncode:
        raise RuntimeError(f"Read-only inventory command failed for {container}")
    return result.stdout.strip()


def counters(broker=BROKER, vhost="/"):
    raw = run(broker, "rabbitmqctl", "-q", "list_queues", "-p", vhost, "name", "type",
              "messages_ready", "messages_unacknowledged", "consumers")
    queues = {}
    for row in raw.splitlines():
        name, kind, ready, unacked, consumers = row.split("\t")
        if name == "name":
            continue
        if kind != "quorum" or int(unacked) or int(consumers):
            raise RuntimeError("Inventory requires quiescent quorum queues")
        queues[name] = int(ready)
    if not queues:
        raise RuntimeError("No queues found in the default vhost")
    return queues


def peek(queue, count, broker=BROKER, vhost="/"):
    # RabbitMQ 4.2.9 rabbit_quorum_queue:peek uses the same internal Raft
    # query but formats only 64 payload bytes. Hash the full body in-node.
    name = json.dumps(queue)
    virtual_host = json.dumps(vhost)
    expr = f"""
    {{ok,Q}} = rabbit_amqqueue:lookup(rabbit_misc:r(<<{virtual_host}>>,queue,<<{name}>>)),
    Rows = lists:map(fun(Pos) ->
      {{ok,{{_,M}}}} = ra:aux_command(amqqueue:get_pid(Q), {{peek,Pos}}),
      C = mc:protocol_state(mc:prepare(read,mc:convert(mc_amqpl,M))),
      {{Props,Body}} = rabbit_basic:from_content(C),
      E = json:decode(Body),
      D = maps:get(<<"data">>,E),
      H = case element(4,Props) of undefined -> []; Headers -> Headers end,
      Attempt = case rabbit_misc:table_lookup(H,<<"civicsignal-attempt">>) of
                    {{_,A}} -> A; _ -> null end,
      #{{position=>Pos,messageId=>element(10,Props),routes=>mc:routing_keys(M),attempt=>Attempt,
        sha256=>binary:encode_hex(crypto:hash(sha256,Body),lowercase),
        envelope=>maps:with([<<"eventId">>,<<"eventType">>,<<"producer">>,
                    <<"correlationId">>,<<"causationId">>,<<"occurredAt">>],E),
        business=>maps:with([<<"reportId">>,<<"workflowRevision">>,
                    <<"oldStatus">>,<<"newStatus">>],D)}}
    end,lists:seq(1,{count})), io:format("~s~n",[json:encode(Rows)]).
    """
    output = run(broker, "rabbitmqctl", "-q", "eval", expr)
    return [{"queue": queue, **row} for row in json.loads(output.splitlines()[0])]


def database(name, query):
    shell = 'export PGOPTIONS="-c default_transaction_read_only=on"; exec psql -XqAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1"'
    txn = f"BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n{query}\nROLLBACK;\n"
    return json.loads(run(POSTGRES, "sh", "-c", shell, "sh", name, sql=txn))


def classify(row, outbox, report_ids, case_ids, previous_synthetic):
    envelope = row["envelope"]
    event = envelope.get("eventId")
    report = row["business"].get("reportId")
    if not event or not report or event != row["messageId"] or report != envelope.get("correlationId"):
        return "unresolved"
    entry = outbox.get(event)
    contract = EVENTS.get(envelope.get("eventType"))
    if (entry and contract and entry["published_at"] and entry["report_id"] == report
            and entry["hash"] == row["sha256"] and entry["routing_key"] == contract["routingKey"]
            and envelope.get("producer") == contract["producer"]
            and (row["queue"].endswith(".dlq") or contract["routingKey"] in row["routes"])):
        return "confirmed"
    if (event, row["sha256"]) in previous_synthetic and report not in report_ids | case_ids and not entry:
        return "prior-test"
    return "unresolved"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prior_classified", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    private_root = Path(".local-dev").resolve()
    if args.output.resolve().parent != private_root:
        parser.error("Inventory output must stay in the repository's ignored .local-dev directory")
    previous = json.loads(args.prior_classified.read_text(encoding="utf-8-sig"))["messages"]
    if not run(BROKER, "rabbitmqctl", "version").startswith("4.2.9"):
        raise RuntimeError("Unsupported RabbitMQ version for the positional hash inspection")
    start = counters()
    rows = [row for queue, count in start.items() if count for row in peek(queue, count)]
    databases = {name: database(name, query) for name, query in SQL.items()}
    if counters() != start:
        raise RuntimeError("Queue counters changed during the read-only inspection")
    report = databases["report_db"]
    if report["projection_schema"]:
        report["projection"] = database("report_db", """
            SELECT json_build_object(
                'events', (SELECT count(*) FROM report.projection_events),
                'history', (SELECT count(*) FROM report.public_status_history),
                'delivery', (SELECT coalesce(json_agg(a), '[]') FROM
                    (SELECT event_id, body_hash, attempt, disposition FROM report.projection_attempts) a)
            );
        """)
    workflow = databases["workflow_db"]
    outbox = {row["event_id"]: row for row in report["outbox"] + workflow["outbox"]}
    report_ids = {row["id"] for row in report["reports"]}
    case_ids = {row["report_id"] for row in workflow["cases"]}
    prior_synthetic = {
        (row["envelope"]["eventId"], row["sha256"])
        for row in previous if row["classification"] == "orphan from incident batch"
    }
    previous_positions = {(r["queue"], r["envelope"]["eventId"], r["sha256"]) for r in previous}
    for row in rows:
        row["classification"] = classify(row, outbox, report_ids, case_ids, prior_synthetic)
        row["previous"] = (row["queue"], row["envelope"]["eventId"], row["sha256"]) in previous_positions
    with args.output.open("x", encoding="utf-8") as output:
        json.dump({"queues": start, "entries": rows, "databases": databases}, output, indent=2)
    for queue, ready in sorted(start.items()):
        if ready:
            print(queue, ready, dict(Counter((r["classification"], r["previous"]) for r in rows if r["queue"] == queue)))


if __name__ == "__main__":
    main()

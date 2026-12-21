"""Rehearse browser flow and coordinated restore on containers this process creates."""

import argparse
import hashlib
import http.client
import json
import mimetypes
import os
import re
import secrets
import socket
import subprocess
import sys
import tarfile
import threading
import time
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import pika


ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "infrastructure" / directory) for directory in ("rabbitmq", "local-dev")]
from provision_minio import provision as provision_minio
from read_projection_inventory import counters, peek
from report_projection_cutover import initialize_fresh


DATABASES = ("auth", "report", "workflow", "notification")
SERVICES = ("eureka-server", "auth-service", "api-gateway", "report-service", "workflow-service", "notification-service")
POSTGIS = "postgis/postgis:17-3.7@sha256:0ea2759d63dae90e778f689bb65b5bc698929697ee188a1ca0aba104b3772264"
RABBIT = "rabbitmq:4.2.9-management@sha256:ccc474914a27f60b402c0945847b4b95987968525bc608a25f91b4baab299055"
MINIO = "civicsignal/minio:RELEASE.2025-10-15T17-29-55Z"
VHOST = "projection-rehearsal"


def run(*args, **kwargs):
    try:
        return subprocess.run(args, check=True, timeout=180, **kwargs).stdout
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"Disposable {args[0]} command failed with exit {error.returncode}") from None


def wait_until(label, probe, timeout=120):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if probe():
                return
        except (OSError, subprocess.CalledProcessError, pika.exceptions.AMQPError):
            pass
        time.sleep(1)
    raise RuntimeError(f"Timed out waiting for disposable {label}")


def available_port():
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        return port.getsockname()[1]


class Fixtures:
    def __init__(self, cleanup):
        self.cleanup = cleanup
        self.prefix = "cs-projection-" + uuid4().hex[:12]
        self.password = secrets.token_hex(24)

    def container(self, suffix, image, args, command=()):
        name = self.prefix + "-" + suffix
        run("docker", "run", "--detach", "--pull=never", "--name", name, *args, image, *command,
            capture_output=True)
        self.cleanup.callback(subprocess.run, ["docker", "rm", "-fv", name], capture_output=True)
        return name

    def volume(self, suffix):
        name = self.prefix + "-" + suffix
        run("docker", "volume", "create", name, capture_output=True)
        self.cleanup.callback(subprocess.run, ["docker", "volume", "rm", name], capture_output=True)
        return name

    @staticmethod
    def port(name, container_port):
        output = run("docker", "port", name, f"{container_port}/tcp", capture_output=True).decode().strip()
        if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", output):
            raise RuntimeError("Fixture port is not bound exclusively to loopback")
        port = int(output.split(":")[1])
        if port < 1024 or port in (4200, 4201, 5432, 5672, 8080, 9000, 15672):
            raise RuntimeError("Fixture must use a separate port from development")
        return port

    def postgres(self, suffix):
        name = self.container(suffix, POSTGIS, ["-p", "127.0.0.1::5432",
                              "-e", f"POSTGRES_PASSWORD={self.password}"])
        wait_until("PostgreSQL", lambda: subprocess.run(
            ["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
            capture_output=True, timeout=5).returncode == 0)
        for service in DATABASES:
            sql(name, "postgres", f"CREATE ROLE {service}_fixture LOGIN PASSWORD '{self.password}';\n"
                                  f"CREATE DATABASE {service}_db OWNER {service}_fixture;")
        sql(name, "report_db", "CREATE EXTENSION IF NOT EXISTS postgis;")
        return name

    def broker(self, suffix, volume):
        name = self.container(suffix, RABBIT, [
            "--hostname", VHOST, "-e", f"RABBITMQ_NODENAME=rabbit@{VHOST}",
            "-e", f"RABBITMQ_ERLANG_COOKIE={self.password}",
            "-e", "RABBITMQ_DEFAULT_USER=fixture", "-e", f"RABBITMQ_DEFAULT_PASS={self.password}",
            "-p", "127.0.0.1::5672", "--mount", f"source={volume},target=/var/lib/rabbitmq"])
        port = self.port(name, 5672)
        wait_until("RabbitMQ", lambda: self.broker_ready(port, "/"))
        return name, port

    def broker_ready(self, port, vhost):
        with self.connect(port, vhost):
            return True

    def connect(self, port, vhost=VHOST):
        return pika.BlockingConnection(pika.ConnectionParameters(
            "127.0.0.1", port, vhost, pika.PlainCredentials("fixture", self.password),
            socket_timeout=3, stack_timeout=5, blocked_connection_timeout=5))


def sql(container, database, statement):
    return run("docker", "exec", "-i", container, "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
               "-U", "postgres", "-d", database, input=statement.encode(), capture_output=True).decode().strip()


def web_proxy(static, gateway, marker, cleanup):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def handle_request(self):
            path = urlsplit(self.path).path
            if path == "/_civicsignal-smoke-fixture":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(marker.encode())
                return
            if path.startswith("/api/"):
                self.forward()
                return
            file = (static / path.lstrip("/")).resolve()
            if not file.is_relative_to(static):
                self.send_error(403)
                return
            if not file.is_file():
                file = static / "index.html"
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(file)[0] or "application/octet-stream")
            self.end_headers()
            self.wfile.write(file.read_bytes())

        def forward(self):
            excluded = {"connection", "transfer-encoding", "host", "keep-alive"}
            headers = {k: v for k, v in self.headers.items() if k.lower() not in excluded}
            upstream = http.client.HTTPConnection("127.0.0.1", gateway, timeout=35)
            try:
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                upstream.request(self.command, self.path, body or None, headers)
                response = upstream.getresponse()
                self.send_response(response.status)
                for key, value in response.getheaders():
                    if key.lower() not in excluded:
                        self.send_header(key, value)
                self.end_headers()
                try:
                    while chunk := response.read1(65536):
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except http.client.IncompleteRead:
                    if not response.getheader("Content-Type", "").startswith("text/event-stream"):
                        raise
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                pass
            finally:
                upstream.close()

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_request

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    cleanup.callback(server.server_close)
    cleanup.callback(server.shutdown)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


def create_keys(work, *, eligibility=False):
    program = """
    const {generateKeyPairSync,randomUUID}=require('node:crypto');
    const fs=require('node:fs');
    for(const name of ['auth','workflow','notification',...process.argv.slice(1)]){
      const {privateKey,publicKey}=generateKeyPairSync('rsa',{modulusLength:2048});
      if(name==='auth') fs.writeFileSync('auth.pem',privateKey.export({type:'pkcs8',format:'pem'}));
      else {
        const kid=randomUUID();
        fs.writeFileSync(name+'-private.jwk',JSON.stringify({...privateKey.export({format:'jwk'}),kid}));
        fs.writeFileSync(name+'-public.jwk',JSON.stringify({...publicKey.export({format:'jwk'}),kid}));
      }
    }
    """
    run("node", "-e", program, *(["auth-eligibility"] if eligibility else []), cwd=work)


def app_environment(work, ports, db_port, broker_port, storage_port, fixtures, origins, photo):
    urls = {name: f"http://127.0.0.1:{port}" for name, port in ports.items()}
    common = {
        "SERVER_ADDRESS": "127.0.0.1", "SERVICE_HOSTNAME": "127.0.0.1",
        "EUREKA_URL": urls["eureka-server"] + "/eureka/",
        "EUREKA_CLIENT_REGISTRYFETCHINTERVALSECONDS": "2",
        "EUREKA_INSTANCE_HEARTBEATINTERVALSECONDS": "2",
        "AUTH_JWT_ISSUER": "https://projection.example.test", "AUTH_JWT_AUDIENCE": "civicsignal-rehearsal",
        "AUTH_JWKS_URI": urls["auth-service"] + "/.well-known/jwks.json",
        "AUTH_ALLOWED_ORIGINS": ",".join(origins), "AUTH_REFRESH_COOKIE_SECURE": "false",
        "DB_HOST": "127.0.0.1", "DB_PORT": str(db_port), "RABBITMQ_ENABLED": "true",
        "RABBITMQ_HOST": "127.0.0.1", "RABBITMQ_PORT": str(broker_port),
        "RABBITMQ_USER": "fixture", "RABBITMQ_PASSWORD": fixtures.password, "RABBITMQ_VHOST": VHOST,
        "AUTH_JWT_PRIVATE_KEY_LOCATION": (work / "auth.pem").as_uri(),
        "WORKFLOW_DIRECTORY_ENABLED": "true", "CIVICSIGNAL_NOTIFICATION_DIRECTORY_ENABLED": "true",
        "REPORT_WORKFLOW_URL": urls["workflow-service"], "WORKFLOW_AUTH_URL": urls["auth-service"],
        "WORKFLOW_REPORT_URL": urls["report-service"], "NOTIFICATION_AUTH_URL": urls["auth-service"],
        "NOTIFICATION_REPORT_URL": urls["report-service"], "NOTIFICATION_EMAIL_ENABLED": "false",
        "WORKFLOW_ANALYSIS_TIMEOUT_SECONDS": "1",
        "REPORT_PHOTO_ENABLED": "true", "REPORT_PHOTO_ENDPOINT": f"http://127.0.0.1:{storage_port}",
        "REPORT_PROJECTION_ENABLED": "true",
        **photo,
    }
    for service in DATABASES:
        common[f"{service.upper()}_DB_USER"] = service + "_fixture"
        common[f"{service.upper()}_DB_PASSWORD"] = fixtures.password
    for service in ("workflow", "notification"):
        for kind in ("private", "public"):
            common[f"{service.upper()}_DIRECTORY_{kind.upper()}_JWK_FILE"] = str(work / f"{service}-{kind}.jwk")
    # Child services cannot import the development .env from this new cwd.
    host_env = {key: value for key, value in os.environ.items()
                if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "JAVA_HOME", "USERPROFILE"}}
    return {**host_env, **common}


def start_apps(work, jars, ports, env, cleanup):
    for service in SERVICES:
        files = list((jars / service / "target").glob(f"{service}-*.jar"))
        if len(files) != 1:
            raise RuntimeError(f"Expected one scratch JAR for {service}")
        with (work / f"{service}.log").open("wb") as log:
            process = subprocess.Popen(["java", "-XX:ActiveProcessorCount=2", "-Xms48m", "-Xmx240m", "-jar", str(files[0])],
                                       env={**env, "SERVER_PORT": str(ports[service])},
                                       cwd=work, stdout=log, stderr=subprocess.STDOUT)
        cleanup.callback(stop_process, process)
        if service == "eureka-server":
            wait_until(service, lambda: healthy(ports[service]))
    for service in SERVICES:
        wait_until(service, lambda: healthy(ports[service]))


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def healthy(port):
    with urlopen(f"http://127.0.0.1:{port}/actuator/health", timeout=3) as response:
        return json.load(response)["status"] == "UP"


def snapshot_state(database, broker):
    databases = {}
    for service in DATABASES:
        name = service + "_db"
        tables = sql(database, name, """
            SELECT quote_ident(schemaname)||'.'||quote_ident(tablename)
            FROM pg_tables WHERE schemaname IN ('public','report','workflow','notification')
            AND tablename NOT IN ('spatial_ref_sys') ORDER BY 1;""").splitlines()
        databases[name] = {}
        for table in tables:
            if not re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", table):
                raise RuntimeError("Unexpected table identifier in fixture")
            digest = sql(database, name, f"""
                BEGIN READ ONLY;
                SELECT count(*)||':'||encode(sha256(convert_to(
                    coalesce(string_agg(j,E'\\n' ORDER BY j),''),'UTF8')),'hex')
                FROM (SELECT to_jsonb(r)::text j FROM {table} r) rows;
                ROLLBACK;""")
            databases[name][table] = digest
    outboxes = {}
    for service in ("report", "workflow"):
        outboxes[service] = sql(database, service + "_db", f"""
            BEGIN READ ONLY;
            SELECT event_id||'|'||encode(sha256(convert_to(body,'UTF8')),'hex')
            FROM {service}.event_outbox ORDER BY event_id;
            ROLLBACK;""").splitlines()
    queues = counters(broker, VHOST)
    messages = [row for name, count in sorted(queues.items()) if count for row in peek(name, count, broker, VHOST)]
    if queues != counters(broker, VHOST):
        raise RuntimeError("Snapshot queue counters changed during capture")
    return {"tables": databases, "outboxes": outboxes, "queues": queues, "messages": messages}


def restore_rehearsal(fixtures, database, broker, work):
    boundary = snapshot_state(database, broker)
    if not boundary["messages"] or any(not events for events in boundary["outboxes"].values()):
        raise RuntimeError("Rehearsal needs a nonempty broker and both outboxes")
    if any(count for queue, count in boundary["queues"].items() if ".retry." in queue):
        raise RuntimeError("Drain retry timers before freezing the snapshot boundary")
    run("docker", "stop", broker, capture_output=True)
    broker_archive = work / "rabbitmq.tar"
    with broker_archive.open("wb") as output:
        run("docker", "cp", f"{broker}:/var/lib/rabbitmq/.", "-", stdout=output)
    with tarfile.open(broker_archive) as archive:
        if not any("mnesia" in name for name in archive.getnames()):
            raise RuntimeError("Broker snapshot is missing durable node data")
    restored_database = fixtures.postgres("restored-db")
    for service in DATABASES:
        name = service + "_db"
        dump = work / f"{name}.dump"
        with dump.open("wb") as output:
            run("docker", "exec", database, "pg_dump", "-Fc", "-U", "postgres", name, stdout=output)
        with dump.open("rb") as source:
            run("docker", "exec", "-i", restored_database, "pg_restore", "--exit-on-error",
                "--clean", "--if-exists", "-U", "postgres", "-d", name, stdin=source, capture_output=True)
    volume = fixtures.volume("restored-rabbit")
    with broker_archive.open("rb") as source:
        run("docker", "run", "--rm", "--pull=never", "--network", "none", "--user", "0", "-i",
            "--mount", f"source={volume},target=/var/lib/rabbitmq", "--entrypoint", "tar",
            RABBIT, "-xpf", "-", "-C", "/var/lib/rabbitmq", stdin=source, capture_output=True)
    restored_broker, _ = fixtures.broker("restored-rabbit", volume)
    restored = snapshot_state(restored_database, restored_broker)
    (work / "boundary.json").write_text(json.dumps(boundary, indent=2), encoding="utf-8")
    (work / "restored.json").write_text(json.dumps(restored, indent=2), encoding="utf-8")
    if restored != boundary:
        difference = [key for key in boundary if boundary[key] != restored[key]]
        raise RuntimeError(f"Disposable restore mismatched in: {', '.join(difference)}")
    print(f"Restore matched {sum(map(len, boundary['tables'].values()))} tables, "
          f"{sum(map(len, boundary['outboxes'].values()))} outbox event IDs and hashes, "
          f"{len(boundary['queues'])} queues and {len(boundary['messages'])} exact queue positions and hashes.",
          flush=True)


def seed_staff(database, origin, password):
    department = str(uuid4())
    sql(database, "report_db", "INSERT INTO report.categories(code,label) VALUES ('POTHOLE','Nid-de-poule');")
    sql(database, "workflow_db", f"INSERT INTO workflow.departments(id,name) VALUES ('{department}','Synthetic service');")
    users = {}
    for label, role in (("manager", "MANAGER"), ("agent", "AGENT"), ("outsider", "AGENT"), ("citizen2", "CITIZEN")):
        email = f"{label}-{uuid4().hex}@example.test"
        payload = json.dumps({"email": email, "password": password, "firstName": "Synthetic", "lastName": label}).encode()

        def register():
            request = Request(origin + "/api/auth/register", payload, {"Content-Type": "application/json"})
            with urlopen(request, timeout=5) as response:
                return response.status == 201

        wait_until("Gateway registration", register, timeout=90)
        identity = sql(database, "auth_db", f"SELECT id FROM users WHERE email='{email}';")
        if not re.fullmatch(r"[0-9a-f-]{36}", identity):
            raise RuntimeError("Fixture staff identity missing")
        if role != "CITIZEN":
            sql(database, "auth_db", f"""
                BEGIN;
                UPDATE users SET department_id='{department}' WHERE id='{identity}';
                DELETE FROM user_roles WHERE user_id='{identity}';
                INSERT INTO user_roles(user_id,role_id) SELECT '{identity}',id FROM roles WHERE name='{role}';
                COMMIT;""")
        users[label] = {"email": email, "id": identity}
    return department, users


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-jars", type=Path, required=True, help="Scratch backend directory with packaged services")
    parser.add_argument("--browser", type=Path, required=True, help="Installed Chromium-family executable")
    parser.add_argument("--playwright-dir", type=Path, required=True, help="Directory containing the playwright-core dependency")
    args = parser.parse_args()
    if not all(path.exists() for path in (args.backend_jars, args.browser, args.playwright_dir)):
        parser.error("Supply existing scratch jars, Chromium and Playwright locations")
    folder = ROOT / ".verification" / ("projection-run-" + uuid4().hex[:10])
    work = folder / "isolated" / "runtime"
    work.mkdir(parents=True)
    print(f"Disposable rehearsal evidence and logs: {folder}", flush=True)
    create_keys(work)
    with ExitStack() as owned:
        fixtures = Fixtures(owned)
        database = fixtures.postgres("db")
        broker, broker_port = fixtures.broker("rabbit", fixtures.volume("source-rabbit"))
        run("docker", "exec", broker, "rabbitmqctl", "-q", "add_vhost", VHOST, capture_output=True)
        run("docker", "exec", broker, "rabbitmqctl", "-q", "set_permissions", "-p", VHOST,
            "fixture", ".*", ".*", ".*", capture_output=True)
        with fixtures.connect(broker_port) as connection:
            initialize_fresh(connection.channel())
            initialize_fresh(connection.channel())
        fresh = counters(broker, VHOST)
        if len(fresh) != 20 or any(fresh.values()):
            raise RuntimeError("Fresh topology did not initialize exactly 20 empty queues")
        print("Fresh named vhost initialized twice with 20 empty queues.", flush=True)
        storage = fixtures.container("minio", MINIO, [
            "-p", "127.0.0.1::9000", "-e", "MINIO_ROOT_USER=fixture-root",
            "-e", f"MINIO_ROOT_PASSWORD={fixtures.password}"], ["server", "/data"])
        storage_port = fixtures.port(storage, 9000)
        wait_until("MinIO", lambda: urlopen(
            f"http://127.0.0.1:{storage_port}/minio/health/ready", timeout=3).status == 200)
        photo = {"REPORT_PHOTO_ACCESS_KEY": "fixture-report",
                 "REPORT_PHOTO_SECRET_KEY": secrets.token_hex(24), "REPORT_PHOTO_BUCKET": "fixture-photos"}
        os.environ.update({"MINIO_ROOT_USER": "fixture-root", "MINIO_ROOT_PASSWORD": fixtures.password, **photo})
        provision_minio(f"127.0.0.1:{storage_port}")
        ports = dict(zip(SERVICES, (available_port() for _ in SERVICES)))
        if len(set(ports.values())) != len(SERVICES) or any(4200 <= p <= 9001 for p in ports.values()):
            raise RuntimeError("Application ports were not isolated")
        marker = secrets.token_hex(24)
        with ExitStack() as apps:
            origins = [web_proxy((ROOT / "frontend" / "dist" / name / "browser").resolve(),
                                 ports["api-gateway"], marker, apps) for name in ("portal", "dashboard")]
            env = app_environment(work, ports, fixtures.port(database, 5432), broker_port, storage_port,
                                  fixtures, origins, photo)
            start_apps(work, args.backend_jars.resolve(), ports, env, apps)
            print("Six disposable Java services are healthy.", flush=True)
            department, users = seed_staff(database, origins[1], fixtures.password)
            browser_input = {
                "origins": origins, "marker": marker, "department": department, "users": users,
                "password": fixtures.password, "minioPort": storage_port,
                "browser": str(args.browser.resolve()), "playwright": str(args.playwright_dir.resolve()),
            }
            run("node", str(Path(__file__).with_name("projection-browser.cjs")),
                input=json.dumps(browser_input).encode(), cwd=work)
        restore_rehearsal(fixtures, database, broker, work)


if __name__ == "__main__":
    main()

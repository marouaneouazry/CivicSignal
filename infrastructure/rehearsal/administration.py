"""Verify municipal administration using only newly created, disposable services."""

import argparse
import http.client
import json
import os
import secrets
import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4
from urllib.error import HTTPError
from urllib.request import Request

from projection import (
    ROOT, MINIO, SERVICES, VHOST, Fixtures, app_environment, available_port, create_keys,
    initialize_fresh, provision_minio, run, start_apps, wait_until, web_proxy,
)


def eligibility_relay(port, marker, cleanup):
    """Relay genuine workload requests and reproduce failures before selected writes."""
    fault = "none"
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_PUT(self):
            nonlocal fault
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            if self.path == "/fixture-fault":
                if self.headers.get("X-Fixture-Marker") != marker or body not in (b"none", b"reserve", b"outcome"):
                    self.send_error(403)
                    return
                with lock:
                    fault = body.decode()
                self.send_response(204)
                self.end_headers()
                return
            if not self.path.startswith("/internal/auth/eligibility/"):
                self.send_error(404)
                return
            with lock:
                blocked = fault == ("outcome" if self.path.endswith("/outcome") else "reserve")
            if blocked:
                self.send_error(503)
                return
            upstream = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
            try:
                upstream.request("PUT", self.path, body, {
                    "Content-Type": "application/json", "Authorization": self.headers.get("Authorization", ""),
                })
                reply = upstream.getresponse()
                payload = reply.read()
                self.send_response(reply.status)
                self.send_header("Content-Type", reply.getheader("Content-Type", "application/json"))
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            finally:
                upstream.close()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    cleanup.callback(server.server_close)
    cleanup.callback(server.shutdown)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


def bootstrap(work, jars, env, email, password):
    source = Path(__file__).with_name("AdministrationBootstrap.java")
    run("javac", "-d", str(work), str(source), cwd=work)
    jar, = (jars / "auth-service" / "target").glob("auth-service-*.jar")
    with (work / "admin-bootstrap.log").open("wb") as output:
        run("java", "-XX:ActiveProcessorCount=2", "-Xmx240m", "-Dloader.path=" + str(work),
            "-Dloader.main=AdministrationBootstrap", "-cp", str(jar),
            "org.springframework.boot.loader.launch.PropertiesLauncher",
            input=f"{email}\n{password}\n".encode(), cwd=work, env=env, stdout=output, stderr=output)


def gateway_auth_ready(origin):
    request = Request(origin + "/api/auth/login", b"{}", {"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=5):
            return False
    except HTTPError as response:
        return response.code == 400


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-jars", required=True, type=Path)
    parser.add_argument("--browser", required=True, type=Path)
    parser.add_argument("--playwright-dir", required=True, type=Path)
    args = parser.parse_args()
    jars, browser, playwright = (path.resolve() for path in (args.backend_jars, args.browser, args.playwright_dir))
    if not all(path.exists() for path in (jars, browser, playwright)):
        parser.error("Supply existing scratch JARs, a Chromium executable and playwright-core")
    folder = ROOT / ".verification" / ("administration-run-" + uuid4().hex[:10])
    work = folder / "isolated" / "runtime"
    work.mkdir(parents=True)
    print(f"Disposable municipal administration logs: {folder}", flush=True)
    create_keys(work, eligibility=True)
    with ExitStack() as owned:
        for key in (*work.glob("*.jwk"), *work.glob("*.pem")):
            owned.callback(key.unlink, missing_ok=True)
        fixtures = Fixtures(owned)
        database = fixtures.postgres("db")
        broker, broker_port = fixtures.broker("rabbit", fixtures.volume("rabbit"))
        run("docker", "exec", broker, "rabbitmqctl", "-q", "add_vhost", VHOST, capture_output=True)
        run("docker", "exec", broker, "rabbitmqctl", "-q", "set_permissions", "-p", VHOST,
            "fixture", ".*", ".*", ".*", capture_output=True)
        with fixtures.connect(broker_port) as connection:
            initialize_fresh(connection.channel())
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
        if len(set(ports.values())) != len(SERVICES) or any(p <= 9001 for p in ports.values()):
            raise RuntimeError("Application ports were not isolated")
        marker = secrets.token_hex(24)
        with ExitStack() as apps:
            origins = [web_proxy((ROOT / "frontend" / "dist" / name / "browser").resolve(),
                                 ports["api-gateway"], marker, apps) for name in ("portal", "dashboard")]
            relay = eligibility_relay(ports["workflow-service"], marker, apps)
            env = app_environment(work, ports, fixtures.port(database, 5432), broker_port, storage_port,
                                  fixtures, origins, photo)
            env.update({
                "REPORT_PROJECTION_ENABLED": "false",
                "REPORT_AUTH_URL": f"http://127.0.0.1:{ports['auth-service']}",
                "AUTH_WORKFLOW_URL": relay, "WORKFLOW_ELIGIBILITY_ENABLED": "true",
                "AUTH_ELIGIBILITY_PRIVATE_JWK_FILE": str(work / "auth-eligibility-private.jwk"),
                "AUTH_ELIGIBILITY_PUBLIC_JWK_FILE": str(work / "auth-eligibility-public.jwk"),
            })
            administrator = f"{uuid4().hex}@example.test"
            bootstrap(work, jars, env, administrator, fixtures.password)
            start_apps(work, jars, ports, env, apps)
            wait_until("Gateway Auth discovery", lambda: gateway_auth_ready(origins[1]))
            print("Disposable Auth bootstrap and six-service startup succeeded.", flush=True)
            data = {"origins": origins, "marker": marker, "relay": relay, "administrator": administrator,
                    "password": fixtures.password, "minioPort": storage_port,
                    "browser": str(browser), "playwright": str(playwright)}
            run("node", str(Path(__file__).with_name("administration-browser.cjs")),
                input=json.dumps(data).encode(), cwd=work)


if __name__ == "__main__":
    main()

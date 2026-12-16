"""Own the disposable broker for the integration suite."""

import os
import re
import secrets
import subprocess
import time

import pika


IMAGE = "rabbitmq:4.2.9-management@sha256:ccc474914a27f60b402c0945847b4b95987968525bc608a25f91b4baab299055"


def docker(*args, environment=None):
    try:
        result = subprocess.run(
            ("docker", *args), env=environment, capture_output=True, text=True,
            check=True, timeout=180,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(f"Docker {args[0]} failed for the disposable RabbitMQ fixture") from None
    return result.stdout.strip()


def connect_disposable(add_cleanup):
    username = "civicsignal_test"
    secret = secrets.token_hex(24)
    # CI retrieves this exact image in a separate step so startup cannot hide a registry error.
    pull_policy = ("--pull=never",) if os.environ.get("GITHUB_ACTIONS") == "true" else ()
    container = docker(
        "run", *pull_policy, "--detach", "--rm", "--publish", "127.0.0.1::5672",
        "--env", "RABBITMQ_DEFAULT_USER", "--env", "RABBITMQ_DEFAULT_PASS",
        "--env", "RABBITMQ_SERVER_ADDITIONAL_ERL_ARGS=-rabbit dead_letter_worker_publisher_confirm_timeout 1000",
        IMAGE,
        environment={**os.environ, "RABBITMQ_DEFAULT_USER": username, "RABBITMQ_DEFAULT_PASS": secret},
    )
    if not re.fullmatch(r"[a-f0-9]{64}", container):
        raise RuntimeError("Docker did not return a disposable RabbitMQ container ID")
    add_cleanup(docker, "stop", container)

    address = docker("port", container, "5672/tcp")
    match = re.fullmatch(r"127\.0\.0\.1:(\d+)", address)
    if not match or int(match[1]) in (0, 5672):
        raise RuntimeError("The RabbitMQ fixture must have a dedicated mapped loopback port")
    params = pika.ConnectionParameters(
        host="127.0.0.1", port=int(match[1]), credentials=pika.PlainCredentials(username, secret),
        socket_timeout=3, stack_timeout=5, blocked_connection_timeout=10,
    )
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            return pika.BlockingConnection(params)
        except pika.exceptions.AMQPConnectionError:
            time.sleep(1)
    raise RuntimeError("The disposable RabbitMQ broker did not accept its generated credentials")

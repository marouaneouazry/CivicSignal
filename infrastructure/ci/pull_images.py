"""Fetch the existing disposable CI fixture images before tests start."""

import argparse
import random
import re
import subprocess
import sys
import time


POSTGRES = "postgres:17.12"
POSTGIS = "postgis/postgis:17-3.7@sha256:0ea2759d63dae90e778f689bb65b5bc698929697ee188a1ca0aba104b3772264"
RABBIT = "rabbitmq:4.2.9-management@sha256:ccc474914a27f60b402c0945847b4b95987968525bc608a25f91b4baab299055"
RYUK = "testcontainers/ryuk:0.14.0"
FIXTURES = {
    "auth-service": (POSTGRES, RYUK),
    "report-service": (POSTGIS, RABBIT, RYUK),
    "workflow-service": (POSTGIS, POSTGRES, RABBIT, RYUK),
    "notification-service": (POSTGRES, RABBIT, RYUK),
    "rabbitmq": (RABBIT,),
}
MAX_ATTEMPTS = 3


def classify(output):
    output = output.lower()
    if "you have reached your pull rate limit" in output:
        return "Docker Hub pull quota exhausted", False
    if re.search(r"\b429\b|too many requests|toomanyrequests", output):
        return "HTTP 429 registry throttling", True
    if re.search(r"\b(?:401|403)\b|unauthorized|authentication required|incorrect username or password|pull access denied", output):
        return "registry authentication or access denied (check Docker Hub access and credentials)", False
    if re.search(r"\b(?:502|503|504)\b|tls handshake timeout|i/o timeout|connection reset|unexpected eof", output):
        return "temporary registry or network failure", True
    return "unclassified Docker pull failure (check runner Docker availability and image reference)", False


def prepare(image):
    try:
        cached = subprocess.run(
            ["docker", "image", "inspect", image], capture_output=True, timeout=20, check=False,
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        print("Docker image inspection could not complete.", file=sys.stderr)
        return False
    if cached:
        print(f"Image available locally: {image}", flush=True)
        return True

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            result = subprocess.run(
                ["docker", "pull", image], capture_output=True, text=True,
                errors="replace", timeout=120, check=False,
            )
        except subprocess.TimeoutExpired:
            reason, retry = "Docker pull timed out", True
        except OSError:
            reason, retry = "Docker command could not start", False
        else:
            if result.returncode == 0:
                print(f"Image pulled: {image}", flush=True)
                return True
            reason, retry = classify(result.stderr + "\n" + result.stdout)

        # Raw registry output can contain sensitive request details.
        print(f"{image} (attempt {attempt}/{MAX_ATTEMPTS}): {reason}", file=sys.stderr, flush=True)
        if not retry or attempt == MAX_ATTEMPTS:
            return False
        time.sleep(10 * 2 ** (attempt - 1) + random.uniform(0, 5))

    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", choices=FIXTURES)
    parser.add_argument("--buildkit-image")
    args = parser.parse_args()
    images = FIXTURES[args.fixture]
    if args.buildkit_image:
        images += (args.buildkit_image,)
    return 0 if all(prepare(image) for image in images) else 1


if __name__ == "__main__":
    sys.exit(main())

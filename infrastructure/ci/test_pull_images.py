import contextlib
import io
import subprocess
import unittest
from unittest.mock import patch

import pull_images


def result(code, error=""):
    return subprocess.CompletedProcess([], code, stdout="", stderr=error)


class PrepareImageTest(unittest.TestCase):
    def prepare_with(self, *results):
        output = io.StringIO()
        with (
            patch.object(pull_images.subprocess, "run", side_effect=results) as docker,
            patch.object(pull_images.time, "sleep") as sleep,
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            success = pull_images.prepare(pull_images.RABBIT)
        return success, docker.call_count, sleep.call_count, output.getvalue()

    def test_existing_image_needs_no_pull(self):
        success, calls, waits, _ = self.prepare_with(result(0))
        self.assertEqual((success, calls, waits), (True, 1, 0))

    def test_token_endpoint_throttling_retries_even_with_authorization_wrapper(self):
        success, calls, waits, log = self.prepare_with(
            result(1), result(1, "failed to authorize: token endpoint responded 429"), result(0),
        )
        self.assertEqual((success, calls, waits), (True, 3, 1))
        self.assertIn("HTTP 429", log)

    def test_pull_quota_does_not_retry(self):
        success, calls, waits, log = self.prepare_with(
            result(1), result(1, "429: You have reached your pull rate limit"),
        )
        self.assertEqual((success, calls, waits), (False, 2, 0))
        self.assertIn("pull quota exhausted", log)

    def test_access_denied_fails_without_exposing_raw_diagnostics(self):
        for error in ("401 Unauthorized", "403 Forbidden", "incorrect username or password"):
            with self.subTest(error=error):
                success, calls, waits, log = self.prepare_with(
                    result(1), result(1, f"{error} synthetic-sensitive-detail"),
                )
                self.assertEqual((success, calls, waits), (False, 2, 0))
                self.assertIn("authentication or access denied", log)
                self.assertNotIn("synthetic-sensitive-detail", log)

    def test_temporary_failures_stop_after_three_attempts(self):
        success, calls, waits, log = self.prepare_with(
            result(1), result(1, "503 Service Unavailable"),
            subprocess.TimeoutExpired("docker pull", 120), result(1, "Too Many Requests"),
        )
        self.assertEqual((success, calls, waits), (False, 4, 2))
        self.assertIn("attempt 3/3", log)

    def test_unknown_failure_remains_fatal(self):
        success, calls, waits, log = self.prepare_with(result(1), result(1, "manifest unknown"))
        self.assertEqual((success, calls, waits), (False, 2, 0))
        self.assertIn("unclassified Docker pull failure", log)


if __name__ == "__main__":
    unittest.main()

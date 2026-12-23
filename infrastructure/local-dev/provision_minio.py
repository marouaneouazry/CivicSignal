"""Provision the local Report identity without replacing existing secrets or policies."""

import io
import json
import os
from pathlib import Path
from uuid import uuid4

from minio import Minio
from minio.credentials import StaticProvider
from minio.error import S3Error
from minio.minioadmin import MinioAdmin
from urllib3 import PoolManager, Timeout


class ProvisionError(Exception):
    """An actionable message safe to print without request or credential details."""


def policy_for(bucket, template_name="report-photos-policy.json"):
    template = Path(__file__).resolve().parents[1] / "minio" / template_name
    policy = json.loads(template.read_text(encoding="utf-8"))
    policy["Statement"][0]["Resource"] = [f"arn:aws:s3:::{bucket}/reports/*"]
    return policy


def normalize_policy(policy):
    # MinIO may reorder the action/resource arrays when it stores the policy.
    for statement in policy.get("Statement", []):
        for field in ("Action", "Resource"):
            if isinstance(statement.get(field), list):
                statement[field].sort()
    return policy


def check_private(storage, bucket):
    try:
        storage.get_bucket_policy(bucket)
    except S3Error as exc:
        if exc.code == "NoSuchBucketPolicy":
            return
        raise
    raise ProvisionError("The Report bucket has a bucket policy. Review it and remove public grants before retrying.")


def verify_report_credentials(report, bucket, ai_reader=None):
    # Only ever delete this run's unique probe. Existing photos are never touched.
    key = f"reports/local-dev-probe-{uuid4()}"
    payload = b"civicsignal local storage check"
    try:
        report.put_object(bucket, key, io.BytesIO(payload), len(payload))
        if report.stat_object(bucket, key).size != len(payload):
            raise ProvisionError("The Report MinIO read probe returned an unexpected size.")
        if ai_reader is not None:
            if ai_reader.stat_object(bucket, key).size != len(payload):
                raise ProvisionError("The AI MinIO read-only probe returned an unexpected size.")
            write_denied = False
            try:
                ai_reader.put_object(bucket, f"reports/local-dev-ai-write-denied-{uuid4()}", io.BytesIO(b"x"), 1)
            except S3Error as exc:
                write_denied = exc.code in {"AccessDenied", "AllAccessDisabled"}
            if not write_denied:
                raise ProvisionError("The AI MinIO user was unexpectedly permitted to write objects. Review its read-only policy.")
    finally:
        report.remove_object(bucket, key)


def _provision_ai_readonly_user(admin, endpoint, transport, bucket, root_user, root_secret, report_user, report_secret):
    ai_user = (os.environ.get("AI_MINIO_ACCESS_KEY") or "").strip()
    ai_secret = (os.environ.get("AI_MINIO_SECRET_KEY") or "").strip()
    if not ai_user and not ai_secret:
        return None
    if not ai_user or not ai_secret:
        raise ProvisionError("Set both AI_MINIO_ACCESS_KEY and AI_MINIO_SECRET_KEY in .env, or omit both.")
    if ai_user in {root_user, report_user} or ai_secret in {root_secret, report_secret}:
        raise ProvisionError("Configure dedicated read-only AI MinIO credentials distinct from root and Report credentials.")

    policy_name = "ai-photos-readonly" if bucket == "civicsignal-report-photos" else f"ai-photos-readonly-{bucket}"
    expected = policy_for(bucket, "ai-photos-readonly-policy.json")
    policies = json.loads(admin.policy_list())
    if policy_name in policies:
        actual = json.loads(admin.policy_info(policy_name))
        if normalize_policy(actual) != normalize_policy(expected):
            raise ProvisionError("The existing AI read-only MinIO policy differs. Review it manually before retrying.")
    else:
        admin.policy_add(policy_name, policy=expected)

    users = json.loads(admin.user_list() or "{}")
    if ai_user not in (users or {}):
        admin.user_add(ai_user, ai_secret)
    user = json.loads(admin.user_info(ai_user))
    names = set(filter(None, user.get("policyName", "").split(",")))
    if user.get("status") != "enabled" or user.get("memberOf") or names - {policy_name}:
        raise ProvisionError("The AI MinIO user is disabled or has extra grants. Review it without resetting credentials.")
    if not names:
        admin.attach_policy([policy_name], user=ai_user)
    return Minio(endpoint, ai_user, ai_secret, secure=False, region="us-east-1", http_client=transport)


def provision(endpoint="127.0.0.1:9000"):
    root_user, root_secret = os.environ["MINIO_ROOT_USER"], os.environ["MINIO_ROOT_PASSWORD"]
    report_user, report_secret = os.environ["REPORT_PHOTO_ACCESS_KEY"], os.environ["REPORT_PHOTO_SECRET_KEY"]
    if report_user == root_user or report_secret == root_secret:
        raise ProvisionError("Configure dedicated Report MinIO credentials distinct from the administrator.")

    transport = PoolManager(timeout=Timeout(connect=3, read=10), retries=False)
    admin = MinioAdmin(endpoint=endpoint, credentials=StaticProvider(root_user, root_secret),
                       secure=False, http_client=transport)
    storage = Minio(endpoint, root_user, root_secret, secure=False, http_client=transport)
    report = Minio(endpoint, report_user, report_secret, secure=False, region="us-east-1", http_client=transport)
    bucket = os.environ["REPORT_PHOTO_BUCKET"]
    # Keep the established default policy name and isolate custom buckets.
    policy_name = "report-photos" if bucket == "civicsignal-report-photos" else f"report-photos-{bucket}"
    expected = policy_for(bucket)

    policies = json.loads(admin.policy_list())
    if policy_name in policies:
        actual = json.loads(admin.policy_info(policy_name))
        if normalize_policy(actual) != normalize_policy(expected):
            raise ProvisionError("The existing Report MinIO policy differs. Review it manually before retrying.")
    else:
        admin.policy_add(policy_name, policy=expected)

    if not storage.bucket_exists(bucket):
        storage.make_bucket(bucket)
    check_private(storage, bucket)

    users = json.loads(admin.user_list() or "{}")
    if report_user not in (users or {}):
        admin.user_add(report_user, report_secret)
    user = json.loads(admin.user_info(report_user))
    names = set(filter(None, user.get("policyName", "").split(",")))
    if user.get("status") != "enabled" or user.get("memberOf") or names - {policy_name}:
        raise ProvisionError("The Report MinIO user is disabled or has other grants. Review it without resetting credentials.")
    if not names:
        admin.attach_policy([policy_name], user=report_user)
    ai_reader = _provision_ai_readonly_user(
        admin, endpoint, transport, bucket, root_user, root_secret, report_user, report_secret
    )
    try:
        verify_report_credentials(report, bucket, ai_reader=ai_reader)
    except S3Error:
        raise ProvisionError("MinIO access probe failed. Check Report and AI read-only credentials and policies in .env.") from None
    return ai_reader is not None


if __name__ == "__main__":
    try:
        ai_verified = provision()
    except ProvisionError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("MinIO provisioning failed. Check local MinIO health and administrator credentials in .env.") from None
    if ai_verified:
        print("Private MinIO Report bucket, policy, dedicated Report credentials, and read-only AI credentials verified.")
    else:
        print("Private MinIO Report bucket, policy and dedicated credentials verified.")

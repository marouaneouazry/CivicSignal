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


def policy_for(bucket):
    template = Path(__file__).resolve().parents[1] / "minio" / "report-photos-policy.json"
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


def verify_report_credentials(report, bucket):
    # Only ever delete this run's unique probe. Existing photos are never touched.
    key = f"reports/local-dev-probe-{uuid4()}"
    payload = b"civicsignal local storage check"
    try:
        report.put_object(bucket, key, io.BytesIO(payload), len(payload))
        if report.stat_object(bucket, key).size != len(payload):
            raise ProvisionError("The Report MinIO read probe returned an unexpected size.")
    finally:
        report.remove_object(bucket, key)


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
    try:
        verify_report_credentials(report, bucket)
    except S3Error:
        raise ProvisionError("Report MinIO access failed. Check its existing credentials and restricted policy in .env.") from None


if __name__ == "__main__":
    try:
        provision()
    except ProvisionError as exc:
        raise SystemExit(str(exc)) from None
    except Exception:
        raise SystemExit("MinIO provisioning failed. Check local MinIO health and administrator credentials in .env.") from None
    print("Private MinIO Report bucket, policy and dedicated credentials verified.")

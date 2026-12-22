"""Private MinIO S3v4 read-only photo reader for CivicSignal internal classification requests.

Preserves private MinIO storage:
- Enforces the exact Report photo object-key pattern ``reports/<report-uuid>/<photo-uuid>.(jpg|png|webp)``.
- Signs S3v4 GET requests with dedicated credentials from environment variables.
- Never exposes credentials, signed URLs, or internal storage errors in responses or logs.
- Enforces strict streaming byte ceiling (5 MiB) before buffering image bytes.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import re
from typing import Protocol
from urllib.parse import quote, urlsplit

import httpx

from .errors import AIProblemError
from .settings import AISettings

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()

REPORT_OBJECT_KEY_PATTERN = re.compile(
    r"^reports/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/"
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(jpg|png|webp)$"
)

EXT_TO_MIME = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


class PhotoObjectReader(Protocol):
    """Protocol for reading private report photo bytes by validated object key."""

    def fetch_photo(self, object_key: str, *, max_bytes: int) -> tuple[bytes, str | None]:
        """Return ``(raw_bytes, content_type)`` for a validated private object key."""


def validate_report_object_key(object_key: str, *, expected_report_id: str | None = None) -> str:
    """Validate private Report MinIO object key format and optional report UUID ownership."""
    clean = (object_key or "").strip()
    match = REPORT_OBJECT_KEY_PATTERN.match(clean)
    if not match:
        raise AIProblemError(
            status=400,
            code="INVALID_IMAGE_KEY",
            title="Invalid report photo reference",
            detail="Image keys must match the private report photo key format reports/<reportId>/<photoId>.(jpg|png|webp).",
            violations=[
                {
                    "field": "imageKeys",
                    "code": "INVALID_IMAGE_KEY",
                    "message": "Invalid private report object key format.",
                }
            ],
        )
    key_report_id = match.group(1)
    if expected_report_id is not None and key_report_id != expected_report_id.strip().lower():
        raise AIProblemError(
            status=400,
            code="INVALID_IMAGE_KEY",
            title="Image key does not belong to report",
            detail="Every image key must belong to the specified reportId.",
            violations=[
                {
                    "field": "imageKeys",
                    "code": "REPORT_KEY_MISMATCH",
                    "message": "Image key prefix does not match reportId.",
                }
            ],
        )
    return clean


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def build_s3v4_get_headers(
    *,
    endpoint: str,
    bucket: str,
    object_key: str,
    access_key: str,
    secret_key: str,
    region: str = "us-east-1",
    now_utc: dt.datetime | None = None,
) -> tuple[str, dict[str, str]]:
    """Build signed AWS Signature Version 4 headers for a private MinIO S3 GET request."""
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Invalid MinIO endpoint URL")

    canonical_uri = "/" + quote(f"{bucket}/{object_key}", safe="/-_.~")
    host = parsed.netloc
    url = f"{parsed.scheme}://{host}{canonical_uri}"

    canonical_headers = f"host:{host}\nx-amz-content-sha256:{EMPTY_SHA256}\nx-amz-date:{amz_date}\n"
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        ["GET", canonical_uri, "", canonical_headers, signed_headers, EMPTY_SHA256]
    )

    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )

    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, "s3")
    k_signing = _hmac_sha256(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    auth_header = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    headers = {
        "Host": host,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": EMPTY_SHA256,
        "Authorization": auth_header,
    }
    return url, headers


class MinioPhotoReader:
    """Read-only private MinIO client using AWS SigV4 GET over httpx."""

    def __init__(self, settings: AISettings) -> None:
        self._settings = settings

    @property
    def is_configured(self) -> bool:
        return bool(
            self._settings.minio_enabled
            and self._settings.minio_endpoint
            and self._settings.minio_bucket
            and self._settings.minio_access_key
            and self._settings.minio_secret_key
        )

    def fetch_photo(self, object_key: str, *, max_bytes: int) -> tuple[bytes, str | None]:
        if not self.is_configured:
            raise AIProblemError(
                status=503,
                code="STORAGE_NOT_CONFIGURED",
                title="Private photo storage is not configured",
                detail="Configure AI_MINIO_ENABLED and read-only MinIO credentials to classify by object key.",
            )

        url, headers = build_s3v4_get_headers(
            endpoint=self._settings.minio_endpoint,
            bucket=self._settings.minio_bucket,
            object_key=object_key,
            access_key=self._settings.minio_access_key,
            secret_key=self._settings.minio_secret_key,
            region=self._settings.minio_region,
        )

        try:
            with httpx.Client(timeout=self._settings.minio_timeout_seconds, follow_redirects=False) as client:
                with client.stream("GET", url, headers=headers) as resp:
                    if resp.status_code == 404:
                        raise AIProblemError(
                            status=404,
                            code="STORAGE_OBJECT_NOT_FOUND",
                            title="Report photo not found",
                            detail="One or more requested report photos were not found in private storage.",
                        )
                    if resp.status_code != 200:
                        raise AIProblemError(
                            status=502,
                            code="STORAGE_UNAVAILABLE",
                            title="Unable to retrieve report photo",
                            detail="Private object storage rejected or failed to fulfill the read request.",
                        )

                    content_length_raw = resp.headers.get("content-length")
                    if content_length_raw and content_length_raw.isdigit() and int(content_length_raw) > max_bytes:
                        raise AIProblemError(
                            status=413,
                            code="IMAGE_TOO_LARGE",
                            title="Stored image exceeds maximum size",
                            detail=f"Image exceeds the maximum allowed size of {max_bytes} bytes.",
                        )

                    chunks: list[bytes] = []
                    total = 0
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        total += len(chunk)
                        if total > max_bytes:
                            raise AIProblemError(
                                status=413,
                                code="IMAGE_TOO_LARGE",
                                title="Stored image exceeds maximum size",
                                detail=f"Image exceeds the maximum allowed size of {max_bytes} bytes.",
                            )
                        chunks.append(chunk)

                    content_type = resp.headers.get("content-type")
                    if not content_type:
                        ext = object_key.rsplit(".", 1)[-1].lower()
                        content_type = EXT_TO_MIME.get(ext)
                    return b"".join(chunks), content_type
        except AIProblemError:
            raise
        except httpx.HTTPError as exc:
            raise AIProblemError(
                status=502,
                code="STORAGE_UNAVAILABLE",
                title="Private photo storage unreachable",
                detail="Could not reach private object storage within the configured timeout.",
            ) from exc

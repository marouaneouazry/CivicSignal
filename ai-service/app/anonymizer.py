"""Best-effort metadata stripping and text redaction prior to explicitly approved external AI calls.

IMPORTANT PRIVACY LIMITATIONS:
- Stripping EXIF/GPS/XMP/IPTC/ICC metadata and applying pattern-based text redaction is NOT
  complete image or text anonymization.
- Visible faces, vehicle license plates, personal names, street signs, house numbers, or other
  identifying details embedded in photographs or free-text descriptions are NOT automatically
  detected or removed.
- Real external Gemini processing is therefore strictly opt-in and fails closed unless the input
  is explicitly approved for external processing (for the academic demo, only non-sensitive
  synthetic fixtures or manually reviewed non-sensitive test inputs).
- Citizen identities (userId), credentials, precise coordinates, and private MinIO object keys/URLs
  are never transmitted to external providers.
"""

from __future__ import annotations

import io
import re

from PIL import Image, ImageOps

ALLOWED_EXTERNAL_APPROVAL_BASES: frozenset[str] = frozenset(
    {
        "SYNTHETIC_FIXTURE",
        "MANUALLY_REVIEWED_NON_SENSITIVE",
    }
)

PRIVACY_LIMITATIONS_NOTICE = (
    "Metadata stripping (EXIF/GPS/XMP/IPTC) and regex text redaction do NOT provide complete "
    "anonymization: visible faces, license plates, personal names, and other identifying details "
    "inside photos or descriptions are not automatically removed. External Gemini calls fail closed "
    "unless inputs are explicitly approved as non-sensitive synthetic or manually reviewed fixtures."
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_URL_RE = re.compile(r"(?:https?|ftp|s3)://\S+|www\.\S+", re.IGNORECASE)
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,4}\d{2,4}")
_GPS_PAIR_RE = re.compile(r"[-+]?\d{1,2}\.\d{3,}\s*[,;/]\s*[-+]?\d{1,3}\.\d{3,}")
_CIN_RE = re.compile(r"\b[A-Za-z]{1,2}\d{5,7}\b")
_STORAGE_KEY_RE = re.compile(
    r"reports/[0-9a-f-]{36}/[0-9a-f-]{36}\.[a-z0-9]+",
    re.IGNORECASE,
)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def strip_image_metadata_and_resize(raw_bytes: bytes, *, max_edge: int = 1024) -> bytes:
    """Re-encode image pixels into a fresh RGB JPEG without EXIF/GPS/XMP/IPTC metadata.

    NOTE: This removes container/header metadata only. It does NOT blur or redact visible
    faces, license plates, signs, or other identifying visual details inside the image pixels.
    """
    with Image.open(io.BytesIO(raw_bytes)) as raw_im:
        oriented = ImageOps.exif_transpose(raw_im).convert("RGB")
        w, h = oriented.size
        if max(w, h) > max_edge:
            scale = max_edge / float(max(w, h))
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            oriented = oriented.resize((new_w, new_h), Image.Resampling.BILINEAR)

        # Copy raw pixels into a fresh Image so EXIF, GPS, XMP, IPTC, and ICC metadata are dropped.
        clean = Image.new("RGB", oriented.size)
        clean.putdata(list(oriented.getdata()))

    out = io.BytesIO()
    clean.save(out, format="JPEG", quality=85, optimize=True)
    return out.getvalue()


def sanitize_citizen_text(text: str | None, *, max_length: int = 600) -> str:
    """Apply best-effort regex redaction of emails, phones, URLs, CINs, coordinates, and keys.

    NOTE: Regex redaction does NOT guarantee removal of personal names, free-form addresses,
    or other contextually identifying details.
    """
    if not text:
        return ""
    cleaned = _CONTROL_RE.sub(" ", text)
    cleaned = _URL_RE.sub("[REDACTED_URL]", cleaned)
    cleaned = _STORAGE_KEY_RE.sub("[REDACTED_REF]", cleaned)
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
    cleaned = _GPS_PAIR_RE.sub("[REDACTED_COORDS]", cleaned)
    cleaned = _CIN_RE.sub("[REDACTED_ID]", cleaned)
    cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    # Neutralize accidental XML-like delimiter injection attempts
    cleaned = cleaned.replace("<", "(").replace(">", ")")
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip() + "..."
    return cleaned

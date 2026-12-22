"""Privacy and untrusted-input sanitization before optional external multimodal AI calls.

Ensures:
- ALL image metadata (EXIF, GPS coordinates, camera serials, XMP, IPTC, comments) is stripped
  by re-encoding raw RGB pixels into a fresh JPEG buffer.
- Citizen descriptions are scrubbed of emails, phone numbers, URLs, Moroccan CIN-like identifiers,
  GPS coordinate pairs, and private storage keys/paths before being wrapped as untrusted data.
- Citizen identities (userId), credentials, precise personal locations, and MinIO URLs/keys
  are NEVER sent to external providers.
"""

from __future__ import annotations

import io
import re

from PIL import Image, ImageOps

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
    """Re-encode image pixels into a fresh metadata-free RGB JPEG bounded by ``max_edge``."""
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
    """Redact PII, URLs, coordinates, and storage keys from citizen text before external analysis."""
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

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

import hashlib
import io
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from PIL import Image, ImageOps

LOG = logging.getLogger("civicsignal.ai.privacy")

ALLOWED_EXTERNAL_APPROVAL_BASES: frozenset[str] = frozenset(
    {
        "SYNTHETIC_FIXTURE",
        "MANUALLY_REVIEWED_NON_SENSITIVE",
    }
)

ACADEMIC_CONSENT_APPROVAL_BASIS = "ACADEMIC_TEST_PARTICIPANT_CONSENT"

ACADEMIC_AUTO_APPROVAL_BASES: frozenset[str] = ALLOWED_EXTERNAL_APPROVAL_BASES | frozenset(
    {ACADEMIC_CONSENT_APPROVAL_BASIS}
)


def allowed_approval_bases_for_mode(mode: str | None) -> frozenset[str]:
    """Return allowed external-processing approval bases for the configured processing mode.

    In default ``MANUAL_APPROVAL`` mode, only operator-approved synthetic fixtures or manually
    reviewed non-sensitive inputs are accepted. ``ACADEMIC_TEST_PARTICIPANT_CONSENT`` is accepted
    exclusively when ``AI_EXTERNAL_PROCESSING_MODE=ACADEMIC_AUTO`` is explicitly configured for
    controlled local academic testing with non-sensitive data.
    """
    if isinstance(mode, str) and mode.strip().upper() == "ACADEMIC_AUTO":
        return ACADEMIC_AUTO_APPROVAL_BASES
    return ALLOWED_EXTERNAL_APPROVAL_BASES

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


def normalize_description_for_hash(text: str | None) -> str:
    """Canonicalize report description whitespace before computing SHA-256."""
    if not isinstance(text, str):
        return ""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def compute_description_sha256(text: str | None) -> str:
    """Compute lowercase SHA-256 digest of a normalized description."""
    normalized = normalize_description_for_hash(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ApprovedSyntheticFixtureEntry:
    """One operator-approved non-sensitive synthetic fixture matching exact photo + description hashes."""

    label: str
    approval_basis: str
    photo_sha256s: frozenset[str]
    description_sha256: str


class ApprovedSyntheticFixtureRegistry:
    """Fail-closed operator manifest of explicitly approved non-sensitive synthetic demo fixtures.

    Ordinary citizen submissions never match because BOTH every uploaded photograph SHA-256 AND
    the exact normalized description SHA-256 must match an explicit operator-approved entry.
    """

    def __init__(self, entries: Sequence[ApprovedSyntheticFixtureEntry] = ()) -> None:
        self._entries: tuple[ApprovedSyntheticFixtureEntry, ...] = tuple(entries)

    def __len__(self) -> int:
        return len(self._entries)

    @classmethod
    def from_file(cls, path: Path | None) -> ApprovedSyntheticFixtureRegistry:
        if path is None:
            return cls()
        if not path.is_file():
            LOG.warning("Approved synthetic fixture manifest path not found; failing closed.")
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            LOG.warning("Failed to parse approved synthetic fixture manifest (%s); failing closed.", type(exc).__name__)
            return cls()
        if not isinstance(raw, dict) or not isinstance(raw.get("entries"), list):
            LOG.warning("Approved synthetic fixture manifest has invalid structure; failing closed.")
            return cls()

        parsed: list[ApprovedSyntheticFixtureEntry] = []
        for idx, item in enumerate(raw["entries"]):
            if not isinstance(item, dict):
                continue
            basis = str(item.get("approvalBasis") or "").strip().upper()
            if basis not in ALLOWED_EXTERNAL_APPROVAL_BASES:
                continue
            raw_photos = item.get("photoSha256s")
            if not isinstance(raw_photos, list) or not raw_photos:
                continue
            clean_photos = frozenset(
                str(h).strip().lower()
                for h in raw_photos
                if isinstance(h, str) and len(h.strip()) == 64
            )
            if not clean_photos:
                continue
            desc_hash = str(item.get("descriptionSha256") or "").strip().lower()
            if len(desc_hash) != 64:
                continue
            label = str(item.get("label") or f"entry-{idx}").strip() or f"entry-{idx}"
            parsed.append(
                ApprovedSyntheticFixtureEntry(
                    label=label,
                    approval_basis=basis,
                    photo_sha256s=clean_photos,
                    description_sha256=desc_hash,
                )
            )
        LOG.info("Loaded %d approved non-sensitive synthetic fixture manifest entries.", len(parsed))
        return cls(parsed)

    def match(self, photo_sha256s: Sequence[str], description: str | None) -> tuple[bool, str | None]:
        """Return ``(True, approval_basis)`` iff every photo hash and the description hash match an approved entry."""
        if not self._entries:
            return False, None
        clean_photos = [str(h).strip().lower() for h in photo_sha256s if isinstance(h, str) and h.strip()]
        if not clean_photos:
            return False, None
        normalized_desc = normalize_description_for_hash(description)
        if not normalized_desc:
            return False, None
        photo_set = frozenset(clean_photos)
        desc_hash = hashlib.sha256(normalized_desc.encode("utf-8")).hexdigest()
        for entry in self._entries:
            if photo_set == entry.photo_sha256s and desc_hash == entry.description_sha256:
                return True, entry.approval_basis
        return False, None

"""Incident grouping, sequence frame grouping, and augmentation provenance checks.

Prevents leakage across train/val/test splits by grouping:
1. Exact byte duplicates (cross-dataset, via SHA-256)
2. Near-duplicates (cross-dataset, via perceptual dHash Hamming distance)
3. Roboflow augmentation exports (``foo_jpg.rf.<hex>.jpg`` -> ``foo``)
4. Common crop, tile, patch, rotation, flip and copy suffixes within a source
5. Repeated incident frames / camera sequences (e.g. ``track_04_frame_0012.jpg``)
6. Explicit ``incident_id`` / ``group_id`` / ``track_id`` annotations
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict

from .models import ImageRecord, PipelineConfig, SourceSpec

_ROBOFLOW_RF_RE = re.compile(r"\.rf\.[0-9a-fA-F]{6,}$")
_TRAILING_FMT_RE = re.compile(r"[_-](?:jpg|jpeg|jpe|png|webp|bmp|tif|tiff)$", re.IGNORECASE)
_AUG_SUFFIX_RE = re.compile(
    r"(?:"
    r"[_-](?:crop|tile|patch|aug|augmented|flip|fliph|flipv|flip_h|flip_v|mirror|"
    r"rot|rotate|rotated|bright|brightness|contrast|blur|noise|jitter|scale|zoom|"
    r"shear|cutout|mosaic|copy|dup|box|bbox|roi|part|sub|slice|view|sample)(?:[_-]?\d+)?"
    r"|[_-]r(?:90|180|270)"
    r"|\s*\(\d+\)"
    r")$",
    re.IGNORECASE,
)
_SEQUENCE_FRAME_RE = re.compile(
    r"^(?P<prefix>.+?)[_-](?:frame|frm|f|seq|track|trk|clip|vid|video|cam|burst|shot|step)[_-]?\d+$",
    re.IGNORECASE,
)
_TRACK_PREFIX_RE = re.compile(
    r"^(?P<prefix>(?:seq|track|trk|clip|vid|video|cam|burst|incident)[_-]?\w+?)[_-]\d{2,}$",
    re.IGNORECASE,
)


class UnionFind:
    """Deterministic disjoint-set (Union-Find) data structure."""

    def __init__(self, items: list[str]) -> None:
        self.parent: dict[str, str] = {item: item for item in items}

    def find(self, x: str) -> str:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            nxt = self.parent[x]
            self.parent[x] = root
            x = nxt
        return root

    def union(self, a: str, b: str) -> None:
        ra = self.find(a)
        rb = self.find(b)
        if ra == rb:
            return
        if ra < rb:
            self.parent[rb] = ra
        else:
            self.parent[ra] = rb


def extract_base_stem(filename: str) -> tuple[str, bool]:
    """Return ``(normalized_base_stem, is_augmented_or_cropped_variant)``."""
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    is_variant = False

    new_stem = _ROBOFLOW_RF_RE.sub("", stem)
    if new_stem != stem:
        is_variant = True
        stem = new_stem
        stem = _TRAILING_FMT_RE.sub("", stem)

    while True:
        stripped = _AUG_SUFFIX_RE.sub("", stem)
        if stripped == stem or not stripped.strip("_- "):
            break
        is_variant = True
        stem = stripped

    normalized = stem.strip().lower()
    return normalized, is_variant


def has_roboflow_rf_suffix(filename: str) -> bool:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    return bool(_ROBOFLOW_RF_RE.search(stem))


def has_explicit_aug_suffix(filename: str) -> bool:
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    stem = _ROBOFLOW_RF_RE.sub("", stem)
    stem = _TRAILING_FMT_RE.sub("", stem)
    stripped = _AUG_SUFFIX_RE.sub("", stem)
    return stripped != stem and bool(stripped.strip("_- "))


def extract_sequence_key(base_stem: str) -> str | None:
    """Detect repeated incident / camera frame sequence prefixes."""
    for regex in (_SEQUENCE_FRAME_RE, _TRACK_PREFIX_RE):
        match = regex.match(base_stem)
        if match:
            prefix = match.group("prefix").strip("_- ").lower()
            if len(prefix) >= 2:
                return prefix
    return None


def assign_incident_groups(
    records: list[ImageRecord],
    *,
    sources: dict[str, SourceSpec] | None = None,
    config: PipelineConfig | None = None,
) -> list[ImageRecord]:
    """Assign deterministic ``incident_group_id`` and evaluate augmentation provenance."""
    if not records:
        return records

    sorted_recs = sorted(records, key=lambda r: r.record_id)
    uf = UnionFind([r.record_id for r in sorted_recs])

    by_sha: dict[str, list[str]] = defaultdict(list)
    by_near: dict[str, list[str]] = defaultdict(list)
    by_source_stem: dict[tuple[str, str], list[str]] = defaultdict(list)
    by_source_sequence: dict[tuple[str, str], list[str]] = defaultdict(list)
    by_source_incident: dict[tuple[str, str], list[str]] = defaultdict(list)
    rf_stem_counts: Counter[tuple[str, str]] = Counter()

    for rec in sorted_recs:
        base_stem, is_var = extract_base_stem(rec.filename)
        rec.base_stem = base_stem or rec.record_id
        rec.is_augmented_variant = bool(rec.is_augmented_variant or is_var)

        seq_key = extract_sequence_key(rec.base_stem)
        rec.sequence_group_key = seq_key

        if has_roboflow_rf_suffix(rec.filename) and base_stem:
            rf_stem_counts[(rec.source_id, base_stem)] += 1

        if rec.sha256:
            by_sha[rec.sha256].append(rec.record_id)
        if rec.near_dup_cluster_id:
            by_near[rec.near_dup_cluster_id].append(rec.record_id)
        if base_stem:
            by_source_stem[(rec.source_id, base_stem)].append(rec.record_id)
        if seq_key:
            by_source_sequence[(rec.source_id, seq_key)].append(rec.record_id)
        if rec.explicit_incident_id:
            by_source_incident[(rec.source_id, rec.explicit_incident_id.lower())].append(rec.record_id)

    # Evaluate augmentation provenance cleanly (handling Roboflow .rf.<hash> accurately).
    exclude_uncertain = bool(config and config.exclude_uncertain_augmentations)
    for rec in sorted_recs:
        spec = sources.get(rec.source_id) if sources else None
        if rec.augmentation_provenance == "source_augmented_folder":
            pass
        elif has_explicit_aug_suffix(rec.filename):
            rec.augmentation_provenance = "explicit_augmented_variant"
        elif has_roboflow_rf_suffix(rec.filename):
            rf_count = rf_stem_counts[(rec.source_id, rec.base_stem or "")]
            if spec and spec.no_augmentation and rf_count <= 1:
                rec.augmentation_provenance = "verified_original"
                rec.is_augmented_variant = False
            elif rf_count > 1 and not (spec and spec.no_augmentation):
                rec.augmentation_provenance = "uncertain_roboflow_augmentation"
            else:
                # Single .rf. image from a source without verified no_augmentation flag.
                rec.augmentation_provenance = "verified_original"
        else:
            rec.augmentation_provenance = "verified_original"

        if (
            exclude_uncertain
            and rec.augmentation_provenance != "verified_original"
            and rec.split not in ("excluded", "quarantined")
        ):
            rec.split = "excluded"
            rec.exclusion_reason = f"uncertain_augmentation:{rec.augmentation_provenance}"

    for bucket in (by_sha, by_near, by_source_stem, by_source_sequence, by_source_incident):
        for members in bucket.values():
            if len(members) > 1:
                first = members[0]
                for other in members[1:]:
                    uf.union(first, other)

    components: dict[str, list[str]] = defaultdict(list)
    for rec in sorted_recs:
        components[uf.find(rec.record_id)].append(rec.record_id)

    group_id_for_root: dict[str, str] = {}
    for root, members in components.items():
        members_sorted = sorted(members)
        digest = hashlib.sha256(",".join(members_sorted).encode("utf-8")).hexdigest()[:12]
        group_id_for_root[root] = f"grp_{digest}"

    for rec in sorted_recs:
        rec.incident_group_id = group_id_for_root[uf.find(rec.record_id)]

    return sorted_recs

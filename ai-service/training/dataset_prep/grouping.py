"""Incident grouping and augmentation/crop stem normalization.

Prevents leakage across train/val/test splits by grouping:
1. Exact byte duplicates (cross-dataset, via SHA-256)
2. Near-duplicates (cross-dataset, via perceptual dHash Hamming distance)
3. Roboflow augmentation exports (``foo_jpg.rf.<hex>.jpg`` -> ``foo``)
4. Common crop, tile, patch, rotation, flip and copy suffixes within a source
5. Explicit ``incident_id`` / ``group_id`` annotations when supplied by a source
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from .models import ImageRecord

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
        # Always attach lexicographically larger root to smaller root for determinism.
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


def assign_incident_groups(records: list[ImageRecord]) -> list[ImageRecord]:
    """Assign deterministic ``incident_group_id`` values across all records."""
    if not records:
        return records

    sorted_recs = sorted(records, key=lambda r: r.record_id)
    uf = UnionFind([r.record_id for r in sorted_recs])

    by_sha: dict[str, list[str]] = defaultdict(list)
    by_near: dict[str, list[str]] = defaultdict(list)
    by_source_stem: dict[tuple[str, str], list[str]] = defaultdict(list)
    by_source_incident: dict[tuple[str, str], list[str]] = defaultdict(list)

    for rec in sorted_recs:
        base_stem, is_var = extract_base_stem(rec.filename)
        rec.base_stem = base_stem or rec.record_id
        rec.is_augmented_variant = is_var

        if rec.sha256:
            by_sha[rec.sha256].append(rec.record_id)
        if rec.near_dup_cluster_id:
            by_near[rec.near_dup_cluster_id].append(rec.record_id)
        if base_stem:
            by_source_stem[(rec.source_id, base_stem)].append(rec.record_id)
        if rec.explicit_incident_id:
            by_source_incident[(rec.source_id, rec.explicit_incident_id.lower())].append(rec.record_id)

    for bucket in (by_sha, by_near, by_source_stem, by_source_incident):
        for members in bucket.values():
            if len(members) > 1:
                first = members[0]
                for other in members[1:]:
                    uf.union(first, other)

    # Give each connected component a stable group ID hashed from its sorted members.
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

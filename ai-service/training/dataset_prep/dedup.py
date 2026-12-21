"""Exact (SHA-256) and near-duplicate (64-bit dHash) detection."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path

from .grouping import UnionFind, extract_base_stem
from .models import ImageRecord, PipelineConfig


def compute_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute lowercase hexadecimal SHA-256 digest of a file."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def hamming_distance_hex(hash_a: str, hash_b: str) -> int:
    """Compute Hamming distance between two hexadecimal perceptual hashes."""
    return (int(hash_a, 16) ^ int(hash_b, 16)).bit_count()


def _canonical_sort_key(rec: ImageRecord) -> tuple[int, int, int, str]:
    """Prefer valid, non-augmented, higher-resolution images, then stable record_id."""
    is_valid = 1 if rec.validation.get("is_valid") else 0
    _, is_var = extract_base_stem(rec.filename)
    not_aug = 0 if is_var else 1
    w = int(rec.validation.get("width") or 0)
    h = int(rec.validation.get("height") or 0)
    return (-is_valid, -not_aug, -(w * h), rec.record_id)


def detect_duplicates(
    records: list[ImageRecord],
    raw_root: Path,
    config: PipelineConfig,
) -> list[ImageRecord]:
    """Populate SHA-256, exact-duplicate clusters, and dHash near-duplicate clusters."""
    sorted_recs = sorted(records, key=lambda r: r.record_id)
    by_id = {r.record_id: r for r in sorted_recs}

    # 1. Exact duplicates via SHA-256 (cross-dataset).
    sha_buckets: dict[str, list[ImageRecord]] = defaultdict(list)
    for rec in sorted_recs:
        img_path = raw_root / rec.relative_path
        if img_path.is_file():
            rec.sha256 = rec.sha256 or compute_sha256(img_path)
            sha_buckets[rec.sha256].append(rec)

    for sha, members in sorted(sha_buckets.items()):
        if len(members) <= 1:
            continue
        cluster_id = f"exact_{sha[:12]}"
        ordered = sorted(members, key=_canonical_sort_key)
        for idx, rec in enumerate(ordered):
            rec.exact_dup_cluster_id = cluster_id
            rec.is_exact_duplicate_non_canonical = idx > 0
            if idx > 0 and config.drop_exact_duplicates and rec.split != "excluded":
                rec.split = "excluded"
                rec.exclusion_reason = f"exact_duplicate_of:{ordered[0].record_id}"

    # 2. Near-duplicates via 64-bit dHash Hamming distance (cross-dataset).
    # Only compare records that decoded successfully and have a dHash.
    hashed_recs = [r for r in sorted_recs if r.dhash]
    if hashed_recs and config.dhash_hamming_threshold >= 0:
        threshold = config.dhash_hamming_threshold
        uf = UnionFind([r.record_id for r in hashed_recs])

        # Group identical dHashes first to avoid redundant pairwise comparisons.
        dhash_groups: dict[str, list[str]] = defaultdict(list)
        for rec in hashed_recs:
            dhash_groups[rec.dhash].append(rec.record_id)  # type: ignore[index]

        unique_hashes = sorted(dhash_groups.keys())
        for h_hex in unique_hashes:
            members = dhash_groups[h_hex]
            for other in members[1:]:
                uf.union(members[0], other)

        if threshold > 0 and len(unique_hashes) > 1:
            hash_ints = [int(h, 16) for h in unique_hashes]
            reps = [dhash_groups[h][0] for h in unique_hashes]
            n = len(hash_ints)
            # For typical Issue #19 scale (a few thousand images), integer XOR + bit_count
            # is fast in Python 3.12 (~seconds). If datasets grow > 50k, replace with BK-tree/LSH.
            for i in range(n):
                hi = hash_ints[i]
                ri = reps[i]
                for j in range(i + 1, n):
                    if (hi ^ hash_ints[j]).bit_count() <= threshold:
                        uf.union(ri, reps[j])

        components: dict[str, list[str]] = defaultdict(list)
        for rec in hashed_recs:
            components[uf.find(rec.record_id)].append(rec.record_id)

        for members in components.values():
            if len(members) <= 1:
                continue
            member_recs = sorted((by_id[mid] for mid in members), key=_canonical_sort_key)
            # Only tag as near-duplicate cluster if it contains >1 distinct SHA-256 or >1 file.
            digest = hashlib.sha256(",".join(r.record_id for r in member_recs).encode("utf-8")).hexdigest()[:12]
            cluster_id = f"near_{digest}"
            for idx, rec in enumerate(member_recs):
                rec.near_dup_cluster_id = cluster_id
                rec.is_near_duplicate_non_canonical = idx > 0
                if idx > 0 and config.drop_near_duplicates and rec.split != "excluded":
                    rec.split = "excluded"
                    rec.exclusion_reason = f"near_duplicate_of:{member_recs[0].record_id}"

    return sorted_recs

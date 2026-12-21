"""Exact (SHA-256) and multi-signal confirmed near-duplicate detection & diagnostics.

Key guarantees (Issue #19 v2.1 fix):
- Canonical selection prioritizes final eligibility (valid, mapped canonical
  category, verified original, not excluded/quarantined/QA-rejected) so an
  excluded representative NEVER eliminates eligible originals.
- Replaces unbounded transitive Union-Find chaining on single 64-bit dHash with
  exact multi-band pigeonhole indexing + anchor-verified (1-hop) multi-signal
  confirmation (dHash + vHash + aHash + aspect ratio + 8x8 thumbnail MAD/corr).
- Quarantines genuinely conflicting duplicate labels across different canonical
  categories rather than silently discarding one category.
- Emits detailed cluster size, source/category distribution, canonical eligibility
  and per-source exclusion diagnostics.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .grouping import extract_base_stem
from .models import CANONICAL_CATEGORIES, ImageRecord, PipelineConfig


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


def compute_thumb_similarity(hex_a: str, hex_b: str) -> tuple[float, float]:
    """Return ``(mean_absolute_diff_0_to_255, pearson_correlation)`` for two 8x8 thumbnails."""
    ba = bytes.fromhex(hex_a)
    bb = bytes.fromhex(hex_b)
    n = min(len(ba), len(bb))
    if n == 0:
        return 255.0, 0.0
    mad = sum(abs(ba[i] - bb[i]) for i in range(n)) / n
    ma = sum(ba[:n]) / n
    mb = sum(bb[:n]) / n
    cov = 0.0
    va = 0.0
    vb = 0.0
    for i in range(n):
        da = ba[i] - ma
        db = bb[i] - mb
        cov += da * db
        va += da * da
        vb += db * db
    denom = math.sqrt(va * vb)
    if denom < 1e-9:
        corr = 1.0 if mad <= 4.0 else 0.0
    else:
        corr = cov / denom
    return mad, corr


def is_record_eligible_for_canonical(rec: ImageRecord, config: PipelineConfig) -> bool:
    """Return True if ``rec`` is currently eligible to enter train/val/test splits."""
    if rec.split in ("excluded", "quarantined"):
        return False
    if rec.annotation_qa_status in ("quarantined_pending_review", "human_rejected"):
        return False
    if not rec.validation.get("is_valid"):
        return False
    if rec.category not in CANONICAL_CATEGORIES:
        return False
    if config.exclude_uncertain_augmentations and rec.augmentation_provenance != "verified_original":
        return False
    return True


def _canonical_sort_key(rec: ImageRecord, config: PipelineConfig) -> tuple[int, int, int, int, int, int, str]:
    """Rank canonical candidates: eligible > human-approved > verified original > valid > resolution > record_id."""
    eligible = 1 if is_record_eligible_for_canonical(rec, config) else 0
    qa_approved = 1 if rec.annotation_qa_status in ("human_approved", "human_relabeled") else 0
    verified_orig = 1 if rec.augmentation_provenance == "verified_original" else 0
    is_valid = 1 if rec.validation.get("is_valid") else 0
    _, is_var = extract_base_stem(rec.filename)
    not_aug_name = 0 if (is_var and rec.augmentation_provenance != "verified_original") else 1
    w = int(rec.validation.get("width") or 0)
    h = int(rec.validation.get("height") or 0)
    return (-eligible, -qa_approved, -verified_orig, -is_valid, -not_aug_name, -(w * h), rec.record_id)


def are_confirmed_near_duplicates(
    anchor: ImageRecord,
    candidate: ImageRecord,
    config: PipelineConfig,
) -> bool:
    """Return True only when multi-signal perceptual checks directly confirm a near-duplicate pair."""
    if not anchor.dhash or not candidate.dhash:
        return False
    if hamming_distance_hex(anchor.dhash, candidate.dhash) > config.dhash_hamming_threshold:
        return False

    if anchor.vhash and candidate.vhash:
        if hamming_distance_hex(anchor.vhash, candidate.vhash) > config.vhash_hamming_threshold:
            return False

    if anchor.ahash and candidate.ahash:
        if hamming_distance_hex(anchor.ahash, candidate.ahash) > config.ahash_hamming_threshold:
            return False

    ar_a = anchor.validation.get("aspect_ratio")
    ar_b = candidate.validation.get("aspect_ratio")
    if ar_a and ar_b and ar_a > 0 and ar_b > 0:
        sim = min(float(ar_a), float(ar_b)) / max(float(ar_a), float(ar_b))
        if sim < config.near_dup_min_aspect_similarity:
            return False

    if anchor.thumb_hex and candidate.thumb_hex:
        mad, corr = compute_thumb_similarity(anchor.thumb_hex, candidate.thumb_hex)
        if mad > config.near_dup_max_thumb_mad:
            return False
        # Allow low-variance scenes only when raw luminance MAD is very tight.
        if corr < config.near_dup_min_thumb_corr and mad > 6.0:
            return False

    return True


def _dhash_band_keys(hash_int: int, threshold: int) -> list[tuple[int, int]]:
    """Split a 64-bit integer into ``threshold + 1`` bands for exact pigeonhole recall."""
    num_bands = threshold + 1
    base_bits = 64 // num_bands
    extra = 64 % num_bands
    keys: list[tuple[int, int]] = []
    shift = 0
    for band_idx in range(num_bands):
        bits = base_bits + (1 if band_idx < extra else 0)
        mask = (1 << bits) - 1
        keys.append((band_idx, (hash_int >> shift) & mask))
        shift += bits
    return keys


def _quarantine_conflicting_cluster(
    members: list[ImageRecord],
    cluster_kind: str,
    config: PipelineConfig,
) -> bool:
    """Quarantine active/eligible members if a confirmed duplicate cluster disagrees on category."""
    if not config.quarantine_conflicting_duplicates:
        return False
    eligible_members = [r for r in members if is_record_eligible_for_canonical(r, config)]
    distinct_cats = sorted({r.category for r in eligible_members if r.category in CANONICAL_CATEGORIES})
    if len(distinct_cats) <= 1:
        return False
    reason = f"conflicting_{cluster_kind}_duplicate_labels:{'+'.join(distinct_cats)}"
    for rec in eligible_members:
        rec.annotation_qa_status = "quarantined_pending_review"
        rec.annotation_qa_reason = reason
        rec.split = "quarantined"
        rec.exclusion_reason = reason
    return True


def detect_duplicates(
    records: list[ImageRecord],
    raw_root: Path,
    config: PipelineConfig,
) -> list[ImageRecord]:
    """Detect exact (SHA-256) and anchor-verified multi-signal near-duplicates.

    Should be invoked AFTER validation, augmentation provenance evaluation,
    quarantine rules, and QA decisions so canonical selection respects final
    eligibility.
    """
    sorted_recs = sorted(records, key=lambda r: r.record_id)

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
        ordered = sorted(members, key=lambda r: _canonical_sort_key(r, config))
        canonical = ordered[0]
        canonical_eligible = is_record_eligible_for_canonical(canonical, config)

        for idx, rec in enumerate(ordered):
            rec.exact_dup_cluster_id = cluster_id
            rec.is_exact_duplicate_non_canonical = idx > 0

        if _quarantine_conflicting_cluster(ordered, "exact", config):
            continue

        if config.drop_exact_duplicates and canonical_eligible:
            for rec in ordered[1:]:
                if rec.split not in ("excluded", "quarantined"):
                    rec.split = "excluded"
                    rec.exclusion_reason = f"exact_duplicate_of:{canonical.record_id}"

    # 2. Anchor-verified multi-signal near-duplicates (NO unbounded transitive chaining).
    hashed_recs = [r for r in sorted_recs if r.dhash]
    if hashed_recs and config.dhash_hamming_threshold >= 0:
        threshold = config.dhash_hamming_threshold
        # Process eligible verified originals first so they always anchor clusters.
        ordered_hashed = sorted(hashed_recs, key=lambda r: _canonical_sort_key(r, config))
        hash_ints = {r.record_id: int(r.dhash, 16) for r in ordered_hashed}  # type: ignore[arg-type]

        use_bands = threshold <= 7
        band_index: dict[tuple[int, int], list[ImageRecord]] = defaultdict(list)
        if use_bands:
            for rec in ordered_hashed:
                for bkey in _dhash_band_keys(hash_ints[rec.record_id], threshold):
                    band_index[bkey].append(rec)

        assigned: set[str] = set()
        clusters: list[list[ImageRecord]] = []

        for anchor in ordered_hashed:
            if anchor.record_id in assigned:
                continue
            assigned.add(anchor.record_id)

            if use_bands:
                seen_cand: set[str] = {anchor.record_id}
                candidates: list[ImageRecord] = []
                for bkey in _dhash_band_keys(hash_ints[anchor.record_id], threshold):
                    for cand in band_index[bkey]:
                        if cand.record_id not in assigned and cand.record_id not in seen_cand:
                            seen_cand.add(cand.record_id)
                            candidates.append(cand)
            else:
                candidates = [c for c in ordered_hashed if c.record_id not in assigned]

            # Pull in ONLY unassigned records directly confirmed against this anchor (1-hop).
            direct_members = [anchor]
            for cand in sorted(candidates, key=lambda r: _canonical_sort_key(r, config)):
                if are_confirmed_near_duplicates(anchor, cand, config):
                    assigned.add(cand.record_id)
                    direct_members.append(cand)

            if len(direct_members) > 1:
                clusters.append(direct_members)

        for member_recs in clusters:
            ordered = sorted(member_recs, key=lambda r: _canonical_sort_key(r, config))
            canonical = ordered[0]
            canonical_eligible = is_record_eligible_for_canonical(canonical, config)
            digest = hashlib.sha256(
                ",".join(sorted(r.record_id for r in ordered)).encode("utf-8")
            ).hexdigest()[:12]
            cluster_id = f"near_{digest}"

            for idx, rec in enumerate(ordered):
                rec.near_dup_cluster_id = cluster_id
                rec.near_dup_anchor_id = canonical.record_id
                rec.is_near_duplicate_non_canonical = idx > 0

            if _quarantine_conflicting_cluster(ordered, "near", config):
                continue

            # Never exclude eligible records against an ineligible canonical representative.
            if config.drop_near_duplicates and canonical_eligible:
                for rec in ordered[1:]:
                    if rec.split not in ("excluded", "quarantined"):
                        rec.split = "excluded"
                        rec.exclusion_reason = f"near_duplicate_of:{canonical.record_id}"

    return sorted_recs


def compute_dedup_diagnostics(
    records: list[ImageRecord],
    config: PipelineConfig,
    *,
    top_n: int = 20,
) -> dict[str, Any]:
    """Build detailed cluster size, source/category distribution, canonical eligibility, and exclusion diagnostics."""
    exact_groups: dict[str, list[ImageRecord]] = defaultdict(list)
    near_groups: dict[str, list[ImageRecord]] = defaultdict(list)
    source_exclusions: dict[str, Counter[str]] = defaultdict(Counter)
    source_splits: dict[str, Counter[str]] = defaultdict(Counter)

    for rec in records:
        if rec.exact_dup_cluster_id:
            exact_groups[rec.exact_dup_cluster_id].append(rec)
        if rec.near_dup_cluster_id:
            near_groups[rec.near_dup_cluster_id].append(rec)
        source_splits[rec.source_id][rec.split] += 1
        if rec.exclusion_reason:
            bucket = rec.exclusion_reason.split(":", 1)[0]
            source_exclusions[rec.source_id][bucket] += 1

    def _summarize_clusters(
        groups: dict[str, list[ImageRecord]],
        kind: str,
    ) -> dict[str, Any]:
        sizes = sorted(len(m) for m in groups.values())
        hist = Counter(sizes)
        cross_source = 0
        cross_category = 0
        oversized = 0
        ineligible_canonical_with_eligible_member = 0
        details: list[dict[str, Any]] = []

        for cid, members in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            ordered = sorted(members, key=lambda r: _canonical_sort_key(r, config))
            canonical = ordered[0]
            can_ok = is_record_eligible_for_canonical(canonical, config) or canonical.split in ("train", "val", "test", "pool_unused")
            any_member_active = any(r.split in ("train", "val", "test", "pool_unused") for r in ordered[1:])
            if not can_ok and any_member_active:
                ineligible_canonical_with_eligible_member += 1

            src_dist = dict(sorted(Counter(r.source_id for r in members).items()))
            cat_dist = dict(sorted(Counter(r.category or "UNMAPPED" for r in members).items()))
            excl_dist = dict(
                sorted(
                    Counter((r.exclusion_reason or "none").split(":", 1)[0] for r in members).items()
                )
            )
            if len(src_dist) > 1:
                cross_source += 1
            active_cats = {r.category for r in members if r.category in CANONICAL_CATEGORIES}
            has_conflict = len(active_cats) > 1
            if has_conflict:
                cross_category += 1
            is_oversized = kind == "near" and len(members) > config.max_near_dup_cluster_size
            if is_oversized:
                oversized += 1

            if len(details) < top_n:
                details.append(
                    {
                        "cluster_id": cid,
                        "cluster_type": kind,
                        "size": len(members),
                        "oversized_suspect": is_oversized,
                        "has_category_conflict": has_conflict,
                        "canonical_record_id": canonical.record_id,
                        "canonical_source": canonical.source_id,
                        "canonical_category": canonical.category,
                        "canonical_split": canonical.split,
                        "canonical_eligible_or_selected": can_ok,
                        "source_distribution": src_dist,
                        "category_distribution": cat_dist,
                        "exclusion_reason_distribution": excl_dist,
                    }
                )

        return {
            "cluster_count": len(groups),
            "total_records_in_clusters": sum(sizes),
            "max_cluster_size": sizes[-1] if sizes else 0,
            "median_cluster_size": sizes[len(sizes) // 2] if sizes else 0,
            "size_histogram": {str(k): int(v) for k, v in sorted(hist.items())},
            "cross_source_clusters": cross_source,
            "cross_category_clusters": cross_category,
            "oversized_clusters": oversized,
            "ineligible_canonical_with_eligible_member": ineligible_canonical_with_eligible_member,
            "top_clusters": details,
        }

    return {
        "exact_duplicates": _summarize_clusters(exact_groups, "exact"),
        "near_duplicates": _summarize_clusters(near_groups, "near"),
        "per_source_split_summary": {
            sid: dict(sorted(cnt.items())) for sid, cnt in sorted(source_splits.items())
        },
        "per_source_exclusion_summary": {
            sid: dict(sorted(cnt.items())) for sid, cnt in sorted(source_exclusions.items())
        },
    }


def write_dedup_diagnostics(diagnostics: dict[str, Any], output_dir: Path) -> Path:
    """Write ``dedup_diagnostics.json``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / "dedup_diagnostics.json"
    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(diagnostics, handle, indent=2, sort_keys=True, ensure_ascii=False)
        handle.write("\n")
    return out_path

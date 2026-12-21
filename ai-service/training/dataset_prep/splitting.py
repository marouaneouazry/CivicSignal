"""Group-based stratified 70/15/15 splitting, category-balanced multi-source selection, and leakage checks."""

from __future__ import annotations

import random
from collections import Counter, defaultdict

from .models import CANONICAL_CATEGORIES, ImageRecord, PipelineConfig, SPLIT_NAMES


class LeakageError(RuntimeError):
    """Raised when a duplicate, augmentation, sequence, or incident group crosses splits."""


def _group_category_counts(members: list[ImageRecord]) -> Counter[str]:
    return Counter(r.category for r in members if r.category is not None)


def _select_groups_toward_targets(
    groups: dict[str, list[ImageRecord]],
    config: PipelineConfig,
) -> tuple[set[str], set[str]]:
    """Deterministically select groups with per-category, multi-source balancing.

    Processes categories rarest-first and round-robins across ALL sources
    contributing to each category so no single source (e.g. TACO) crowds out
    eligible examples from other sources (e.g. Illegal Dumping). Keeps every
    incident group atomic.
    """
    all_ids = sorted(groups.keys())
    if not config.apply_target_caps or not config.target_counts:
        return set(all_ids), set()

    rng = random.Random(config.seed)
    group_cats = {gid: _group_category_counts(groups[gid]) for gid in all_ids}
    group_primary_source = {
        gid: sorted(r.source_id for r in groups[gid])[0] for gid in all_ids
    }

    # Count total available per category to prioritize scarcer categories first.
    avail_by_cat: Counter[str] = Counter()
    for gc in group_cats.values():
        avail_by_cat.update(gc)

    ordered_cats = sorted(
        (c for c in CANONICAL_CATEGORIES if config.target_counts.get(c, 0) > 0),
        key=lambda c: (avail_by_cat[c], c),
    )

    selected: set[str] = set()
    counts: Counter[str] = Counter()

    for cat in ordered_cats:
        target = int(config.target_counts.get(cat, 0))
        if counts[cat] >= target:
            continue

        # Collect unselected groups contributing to `cat`, bucketed by primary source.
        by_src: dict[str, list[str]] = defaultdict(list)
        for gid in all_ids:
            if gid not in selected and group_cats[gid].get(cat, 0) > 0:
                by_src[group_primary_source[gid]].append(gid)

        # Within each source, shuffle deterministically while preferring smaller groups
        # when near the cap to avoid huge overshoots.
        for src in sorted(by_src.keys()):
            rng.shuffle(by_src[src])

        src_keys = sorted(by_src.keys())
        while counts[cat] < target and any(by_src[s] for s in src_keys):
            progressed = False
            for src in src_keys:
                if counts[cat] >= target:
                    break
                queue = by_src[src]
                while queue:
                    gid = queue.pop()
                    if gid in selected:
                        continue
                    g_add = group_cats[gid][cat]
                    remaining = target - counts[cat]
                    # Avoid large overshoot if smaller groups remain in this source.
                    if g_add > remaining and any(group_cats[q][cat] <= remaining for q in queue):
                        queue.insert(0, gid)
                        # Pull the first fitting group instead.
                        fit_idx = next(i for i, q in enumerate(queue) if group_cats[q][cat] <= remaining)
                        gid = queue.pop(fit_idx)
                    selected.add(gid)
                    counts.update(group_cats[gid])
                    progressed = True
                    break
            if not progressed:
                break

    unused = set(all_ids) - selected
    return selected, unused


def assign_grouped_splits(
    records: list[ImageRecord],
    config: PipelineConfig,
) -> list[ImageRecord]:
    """Assign eligible records to train/val/test preserving incident groups."""
    sorted_recs = sorted(records, key=lambda r: r.record_id)
    eligible: list[ImageRecord] = []

    for rec in sorted_recs:
        if rec.split in ("excluded", "quarantined"):
            continue
        if rec.annotation_qa_status == "quarantined_pending_review":
            rec.split = "quarantined"
            rec.exclusion_reason = rec.exclusion_reason or rec.annotation_qa_reason or "quarantined_pending_review"
            continue
        if rec.annotation_qa_status == "human_rejected":
            rec.split = "excluded"
            rec.exclusion_reason = rec.exclusion_reason or "qa_rejected"
            continue
        if not rec.validation.get("is_valid"):
            rec.split = "excluded"
            rec.exclusion_reason = rec.exclusion_reason or "validation_failed"
            continue
        if rec.category not in CANONICAL_CATEGORIES:
            rec.split = "excluded"
            rec.exclusion_reason = rec.exclusion_reason or f"label_excluded:{rec.label_status}"
            continue
        if config.exclude_uncertain_augmentations and rec.augmentation_provenance != "verified_original":
            rec.split = "excluded"
            rec.exclusion_reason = rec.exclusion_reason or f"uncertain_augmentation:{rec.augmentation_provenance}"
            continue
        if config.drop_exact_duplicates and rec.is_exact_duplicate_non_canonical:
            rec.split = "excluded"
            rec.exclusion_reason = rec.exclusion_reason or "exact_duplicate"
            continue
        if config.drop_near_duplicates and rec.is_near_duplicate_non_canonical:
            rec.split = "excluded"
            rec.exclusion_reason = rec.exclusion_reason or "near_duplicate"
            continue
        eligible.append(rec)

    if not eligible:
        return sorted_recs

    groups: dict[str, list[ImageRecord]] = defaultdict(list)
    for rec in eligible:
        gid = rec.incident_group_id or f"singleton_{rec.record_id}"
        rec.incident_group_id = gid
        groups[gid].append(rec)

    selected_ids, unused_ids = _select_groups_toward_targets(groups, config)
    for gid in unused_ids:
        for rec in groups[gid]:
            rec.split = "pool_unused"
            rec.exclusion_reason = "above_target_cap"

    if not selected_ids:
        return sorted_recs

    total_by_cat: Counter[str] = Counter()
    for gid in selected_ids:
        total_by_cat.update(_group_category_counts(groups[gid]))

    desired: dict[str, dict[str, float]] = {
        split: {cat: total_by_cat[cat] * config.split_ratios[split] for cat in CANONICAL_CATEGORIES}
        for split in SPLIT_NAMES
    }
    current: dict[str, Counter[str]] = {split: Counter() for split in SPLIT_NAMES}
    total_desired: dict[str, float] = {
        split: sum(total_by_cat.values()) * config.split_ratios[split] for split in SPLIT_NAMES
    }
    total_current: dict[str, int] = {split: 0 for split in SPLIT_NAMES}

    rng = random.Random(config.seed + 1009)
    tie_breaker = {gid: rng.random() for gid in sorted(selected_ids)}
    ordered_groups = sorted(
        selected_ids,
        key=lambda gid: (-len(groups[gid]), tie_breaker[gid], gid),
    )

    for gid in ordered_groups:
        members = groups[gid]
        g_counts = _group_category_counts(members)
        g_size = len(members)
        best_split = "train"
        best_score: float | None = None

        for split in SPLIT_NAMES:
            score = 0.0
            for cat, total_c in total_by_cat.items():
                if total_c == 0:
                    continue
                target_sc = desired[split][cat]
                new_val = current[split][cat] + g_counts.get(cat, 0)
                old_val = current[split][cat]
                denom = max(1.0, target_sc)
                score += ((new_val - target_sc) ** 2 - (old_val - target_sc) ** 2) / denom
            denom_t = max(1.0, total_desired[split])
            score += 0.25 * (
                (total_current[split] + g_size - total_desired[split]) ** 2
                - (total_current[split] - total_desired[split]) ** 2
            ) / denom_t

            if best_score is None or score < best_score:
                best_score = score
                best_split = split

        current[best_split].update(g_counts)
        total_current[best_split] += g_size
        for rec in members:
            if (
                config.drop_augmented_in_eval
                and best_split in ("val", "test")
                and rec.is_augmented_variant
                and any(not m.is_augmented_variant for m in members)
            ):
                rec.split = "excluded"
                rec.exclusion_reason = f"augmented_variant_in_{best_split}"
            else:
                rec.split = best_split

    verify_no_leakage(sorted_recs)
    return sorted_recs


def verify_no_leakage(records: list[ImageRecord]) -> None:
    """Assert zero overlap of groups, exact hashes, near-dup clusters, sequences or base stems across splits."""
    active = [r for r in records if r.split in SPLIT_NAMES]
    group_splits: dict[str, set[str]] = defaultdict(set)
    sha_splits: dict[str, set[str]] = defaultdict(set)
    near_splits: dict[str, set[str]] = defaultdict(set)
    stem_splits: dict[tuple[str, str], set[str]] = defaultdict(set)
    seq_splits: dict[tuple[str, str], set[str]] = defaultdict(set)

    for rec in active:
        if rec.incident_group_id:
            group_splits[rec.incident_group_id].add(rec.split)
        if rec.sha256:
            sha_splits[rec.sha256].add(rec.split)
        if rec.near_dup_cluster_id:
            near_splits[rec.near_dup_cluster_id].add(rec.split)
        if rec.base_stem:
            stem_splits[(rec.source_id, rec.base_stem)].add(rec.split)
        if rec.sequence_group_key:
            seq_splits[(rec.source_id, rec.sequence_group_key)].add(rec.split)

    violations: list[str] = []
    for label, mapping in (
        ("incident_group", group_splits),
        ("sha256", sha_splits),
        ("near_dup_cluster", near_splits),
        ("source_base_stem", stem_splits),
        ("sequence_group", seq_splits),
    ):
        bad = [str(k) for k, splits in mapping.items() if len(splits) > 1]
        if bad:
            violations.append(f"{label} leakage ({len(bad)}): {', '.join(sorted(bad)[:5])}")

    if violations:
        raise LeakageError("Split leakage detected: " + "; ".join(violations))

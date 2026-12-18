"""Human-reviewable severity annotation workflow.

Severity labels align with CivicSignal v2.1 / API-CONTRACTS.md:
``LOW`` (P4), ``MEDIUM`` (P3), ``HIGH`` (P2), ``CRITICAL`` (P1).

Source-provided severity labels (e.g. from Kaggle annotated potholes) are shown
only as ``source_severity_hint`` with status ``source_hint_unverified``. They are
NEVER automatically promoted to ``severity_label`` / ``human_verified``.
"""

from __future__ import annotations

import csv
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

from .models import (
    ImageRecord,
    REPORT_CATEGORIES,
    REVIEW_ALLOWED_LABELS,
    SEVERITY_LEVELS,
    SPLIT_NAMES,
)

REVIEW_QUEUE_FIELDS: tuple[str, ...] = (
    "record_id",
    "split",
    "category",
    "source_id",
    "relative_path",
    "source_severity_raw",
    "source_severity_hint",
    "current_verification_status",
    "double_review_recommended",
    "reviewer_1_id",
    "reviewer_1_label",
    "reviewer_1_confidence",
    "reviewer_1_notes",
    "reviewer_2_id",
    "reviewer_2_label",
    "reviewer_2_confidence",
    "reviewer_2_notes",
    "adjudicated_label",
    "adjudicated_by",
    "adjudication_notes",
)

CONCRETE_LABELS: frozenset[str] = frozenset(SEVERITY_LEVELS) | {"NOT_APPLICABLE"}


def export_severity_review_queue(
    records: list[ImageRecord],
    output_dir: Path,
    *,
    max_items: int | None = None,
    seed: int = 42,
    double_review_fraction: float = 0.20,
    include_splits: tuple[str, ...] = SPLIT_NAMES,
    show_source_hints: bool = False,
) -> tuple[Path, Path, int]:
    """Export a stratified severity review CSV and Label Studio JSON tasks.

    By default ``show_source_hints=False`` to reduce anchoring bias during human
    labeling; pass ``show_source_hints=True`` to display unverified source hints.
    """
    eligible = [
        r
        for r in sorted(records, key=lambda x: x.record_id)
        if r.split in include_splits and r.category in REPORT_CATEGORIES
    ]
    # Prioritize test and val splits so evaluation sets are verified first.
    split_priority = {"test": 0, "val": 1, "train": 2}
    rng = random.Random(seed)
    eligible.sort(key=lambda r: (split_priority.get(r.split, 9), r.category or "", rng.random(), r.record_id))

    if max_items is not None and max_items >= 0:
        selected = eligible[:max_items]
    else:
        selected = eligible

    double_count = int(round(len(selected) * max(0.0, min(1.0, double_review_fraction))))
    double_ids = {r.record_id for r in rng.sample(selected, k=min(double_count, len(selected)))}

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "severity_review_queue.csv"
    ls_path = output_dir / "severity_label_studio_tasks.json"

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REVIEW_QUEUE_FIELDS)
        writer.writeheader()
        for rec in selected:
            writer.writerow(
                {
                    "record_id": rec.record_id,
                    "split": rec.split,
                    "category": rec.category or "",
                    "source_id": rec.source_id,
                    "relative_path": rec.relative_path,
                    "source_severity_raw": ";".join(rec.source_severity_raw) if show_source_hints else "[hidden_to_prevent_bias]",
                    "source_severity_hint": (rec.source_severity_hint or "") if show_source_hints else "",
                    "current_verification_status": rec.severity_verification_status,
                    "double_review_recommended": str(rec.record_id in double_ids).lower(),
                    "reviewer_1_id": "",
                    "reviewer_1_label": "",
                    "reviewer_1_confidence": "",
                    "reviewer_1_notes": "",
                    "reviewer_2_id": "",
                    "reviewer_2_label": "",
                    "reviewer_2_confidence": "",
                    "reviewer_2_notes": "",
                    "adjudicated_label": "",
                    "adjudicated_by": "",
                    "adjudication_notes": "",
                }
            )

    tasks: list[dict[str, Any]] = []
    for rec in selected:
        tasks.append(
            {
                "data": {
                    "record_id": rec.record_id,
                    "image": f"/data/local-files/?d={rec.relative_path}",
                    "relative_path": rec.relative_path,
                    "category": rec.category,
                    "split": rec.split,
                    "source_id": rec.source_id,
                    "double_review_recommended": rec.record_id in double_ids,
                },
                "meta": {
                    "severity_verification_status": rec.severity_verification_status,
                    "allowed_labels": list(REVIEW_ALLOWED_LABELS),
                },
            }
        )
    with ls_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(tasks, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    return csv_path, ls_path, len(selected)


def _normalize_review_label(raw: str | None) -> str | None:
    if raw is None:
        return None
    val = raw.strip().upper().replace(" ", "_")
    if not val:
        return None
    if val not in REVIEW_ALLOWED_LABELS:
        raise ValueError(
            f"Invalid severity review label {raw!r}. Allowed: {', '.join(REVIEW_ALLOWED_LABELS)}"
        )
    return val


def merge_severity_reviews(
    records: list[ImageRecord],
    review_csv_paths: list[Path],
) -> tuple[list[ImageRecord], dict[str, Any]]:
    """Merge human-reviewed severity CSV rows into ``ImageRecord`` objects.

    Raises ``ValueError`` on invalid labels or missing reviewer identifiers.
    Never promotes unverified source hints to ``human_verified``.
    """
    by_id = {r.record_id: r for r in records}
    paired_annotations: list[tuple[str, str]] = []
    unknown_ids: list[str] = []
    merged_rows = 0

    for csv_path in review_csv_paths:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for row_num, row in enumerate(reader, start=2):
                rid = (row.get("record_id") or "").strip()
                if not rid:
                    continue
                rec = by_id.get(rid)
                if rec is None:
                    unknown_ids.append(rid)
                    continue

                r1_id = (row.get("reviewer_1_id") or "").strip()
                r1_lbl = _normalize_review_label(row.get("reviewer_1_label"))
                r2_id = (row.get("reviewer_2_id") or "").strip()
                r2_lbl = _normalize_review_label(row.get("reviewer_2_label"))
                adj_lbl = _normalize_review_label(row.get("adjudicated_label"))
                adj_by = (row.get("adjudicated_by") or "").strip()

                if r1_lbl and not r1_id:
                    raise ValueError(f"{csv_path.name}:{row_num}: reviewer_1_id required when reviewer_1_label is set")
                if r2_lbl and not r2_id:
                    raise ValueError(f"{csv_path.name}:{row_num}: reviewer_2_id required when reviewer_2_label is set")
                if adj_lbl and not adj_by:
                    raise ValueError(f"{csv_path.name}:{row_num}: adjudicated_by required when adjudicated_label is set")

                if r1_lbl is None and r2_lbl is None and adj_lbl is None:
                    # Leave existing status untouched (never auto-promote hints).
                    continue

                merged_rows += 1
                reviewers = [x for x in (r1_id, r2_id, adj_by) if x]
                rec.severity_reviewed_by = sorted(set(reviewers))

                if r1_lbl in CONCRETE_LABELS and r2_lbl in CONCRETE_LABELS:
                    paired_annotations.append((r1_lbl, r2_lbl))

                if adj_lbl is not None:
                    if adj_lbl == "UNCERTAIN":
                        rec.severity_label = None
                        rec.severity_verification_status = "pending_human_review"
                        rec.severity_agreement_status = "adjudicated_uncertain"
                    elif adj_lbl == "NOT_APPLICABLE":
                        rec.severity_label = None
                        rec.severity_verification_status = "not_applicable"
                        rec.severity_agreement_status = "adjudicated"
                    else:
                        rec.severity_label = adj_lbl
                        rec.severity_verification_status = "human_verified"
                        rec.severity_agreement_status = "adjudicated"
                    continue

                present = [lbl for lbl in (r1_lbl, r2_lbl) if lbl is not None]
                if "UNCERTAIN" in present:
                    rec.severity_label = None
                    rec.severity_verification_status = "pending_human_review"
                    rec.severity_agreement_status = "uncertain"
                elif len(present) == 1:
                    chosen = present[0]
                    if chosen == "NOT_APPLICABLE":
                        rec.severity_label = None
                        rec.severity_verification_status = "not_applicable"
                    else:
                        rec.severity_label = chosen
                        rec.severity_verification_status = "human_verified"
                    rec.severity_agreement_status = "single_reviewer"
                elif present[0] == present[1]:
                    chosen = present[0]
                    if chosen == "NOT_APPLICABLE":
                        rec.severity_label = None
                        rec.severity_verification_status = "not_applicable"
                    else:
                        rec.severity_label = chosen
                        rec.severity_verification_status = "human_verified"
                    rec.severity_agreement_status = "agreed"
                else:
                    rec.severity_label = None
                    rec.severity_verification_status = "disputed"
                    rec.severity_agreement_status = "disagreed"

    agreement = compute_inter_annotator_agreement(paired_annotations)
    report = {
        "merged_rows": merged_rows,
        "unknown_record_ids": sorted(set(unknown_ids)),
        "inter_annotator_agreement": agreement,
    }
    return sorted(records, key=lambda r: r.record_id), report


def compute_inter_annotator_agreement(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """Compute observed agreement and Cohen's kappa on double-annotated pairs."""
    n = len(pairs)
    if n == 0:
        return {"paired_count": 0, "exact_agreement": None, "cohens_kappa": None}
    matches = sum(1 for a, b in pairs if a == b)
    po = matches / n
    c1 = Counter(a for a, _ in pairs)
    c2 = Counter(b for _, b in pairs)
    labels = sorted(set(c1.keys()) | set(c2.keys()))
    pe = sum((c1[lbl] / n) * (c2[lbl] / n) for lbl in labels)
    if abs(1.0 - pe) < 1e-12:
        kappa: float | None = 1.0 if abs(po - 1.0) < 1e-12 else None
    else:
        kappa = round((po - pe) / (1.0 - pe), 4)
    return {
        "paired_count": n,
        "exact_agreement": round(po, 4),
        "cohens_kappa": kappa,
    }


def summarize_severity(records: list[ImageRecord]) -> dict[str, Any]:
    """Summarize verified and unverified severity counts across splits and categories."""
    status_counts = Counter(r.severity_verification_status for r in records)
    verified_label_counts = Counter(
        r.severity_label
        for r in records
        if r.severity_verification_status == "human_verified" and r.severity_label
    )
    hint_counts = Counter(
        r.source_severity_hint
        for r in records
        if r.source_severity_hint and r.severity_verification_status != "human_verified"
    )
    verified_by_split: dict[str, dict[str, int]] = {
        s: {lvl: 0 for lvl in SEVERITY_LEVELS} for s in SPLIT_NAMES
    }
    for rec in records:
        if (
            rec.split in SPLIT_NAMES
            and rec.severity_verification_status == "human_verified"
            and rec.severity_label in SEVERITY_LEVELS
        ):
            verified_by_split[rec.split][rec.severity_label] += 1

    return {
        "total_records": len(records),
        "status_counts": dict(sorted(status_counts.items())),
        "human_verified_total": int(status_counts["human_verified"]),
        "human_verified_by_label": {lvl: int(verified_label_counts[lvl]) for lvl in SEVERITY_LEVELS},
        "human_verified_by_split": verified_by_split,
        "unverified_source_hints_by_label": {lvl: int(hint_counts[lvl]) for lvl in SEVERITY_LEVELS},
    }

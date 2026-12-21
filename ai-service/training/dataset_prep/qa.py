"""Annotation quarantine and human-reviewable quality assurance workflow.

Guarantees:
- Questionable upstream annotations (e.g. Smartathon WASTE and STREETLIGHT, or
  ambiguous mixed labels such as Crack-damage-hole) are quarantined pending
  explicit human review rather than entering train/val/test splits.
- Uncertain records are NEVER automatically relabeled as OTHER.
- Every human QA decision (APPROVE, REJECT, RELABEL, UNCERTAIN) requires a
  non-empty ``reviewer_id`` for auditability.
"""

from __future__ import annotations

import csv
import random
from collections import Counter
from pathlib import Path
from typing import Any

from .config import normalize_label
from .models import (
    CANONICAL_CATEGORIES,
    ImageRecord,
    PipelineConfig,
    QA_ALLOWED_DECISIONS,
    REPORT_CATEGORIES,
    SourceSpec,
)

QA_QUEUE_FIELDS: tuple[str, ...] = (
    "record_id",
    "source_id",
    "relative_path",
    "current_category",
    "annotation_qa_status",
    "annotation_qa_reason",
    "split",
    "raw_labels",
    "bbox_count",
    "validation_warnings",
    "fault_evidence_type",
    "qa_decision",
    "corrected_category",
    "reviewer_id",
    "qa_notes",
)

_AMBIGUOUS_STREETLIGHT_WARNINGS: frozenset[str] = frozenset(
    {
        "streetlight_daytime_off_needs_fault_verification",
        "streetlight_dark_needs_fault_verification",
    }
)


def apply_quarantine_rules(
    records: list[ImageRecord],
    sources: dict[str, SourceSpec],
    config: PipelineConfig,
) -> list[ImageRecord]:
    """Quarantine records matching source-level quality rules (e.g. Smartathon WASTE/STREETLIGHT).

    Does NOT alter ``record.category`` and NEVER relabels uncertain examples as ``OTHER``.
    """
    if not config.apply_quarantine_rules:
        return records

    for rec in records:
        if rec.split == "excluded":
            continue
        if rec.annotation_qa_status in ("human_approved", "human_rejected", "human_relabeled"):
            continue
        spec = sources.get(rec.source_id)
        if spec is None:
            continue

        quarantined_cats = set(spec.quarantined_categories)
        quarantined_raws = {normalize_label(lbl) for lbl in spec.quarantined_raw_labels}
        matched_raws = [lbl for lbl in rec.raw_labels if normalize_label(lbl) in quarantined_raws]

        reason: str | None = None
        if rec.category and rec.category in quarantined_cats:
            reason = f"source_category_quarantine:{rec.source_id}:{rec.category}"
        elif matched_raws:
            reason = f"source_raw_label_quarantine:{rec.source_id}:{matched_raws[0]}"
        elif config.quarantine_ambiguous_streetlight_not_working and rec.category == "STREETLIGHT":
            warnings = set(rec.validation.get("warnings") or [])
            matched_warnings = sorted(warnings & _AMBIGUOUS_STREETLIGHT_WARNINGS)
            if matched_warnings:
                reason = f"streetlight_fault_verification_required:{matched_warnings[0]}"

        if reason:
            rec.annotation_qa_status = "quarantined_pending_review"
            rec.annotation_qa_reason = reason
            rec.split = "quarantined"
            rec.exclusion_reason = reason
    return records


def export_qa_review_queue(
    records: list[ImageRecord],
    output_dir: Path,
    *,
    audit_sample_per_bucket: int = 30,
    seed: int = 42,
    include_quarantined: bool = True,
) -> tuple[Path, int]:
    """Export ``annotation_qa_queue.csv`` prioritizing quarantined rows + audit samples."""
    rng = random.Random(seed)
    sorted_recs = sorted(records, key=lambda r: r.record_id)

    quarantined: list[ImageRecord] = []
    buckets: dict[tuple[str, str], list[ImageRecord]] = {}

    for rec in sorted_recs:
        if include_quarantined and rec.annotation_qa_status == "quarantined_pending_review":
            quarantined.append(rec)
        elif rec.split in ("train", "val", "test") and rec.category in CANONICAL_CATEGORIES:
            key = (rec.source_id, rec.category)
            buckets.setdefault(key, []).append(rec)

    selected: list[ImageRecord] = list(quarantined)
    seen_ids = {r.record_id for r in selected}

    for key in sorted(buckets.keys()):
        pool = [r for r in buckets[key] if r.record_id not in seen_ids]
        rng.shuffle(pool)
        for rec in pool[: max(0, audit_sample_per_bucket)]:
            selected.append(rec)
            seen_ids.add(rec.record_id)

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "annotation_qa_queue.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=QA_QUEUE_FIELDS)
        writer.writeheader()
        for rec in selected:
            bbox_count = sum(1 for a in rec.annotations if a.get("bbox_xywh") is not None)
            writer.writerow(
                {
                    "record_id": rec.record_id,
                    "source_id": rec.source_id,
                    "relative_path": rec.relative_path,
                    "current_category": rec.category or "",
                    "annotation_qa_status": rec.annotation_qa_status,
                    "annotation_qa_reason": rec.annotation_qa_reason or "",
                    "split": rec.split,
                    "raw_labels": ";".join(rec.raw_labels),
                    "bbox_count": bbox_count,
                    "validation_warnings": ";".join(rec.validation.get("warnings") or []),
                    "fault_evidence_type": "",
                    "qa_decision": "",
                    "corrected_category": "",
                    "reviewer_id": "",
                    "qa_notes": "",
                }
            )
    return csv_path, len(selected)


def apply_qa_decisions(
    records: list[ImageRecord],
    decision_csv_paths: list[Path],
    class_mapping: dict[str, Any],
) -> tuple[list[ImageRecord], dict[str, Any]]:
    """Apply human annotation QA decisions before splitting.

    - ``APPROVE``: marks ``human_approved`` and makes a valid quarantined record eligible for splits.
    - ``REJECT``: marks ``human_rejected`` and excludes record from splits.
    - ``RELABEL``: requires explicit ``corrected_category`` in canonical classes; marks ``human_relabeled``.
    - ``UNCERTAIN``: keeps record in ``quarantined_pending_review`` / ``split='quarantined'``;
      NEVER relabels as ``OTHER``.
    """
    by_id = {r.record_id: r for r in records}
    class_defs = class_mapping["classes"]
    counts: Counter[str] = Counter()
    unknown_ids: list[str] = []

    for csv_path in decision_csv_paths:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            for row_num, row in enumerate(reader, start=2):
                rid = (row.get("record_id") or "").strip()
                if not rid:
                    continue
                decision = (row.get("qa_decision") or "").strip().upper()
                if not decision:
                    continue
                if decision not in QA_ALLOWED_DECISIONS:
                    raise ValueError(
                        f"{csv_path.name}:{row_num}: Invalid qa_decision {decision!r}. "
                        f"Allowed: {', '.join(QA_ALLOWED_DECISIONS)}"
                    )
                reviewer = (row.get("reviewer_id") or "").strip()
                if not reviewer:
                    raise ValueError(
                        f"{csv_path.name}:{row_num}: reviewer_id is required when qa_decision is set"
                    )
                rec = by_id.get(rid)
                if rec is None:
                    unknown_ids.append(rid)
                    continue

                notes = (row.get("qa_notes") or "").strip()
                rec.annotation_qa_reviewed_by = reviewer
                rec.annotation_qa_notes = notes
                counts[decision] += 1

                if decision == "APPROVE":
                    rec.annotation_qa_status = "human_approved"
                    rec.annotation_qa_reason = None
                    if rec.split == "quarantined":
                        rec.split = "unassigned"
                        rec.exclusion_reason = None
                elif decision == "REJECT":
                    rec.annotation_qa_status = "human_rejected"
                    rec.annotation_qa_reason = "qa_rejected"
                    rec.split = "excluded"
                    rec.exclusion_reason = "qa_rejected"
                elif decision == "UNCERTAIN":
                    rec.annotation_qa_status = "quarantined_pending_review"
                    rec.annotation_qa_reason = "qa_uncertain"
                    rec.split = "quarantined"
                    rec.exclusion_reason = "qa_uncertain"
                elif decision == "RELABEL":
                    new_cat = (row.get("corrected_category") or "").strip().upper()
                    if new_cat not in CANONICAL_CATEGORIES:
                        raise ValueError(
                            f"{csv_path.name}:{row_num}: RELABEL requires corrected_category in "
                            f"{', '.join(CANONICAL_CATEGORIES)} (got {new_cat!r})"
                        )
                    rec.category = new_cat
                    rec.is_report_category = bool(class_defs[new_cat]["is_report_category"])
                    rec.label_status = "human_relabeled"
                    rec.annotation_qa_status = "human_relabeled"
                    rec.annotation_qa_reason = None
                    if new_cat == "OTHER":
                        rec.severity_verification_status = "not_applicable"
                        rec.severity_label = None
                    elif new_cat in REPORT_CATEGORIES and rec.severity_verification_status == "not_applicable":
                        rec.severity_verification_status = "unlabeled"
                    if rec.split == "quarantined":
                        rec.split = "unassigned"
                        rec.exclusion_reason = None

    summary = {
        "applied_decisions": dict(sorted(counts.items())),
        "unknown_record_ids": sorted(set(unknown_ids)),
    }
    return sorted(records, key=lambda r: r.record_id), summary

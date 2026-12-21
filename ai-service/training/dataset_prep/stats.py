"""Dataset statistics and Markdown report generation."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION
from .models import CANONICAL_CATEGORIES, ImageRecord, PipelineConfig, SPLIT_NAMES, SourceSpec
from .splitting import LeakageError, verify_no_leakage


def compute_dataset_stats(
    records: list[ImageRecord],
    config: PipelineConfig,
    sources: dict[str, SourceSpec],
    *,
    inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute summary counts, shortfalls, rejections, duplicates, and leakage status."""
    split_counts = Counter(r.split for r in records)
    source_counts = Counter(r.source_id for r in records)
    valid_counts = Counter("valid" if r.validation.get("is_valid") else "invalid" for r in records)
    exclusion_counts = Counter(r.exclusion_reason for r in records if r.exclusion_reason)
    label_status_counts = Counter(r.label_status for r in records)
    severity_status_counts = Counter(r.severity_verification_status for r in records)
    unmapped_counts: Counter[str] = Counter()
    rejection_counts: Counter[str] = Counter()
    warning_counts: Counter[str] = Counter()
    decoders = Counter(r.validation.get("decoder") or "none" for r in records)

    for rec in records:
        for lbl in rec.unmapped_raw_labels:
            unmapped_counts[f"{rec.source_id}:{lbl}"] += 1
        for rej in rec.validation.get("rejection_reasons") or []:
            rejection_counts[rej] += 1
        for warn in rec.validation.get("warnings") or []:
            warning_counts[warn] += 1

    split_by_cat: dict[str, dict[str, int]] = {
        s: {c: 0 for c in CANONICAL_CATEGORIES} for s in SPLIT_NAMES
    }
    selected_by_cat: Counter[str] = Counter()
    eligible_by_cat: Counter[str] = Counter()
    source_by_cat: dict[str, Counter[str]] = defaultdict(Counter)

    for rec in records:
        if rec.category in CANONICAL_CATEGORIES and rec.split in SPLIT_NAMES:
            split_by_cat[rec.split][rec.category] += 1
            selected_by_cat[rec.category] += 1
        if rec.category in CANONICAL_CATEGORIES and rec.split in (*SPLIT_NAMES, "pool_unused"):
            eligible_by_cat[rec.category] += 1
            source_by_cat[rec.source_id][rec.category] += 1

    target_comparison: dict[str, dict[str, int]] = {}
    for cat in CANONICAL_CATEGORIES:
        target = int(config.target_counts.get(cat, 0))
        selected = int(selected_by_cat[cat])
        eligible = int(eligible_by_cat[cat])
        target_comparison[cat] = {
            "target": target,
            "eligible_canonical": eligible,
            "selected_in_splits": selected,
            "shortfall": max(0, target - selected),
            "surplus_in_pool": max(0, eligible - selected),
        }

    exact_clusters = {r.exact_dup_cluster_id for r in records if r.exact_dup_cluster_id}
    near_clusters = {r.near_dup_cluster_id for r in records if r.near_dup_cluster_id}
    active_groups = {
        s: len({r.incident_group_id for r in records if r.split == s and r.incident_group_id})
        for s in SPLIT_NAMES
    }

    leakage_ok = True
    leakage_error: str | None = None
    try:
        verify_no_leakage(records)
    except LeakageError as exc:
        leakage_ok = False
        leakage_error = str(exc)

    configured_sources = sorted(sources.keys())
    if inventory is not None:
        present_sources = sorted(
            s["source_id"] for s in inventory.get("sources", []) if s.get("status") == "present"
        )
        missing_sources = sorted(inventory.get("missing_sources", []))
    else:
        present_sources = sorted(source_counts.keys())
        missing_sources = [sid for sid in configured_sources if sid not in present_sources]

    unverified_present = [
        sid for sid in present_sources if sid in sources and not sources[sid].license_verified
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "seed": config.seed,
        "split_ratios": config.split_ratios,
        "total_records": len(records),
        "configured_sources": configured_sources,
        "present_sources": present_sources,
        "missing_sources": missing_sources,
        "split_counts": dict(sorted(split_counts.items())),
        "source_counts": dict(sorted(source_counts.items())),
        "valid_counts": dict(sorted(valid_counts.items())),
        "decoders_used": dict(sorted(decoders.items())),
        "target_comparison": target_comparison,
        "split_by_category": split_by_cat,
        "eligible_source_by_category": {
            sid: dict(sorted(cnt.items())) for sid, cnt in sorted(source_by_cat.items())
        },
        "active_group_counts": active_groups,
        "exact_duplicate_clusters": len(exact_clusters),
        "exact_duplicate_non_canonical_records": sum(
            1 for r in records if r.is_exact_duplicate_non_canonical
        ),
        "near_duplicate_clusters": len(near_clusters),
        "near_duplicate_non_canonical_records": sum(
            1 for r in records if r.is_near_duplicate_non_canonical
        ),
        "multi_target_conflicts": sum(1 for r in records if r.has_target_conflict),
        "label_status_counts": dict(sorted(label_status_counts.items())),
        "severity_verification_status_counts": dict(sorted(severity_status_counts.items())),
        "exclusion_reason_counts": dict(sorted(exclusion_counts.items())),
        "validation_rejection_counts": dict(sorted(rejection_counts.items())),
        "validation_warning_counts": dict(sorted(warning_counts.items())),
        "unmapped_classes": dict(sorted(unmapped_counts.items())),
        "unverified_licenses_present": unverified_present,
        "leakage_check": {"passed": leakage_ok, "error": leakage_error},
    }


def render_dataset_report_md(stats: dict[str, Any]) -> str:
    """Render a concise Markdown summary report from computed dataset stats."""
    lines: list[str] = [
        "# CivicSignal AI Dataset Preparation Report",
        "",
        f"- Generated (UTC): `{stats['generated_at']}`",
        f"- Seed: `{stats['seed']}`",
        f"- Split ratios: `{stats['split_ratios']}`",
        f"- Total parsed records: `{stats['total_records']}`",
        f"- Present sources: `{len(stats.get('present_sources', []))}/{len(stats.get('configured_sources', []))}`",
        f"- Leakage check: `{'PASSED' if stats['leakage_check']['passed'] else 'FAILED'}`",
        f"- Decoders used: `{stats['decoders_used']}`",
        "",
        "> **Policy reminders:** `OTHER` is a model-only class, not a `Report` category, and must never trigger automatic citizen report rejection. Source-provided severity labels remain `source_hint_unverified` until human-verified.",
        "",
    ]

    if stats.get("missing_sources"):
        lines.extend(
            [
                "## Missing Sources",
                "",
                "The following configured sources were not present under `raw_root` during this run "
                "(see `source_inventory.csv` and `COLAB_GUIDE.md` for manual authentication/download steps):",
                "",
                *[f"- `{sid}`" for sid in stats["missing_sources"]],
                "",
            ]
        )

    if stats["unverified_licenses_present"]:
        lines.extend(
            [
                "## WARNING: Unverified Licenses",
                "",
                "The following present sources still have `license_verified: false` in `sources.json`:",
                "",
                *[f"- `{sid}`" for sid in stats["unverified_licenses_present"]],
                "",
            ]
        )

    lines.extend(
        [
            "## Target vs. Verified Availability",
            "",
            "| Category | Target | Eligible canonical | Selected (train+val+test) | Shortfall | Pool unused |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for cat in CANONICAL_CATEGORIES:
        row = stats["target_comparison"][cat]
        lines.append(
            f"| `{cat}` | {row['target']} | {row['eligible_canonical']} | "
            f"{row['selected_in_splits']} | {row['shortfall']} | {row['surplus_in_pool']} |"
        )

    lines.extend(
        [
            "",
            "## Split x Category Matrix",
            "",
            "| Split | Groups | " + " | ".join(f"`{c}`" for c in CANONICAL_CATEGORIES) + " | Total |",
            "| --- | ---: | " + " | ".join("---:" for _ in CANONICAL_CATEGORIES) + " | ---: |",
        ]
    )
    for s in SPLIT_NAMES:
        row = stats["split_by_category"][s]
        total_s = sum(row.values())
        groups_s = stats["active_group_counts"][s]
        vals = " | ".join(str(row[c]) for c in CANONICAL_CATEGORIES)
        lines.append(f"| `{s}` | {groups_s} | {vals} | {total_s} |")

    lines.extend(
        [
            "",
            "## Duplicates & Conflicts",
            "",
            f"- Exact duplicate clusters: `{stats['exact_duplicate_clusters']}` "
            f"(non-canonical excluded: `{stats['exact_duplicate_non_canonical_records']}`)",
            f"- Near-duplicate clusters (dHash): `{stats['near_duplicate_clusters']}` "
            f"(non-canonical count: `{stats['near_duplicate_non_canonical_records']}`)",
            f"- Multi-target conflicts: `{stats['multi_target_conflicts']}`",
            "",
            "## Severity Verification Status",
            "",
        ]
    )
    if stats["severity_verification_status_counts"]:
        for k, v in stats["severity_verification_status_counts"].items():
            lines.append(f"- `{k}`: `{v}`")
    else:
        lines.append("- None")

    if stats["unmapped_classes"]:
        lines.extend(["", "## Unmapped Source Classes (Review Required)", ""])
        for k, v in stats["unmapped_classes"].items():
            lines.append(f"- `{k}`: `{v}`")

    if stats["validation_rejection_counts"]:
        lines.extend(["", "## Validation Rejections", ""])
        for k, v in stats["validation_rejection_counts"].items():
            lines.append(f"- `{k}`: `{v}`")

    if stats["validation_warning_counts"]:
        lines.extend(["", "## Validation Warnings", ""])
        for k, v in stats["validation_warning_counts"].items():
            lines.append(f"- `{k}`: `{v}`")

    return "\n".join(lines) + "\n"


def write_dataset_stats(stats: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    """Write ``dataset_stats.json`` and ``dataset_report.md``."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "dataset_stats.json"
    md_path = output_dir / "dataset_report.md"

    with json_path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(stats, handle, indent=2, sort_keys=True, ensure_ascii=False)
        handle.write("\n")

    md_path.write_text(render_dataset_report_md(stats), encoding="utf-8")
    return json_path, md_path

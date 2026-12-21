"""Dataset statistics, source-bias diagnostics, training-readiness gate, and Markdown reporting."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import SCHEMA_VERSION
from .dedup import compute_dedup_diagnostics
from .models import CANONICAL_CATEGORIES, ImageRecord, PipelineConfig, SPLIT_NAMES, SourceSpec
from .splitting import LeakageError, verify_no_leakage


def evaluate_training_readiness(
    records: list[ImageRecord],
    split_by_cat: dict[str, dict[str, int]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Evaluate whether every required class has enough independent groups and train/val/test samples."""
    groups_by_cat: dict[str, set[str]] = {c: set() for c in CANONICAL_CATEGORIES}
    for rec in records:
        if rec.split in SPLIT_NAMES and rec.category in groups_by_cat and rec.incident_group_id:
            groups_by_cat[rec.category].add(rec.incident_group_id)

    per_category: dict[str, dict[str, Any]] = {}
    failures: list[str] = []

    for cat in config.required_categories:
        tr = int(split_by_cat.get("train", {}).get(cat, 0))
        va = int(split_by_cat.get("val", {}).get(cat, 0))
        te = int(split_by_cat.get("test", {}).get(cat, 0))
        indep_groups = len(groups_by_cat.get(cat, set()))
        issues: list[str] = []

        if indep_groups < config.min_independent_groups_per_class:
            issues.append(
                f"independent_groups={indep_groups} < min={config.min_independent_groups_per_class}"
            )
        if tr < config.min_train_per_class:
            issues.append(f"train={tr} < min={config.min_train_per_class}")
        if va < config.min_val_per_class:
            issues.append(f"val={va} < min={config.min_val_per_class}")
        if te < config.min_test_per_class:
            issues.append(f"test={te} < min={config.min_test_per_class}")

        passed_cat = len(issues) == 0
        if not passed_cat:
            failures.append(f"{cat}: {'; '.join(issues)}")
        per_category[cat] = {
            "independent_groups": indep_groups,
            "train": tr,
            "val": va,
            "test": te,
            "passed": passed_cat,
            "issues": issues,
        }

    return {
        "passed": len(failures) == 0,
        "enforced": config.enforce_readiness_gate,
        "thresholds": {
            "required_categories": list(config.required_categories),
            "min_independent_groups_per_class": config.min_independent_groups_per_class,
            "min_train_per_class": config.min_train_per_class,
            "min_val_per_class": config.min_val_per_class,
            "min_test_per_class": config.min_test_per_class,
        },
        "failures": failures,
        "per_category": per_category,
    }


def compute_dataset_stats(
    records: list[ImageRecord],
    config: PipelineConfig,
    sources: dict[str, SourceSpec],
    *,
    inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute summary counts, source-bias breakdowns, dedup diagnostics, and readiness gate."""
    split_counts = Counter(r.split for r in records)
    source_counts = Counter(r.source_id for r in records)
    valid_counts = Counter("valid" if r.validation.get("is_valid") else "invalid" for r in records)
    exclusion_counts = Counter(r.exclusion_reason for r in records if r.exclusion_reason)
    label_status_counts = Counter(r.label_status for r in records)
    qa_status_counts = Counter(r.annotation_qa_status for r in records)
    aug_prov_counts = Counter(r.augmentation_provenance for r in records)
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
    source_by_cat_eligible: dict[str, Counter[str]] = defaultdict(Counter)
    source_by_cat_selected: dict[str, Counter[str]] = defaultdict(Counter)
    source_by_split: dict[str, Counter[str]] = {s: Counter() for s in SPLIT_NAMES}
    source_by_split_and_cat: dict[str, dict[str, Counter[str]]] = {
        s: {c: Counter() for c in CANONICAL_CATEGORIES} for s in SPLIT_NAMES
    }
    quarantined_by_source_cat: Counter[str] = Counter()
    hard_negative_subtypes: Counter[str] = Counter()

    for rec in records:
        if rec.split == "quarantined":
            quarantined_by_source_cat[f"{rec.source_id}:{rec.category or 'UNMAPPED'}"] += 1
        if rec.category in CANONICAL_CATEGORIES and rec.split in SPLIT_NAMES:
            split_by_cat[rec.split][rec.category] += 1
            selected_by_cat[rec.category] += 1
            source_by_cat_selected[rec.source_id][rec.category] += 1
            source_by_split[rec.split][rec.source_id] += 1
            source_by_split_and_cat[rec.split][rec.category][rec.source_id] += 1
            if rec.category == "OTHER" and rec.hard_negative_subtype:
                hard_negative_subtypes[rec.hard_negative_subtype] += 1
        if rec.category in CANONICAL_CATEGORIES and rec.split in (*SPLIT_NAMES, "pool_unused"):
            eligible_by_cat[rec.category] += 1
            source_by_cat_eligible[rec.source_id][rec.category] += 1

    source_share_by_category: dict[str, dict[str, float]] = {}
    source_bias_warnings: list[str] = []
    for cat in CANONICAL_CATEGORIES:
        total_c = int(selected_by_cat[cat])
        shares: dict[str, float] = {}
        if total_c > 0:
            for sid in sorted(source_by_cat_selected.keys()):
                cnt = int(source_by_cat_selected[sid][cat])
                if cnt > 0:
                    share = round(cnt / total_c, 4)
                    shares[sid] = share
                    if total_c >= 10 and share >= config.source_bias_warning_threshold:
                        source_bias_warnings.append(
                            f"Category {cat} is {share * 100:.1f}% from single source '{sid}' ({cnt}/{total_c})"
                        )
        source_share_by_category[cat] = shares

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

    enabled_sources = sorted(sid for sid, spec in sources.items() if spec.enabled)
    disabled_sources = sorted(sid for sid, spec in sources.items() if not spec.enabled)
    if inventory is not None:
        present_sources = sorted(
            s["source_id"] for s in inventory.get("sources", []) if s.get("status") == "present"
        )
        missing_sources = sorted(inventory.get("missing_sources", []))
        roboflow_provenance = {
            s["source_id"]: s.get("roboflow_export_provenance", {})
            for s in inventory.get("sources", [])
            if s.get("roboflow_export_provenance", {}).get("readme_found")
        }
    else:
        present_sources = sorted(source_counts.keys())
        missing_sources = [sid for sid in enabled_sources if sid not in present_sources]
        roboflow_provenance = {}

    unverified_present = [
        sid for sid in present_sources if sid in sources and not sources[sid].license_verified
    ]

    dedup_diag = compute_dedup_diagnostics(records, config, top_n=10)
    readiness = evaluate_training_readiness(records, split_by_cat, config)

    return {
        "schema_version": SCHEMA_VERSION,
        "dataset_version": config.dataset_version,
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "seed": config.seed,
        "split_ratios": config.split_ratios,
        "total_records": len(records),
        "configured_sources": enabled_sources,
        "disabled_sources": disabled_sources,
        "present_sources": present_sources,
        "missing_sources": missing_sources,
        "roboflow_export_provenance": roboflow_provenance,
        "split_counts": dict(sorted(split_counts.items())),
        "source_counts": dict(sorted(source_counts.items())),
        "valid_counts": dict(sorted(valid_counts.items())),
        "decoders_used": dict(sorted(decoders.items())),
        "target_comparison": target_comparison,
        "split_by_category": split_by_cat,
        "eligible_source_by_category": {
            sid: dict(sorted(cnt.items())) for sid, cnt in sorted(source_by_cat_eligible.items())
        },
        "selected_source_by_category": {
            sid: {c: int(cnt[c]) for c in CANONICAL_CATEGORIES}
            for sid, cnt in sorted(source_by_cat_selected.items())
        },
        "source_share_by_category": source_share_by_category,
        "source_by_split": {
            s: dict(sorted(cnt.items())) for s, cnt in source_by_split.items()
        },
        "source_by_split_and_category": {
            s: {c: dict(sorted(cnt.items())) for c, cnt in cat_map.items()}
            for s, cat_map in source_by_split_and_cat.items()
        },
        "source_bias_warnings": source_bias_warnings,
        "active_group_counts": active_groups,
        "exact_duplicate_clusters": len(exact_clusters),
        "exact_duplicate_non_canonical_records": sum(
            1 for r in records if r.is_exact_duplicate_non_canonical
        ),
        "near_duplicate_clusters": len(near_clusters),
        "near_duplicate_non_canonical_records": sum(
            1 for r in records if r.is_near_duplicate_non_canonical
        ),
        "dedup_diagnostics_summary": {
            "exact_max_cluster_size": dedup_diag["exact_duplicates"]["max_cluster_size"],
            "exact_cross_category_clusters": dedup_diag["exact_duplicates"]["cross_category_clusters"],
            "near_max_cluster_size": dedup_diag["near_duplicates"]["max_cluster_size"],
            "near_cross_source_clusters": dedup_diag["near_duplicates"]["cross_source_clusters"],
            "near_cross_category_clusters": dedup_diag["near_duplicates"]["cross_category_clusters"],
            "near_oversized_clusters": dedup_diag["near_duplicates"]["oversized_clusters"],
            "per_source_exclusion_summary": dedup_diag["per_source_exclusion_summary"],
        },
        "multi_target_conflicts": sum(1 for r in records if r.has_target_conflict),
        "quarantined_records": int(split_counts.get("quarantined", 0)),
        "quarantined_by_source_category": dict(sorted(quarantined_by_source_cat.items())),
        "annotation_qa_status_counts": dict(sorted(qa_status_counts.items())),
        "augmentation_provenance_counts": dict(sorted(aug_prov_counts.items())),
        "hard_negative_subtype_counts": dict(sorted(hard_negative_subtypes.items())),
        "label_status_counts": dict(sorted(label_status_counts.items())),
        "severity_verification_status_counts": dict(sorted(severity_status_counts.items())),
        "exclusion_reason_counts": dict(sorted(exclusion_counts.items())),
        "validation_rejection_counts": dict(sorted(rejection_counts.items())),
        "validation_warning_counts": dict(sorted(warning_counts.items())),
        "unmapped_classes": dict(sorted(unmapped_counts.items())),
        "unverified_licenses_present": unverified_present,
        "leakage_check": {"passed": leakage_ok, "error": leakage_error},
        "training_readiness": readiness,
    }


def render_dataset_report_md(stats: dict[str, Any]) -> str:
    """Render a Markdown summary report including readiness gate, dedup diagnostics, and bias checks."""
    readiness = stats.get("training_readiness", {})
    lines: list[str] = [
        f"# CivicSignal AI Dataset Preparation Report ({stats.get('dataset_version', 'v1')})",
        "",
        f"- Generated (UTC): `{stats['generated_at']}`",
        f"- Seed: `{stats['seed']}`",
        f"- Split ratios: `{stats['split_ratios']}`",
        f"- Total parsed records: `{stats['total_records']}`",
        f"- Present enabled sources: `{len(stats.get('present_sources', []))}/{len(stats.get('configured_sources', []))}`",
        f"- Disabled (skipped) sources: `{stats.get('disabled_sources', [])}`",
        f"- Quarantined records (pending QA review): `{stats.get('quarantined_records', 0)}`",
        f"- Leakage check: `{'PASSED' if stats['leakage_check']['passed'] else 'FAILED'}`",
        f"- Training-readiness gate: `{'PASSED' if readiness.get('passed') else 'FAILED'}`",
        f"- Decoders used: `{stats['decoders_used']}`",
        "",
        "> **Policy reminders:** `OTHER` is a model-only class, not a `Report` category, and must never trigger automatic citizen report rejection. Uncertain or quarantined annotations are never automatically relabeled as `OTHER`. Source-provided severity labels remain `source_hint_unverified` until human-verified.",
        "",
    ]

    if readiness:
        lines.extend(
            [
                "## Training-Readiness Gate",
                "",
                "| Category | Independent Groups | `train` | `val` | `test` | Status |",
                "| --- | ---: | ---: | ---: | ---: | --- |",
            ]
        )
        for cat, info in readiness.get("per_category", {}).items():
            status = "PASS" if info["passed"] else f"FAIL ({'; '.join(info['issues'])})"
            lines.append(
                f"| `{cat}` | {info['independent_groups']} | {info['train']} | "
                f"{info['val']} | {info['test']} | {status} |"
            )
        lines.append("")

    if stats.get("missing_sources"):
        lines.extend(
            [
                "## Missing Enabled Sources",
                "",
                "The following enabled sources were not present under `raw_root` during this run "
                "(see `source_inventory.csv` and `COLAB_GUIDE.md` for acquisition/manual steps):",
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
            "## Source Distribution by Category (Selected Splits — Bias Check)",
            "",
            "| Source | " + " | ".join(f"`{c}`" for c in CANONICAL_CATEGORIES) + " | Total |",
            "| --- | " + " | ".join("---:" for _ in CANONICAL_CATEGORIES) + " | ---: |",
        ]
    )
    sel_src = stats.get("selected_source_by_category", {})
    if sel_src:
        for sid, cmap in sel_src.items():
            total_src = sum(cmap.values())
            vals = " | ".join(str(cmap[c]) for c in CANONICAL_CATEGORIES)
            lines.append(f"| `{sid}` | {vals} | {total_src} |")
    else:
        lines.append("| *(none)* | " + " | ".join("0" for _ in CANONICAL_CATEGORIES) + " | 0 |")

    lines.extend(
        [
            "",
            "## Source Distribution by Split",
            "",
            "| Source | `train` | `val` | `test` | Total |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    all_split_sources = sorted(
        {sid for s in SPLIT_NAMES for sid in stats.get("source_by_split", {}).get(s, {}).keys()}
    )
    if all_split_sources:
        for sid in all_split_sources:
            tr = stats["source_by_split"]["train"].get(sid, 0)
            va = stats["source_by_split"]["val"].get(sid, 0)
            te = stats["source_by_split"]["test"].get(sid, 0)
            lines.append(f"| `{sid}` | {tr} | {va} | {te} | {tr + va + te} |")
    else:
        lines.append("| *(none)* | 0 | 0 | 0 | 0 |")

    if stats.get("source_bias_warnings"):
        lines.extend(["", "### Dataset-Source Bias Warnings", ""])
        for warn in stats["source_bias_warnings"]:
            lines.append(f"- **WARNING:** {warn}")

    if stats.get("roboflow_export_provenance"):
        lines.extend(["", "## Roboflow Export Provenance (`README.roboflow.txt`)", ""])
        for sid, prov in sorted(stats["roboflow_export_provenance"].items()):
            lines.append(
                f"- `{sid}`: status=`{prov.get('export_augmentation_status')}`, "
                f"version=`{prov.get('export_version_text')}`, "
                f"summary=`{prov.get('augmentation_summary')}`"
            )

    if stats.get("quarantined_by_source_category"):
        lines.extend(["", "## Quarantined Annotations (Pending Human QA Review)", ""])
        for k, v in stats["quarantined_by_source_category"].items():
            lines.append(f"- `{k}`: `{v}`")

    if stats.get("hard_negative_subtype_counts"):
        lines.extend(["", "## Verified Hard-Negative Subtypes (`OTHER`)", ""])
        for k, v in stats["hard_negative_subtype_counts"].items():
            lines.append(f"- `{k}`: `{v}`")

    if stats.get("augmentation_provenance_counts"):
        lines.extend(["", "## Augmentation Provenance", ""])
        for k, v in stats["augmentation_provenance_counts"].items():
            lines.append(f"- `{k}`: `{v}`")

    dd = stats.get("dedup_diagnostics_summary", {})
    lines.extend(
        [
            "",
            "## Deduplication & Cluster Diagnostics",
            "",
            f"- Exact duplicate clusters: `{stats['exact_duplicate_clusters']}` "
            f"(max size: `{dd.get('exact_max_cluster_size', 0)}`, "
            f"cross-category conflicts: `{dd.get('exact_cross_category_clusters', 0)}`, "
            f"non-canonical excluded: `{stats['exact_duplicate_non_canonical_records']}`)",
            f"- Confirmed near-duplicate clusters: `{stats['near_duplicate_clusters']}` "
            f"(max size: `{dd.get('near_max_cluster_size', 0)}`, "
            f"cross-source: `{dd.get('near_cross_source_clusters', 0)}`, "
            f"cross-category conflicts: `{dd.get('near_cross_category_clusters', 0)}`, "
            f"oversized suspects: `{dd.get('near_oversized_clusters', 0)}`, "
            f"non-canonical count: `{stats['near_duplicate_non_canonical_records']}`)",
            f"- Multi-target conflicts: `{stats['multi_target_conflicts']}`",
            "- Full cluster table saved in `dedup_diagnostics.json`.",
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

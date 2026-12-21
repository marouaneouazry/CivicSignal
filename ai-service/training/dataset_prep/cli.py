"""Command-line interface for CivicSignal AI dataset preparation (Issue #19)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .acquire import acquire_source, write_acquisition_log
from .config import load_class_mapping, load_pipeline_config, load_sources
from .contact_sheets import generate_contact_sheets
from .crops import export_training_crops
from .dedup import compute_dedup_diagnostics, detect_duplicates, write_dedup_diagnostics
from .grouping import assign_incident_groups, evaluate_augmentation_provenance
from .inventory import build_source_inventory, write_source_inventory
from .manifests import read_records_jsonl, write_all_manifests, write_records_jsonl
from .parsers import parse_all_sources
from .qa import apply_qa_decisions, apply_quarantine_rules, export_qa_review_queue
from .severity import export_severity_review_queue, merge_severity_reviews, summarize_severity
from .splitting import assign_grouped_splits
from .stats import compute_dataset_stats, write_dataset_stats
from .validation import validate_records


def _parse_version_overrides(items: list[str] | None) -> dict[str, int]:
    overrides: dict[str, int] = {}
    for item in items or []:
        if "=" not in item:
            raise argparse.ArgumentTypeError(f"Expected source_id=VERSION, got {item!r}")
        sid, ver = item.split("=", 1)
        overrides[sid.strip()] = int(ver.strip())
    return overrides


def _add_common_config_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--sources-config", type=Path, default=None)
    parser.add_argument("--mapping-config", type=Path, default=None)
    parser.add_argument("--pipeline-config", type=Path, default=None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m dataset_prep",
        description="CivicSignal Issue #19 — Offline AI dataset preparation pipeline.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Scan raw datasets and emit source_inventory.{json,csv}.")
    p_inv.add_argument("--raw-root", type=Path, required=True)
    p_inv.add_argument("--output-dir", type=Path, required=True)
    _add_common_config_args(p_inv)

    p_acq = sub.add_parser("acquire", help="Download configured sources (credential-aware, selective).")
    p_acq.add_argument("--raw-root", type=Path, required=True)
    p_acq.add_argument("--output-dir", type=Path, required=True)
    p_acq.add_argument("--source", action="append", default=None, help="Limit to specific source_id(s).")
    p_acq.add_argument("--priority-tier", type=int, default=None, help="Limit to sources with priority_tier <= N.")
    p_acq.add_argument("--max-samples", type=int, default=None, help="Cap for selective streaming sources (e.g. Mapillary).")
    p_acq.add_argument("--dry-run", action="store_true")
    p_acq.add_argument("--overwrite", action="store_true")
    p_acq.add_argument("--roboflow-version", action="append", default=None, help="source_id=VERSION")
    p_acq.add_argument("--roboflow-format", type=str, default=None, help="e.g. coco, yolov8, voc")
    _add_common_config_args(p_acq)

    p_run = sub.add_parser("run-all", help="Run inventory, parse, validate, dedup, group, QA/quarantine, split, manifests and stats.")
    p_run.add_argument("--raw-root", type=Path, required=True)
    p_run.add_argument("--output-dir", type=Path, required=True)
    p_run.add_argument("--strict-licenses", action="store_true", help="Fail if any present source has license_verified=false.")
    p_run.add_argument("--require-all-sources", action="store_true", help="Fail if any enabled source is missing under raw_root.")
    p_run.add_argument("--enforce-readiness-gate", action="store_true", help="Exit non-zero (3) if training-readiness gate fails.")
    p_run.add_argument("--allow-unready", action="store_true", help="Override config.enforce_readiness_gate so manifests/reports exit 0 even if unready.")
    p_run.add_argument("--qa-decisions", type=Path, nargs="*", default=None, help="Human QA review CSV(s) to apply before deduplication and splitting.")
    p_run.add_argument("--generate-contact-sheets", action="store_true", help="Also build visual contact sheets under output_dir/contact_sheets.")
    p_run.add_argument("--contact-sheets-max-per-group", type=int, default=24)
    p_run.add_argument("--allow-stdlib-png-fallback", action="store_true", help="Allow 8-bit PNG fallback when Pillow is absent.")
    _add_common_config_args(p_run)

    p_cs = sub.add_parser("contact-sheets", help="Generate visual contact sheets with bounding boxes and object crops.")
    p_cs.add_argument("--manifest", type=Path, required=True, help="Path to manifest_all.jsonl")
    p_cs.add_argument("--raw-root", type=Path, required=True)
    p_cs.add_argument("--output-dir", type=Path, required=True)
    p_cs.add_argument("--max-per-group", type=int, default=24)
    p_cs.add_argument("--per-page", type=int, default=8)
    p_cs.add_argument("--seed", type=int, default=42)
    p_cs.add_argument("--index-only", action="store_true", help="Write HTML/JSON index without PNG rendering.")

    p_qa_init = sub.add_parser("qa-init", help="Export human-reviewable annotation QA queue CSV.")
    p_qa_init.add_argument("--manifest", type=Path, required=True, help="Path to manifest_all.jsonl")
    p_qa_init.add_argument("--output-dir", type=Path, required=True)
    p_qa_init.add_argument("--audit-sample-per-bucket", type=int, default=30)
    p_qa_init.add_argument("--seed", type=int, default=42)

    p_qa_apply = sub.add_parser("qa-apply", help="Apply human QA decisions to a manifest and re-split deterministically.")
    p_qa_apply.add_argument("--manifest", type=Path, required=True)
    p_qa_apply.add_argument("--decisions", type=Path, nargs="+", required=True)
    p_qa_apply.add_argument("--output-dir", type=Path, required=True)
    _add_common_config_args(p_qa_apply)

    p_crops = sub.add_parser("export-crops", help="Export optional training-only bounding-box crops (never val/test).")
    p_crops.add_argument("--manifest", type=Path, required=True)
    p_crops.add_argument("--raw-root", type=Path, required=True)
    p_crops.add_argument("--output-dir", type=Path, required=True)
    p_crops.add_argument("--padding-ratio", type=float, default=0.15)
    p_crops.add_argument("--min-crop-px", type=int, default=32)
    p_crops.add_argument("--max-crops-per-image", type=int, default=3)
    p_crops.add_argument("--manifest-only", action="store_true", help="Write crop manifest without saving JPEG files.")

    p_sev_init = sub.add_parser("severity-init", help="Export human-reviewable severity queue CSV and Label Studio JSON.")
    p_sev_init.add_argument("--manifest", type=Path, required=True, help="Path to manifest_all.jsonl")
    p_sev_init.add_argument("--output-dir", type=Path, required=True)
    p_sev_init.add_argument("--max-items", type=int, default=None)
    p_sev_init.add_argument("--seed", type=int, default=42)
    p_sev_init.add_argument("--double-review-fraction", type=float, default=0.20)
    p_sev_init.add_argument("--show-source-hints", action="store_true")

    p_sev_merge = sub.add_parser("severity-merge", help="Merge completed severity review CSV(s) into a manifest.")
    p_sev_merge.add_argument("--manifest", type=Path, required=True, help="Path to manifest_all.jsonl")
    p_sev_merge.add_argument("--reviews", type=Path, nargs="+", required=True)
    p_sev_merge.add_argument("--output-manifest", type=Path, required=True)
    p_sev_merge.add_argument("--report-json", type=Path, default=None)

    p_sev_sum = sub.add_parser("severity-summary", help="Print severity verification status summary.")
    p_sev_sum.add_argument("--manifest", type=Path, required=True)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inventory":
        sources = load_sources(args.sources_config)
        inv = build_source_inventory(sources, args.raw_root)
        json_p, csv_p = write_source_inventory(inv, args.output_dir)
        print(
            f"Wrote {json_p} and {csv_p} "
            f"({inv['present_source_count']}/{inv['source_count']} enabled sources present; "
            f"{len(inv['disabled_sources'])} disabled)."
        )
        if inv["unverified_licenses"]:
            print(f"WARNING: Unverified licenses: {', '.join(inv['unverified_licenses'])}")
        return 0

    if args.command == "acquire":
        sources = load_sources(args.sources_config)
        if args.source:
            selected_ids = args.source
        else:
            selected_ids = sorted(
                sid for sid, spec in sources.items()
                if args.priority_tier is None or spec.priority_tier <= args.priority_tier
            )
        overrides = _parse_version_overrides(args.roboflow_version)
        results = []
        for sid in selected_ids:
            if sid not in sources:
                print(f"ERROR: Unknown source_id '{sid}'", file=sys.stderr)
                return 2
            res = acquire_source(
                sources[sid],
                args.raw_root,
                dry_run=args.dry_run,
                overwrite=args.overwrite,
                version_override=overrides.get(sid),
                export_format=args.roboflow_format,
                max_samples=args.max_samples,
            )
            results.append(res)
            print(f"[{res.status}] {res.source_id}: {res.message}")
            if res.action_required:
                print(f"  Action: {res.action_required}")
        log_path = write_acquisition_log(results, args.output_dir / "acquisition_log.json")
        print(f"Saved acquisition log to {log_path}")
        return 0

    if args.command == "run-all":
        sources = load_sources(args.sources_config)
        mapping = load_class_mapping(args.mapping_config)
        config = load_pipeline_config(args.pipeline_config)

        inv = build_source_inventory(sources, args.raw_root)
        write_source_inventory(inv, args.output_dir)

        if inv["missing_sources"] and args.require_all_sources:
            print(
                f"ERROR: --require-all-sources set; missing enabled sources: {', '.join(inv['missing_sources'])}",
                file=sys.stderr,
            )
            return 2

        present_unverified = [
            s["source_id"] for s in inv["sources"] if s["status"] == "present" and not s["license_verified"]
        ]
        if present_unverified and args.strict_licenses:
            print(
                f"ERROR: --strict-licenses set; unverified present sources: {', '.join(present_unverified)}",
                file=sys.stderr,
            )
            return 2

        records = parse_all_sources(sources, args.raw_root, mapping, config)
        records = validate_records(
            records,
            args.raw_root,
            config,
            require_pillow=not args.allow_stdlib_png_fallback,
        )
        # Corrected v2.1 order: evaluate augmentation provenance, quarantine, and QA decisions
        # BEFORE deduplication so excluded/quarantined records never beat eligible originals.
        records = evaluate_augmentation_provenance(
            records,
            sources=sources,
            config=config,
            raw_root=args.raw_root,
        )
        records = apply_quarantine_rules(records, sources, config)
        if args.qa_decisions:
            records, qa_summary = apply_qa_decisions(records, args.qa_decisions, mapping)
            print(f"Applied QA decisions: {qa_summary['applied_decisions']}")
        records = detect_duplicates(records, args.raw_root, config)
        records = assign_incident_groups(
            records,
            sources=sources,
            config=config,
            raw_root=args.raw_root,
        )
        records = assign_grouped_splits(records, config)

        written = write_all_manifests(records, args.output_dir, config, sources)
        dedup_diag = compute_dedup_diagnostics(records, config)
        dedup_diag_path = write_dedup_diagnostics(dedup_diag, args.output_dir)
        stats = compute_dataset_stats(records, config, sources, inventory=inv)
        stats_json, report_md = write_dataset_stats(stats, args.output_dir)

        if args.generate_contact_sheets:
            cs_res = generate_contact_sheets(
                records,
                args.raw_root,
                args.output_dir / "contact_sheets",
                max_per_group=args.contact_sheets_max_per_group,
                seed=config.seed,
            )
            print(f"Generated {cs_res['sheet_count']} contact sheets -> {cs_res['index_html']}")

        print(
            f"Processed {len(records)} records ({config.dataset_version}) from "
            f"{inv['present_source_count']}/{inv['source_count']} enabled sources."
        )
        if inv["present_source_count"] == 0:
            print(
                "WARNING: No enabled datasets were found under raw_root. "
                "Empty manifests were written; run acquisition or download sources first."
            )
        elif inv["missing_sources"]:
            print(f"WARNING: Missing enabled sources skipped: {', '.join(inv['missing_sources'])}")
        print(f"Split counts: {stats['split_counts']}")
        print(f"Leakage check: {'PASSED' if stats['leakage_check']['passed'] else 'FAILED'}")
        readiness = stats["training_readiness"]
        print(f"Training-readiness gate: {'PASSED' if readiness['passed'] else 'FAILED'}")
        if not readiness["passed"]:
            for failure in readiness["failures"]:
                print(f"  READINESS FAILURE: {failure}")
        if stats["source_bias_warnings"]:
            for warn in stats["source_bias_warnings"]:
                print(f"BIAS WARNING: {warn}")
        print(
            f"Report: {report_md} | Stats: {stats_json} | "
            f"Dedup diagnostics: {dedup_diag_path} | Checksums: {written['checksums']}"
        )
        if present_unverified:
            print(f"WARNING: Unverified licenses on present sources: {', '.join(present_unverified)}")

        if not stats["leakage_check"]["passed"]:
            return 1
        enforce_gate = (config.enforce_readiness_gate or args.enforce_readiness_gate) and not args.allow_unready
        if enforce_gate and not readiness["passed"]:
            print(
                "ERROR: Training-readiness gate failed (pass --allow-unready to inspect manifests with exit 0).",
                file=sys.stderr,
            )
            return 3
        return 0

    if args.command == "contact-sheets":
        if not args.manifest.is_file():
            print(f"ERROR: Manifest file not found: {args.manifest}", file=sys.stderr)
            return 2
        records = read_records_jsonl(args.manifest)
        res = generate_contact_sheets(
            records,
            args.raw_root,
            args.output_dir,
            max_per_group=args.max_per_group,
            per_page=args.per_page,
            seed=args.seed,
            render_images=not args.index_only,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "qa-init":
        if not args.manifest.is_file():
            print(f"ERROR: Manifest file not found: {args.manifest}", file=sys.stderr)
            return 2
        records = read_records_jsonl(args.manifest)
        csv_p, count = export_qa_review_queue(
            records,
            args.output_dir,
            audit_sample_per_bucket=args.audit_sample_per_bucket,
            seed=args.seed,
        )
        print(f"Exported {count} annotation QA tasks to {csv_p}.")
        return 0

    if args.command == "qa-apply":
        if not args.manifest.is_file():
            print(f"ERROR: Manifest file not found: {args.manifest}", file=sys.stderr)
            return 2
        sources = load_sources(args.sources_config)
        mapping = load_class_mapping(args.mapping_config)
        config = load_pipeline_config(args.pipeline_config)
        records = read_records_jsonl(args.manifest)
        # Reset non-excluded/non-quarantined split assignments before re-splitting cleanly.
        for rec in records:
            if rec.split in ("train", "val", "test", "pool_unused"):
                rec.split = "unassigned"
                if rec.exclusion_reason == "above_target_cap":
                    rec.exclusion_reason = None
        records, qa_summary = apply_qa_decisions(records, args.decisions, mapping)
        records = assign_grouped_splits(records, config)
        write_all_manifests(records, args.output_dir, config, sources)
        stats = compute_dataset_stats(records, config, sources)
        write_dataset_stats(stats, args.output_dir)
        print(json.dumps(qa_summary, indent=2))
        return 0

    if args.command == "export-crops":
        if not args.manifest.is_file():
            print(f"ERROR: Manifest file not found: {args.manifest}", file=sys.stderr)
            return 2
        records = read_records_jsonl(args.manifest)
        res = export_training_crops(
            records,
            args.raw_root,
            args.output_dir,
            padding_ratio=args.padding_ratio,
            min_crop_px=args.min_crop_px,
            max_crops_per_image=args.max_crops_per_image,
            write_images=not args.manifest_only,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "severity-init":
        if not args.manifest.is_file():
            print(f"ERROR: Manifest file not found: {args.manifest}", file=sys.stderr)
            return 2
        records = read_records_jsonl(args.manifest)
        csv_p, ls_p, count = export_severity_review_queue(
            records,
            args.output_dir,
            max_items=args.max_items,
            seed=args.seed,
            double_review_fraction=args.double_review_fraction,
            show_source_hints=args.show_source_hints,
        )
        print(f"Exported {count} review tasks to {csv_p} and {ls_p}.")
        return 0

    if args.command == "severity-merge":
        if not args.manifest.is_file():
            print(f"ERROR: Manifest file not found: {args.manifest}", file=sys.stderr)
            return 2
        records = read_records_jsonl(args.manifest)
        updated, report = merge_severity_reviews(records, args.reviews)
        write_records_jsonl(updated, args.output_manifest)
        if args.report_json:
            args.report_json.parent.mkdir(parents=True, exist_ok=True)
            args.report_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0

    if args.command == "severity-summary":
        if not args.manifest.is_file():
            print(f"ERROR: Manifest file not found: {args.manifest}", file=sys.stderr)
            return 2
        records = read_records_jsonl(args.manifest)
        print(json.dumps(summarize_severity(records), indent=2))
        return 0

    return 2

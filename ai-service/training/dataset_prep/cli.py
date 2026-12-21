"""Command-line interface for CivicSignal AI dataset preparation (Issue #19)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .acquire import acquire_source, write_acquisition_log
from .config import load_class_mapping, load_pipeline_config, load_sources
from .dedup import detect_duplicates
from .grouping import assign_incident_groups
from .inventory import build_source_inventory, write_source_inventory
from .manifests import read_records_jsonl, write_all_manifests, write_records_jsonl
from .parsers import parse_all_sources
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

    p_acq = sub.add_parser("acquire", help="Download configured sources (credential-aware).")
    p_acq.add_argument("--raw-root", type=Path, required=True)
    p_acq.add_argument("--output-dir", type=Path, required=True)
    p_acq.add_argument("--source", action="append", default=None, help="Limit to specific source_id(s).")
    p_acq.add_argument("--dry-run", action="store_true")
    p_acq.add_argument("--overwrite", action="store_true")
    p_acq.add_argument("--roboflow-version", action="append", default=None, help="source_id=VERSION")
    p_acq.add_argument("--roboflow-format", type=str, default=None, help="e.g. coco, yolov8, voc")
    _add_common_config_args(p_acq)

    p_run = sub.add_parser("run-all", help="Run inventory, parse, validate, dedup, group, split, manifests and stats.")
    p_run.add_argument("--raw-root", type=Path, required=True)
    p_run.add_argument("--output-dir", type=Path, required=True)
    p_run.add_argument("--strict-licenses", action="store_true", help="Fail if any present source has license_verified=false.")
    p_run.add_argument("--require-all-sources", action="store_true", help="Fail if any configured source is missing under raw_root.")
    p_run.add_argument("--allow-stdlib-png-fallback", action="store_true", help="Allow 8-bit PNG fallback when Pillow is absent.")
    _add_common_config_args(p_run)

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
        print(f"Wrote {json_p} and {csv_p} ({inv['present_source_count']}/{inv['source_count']} sources present).")
        if inv["unverified_licenses"]:
            print(f"WARNING: Unverified licenses: {', '.join(inv['unverified_licenses'])}")
        return 0

    if args.command == "acquire":
        sources = load_sources(args.sources_config)
        selected_ids = args.source or sorted(sources.keys())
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
                f"ERROR: --require-all-sources set; missing sources: {', '.join(inv['missing_sources'])}",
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
        records = detect_duplicates(records, args.raw_root, config)
        records = assign_incident_groups(records)
        records = assign_grouped_splits(records, config)

        written = write_all_manifests(records, args.output_dir, config, sources)
        stats = compute_dataset_stats(records, config, sources, inventory=inv)
        stats_json, report_md = write_dataset_stats(stats, args.output_dir)

        print(
            f"Processed {len(records)} records from "
            f"{inv['present_source_count']}/{inv['source_count']} configured sources."
        )
        if inv["present_source_count"] == 0:
            print(
                "WARNING: No configured datasets were found under raw_root. "
                "Empty manifests were written; run acquisition or download sources first."
            )
        elif inv["missing_sources"]:
            print(f"WARNING: Missing sources skipped: {', '.join(inv['missing_sources'])}")
        print(f"Split counts: {stats['split_counts']}")
        print(f"Leakage check: {'PASSED' if stats['leakage_check']['passed'] else 'FAILED'}")
        print(f"Report: {report_md} | Stats: {stats_json} | Checksums: {written['checksums']}")
        if present_unverified:
            print(f"WARNING: Unverified licenses on present sources: {', '.join(present_unverified)}")
        return 0 if stats["leakage_check"]["passed"] else 1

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

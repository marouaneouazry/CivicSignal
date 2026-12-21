"""Lightweight automated tests for the Issue #19 dataset preparation pipeline.

Uses only synthetic PNG fixtures and the Python 3.12 standard library so it runs
without network access, raw datasets, credentials, or a running FastAPI server.
"""

from __future__ import annotations

import ast
import csv
import json
import os
import struct
import sys
import tempfile
import types
import unittest
import zlib
from pathlib import Path

AI_SERVICE_DIR = Path(__file__).resolve().parents[1]
TRAINING_DIR = AI_SERVICE_DIR / "training"
if str(TRAINING_DIR) not in sys.path:
    sys.path.insert(0, str(TRAINING_DIR))

from dataset_prep.acquire import acquire_source  # noqa: E402
from dataset_prep.cli import main as cli_main  # noqa: E402
from dataset_prep.config import (  # noqa: E402
    DEFAULT_PIPELINE_V2_1_PATH,
    DEFAULT_PIPELINE_V2_PATH,
    load_class_mapping,
    load_pipeline_config,
    load_sources,
)
from dataset_prep.contact_sheets import generate_contact_sheets  # noqa: E402
from dataset_prep.crops import export_training_crops  # noqa: E402
from dataset_prep.dedup import (  # noqa: E402
    are_confirmed_near_duplicates,
    compute_dedup_diagnostics,
    detect_duplicates,
)
from dataset_prep.grouping import (  # noqa: E402
    assign_incident_groups,
    evaluate_augmentation_provenance,
    extract_base_stem,
    extract_sequence_key,
)
from dataset_prep.inventory import build_source_inventory, inspect_roboflow_export_provenance  # noqa: E402
from dataset_prep.manifests import read_records_jsonl, write_all_manifests  # noqa: E402
from dataset_prep.models import ImageRecord, PipelineConfig  # noqa: E402
from dataset_prep.parsers import parse_all_sources  # noqa: E402
from dataset_prep.qa import apply_qa_decisions, apply_quarantine_rules, export_qa_review_queue  # noqa: E402
from dataset_prep.severity import (  # noqa: E402
    compute_inter_annotator_agreement,
    export_severity_review_queue,
    merge_severity_reviews,
    summarize_severity,
)
from dataset_prep.splitting import LeakageError, assign_grouped_splits, verify_no_leakage  # noqa: E402
from dataset_prep.stats import compute_dataset_stats, render_dataset_report_md  # noqa: E402
from dataset_prep.validation import validate_image_file, validate_records  # noqa: E402


def _make_png_bytes(width: int, height: int, pixel_fn) -> bytes:
    """Create a valid 8-bit grayscale PNG using stdlib zlib + struct."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type None
        for x in range(width):
            raw.append(max(0, min(255, int(pixel_fn(x, y)))))

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw)))
        + chunk(b"IEND", b"")
    )


def _write_textured_png(path: Path, seed_offset: int, width: int = 32, height: int = 32) -> None:
    """Write a distinct, textured synthetic PNG with unique dHash pattern."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Deterministic pseudo-random per-cell pattern so distinct seed_offsets differ strongly.
    def px(x: int, y: int) -> int:
        s = seed_offset + (seed_offset >> 8) * 31
        val = ((x * 37 + y * 73 + s * 197) ^ ((x + s) * (y + 11 + (seed_offset >> 4)))) & 0xFF
        return 40 + (val % 180)

    path.write_bytes(_make_png_bytes(width, height, px))


def _test_config(**overrides) -> PipelineConfig:
    defaults = dict(
        seed=42,
        min_dimension=16,
        apply_target_caps=False,
        dhash_hamming_threshold=4,
    )
    defaults.update(overrides)
    return PipelineConfig(**defaults)


class ConfigAndInvariantTests(unittest.TestCase):
    def test_default_sources_and_unverified_licenses(self) -> None:
        sources = load_sources()
        expected = {
            "smartathon_visual_pollution",
            "rdd2022",
            "kaggle_annotated_potholes_severity",
            "roboflow_illegal_dumping",
            "roboflow_damaged_lights",
            "roboflow_taco_v12",
            "mendeley_illegal_dumping_bangladesh",
            "roboflow_damages_detection",
            "roboflow_annotated_potholes_kaggle",
            "streetview_waste",
            "mapillary_vistas_v2",
        }
        self.assertEqual(set(sources.keys()), expected)
        for spec in sources.values():
            self.assertFalse(spec.license_verified, f"{spec.source_id} must start unverified")
            self.assertTrue(spec.url.startswith("https://"))
        # v2-specific policy checks
        self.assertFalse(sources["rdd2022"].enabled)
        self.assertEqual(sources["roboflow_taco_v12"].roboflow_version, 12)
        self.assertTrue(sources["roboflow_taco_v12"].no_augmentation)
        self.assertEqual(
            set(sources["smartathon_visual_pollution"].quarantined_categories),
            {"WASTE", "STREETLIGHT"},
        )

    def test_other_is_model_only_and_never_auto_rejects(self) -> None:
        mapping = load_class_mapping()
        self.assertFalse(mapping["classes"]["OTHER"]["is_report_category"])
        self.assertFalse(mapping["classes"]["OTHER"]["auto_reject_report"])

        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "bad_mapping.json"
            mapping["classes"]["OTHER"]["is_report_category"] = True
            bad_path.write_text(json.dumps(mapping), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_class_mapping(bad_path)

    def test_pipeline_defaults(self) -> None:
        cfg_v1 = load_pipeline_config()
        self.assertEqual(cfg_v1.seed, 42)
        self.assertEqual(cfg_v1.split_ratios, {"train": 0.70, "val": 0.15, "test": 0.15})
        self.assertEqual(
            cfg_v1.target_counts,
            {"POTHOLE": 800, "WASTE": 800, "STREETLIGHT": 400, "OTHER": 600},
        )

        cfg_v2 = load_pipeline_config(DEFAULT_PIPELINE_V2_PATH)
        self.assertEqual(cfg_v2.dataset_version, "v2")
        self.assertEqual(cfg_v2.seed, 42)
        self.assertEqual(cfg_v2.split_ratios, {"train": 0.70, "val": 0.15, "test": 0.15})
        self.assertEqual(
            cfg_v2.target_counts,
            {"POTHOLE": 1500, "WASTE": 1500, "STREETLIGHT": 800, "OTHER": 1200},
        )
        self.assertEqual(sum(cfg_v2.target_counts.values()), 5000)
        self.assertTrue(cfg_v2.apply_quarantine_rules)
        self.assertTrue(cfg_v2.exclude_uncertain_augmentations)
        self.assertTrue(cfg_v2.drop_near_duplicates)

        cfg_v2_1 = load_pipeline_config(DEFAULT_PIPELINE_V2_1_PATH)
        self.assertEqual(cfg_v2_1.dataset_version, "v2.1")
        self.assertTrue(cfg_v2_1.enforce_readiness_gate)
        self.assertTrue(cfg_v2_1.quarantine_conflicting_duplicates)
        self.assertTrue(cfg_v2_1.quarantine_ambiguous_streetlight_not_working)
        self.assertEqual(cfg_v2_1.dhash_hamming_threshold, 4)
        self.assertEqual(cfg_v2_1.vhash_hamming_threshold, 4)

    def test_notebooks_are_valid_json_and_python_without_outputs_or_secrets(self) -> None:
        v1_sources = {
            "smartathon_visual_pollution",
            "rdd2022",
            "kaggle_annotated_potholes_severity",
            "roboflow_illegal_dumping",
            "roboflow_damaged_lights",
        }
        all_sources = load_sources()
        for nb_name, required_sids, extra_tokens in (
            (
                "civicsignal_issue19_dataset_prep.ipynb",
                v1_sources,
                ("sys.executable", "missing_sources", "--require-all-sources"),
            ),
            (
                "civicsignal_issue19_dataset_prep_v2.ipynb",
                set(all_sources.keys()) - {"rdd2022"},
                (
                    "sys.executable",
                    "pipeline_v2.json",
                    "contact_sheets",
                    "qa-init",
                    "export-crops",
                    "severity-init",
                    "'v2'",
                ),
            ),
            (
                "civicsignal_issue19_dataset_prep_v2_1.ipynb",
                set(),
                (
                    "sys.executable",
                    "pipeline_v2_1.json",
                    "dedup_diagnostics.json",
                    "roboflow_export_provenance",
                    "'v2_1'",
                    "qa-init",
                    "severity-init",
                ),
            ),
        ):
            nb_path = TRAINING_DIR / "notebooks" / nb_name
            nb = json.loads(nb_path.read_text(encoding="utf-8"))
            self.assertEqual(nb["nbformat"], 4)
            self.assertGreaterEqual(len(nb["cells"]), 10)
            all_text = []
            for idx, cell in enumerate(nb["cells"]):
                src = "".join(cell.get("source", []))
                all_text.append(src)
                if cell["cell_type"] == "code":
                    self.assertEqual(cell.get("outputs", []), [])
                    self.assertIsNone(cell.get("execution_count"))
                    ast.parse(src, filename=f"{nb_path.name}:cell[{idx}]")
            combined = "\n".join(all_text)
            for sid in required_sids:
                self.assertIn(sid, combined, f"{nb_name} should reference {sid}")
                if sid in ("smartathon_visual_pollution", "kaggle_annotated_potholes_severity") and nb_name.endswith("_v2.ipynb"):
                    continue
                self.assertIn(all_sources[sid].url, combined, f"{nb_name} should reference URL for {sid}")
            for token in extra_tokens:
                self.assertIn(token, combined, f"{nb_name} missing token {token}")
            self.assertNotIn("rf_live_", combined)


class ValidationTests(unittest.TestCase):
    def test_image_validation_cases(self) -> None:
        cfg = _test_config(min_dimension=24)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            good = root / "good.png"
            _write_textured_png(good, 1, 32, 32)
            info, dhash = validate_image_file(good, cfg, require_pillow=False)
            self.assertTrue(info.is_valid, info.rejection_reasons)
            self.assertEqual(info.detected_format, "PNG")
            self.assertEqual(info.width, 32)
            self.assertIsNotNone(dhash)
            self.assertEqual(len(dhash), 16)

            empty = root / "empty.png"
            empty.write_bytes(b"")
            info, _ = validate_image_file(empty, cfg, require_pillow=False)
            self.assertFalse(info.is_valid)
            self.assertIn("file_empty", info.rejection_reasons)

            corrupt = root / "corrupt.png"
            corrupt.write_bytes(b"\x89PNG\r\n\x1a\n" + b"not_a_real_png")
            info, _ = validate_image_file(corrupt, cfg, require_pillow=False)
            self.assertFalse(info.is_valid)
            self.assertTrue(any(r.startswith("decode_failed") for r in info.rejection_reasons))

            tiny = root / "tiny.png"
            _write_textured_png(tiny, 2, 12, 12)
            info, _ = validate_image_file(tiny, cfg, require_pillow=False)
            self.assertFalse(info.is_valid)
            self.assertIn("resolution_too_low", info.rejection_reasons)

            blank = root / "blank.png"
            blank.write_bytes(_make_png_bytes(32, 32, lambda x, y: 128))
            info, _ = validate_image_file(blank, cfg, require_pillow=False)
            self.assertFalse(info.is_valid)
            self.assertIn("near_constant_image", info.rejection_reasons)

            pitch_black = root / "black.png"
            pitch_black.write_bytes(_make_png_bytes(32, 32, lambda x, y: 0))
            info, _ = validate_image_file(pitch_black, cfg, require_pillow=False)
            self.assertFalse(info.is_valid)
            self.assertIn("too_dark_pitch_black", info.rejection_reasons)

            # Dim night streetlight with contrast should WARN, not reject.
            dim_light = root / "night.png"
            dim_light.write_bytes(_make_png_bytes(32, 32, lambda x, y: 10 if (x + y) % 2 == 0 else 22))
            info, _ = validate_image_file(dim_light, cfg, category="STREETLIGHT", require_pillow=False)
            self.assertTrue(info.is_valid, info.rejection_reasons)
            self.assertIn("low_brightness_night_streetlight", info.warnings)

            # Extension mismatch warning (PNG bytes with .jpg extension).
            mismatch = root / "png_as_jpg.jpg"
            _write_textured_png(mismatch, 3, 32, 32)
            info, _ = validate_image_file(mismatch, cfg, require_pillow=False)
            self.assertTrue(info.is_valid)
            self.assertIn("extension_mismatch:JPEG_vs_PNG", info.warnings)

            # Non-image text bytes rejected.
            fake = root / "fake.png"
            fake.write_text("hello world", encoding="utf-8")
            info, _ = validate_image_file(fake, cfg, require_pillow=False)
            self.assertFalse(info.is_valid)
            self.assertIn("unrecognized_magic_bytes", info.rejection_reasons)


class StemAndParserTests(unittest.TestCase):
    def test_extract_base_stem_variants(self) -> None:
        self.assertEqual(
            extract_base_stem("IMG_1234_jpg.rf.0a1b2c3d4e5f.jpg"),
            ("img_1234", True),
        )
        self.assertEqual(
            extract_base_stem("photo_01_crop_2_flip_h.png"),
            ("photo_01", True),
        )
        self.assertEqual(
            extract_base_stem("photo_01.png"),
            ("photo_01", False),
        )

    def test_all_four_parsers_and_unverified_severity_hint(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config()

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)

            # 1. COCO (smartathon): target_over_other, conflict, unmapped
            sm_dir = raw / "smartathon_visual_pollution" / "train"
            _write_textured_png(sm_dir / "a.png", 10)
            _write_textured_png(sm_dir / "b.png", 11)
            _write_textured_png(sm_dir / "c.png", 12)
            coco = {
                "images": [
                    {"id": 1, "file_name": "a.png"},
                    {"id": 2, "file_name": "b.png"},
                    {"id": 3, "file_name": "c.png"},
                ],
                "categories": [
                    {"id": 1, "name": "POTHOLES"},
                    {"id": 2, "name": "GRAFFITI"},
                    {"id": 3, "name": "GARBAGE"},
                    {"id": 4, "name": "MYSTERY_CLASS"},
                ],
                "annotations": [
                    {"id": 1, "image_id": 1, "category_id": 1, "bbox": [0, 0, 10, 10]},
                    {"id": 2, "image_id": 1, "category_id": 2, "bbox": [5, 5, 5, 5]},
                    {"id": 3, "image_id": 2, "category_id": 1, "bbox": [0, 0, 10, 10]},
                    {"id": 4, "image_id": 2, "category_id": 3, "bbox": [0, 0, 10, 10]},
                    {"id": 5, "image_id": 3, "category_id": 4, "bbox": [0, 0, 10, 10]},
                ],
            }
            (sm_dir / "_annotations.coco.json").write_text(json.dumps(coco), encoding="utf-8")

            # 2. Pascal VOC (rdd2022 re-enabled in-memory): D40, D00, unlabeled test skipped
            from dataclasses import replace

            sources["rdd2022"] = replace(sources["rdd2022"], enabled=True)
            rdd_tr = raw / "rdd2022" / "India" / "train"
            _write_textured_png(rdd_tr / "images" / "r1.png", 20)
            _write_textured_png(rdd_tr / "images" / "r2.png", 21)
            _write_textured_png(raw / "rdd2022" / "India" / "test" / "images" / "unlabeled.png", 22)
            xml_dir = rdd_tr / "annotations" / "xmls"
            xml_dir.mkdir(parents=True)
            (xml_dir / "r1.xml").write_text(
                "<annotation><filename>r1.png</filename><object><name>D40</name></object></annotation>",
                encoding="utf-8",
            )
            (xml_dir / "r2.xml").write_text(
                "<annotation><filename>r2.png</filename><object><name>D00</name></object></annotation>",
                encoding="utf-8",
            )

            # 3. Kaggle Pascal VOC with severity labels (must stay unverified!)
            kg_dir = raw / "kaggle_annotated_potholes_severity"
            _write_textured_png(kg_dir / "images" / "k1.png", 30)
            (kg_dir / "annotations").mkdir(parents=True)
            (kg_dir / "annotations" / "k1.xml").write_text(
                "<annotation><filename>k1.png</filename>"
                "<object><name>minor_pothole</name></object>"
                "<object><name>major_pothole</name></object>"
                "</annotation>",
                encoding="utf-8",
            )

            # 4. YOLO (damaged_lights)
            dl_dir = raw / "roboflow_damaged_lights"
            _write_textured_png(dl_dir / "train" / "images" / "l1.png", 40)
            _write_textured_png(dl_dir / "train" / "images" / "l2.png", 41)
            (dl_dir / "train" / "labels").mkdir(parents=True)
            (dl_dir / "train" / "labels" / "l1.txt").write_text("0 0.5 0.5 0.2 0.2\n", encoding="utf-8")
            (dl_dir / "train" / "labels" / "l2.txt").write_text("1 0.5 0.5 0.2 0.2\n", encoding="utf-8")
            (dl_dir / "data.yaml").write_text("names: ['Not Working', 'Working']\n", encoding="utf-8")

            # 5. CSV (illegal_dumping)
            id_dir = raw / "roboflow_illegal_dumping"
            _write_textured_png(id_dir / "w1.png", 50)
            (id_dir / "labels.csv").write_text(
                "filename,class,incident_id\nw1.png,rubbish,inc_99\n",
                encoding="utf-8",
            )

            records = parse_all_sources(sources, raw, mapping, cfg)
            by_file = {r.filename: r for r in records}

            self.assertNotIn("unlabeled.png", by_file)
            self.assertEqual(by_file["a.png"].category, "POTHOLE")
            self.assertEqual(by_file["a.png"].label_status, "target_over_other")
            self.assertIsNone(by_file["b.png"].category)
            self.assertTrue(by_file["b.png"].has_target_conflict)
            self.assertEqual(by_file["c.png"].unmapped_raw_labels, ["MYSTERY_CLASS"])
            self.assertEqual(by_file["r1.png"].category, "POTHOLE")
            self.assertEqual(by_file["r2.png"].category, "OTHER")
            self.assertFalse(by_file["r2.png"].is_report_category)
            self.assertEqual(by_file["r2.png"].severity_verification_status, "not_applicable")

            # Severity hint is HIGH (max of minor/major), NOT verified!
            k1 = by_file["k1.png"]
            self.assertEqual(k1.category, "POTHOLE")
            self.assertEqual(k1.source_severity_hint, "HIGH")
            self.assertIsNone(k1.severity_label)
            self.assertEqual(k1.severity_verification_status, "source_hint_unverified")

            self.assertEqual(by_file["l1.png"].category, "STREETLIGHT")
            self.assertEqual(by_file["l2.png"].category, "OTHER")
            self.assertEqual(by_file["w1.png"].category, "WASTE")
            self.assertEqual(by_file["w1.png"].explicit_incident_id, "inc_99")


class EndToEndGroupingSplittingAndReproducibilityTests(unittest.TestCase):
    def _build_synthetic_raw(self, raw: Path) -> None:
        sm = raw / "smartathon_visual_pollution"
        rows = []
        # 20 distinct potholes, 20 distinct waste, 20 distinct streetlights, 20 distinct other
        idx = 100
        for label, count in (("POTHOLES", 20), ("GARBAGE", 20), ("BAD_STREETLIGHT", 20), ("GRAFFITI", 20)):
            for i in range(count):
                fn = f"{label.lower()}_{i:02d}.png"
                _write_textured_png(sm / fn, idx)
                rows.append((fn, label, ""))
                idx += 1

        # Roboflow augmentation pair of same stem
        _write_textured_png(sm / "augpair_jpg.rf.aaaa111111.png", 900)
        _write_textured_png(sm / "augpair_jpg.rf.bbbb222222.png", 901)
        rows.append(("augpair_jpg.rf.aaaa111111.png", "POTHOLES", ""))
        rows.append(("augpair_jpg.rf.bbbb222222.png", "POTHOLES", ""))

        # Crop pair of same stem
        _write_textured_png(sm / "croppair.png", 902)
        _write_textured_png(sm / "croppair_crop_1.png", 903)
        rows.append(("croppair.png", "GARBAGE", ""))
        rows.append(("croppair_crop_1.png", "GARBAGE", ""))

        # Explicit shared filename `0001.png` across two datasets with different bytes
        _write_textured_png(sm / "0001.png", 950)
        rows.append(("0001.png", "POTHOLES", ""))

        with (sm / "annotations.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["filename", "class", "incident_id"])
            w.writerows(rows)

        # Second dataset with exact duplicate of pothole_00.png + distinct 0001.png
        kg = raw / "kaggle_annotated_potholes_severity"
        kg.mkdir(parents=True)
        (kg / "dup_of_pothole00.png").write_bytes((sm / "potholes_00.png").read_bytes())
        _write_textured_png(kg / "0001.png", 999)
        with (kg / "annotations.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["filename", "class"])
            w.writerow(["dup_of_pothole00.png", "minor_pothole"])
            w.writerow(["0001.png", "major_pothole"])

    def test_no_leakage_cross_dataset_and_reproducibility(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(seed=42, apply_target_caps=False)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            out1 = root / "out1"
            out2 = root / "out2"
            self._build_synthetic_raw(raw)

            # Run twice via full pipeline
            for out_dir in (out1, out2):
                recs = parse_all_sources(sources, raw, mapping, cfg)
                recs = validate_records(recs, raw, cfg, require_pillow=False)
                recs = detect_duplicates(recs, raw, cfg)
                recs = assign_incident_groups(recs)
                recs = assign_grouped_splits(recs, cfg)
                write_all_manifests(recs, out_dir, cfg, sources)
                stats = compute_dataset_stats(recs, cfg, sources)
                self.assertTrue(stats["leakage_check"]["passed"])

            # Byte-identical deterministic outputs
            for fname in ("manifest_all.jsonl", "train.csv", "val.csv", "test.csv", "manifests_checksums.sha256"):
                self.assertEqual((out1 / fname).read_bytes(), (out2 / fname).read_bytes(), fname)

            recs = read_records_jsonl(out1 / "manifest_all.jsonl")
            by_rel = {r.relative_path: r for r in recs}

            # Cross-dataset exact duplicate grouped & one excluded
            p0 = by_rel["smartathon_visual_pollution/potholes_00.png"]
            dup = by_rel["kaggle_annotated_potholes_severity/dup_of_pothole00.png"]
            self.assertEqual(p0.incident_group_id, dup.incident_group_id)
            self.assertEqual(p0.exact_dup_cluster_id, dup.exact_dup_cluster_id)
            self.assertEqual(
                int(p0.is_exact_duplicate_non_canonical) + int(dup.is_exact_duplicate_non_canonical),
                1,
            )

            # Roboflow augmentation pair grouped in same split
            a1 = by_rel["smartathon_visual_pollution/augpair_jpg.rf.aaaa111111.png"]
            a2 = by_rel["smartathon_visual_pollution/augpair_jpg.rf.bbbb222222.png"]
            self.assertEqual(a1.incident_group_id, a2.incident_group_id)
            self.assertEqual(a1.split, a2.split)

            # Crop pair grouped in same incident group (and if in val/test, crop excluded)
            c1 = by_rel["smartathon_visual_pollution/croppair.png"]
            c2 = by_rel["smartathon_visual_pollution/croppair_crop_1.png"]
            self.assertEqual(c1.incident_group_id, c2.incident_group_id)
            self.assertIn(c2.split, (c1.split, "excluded"))

            # Distinct `0001.png` across datasets NOT falsely merged
            s1 = by_rel["smartathon_visual_pollution/0001.png"]
            s2 = by_rel["kaggle_annotated_potholes_severity/0001.png"]
            self.assertNotEqual(s1.incident_group_id, s2.incident_group_id)

            # Forced leakage must raise LeakageError
            a1.split = "train"
            a2.split = "test"
            with self.assertRaises(LeakageError):
                verify_no_leakage(recs)

    def test_target_capping_moves_surplus_to_pool_unused(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(
            seed=42,
            apply_target_caps=True,
            target_counts={"POTHOLE": 5, "WASTE": 5, "STREETLIGHT": 5, "OTHER": 5},
        )
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            self._build_synthetic_raw(raw)
            recs = parse_all_sources(sources, raw, mapping, cfg)
            recs = validate_records(recs, raw, cfg, require_pillow=False)
            recs = detect_duplicates(recs, raw, cfg)
            recs = assign_incident_groups(recs)
            recs = assign_grouped_splits(recs, cfg)
            stats = compute_dataset_stats(recs, cfg, sources)
            self.assertGreater(stats["split_counts"].get("pool_unused", 0), 0)
            self.assertEqual(stats["target_comparison"]["POTHOLE"]["shortfall"], 0)


class SeverityWorkflowTests(unittest.TestCase):
    def test_export_merge_and_cohens_kappa(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(seed=42)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            kg = raw / "kaggle_annotated_potholes_severity"
            for i in range(6):
                _write_textured_png(kg / f"p{i}.png", 200 + i)
            with (kg / "labels.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["filename", "class"])
                for i in range(6):
                    w.writerow([f"p{i}.png", "major_pothole"])

            recs = parse_all_sources(sources, raw, mapping, cfg)
            recs = validate_records(recs, raw, cfg, require_pillow=False)
            recs = detect_duplicates(recs, raw, cfg)
            recs = assign_incident_groups(recs)
            recs = assign_grouped_splits(recs, cfg)

            q_csv, q_ls, count = export_severity_review_queue(recs, root / "sev", seed=42)
            self.assertEqual(count, 6)
            self.assertTrue(q_ls.exists())

            with q_csv.open("r", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            # Hints hidden by default
            self.assertEqual(rows[0]["source_severity_raw"], "[hidden_to_prevent_bias]")
            self.assertEqual(rows[0]["source_severity_hint"], "")

            # Row 0: single reviewer -> human_verified
            rows[0]["reviewer_1_id"] = "marouane"
            rows[0]["reviewer_1_label"] = "MEDIUM"
            # Row 1: two agree -> human_verified
            rows[1]["reviewer_1_id"] = "marouane"
            rows[1]["reviewer_1_label"] = "HIGH"
            rows[1]["reviewer_2_id"] = "yazid"
            rows[1]["reviewer_2_label"] = "HIGH"
            # Row 2: two disagree -> disputed
            rows[2]["reviewer_1_id"] = "marouane"
            rows[2]["reviewer_1_label"] = "LOW"
            rows[2]["reviewer_2_id"] = "yazid"
            rows[2]["reviewer_2_label"] = "CRITICAL"
            # Row 3: two disagree + adjudicated -> human_verified
            rows[3]["reviewer_1_id"] = "marouane"
            rows[3]["reviewer_1_label"] = "LOW"
            rows[3]["reviewer_2_id"] = "yazid"
            rows[3]["reviewer_2_label"] = "MEDIUM"
            rows[3]["adjudicated_label"] = "MEDIUM"
            rows[3]["adjudicated_by"] = "marouane"
            # Row 4: left blank -> must remain source_hint_unverified!

            done_csv = root / "sev" / "done.csv"
            with done_csv.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)

            merged, report = merge_severity_reviews(recs, [done_csv])
            by_id = {r.record_id: r for r in merged}

            self.assertEqual(by_id[rows[0]["record_id"]].severity_verification_status, "human_verified")
            self.assertEqual(by_id[rows[0]["record_id"]].severity_label, "MEDIUM")
            self.assertEqual(by_id[rows[1]["record_id"]].severity_verification_status, "human_verified")
            self.assertEqual(by_id[rows[1]["record_id"]].severity_agreement_status, "agreed")
            self.assertEqual(by_id[rows[2]["record_id"]].severity_verification_status, "disputed")
            self.assertIsNone(by_id[rows[2]["record_id"]].severity_label)
            self.assertEqual(by_id[rows[3]["record_id"]].severity_verification_status, "human_verified")
            self.assertEqual(by_id[rows[3]["record_id"]].severity_agreement_status, "adjudicated")
            self.assertEqual(by_id[rows[4]["record_id"]].severity_verification_status, "source_hint_unverified")
            self.assertIsNone(by_id[rows[4]["record_id"]].severity_label)

            self.assertEqual(report["inter_annotator_agreement"]["paired_count"], 3)
            summary = summarize_severity(merged)
            self.assertEqual(summary["human_verified_total"], 3)

            # Perfect agreement kappa = 1.0
            iaa = compute_inter_annotator_agreement([("LOW", "LOW"), ("HIGH", "HIGH"), ("MEDIUM", "MEDIUM")])
            self.assertEqual(iaa["cohens_kappa"], 1.0)


class InventoryAndAcquireTests(unittest.TestCase):
    def test_empty_inventory_never_invents_counts(self) -> None:
        sources = load_sources()
        with tempfile.TemporaryDirectory() as tmp:
            inv = build_source_inventory(sources, Path(tmp))
            self.assertEqual(inv["source_count"], 10)
            self.assertEqual(inv["total_registered_sources"], 11)
            self.assertEqual(inv["disabled_sources"], ["rdd2022"])
            self.assertEqual(inv["present_source_count"], 0)
            for s in inv["sources"]:
                if s["enabled"]:
                    self.assertEqual(s["status"], "not_downloaded")
                else:
                    self.assertEqual(s["status"], "disabled")
                self.assertEqual(s["image_file_count"], 0)

    def test_acquire_dry_run_never_leaks_secret_values(self) -> None:
        sources = load_sources()
        secret = "super_secret_test_token_do_not_leak"
        old = os.environ.get("ROBOFLOW_API_KEY")
        os.environ["ROBOFLOW_API_KEY"] = secret
        try:
            with tempfile.TemporaryDirectory() as tmp:
                res = acquire_source(sources["smartathon_visual_pollution"], Path(tmp), dry_run=True)
                self.assertEqual(res.status, "dry_run")
                self.assertNotIn(secret, res.message)
                self.assertNotIn(secret, res.action_required or "")
                self.assertIn("version number not set", res.message)
                self.assertIn("--roboflow-version", res.action_required or "")

                # TACO v12 has pinned version=12
                taco_res = acquire_source(sources["roboflow_taco_v12"], Path(tmp), dry_run=True)
                self.assertEqual(taco_res.status, "dry_run")
                self.assertIn("version=12", taco_res.message)

                # RDD2022 is disabled in v2
                rdd_res = acquire_source(sources["rdd2022"], Path(tmp), dry_run=True)
                self.assertEqual(rdd_res.status, "skipped_disabled")

                # Mendeley manual download surfaces instructions
                mend_res = acquire_source(sources["mendeley_illegal_dumping_bangladesh"], Path(tmp), dry_run=True)
                self.assertEqual(mend_res.status, "dry_run")
                self.assertIn("mendeley", (mend_res.action_required or "").lower())
        finally:
            if old is None:
                os.environ.pop("ROBOFLOW_API_KEY", None)
            else:
                os.environ["ROBOFLOW_API_KEY"] = old

    def test_acquire_handles_placeholder_dir_manual_source_and_roboflow_error(self) -> None:
        sources = load_sources()
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)

            # Empty/placeholder directory (.gitkeep only) must NOT falsely report already_present.
            placeholder = raw / "mendeley_illegal_dumping_bangladesh"
            placeholder.mkdir()
            (placeholder / ".gitkeep").write_text("", encoding="utf-8")
            res_mend = acquire_source(sources["mendeley_illegal_dumping_bangladesh"], raw)
            self.assertEqual(res_mend.status, "blocked_manual_action")
            self.assertIn("mendeley", (res_mend.action_required or "").lower())

            # Directory with actual image file reports already_present (preserved).
            _write_textured_png(placeholder / "sample.png", 7)
            res_present = acquire_source(sources["mendeley_illegal_dumping_bangladesh"], raw)
            self.assertEqual(res_present.status, "already_present")

            # StreetView-Waste manual registration & Mapillary missing HF_TOKEN
            sv_res = acquire_source(sources["streetview_waste"], raw)
            self.assertEqual(sv_res.status, "blocked_manual_action")
            self.assertIn("streetview-waste", (sv_res.action_required or "").lower())

            old_hf = os.environ.pop("HF_TOKEN", None)
            try:
                mp_res = acquire_source(sources["mapillary_vistas_v2"], raw)
                self.assertEqual(mp_res.status, "blocked_manual_action")
                self.assertIn("HF_TOKEN", mp_res.message)
            finally:
                if old_hf is not None:
                    os.environ["HF_TOKEN"] = old_hf

            # Roboflow download exception is caught cleanly and scrubs API key.
            secret = "rf_secret_value_12345"
            old_key = os.environ.get("ROBOFLOW_API_KEY")
            os.environ["ROBOFLOW_API_KEY"] = secret
            fake_mod = types.ModuleType("roboflow")

            class _FailingRoboflow:
                def __init__(self, api_key: str) -> None:
                    raise RuntimeError(f"401 unauthorized for key={api_key}")

            fake_mod.Roboflow = _FailingRoboflow  # type: ignore[attr-defined]
            old_mod = sys.modules.get("roboflow")
            sys.modules["roboflow"] = fake_mod
            try:
                res_err = acquire_source(
                    sources["smartathon_visual_pollution"],
                    raw,
                    version_override=1,
                )
                self.assertEqual(res_err.status, "blocked_manual_action")
                self.assertNotIn(secret, res_err.message)
                self.assertIn("[REDACTED]", res_err.message)
            finally:
                if old_mod is None:
                    sys.modules.pop("roboflow", None)
                else:
                    sys.modules["roboflow"] = old_mod
                if old_key is None:
                    os.environ.pop("ROBOFLOW_API_KEY", None)
                else:
                    os.environ["ROBOFLOW_API_KEY"] = old_key

    def test_cli_handles_missing_and_partial_datasets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            raw.mkdir()
            out_empty = root / "out_empty"

            # 1. Empty raw_root succeeds by default and reports all 5 missing sources honestly.
            rc = cli_main(
                [
                    "run-all",
                    "--raw-root",
                    str(raw),
                    "--output-dir",
                    str(out_empty),
                    "--allow-stdlib-png-fallback",
                ]
            )
            self.assertEqual(rc, 0)
            stats = json.loads((out_empty / "dataset_stats.json").read_text(encoding="utf-8"))
            self.assertEqual(stats["total_records"], 0)
            self.assertEqual(len(stats["missing_sources"]), 10)
            report_md = (out_empty / "dataset_report.md").read_text(encoding="utf-8")
            self.assertIn("## Missing Enabled Sources", report_md)

            # 2. severity-init on empty manifest exports 0 tasks cleanly; missing manifest returns 2.
            rc_sev_empty = cli_main(
                [
                    "severity-init",
                    "--manifest",
                    str(out_empty / "manifest_all.jsonl"),
                    "--output-dir",
                    str(root / "sev_empty"),
                ]
            )
            self.assertEqual(rc_sev_empty, 0)
            rc_sev_missing = cli_main(
                [
                    "severity-init",
                    "--manifest",
                    str(root / "does_not_exist.jsonl"),
                    "--output-dir",
                    str(root / "sev_missing"),
                ]
            )
            self.assertEqual(rc_sev_missing, 2)

            # 3. --require-all-sources fails fast when any source is missing.
            rc_req = cli_main(
                [
                    "run-all",
                    "--raw-root",
                    str(raw),
                    "--output-dir",
                    str(root / "out_req"),
                    "--require-all-sources",
                    "--allow-stdlib-png-fallback",
                ]
            )
            self.assertEqual(rc_req, 2)

            # 4. Partial dataset (1 of 5 sources present) succeeds and reports the 4 missing sources.
            kg = raw / "kaggle_annotated_potholes_severity"
            _write_textured_png(kg / "p1.png", 33, 140, 140)
            (kg / "labels.csv").write_text("filename,class\np1.png,minor_pothole\n", encoding="utf-8")
            out_partial = root / "out_partial"
            rc_part = cli_main(
                [
                    "run-all",
                    "--raw-root",
                    str(raw),
                    "--output-dir",
                    str(out_partial),
                    "--allow-stdlib-png-fallback",
                ]
            )
            self.assertEqual(rc_part, 0)
            p_stats = json.loads((out_partial / "dataset_stats.json").read_text(encoding="utf-8"))
            self.assertEqual(p_stats["total_records"], 1)
            self.assertEqual(p_stats["present_sources"], ["kaggle_annotated_potholes_severity"])
            self.assertEqual(len(p_stats["missing_sources"]), 9)

    def test_cli_strict_licenses_blocks_unverified_present_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            _write_textured_png(raw / "kaggle_annotated_potholes_severity" / "a.png", 1)
            rc = cli_main(
                [
                    "run-all",
                    "--raw-root",
                    str(raw),
                    "--output-dir",
                    str(Path(tmp) / "out"),
                    "--strict-licenses",
                    "--allow-stdlib-png-fallback",
                ]
            )
            self.assertEqual(rc, 2)


class QualityExpansionV2Tests(unittest.TestCase):
    def test_v2_quarantine_qa_hard_negatives_and_folder_aug_exclusion(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(
            dataset_version="v2",
            apply_quarantine_rules=True,
            exclude_uncertain_augmentations=True,
            drop_near_duplicates=True,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"

            # Smartathon: WASTE and STREETLIGHT must be quarantined, POTHOLE active.
            sm = raw / "smartathon_visual_pollution"
            _write_textured_png(sm / "sm_pothole.png", 101, 48, 48)
            _write_textured_png(sm / "sm_waste.png", 102, 48, 48)
            _write_textured_png(sm / "sm_light.png", 103, 48, 48)
            (sm / "labels.csv").write_text(
                "filename,class,xmin,ymin,xmax,ymax\n"
                "sm_pothole.png,POTHOLES,2,2,40,40\n"
                "sm_waste.png,GARBAGE,2,2,40,40\n"
                "sm_light.png,BAD_STREETLIGHT,2,2,40,40\n",
                encoding="utf-8",
            )

            # Mendeley folder dataset: Positive -> WASTE, Critical Clean -> OTHER, augmented/ excluded.
            mend = raw / "mendeley_illegal_dumping_bangladesh"
            _write_textured_png(mend / "Real" / "Positive" / "m_dump.png", 110, 48, 48)
            _write_textured_png(mend / "Real" / "Critical Clean" / "m_clean.png", 111, 48, 48)
            _write_textured_png(mend / "augmented" / "Positive" / "m_aug.png", 112, 48, 48)

            # Damages detection: broken streetlight -> STREETLIGHT, traffic light -> OTHER, Crack-damage-hole -> quarantined.
            dmg = raw / "roboflow_damages_detection"
            _write_textured_png(dmg / "d_sl.png", 120, 48, 48)
            _write_textured_png(dmg / "d_tl.png", 121, 48, 48)
            _write_textured_png(dmg / "d_crack.png", 122, 48, 48)
            (dmg / "labels.csv").write_text(
                "filename,class,xmin,ymin,xmax,ymax\n"
                "d_sl.png,street light broken,4,4,42,42\n"
                "d_tl.png,traffic light broken,4,4,42,42\n"
                "d_crack.png,Crack-damage-hole,4,4,42,42\n",
                encoding="utf-8",
            )

            # StreetView-Waste: Overflow -> WASTE, Yellow container -> OTHER rubbish_container.
            sv = raw / "streetview_waste"
            _write_textured_png(sv / "track_04_frame_0001.png", 130, 48, 48)
            _write_textured_png(sv / "track_04_frame_0002.png", 131, 48, 48)
            (sv / "labels.csv").write_text(
                "filename,class\n"
                "track_04_frame_0001.png,Overflow\n"
                "track_04_frame_0002.png,Yellow\n",
                encoding="utf-8",
            )

            # TACO v12 (no_augmentation=True): single .rf. file stays verified_original.
            taco = raw / "roboflow_taco_v12"
            _write_textured_png(taco / "taco01_jpg.rf.abcdef123456.png", 140, 48, 48)
            (taco / "labels.csv").write_text(
                "filename,class\ntaco01_jpg.rf.abcdef123456.png,Clear plastic bottle\n",
                encoding="utf-8",
            )

            # Uncertain multi-.rf. variants on a source without no_augmentation=True -> excluded.
            il = raw / "roboflow_illegal_dumping"
            _write_textured_png(il / "pile_jpg.rf.11111111.png", 150, 48, 48)
            _write_textured_png(il / "pile_jpg.rf.22222222.png", 151, 48, 48)
            (il / "labels.csv").write_text(
                "filename,class\n"
                "pile_jpg.rf.11111111.png,rubbish\n"
                "pile_jpg.rf.22222222.png,rubbish\n",
                encoding="utf-8",
            )

            recs = parse_all_sources(sources, raw, mapping, cfg)
            recs = validate_records(recs, raw, cfg, require_pillow=False)
            recs = detect_duplicates(recs, raw, cfg)
            recs = assign_incident_groups(recs, sources=sources, config=cfg)
            recs = apply_quarantine_rules(recs, sources, cfg)
            recs = assign_grouped_splits(recs, cfg)
            by_fn = {r.filename: r for r in recs}

            # Smartathon quarantine preserves original category (never auto-relabeled to OTHER!).
            self.assertEqual(by_fn["sm_waste.png"].split, "quarantined")
            self.assertEqual(by_fn["sm_waste.png"].category, "WASTE")
            self.assertEqual(by_fn["sm_light.png"].split, "quarantined")
            self.assertEqual(by_fn["sm_light.png"].category, "STREETLIGHT")
            self.assertIn(by_fn["sm_pothole.png"].split, ("train", "val", "test"))

            # Mendeley folder parsing & augmented folder exclusion.
            self.assertEqual(by_fn["m_dump.png"].category, "WASTE")
            self.assertEqual(by_fn["m_clean.png"].category, "OTHER")
            self.assertEqual(by_fn["m_clean.png"].hard_negative_subtype, "clean_urban_scene")
            self.assertEqual(by_fn["m_aug.png"].augmentation_provenance, "source_augmented_folder")
            self.assertEqual(by_fn["m_aug.png"].split, "excluded")

            # Traffic light vs streetlight distinction + Crack-damage-hole quarantine.
            self.assertEqual(by_fn["d_sl.png"].category, "STREETLIGHT")
            self.assertEqual(by_fn["d_tl.png"].category, "OTHER")
            self.assertEqual(by_fn["d_tl.png"].hard_negative_subtype, "traffic_light")
            self.assertEqual(by_fn["d_crack.png"].split, "quarantined")
            self.assertEqual(by_fn["d_crack.png"].category, "POTHOLE")

            # StreetView-Waste overflow vs ordinary bin + sequence frame grouping.
            self.assertEqual(by_fn["track_04_frame_0001.png"].category, "WASTE")
            self.assertEqual(by_fn["track_04_frame_0002.png"].category, "OTHER")
            self.assertEqual(by_fn["track_04_frame_0002.png"].hard_negative_subtype, "rubbish_container")
            self.assertEqual(extract_sequence_key("track_04_frame_0001"), "track_04")
            self.assertEqual(
                by_fn["track_04_frame_0001.png"].incident_group_id,
                by_fn["track_04_frame_0002.png"].incident_group_id,
            )
            self.assertEqual(
                by_fn["track_04_frame_0001.png"].split,
                by_fn["track_04_frame_0002.png"].split,
            )

            # TACO v12 single .rf. is verified_original; multi-.rf. uncertain variants excluded.
            self.assertEqual(by_fn["taco01_jpg.rf.abcdef123456.png"].augmentation_provenance, "verified_original")
            self.assertEqual(by_fn["pile_jpg.rf.11111111.png"].augmentation_provenance, "uncertain_roboflow_augmentation")
            self.assertEqual(by_fn["pile_jpg.rf.11111111.png"].split, "excluded")
            self.assertEqual(by_fn["pile_jpg.rf.22222222.png"].split, "excluded")

            # Contact sheets (HTML/JSON index works even without Pillow).
            cs_res = generate_contact_sheets(recs, raw, root / "sheets", render_images=False)
            self.assertGreater(cs_res["sheet_count"], 0)
            self.assertTrue(Path(cs_res["index_html"]).is_file())
            self.assertTrue(Path(cs_res["index_json"]).is_file())

            # QA queue export & human decisions: APPROVE / REJECT / UNCERTAIN / RELABEL.
            qa_csv, qa_count = export_qa_review_queue(recs, root / "qa", audit_sample_per_bucket=5)
            self.assertGreaterEqual(qa_count, 3)
            with qa_csv.open("r", encoding="utf-8") as handle:
                qa_rows = list(csv.DictReader(handle))

            for row in qa_rows:
                if row["record_id"] == by_fn["sm_waste.png"].record_id:
                    row["qa_decision"] = "APPROVE"
                    row["reviewer_id"] = "marouane"
                elif row["record_id"] == by_fn["sm_light.png"].record_id:
                    row["qa_decision"] = "UNCERTAIN"
                    row["reviewer_id"] = "yazid"
                elif row["record_id"] == by_fn["d_crack.png"].record_id:
                    row["qa_decision"] = "REJECT"
                    row["reviewer_id"] = "marouane"

            qa_done = root / "qa" / "done.csv"
            with qa_done.open("w", encoding="utf-8", newline="") as handle:
                w = csv.DictWriter(handle, fieldnames=list(qa_rows[0].keys()))
                w.writeheader()
                w.writerows(qa_rows)

            updated, qa_summary = apply_qa_decisions(recs, [qa_done], mapping)
            self.assertEqual(qa_summary["applied_decisions"], {"APPROVE": 1, "REJECT": 1, "UNCERTAIN": 1})
            updated = assign_grouped_splits(updated, cfg)
            by_fn2 = {r.filename: r for r in updated}
            self.assertIn(by_fn2["sm_waste.png"].split, ("train", "val", "test"))
            self.assertEqual(by_fn2["sm_light.png"].split, "quarantined")
            self.assertEqual(by_fn2["sm_light.png"].category, "STREETLIGHT")  # NEVER auto-relabeled to OTHER!
            self.assertEqual(by_fn2["d_crack.png"].split, "excluded")

            # Training-only crops: strictly split == 'train', zero val/test/quarantined leakage.
            crop_res = export_training_crops(updated, raw, root / "crops", write_images=False)
            crop_lines = [
                json.loads(line)
                for line in Path(crop_res["jsonl_path"]).read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            for crop in crop_lines:
                self.assertEqual(crop["split"], "train")
                self.assertIn(crop["category"], ("POTHOLE", "WASTE", "STREETLIGHT"))

    def test_source_bias_reporting(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(dataset_version="v2", apply_target_caps=False, source_bias_warning_threshold=0.75)

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            kg = raw / "kaggle_annotated_potholes_severity"
            rows = []
            for i in range(12):
                fn = f"p_{i:02d}.png"
                _write_textured_png(kg / fn, 300 + i, 32, 32)
                rows.append((fn, "minor_pothole"))
            with (kg / "labels.csv").open("w", encoding="utf-8", newline="") as handle:
                w = csv.writer(handle)
                w.writerow(["filename", "class"])
                w.writerows(rows)

            recs = parse_all_sources(sources, raw, mapping, cfg)
            recs = validate_records(recs, raw, cfg, require_pillow=False)
            recs = detect_duplicates(recs, raw, cfg)
            recs = assign_incident_groups(recs, sources=sources, config=cfg)
            recs = assign_grouped_splits(recs, cfg)
            stats = compute_dataset_stats(recs, cfg, sources)

            self.assertEqual(stats["source_share_by_category"]["POTHOLE"]["kaggle_annotated_potholes_severity"], 1.0)
            self.assertTrue(any("POTHOLE" in w for w in stats["source_bias_warnings"]))
            md = render_dataset_report_md(stats)
            self.assertIn("## Source Distribution by Category", md)
            self.assertIn("## Source Distribution by Split", md)
            self.assertIn("### Dataset-Source Bias Warnings", md)


class DeduplicationAndReadinessV21RegressionTests(unittest.TestCase):
    def test_excluded_canonical_representative_never_eliminates_eligible_original(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(
            dataset_version="v2.1",
            apply_quarantine_rules=True,
            exclude_uncertain_augmentations=True,
            drop_exact_duplicates=True,
            drop_near_duplicates=True,
        )
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            # Smartathon WASTE (quarantined in v2.1) and Illegal Dumping WASTE (eligible)
            # have IDENTICAL bytes — Smartathon would have higher/earlier ID if eligibility were ignored.
            sm = raw / "smartathon_visual_pollution"
            il = raw / "roboflow_illegal_dumping"
            _write_textured_png(sm / "000_quarantined_waste.png", 77, 64, 64)
            il.mkdir(parents=True, exist_ok=True)
            (il / "zzz_eligible_waste.png").write_bytes((sm / "000_quarantined_waste.png").read_bytes())
            (sm / "labels.csv").write_text("filename,class\n000_quarantined_waste.png,GARBAGE\n", encoding="utf-8")
            (il / "labels.csv").write_text("filename,class\nzzz_eligible_waste.png,rubbish\n", encoding="utf-8")

            recs = parse_all_sources(sources, raw, mapping, cfg)
            recs = validate_records(recs, raw, cfg, require_pillow=False)
            recs = evaluate_augmentation_provenance(recs, sources=sources, config=cfg, raw_root=raw)
            recs = apply_quarantine_rules(recs, sources, cfg)
            recs = detect_duplicates(recs, raw, cfg)
            recs = assign_incident_groups(recs, sources=sources, config=cfg, raw_root=raw)
            recs = assign_grouped_splits(recs, cfg)
            by_fn = {r.filename: r for r in recs}

            self.assertEqual(by_fn["000_quarantined_waste.png"].split, "quarantined")
            self.assertIn(by_fn["zzz_eligible_waste.png"].split, ("train", "val", "test"))
            self.assertFalse(by_fn["zzz_eligible_waste.png"].is_exact_duplicate_non_canonical)

    def test_cross_category_perceptual_hash_collision_and_conflicting_duplicate_quarantine(self) -> None:
        cfg = _test_config(
            dataset_version="v2.1",
            drop_near_duplicates=True,
            quarantine_conflicting_duplicates=True,
        )
        # Part A: identical dHash across POTHOLE and STREETLIGHT, but different vHash & thumbnail -> NOT a duplicate!
        rec_p = ImageRecord(
            record_id="aaaa000000000001",
            source_id="roboflow_annotated_potholes_kaggle",
            relative_path="roboflow_annotated_potholes_kaggle/p.png",
            filename="p.png",
            category="POTHOLE",
            is_report_category=True,
            validation={"is_valid": True, "width": 256, "height": 256, "aspect_ratio": 1.0},
            dhash="0f0f0f0f0f0f0f0f",
            vhash="0000000000000000",
            ahash="0000000000000000",
            thumb_hex=bytes([20 + (i % 8) * 10 for i in range(64)]).hex(),
        )
        rec_s = ImageRecord(
            record_id="bbbb000000000002",
            source_id="roboflow_damaged_lights",
            relative_path="roboflow_damaged_lights/s.png",
            filename="s.png",
            category="STREETLIGHT",
            is_report_category=True,
            validation={"is_valid": True, "width": 256, "height": 256, "aspect_ratio": 1.0},
            dhash="0f0f0f0f0f0f0f0f",  # collides on horizontal dHash!
            vhash="ffffffffffffffff",  # completely different vertical hash
            ahash="ffffffffffffffff",
            thumb_hex=bytes([230 - (i // 8) * 20 for i in range(64)]).hex(),
        )
        self.assertFalse(are_confirmed_near_duplicates(rec_p, rec_s, cfg))
        with tempfile.TemporaryDirectory() as tmp:
            out = detect_duplicates([rec_p, rec_s], Path(tmp), cfg)
            self.assertIsNone(out[0].near_dup_cluster_id)
            self.assertIsNone(out[1].near_dup_cluster_id)

        # Part B: genuinely confirmed near-duplicate with conflicting categories -> QUARANTINED!
        same_thumb = bytes([30 + ((i * 19) % 180) for i in range(64)]).hex()
        conf_a = ImageRecord(
            record_id="cccc000000000001",
            source_id="roboflow_annotated_potholes_kaggle",
            relative_path="roboflow_annotated_potholes_kaggle/c1.png",
            filename="c1.png",
            category="POTHOLE",
            is_report_category=True,
            validation={"is_valid": True, "width": 256, "height": 256, "aspect_ratio": 1.0},
            dhash="123456789abcdef0",
            vhash="fedcba9876543210",
            ahash="0123456789abcdef",
            thumb_hex=same_thumb,
        )
        conf_b = ImageRecord(
            record_id="dddd000000000002",
            source_id="roboflow_illegal_dumping",
            relative_path="roboflow_illegal_dumping/c2.png",
            filename="c2.png",
            category="WASTE",
            is_report_category=True,
            validation={"is_valid": True, "width": 256, "height": 256, "aspect_ratio": 1.0},
            dhash="123456789abcdef1",  # Hamming = 1
            vhash="fedcba9876543211",  # Hamming = 1
            ahash="0123456789abcdef",
            thumb_hex=same_thumb,
        )
        with tempfile.TemporaryDirectory() as tmp:
            out_conf = detect_duplicates([conf_a, conf_b], Path(tmp), cfg)
            for rec in out_conf:
                self.assertEqual(rec.split, "quarantined")
                self.assertEqual(rec.annotation_qa_status, "quarantined_pending_review")
                self.assertIn("conflicting_near_duplicate_labels", rec.annotation_qa_reason or "")

    def test_no_transitive_near_duplicate_cluster_growth(self) -> None:
        cfg = _test_config(
            dataset_version="v2.1",
            dhash_hamming_threshold=4,
            vhash_hamming_threshold=4,
            ahash_hamming_threshold=6,
            drop_near_duplicates=True,
        )
        # Build a 6-step chain where each step flips 3 bits (<= 4), so step 0 and step 5
        # differ by 15 bits (>> 4) and MUST NOT be transitively merged into one giant cluster.
        base_thumb = bytes([50 + ((i * 17) % 150) for i in range(64)]).hex()
        chain: list[ImageRecord] = []
        h_val = 0
        for step in range(6):
            if step > 0:
                # Flip 3 fresh disjoint bits per step
                h_val ^= (0b111 << ((step - 1) * 3))
            hex_h = f"{h_val:016x}"
            chain.append(
                ImageRecord(
                    record_id=f"chain0000000000{step}",
                    source_id="roboflow_damaged_lights",
                    relative_path=f"roboflow_damaged_lights/c_{step}.png",
                    filename=f"c_{step}.png",
                    category="STREETLIGHT",
                    is_report_category=True,
                    validation={"is_valid": True, "width": 256, "height": 256, "aspect_ratio": 1.0},
                    dhash=hex_h,
                    vhash=hex_h,
                    ahash=hex_h,
                    thumb_hex=base_thumb,
                )
            )
        with tempfile.TemporaryDirectory() as tmp:
            out = detect_duplicates(chain, Path(tmp), cfg)
            by_id = {r.record_id: r for r in out}
            # Endpoint 0 and endpoint 5 (Hamming=15) MUST NOT share a cluster!
            self.assertNotEqual(
                by_id["chain00000000000"].near_dup_cluster_id,
                by_id["chain00000000005"].near_dup_cluster_id,
            )
            diag = compute_dedup_diagnostics(out, cfg)
            self.assertLessEqual(diag["near_duplicates"]["max_cluster_size"], 2)

    def test_roboflow_readme_provenance_and_augmented_variant_leakage_guard(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(
            dataset_version="v2.1",
            exclude_uncertain_augmentations=True,
            apply_target_caps=False,
        )
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"

            # Unaugmented Annotated Potholes v1 with README.roboflow.txt
            ap = raw / "roboflow_annotated_potholes_kaggle"
            _write_textured_png(ap / "img1_jpg.rf.aaaa111111.png", 401, 48, 48)
            (ap / "README.roboflow.txt").write_text(
                "Annotated Potholes - v1\nNo image augmentation techniques were applied.\n",
                encoding="utf-8",
            )
            (ap / "labels.csv").write_text("filename,class\nimg1_jpg.rf.aaaa111111.png,Pothole\n", encoding="utf-8")

            # Augmented Illegal Dumping v1 with README.roboflow.txt + 2 .rf. variants of same stem
            il = raw / "roboflow_illegal_dumping"
            _write_textured_png(il / "pile_jpg.rf.1111aaaa.png", 402, 48, 48)
            _write_textured_png(il / "pile_jpg.rf.2222bbbb.png", 403, 48, 48)
            (il / "README.roboflow.txt").write_text(
                "Illegal Dumping - v1\nThe following augmentation was applied to create 3 versions of each source image:\n- 50% probability of horizontal flip\n",
                encoding="utf-8",
            )
            (il / "labels.csv").write_text(
                "filename,class\npile_jpg.rf.1111aaaa.png,rubbish\npile_jpg.rf.2222bbbb.png,rubbish\n",
                encoding="utf-8",
            )

            prov_ap = inspect_roboflow_export_provenance(ap)
            prov_il = inspect_roboflow_export_provenance(il)
            self.assertEqual(prov_ap["export_augmentation_status"], "verified_no_augmentation")
            self.assertEqual(prov_il["export_augmentation_status"], "source_applied_augmentations")

            recs = parse_all_sources(sources, raw, mapping, cfg)
            recs = validate_records(recs, raw, cfg, require_pillow=False)
            recs = evaluate_augmentation_provenance(recs, sources=sources, config=cfg, raw_root=raw)
            recs = detect_duplicates(recs, raw, cfg)
            recs = assign_incident_groups(recs, sources=sources, config=cfg, raw_root=raw)
            recs = assign_grouped_splits(recs, cfg)
            by_fn = {r.filename: r for r in recs}

            self.assertEqual(by_fn["img1_jpg.rf.aaaa111111.png"].augmentation_provenance, "verified_original")
            self.assertIn(by_fn["img1_jpg.rf.aaaa111111.png"].split, ("train", "val", "test"))
            self.assertEqual(by_fn["pile_jpg.rf.1111aaaa.png"].augmentation_provenance, "uncertain_roboflow_augmentation")
            self.assertEqual(by_fn["pile_jpg.rf.1111aaaa.png"].split, "excluded")
            # Parent/incident grouping is STILL preserved across excluded augmented variants.
            self.assertEqual(
                by_fn["pile_jpg.rf.1111aaaa.png"].incident_group_id,
                by_fn["pile_jpg.rf.2222bbbb.png"].incident_group_id,
            )

            # Forcing two variants of the same stem into different splits MUST raise LeakageError.
            by_fn["pile_jpg.rf.1111aaaa.png"].split = "train"
            by_fn["pile_jpg.rf.2222bbbb.png"].split = "test"
            with self.assertRaises(LeakageError):
                verify_no_leakage(recs)

    def test_training_readiness_gate_fails_on_underrepresented_or_absent_class(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            out = root / "v2_1"
            # Populate POTHOLE only (STREETLIGHT, WASTE, OTHER absent -> readiness gate MUST fail!).
            kg = raw / "kaggle_annotated_potholes_severity"
            rows = []
            for i in range(15):
                fn = f"p_{i:02d}.png"
                _write_textured_png(kg / fn, 500 + i, 140, 140)
                rows.append((fn, "minor_pothole"))
            with (kg / "labels.csv").open("w", encoding="utf-8", newline="") as handle:
                w = csv.writer(handle)
                w.writerow(["filename", "class"])
                w.writerows(rows)

            rc_fail = cli_main(
                [
                    "run-all",
                    "--raw-root",
                    str(raw),
                    "--output-dir",
                    str(out),
                    "--pipeline-config",
                    str(DEFAULT_PIPELINE_V2_1_PATH),
                    "--allow-stdlib-png-fallback",
                ]
            )
            self.assertEqual(rc_fail, 3)
            stats = json.loads((out / "dataset_stats.json").read_text(encoding="utf-8"))
            self.assertFalse(stats["training_readiness"]["passed"])
            self.assertFalse(stats["training_readiness"]["per_category"]["STREETLIGHT"]["passed"])
            self.assertTrue((out / "dedup_diagnostics.json").is_file())

            # --allow-unready returns 0 while still honestly reporting passed=False.
            rc_allow = cli_main(
                [
                    "run-all",
                    "--raw-root",
                    str(raw),
                    "--output-dir",
                    str(out),
                    "--pipeline-config",
                    str(DEFAULT_PIPELINE_V2_1_PATH),
                    "--allow-unready",
                    "--allow-stdlib-png-fallback",
                ]
            )
            self.assertEqual(rc_allow, 0)

    def test_category_aware_source_balanced_sampling_prevents_single_source_monopoly(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(
            dataset_version="v2.1",
            apply_target_caps=True,
            target_counts={"POTHOLE": 100, "WASTE": 20, "STREETLIGHT": 100, "OTHER": 100},
        )
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            # 30 TACO WASTE + 30 Illegal Dumping WASTE -> target=20 must balance 10 + 10!
            taco = raw / "roboflow_taco_v12"
            il = raw / "roboflow_illegal_dumping"
            taco_rows, il_rows = [], []
            for i in range(30):
                _write_textured_png(taco / f"t_{i:02d}.png", 600 + i, 32, 32)
                taco_rows.append((f"t_{i:02d}.png", "Clear plastic bottle"))
                _write_textured_png(il / f"d_{i:02d}.png", 700 + i, 32, 32)
                il_rows.append((f"d_{i:02d}.png", "rubbish"))
            with (taco / "labels.csv").open("w", encoding="utf-8", newline="") as handle:
                w = csv.writer(handle)
                w.writerow(["filename", "class"])
                w.writerows(taco_rows)
            with (il / "labels.csv").open("w", encoding="utf-8", newline="") as handle:
                w = csv.writer(handle)
                w.writerow(["filename", "class"])
                w.writerows(il_rows)

            recs = parse_all_sources(sources, raw, mapping, cfg)
            recs = validate_records(recs, raw, cfg, require_pillow=False)
            recs = evaluate_augmentation_provenance(recs, sources=sources, config=cfg, raw_root=raw)
            recs = detect_duplicates(recs, raw, cfg)
            recs = assign_incident_groups(recs, sources=sources, config=cfg, raw_root=raw)
            recs = assign_grouped_splits(recs, cfg)
            stats = compute_dataset_stats(recs, cfg, sources)

            self.assertEqual(stats["selected_source_by_category"]["roboflow_taco_v12"]["WASTE"], 10)
            self.assertEqual(stats["selected_source_by_category"]["roboflow_illegal_dumping"]["WASTE"], 10)

    def test_streetlight_not_working_daytime_and_dark_fault_plausibility(self) -> None:
        sources = load_sources()
        mapping = load_class_mapping()
        cfg = _test_config(
            dataset_version="v2.1",
            apply_quarantine_rules=True,
            quarantine_ambiguous_streetlight_not_working=True,
            streetlight_daytime_brightness_warn=115.0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            dl = raw / "roboflow_damaged_lights"
            dl.mkdir(parents=True)
            # Bright daytime Not Working (mean ~165) -> must be quarantined for fault confirmation!
            (dl / "day_off.png").write_bytes(
                _make_png_bytes(32, 32, lambda x, y: 150 + ((x * 7 + y * 13) % 35))
            )
            # Very dark Not Working (mean ~14) -> must be quarantined for fault confirmation!
            (dl / "dark_off.png").write_bytes(
                _make_png_bytes(32, 32, lambda x, y: 8 + ((x * 5 + y * 9) % 13))
            )
            # Moderate twilight Not Working (mean ~55) -> passes plausibility check (still in QA audit).
            (dl / "twilight_off.png").write_bytes(
                _make_png_bytes(32, 32, lambda x, y: 35 + ((x * 11 + y * 17) % 45))
            )
            # Physically damaged streetlight in bright daylight -> NOT falsely quarantined by brightness!
            (dl / "day_broken_pole.png").write_bytes(
                _make_png_bytes(32, 32, lambda x, y: 155 + ((x * 9 + y * 5) % 35))
            )
            (dl / "labels.csv").write_text(
                "filename,class\n"
                "day_off.png,Not Working\n"
                "dark_off.png,Not Working\n"
                "twilight_off.png,Not Working\n"
                "day_broken_pole.png,damaged_streetlight\n",
                encoding="utf-8",
            )

            recs = parse_all_sources(sources, raw, mapping, cfg)
            recs = validate_records(recs, raw, cfg, require_pillow=False)
            recs = apply_quarantine_rules(recs, sources, cfg)
            by_fn = {r.filename: r for r in recs}

            self.assertEqual(by_fn["day_off.png"].split, "quarantined")
            self.assertEqual(by_fn["day_off.png"].category, "STREETLIGHT")  # NEVER auto-relabeled to OTHER
            self.assertIn(
                "streetlight_daytime_off_needs_fault_verification",
                by_fn["day_off.png"].validation["warnings"],
            )
            self.assertEqual(by_fn["dark_off.png"].split, "quarantined")
            self.assertIn(
                "streetlight_dark_needs_fault_verification",
                by_fn["dark_off.png"].validation["warnings"],
            )
            self.assertNotEqual(by_fn["twilight_off.png"].split, "quarantined")
            self.assertNotEqual(by_fn["day_broken_pole.png"].split, "quarantined")


if __name__ == "__main__":
    unittest.main()

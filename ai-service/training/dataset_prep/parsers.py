"""Source-specific annotation parsers and image-level category extraction.

Supported formats:
- COCO JSON (e.g. Roboflow ``_annotations.coco.json`` exports)
- Pascal VOC XML (e.g. RDD2022, Kaggle annotated potholes)
- YOLO ``.txt`` + ``data.yaml`` / ``classes.txt``
- CSV (Roboflow TFRecord CSV or generic ``filename,class`` tables)
- Folder classification trees (e.g. Mendeley Illegal Dumping in Bangladesh)
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

from .config import normalize_label
from .image_backend import IMAGE_EXTENSIONS
from .models import (
    ImageRecord,
    PipelineConfig,
    RawAnnotation,
    REPORT_CATEGORIES,
    SEVERITY_LEVELS,
    SourceSpec,
)

try:
    import yaml

    YAML_AVAILABLE = True
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore[assignment]
    YAML_AVAILABLE = False

_SEVERITY_RANK: dict[str, int] = {level: idx for idx, level in enumerate(SEVERITY_LEVELS)}
_GENERIC_FOLDER_NAMES: frozenset[str] = frozenset(
    {"images", "image", "img", "imgs", "train", "training", "val", "valid", "validation", "test", "testing", "data", "dataset", "original", "originals", "raw", "real"}
)


def make_record_id(source_id: str, relative_path: str) -> str:
    """Create a deterministic, OS-independent 16-hex-char record identifier."""
    digest = hashlib.sha256(f"{source_id}:{relative_path}".encode("utf-8")).hexdigest()
    return digest[:16]


def _infer_source_split(rel_parts: tuple[str, ...]) -> str | None:
    lowered = [p.lower() for p in rel_parts]
    for token in ("train", "training"):
        if token in lowered:
            return "train"
    for token in ("val", "valid", "validation"):
        if token in lowered:
            return "val"
    for token in ("test", "testing"):
        if token in lowered:
            return "test"
    return None


def _matches_excluded_path(rel_posix: str, patterns: tuple[str, ...]) -> bool:
    if not patterns:
        return False
    lowered = rel_posix.lower()
    return any(pat.lower() in lowered for pat in patterns if pat)


def _index_source_images(source_dir: Path) -> tuple[dict[str, Path], dict[str, list[Path]]]:
    """Return ``(rel_posix -> Path, basename_lower -> [Path, ...])`` for images."""
    by_rel: dict[str, Path] = {}
    by_name: dict[str, list[Path]] = defaultdict(list)
    for item in sorted(source_dir.rglob("*")):
        if item.is_file() and item.suffix.lower() in IMAGE_EXTENSIONS:
            rel = item.relative_to(source_dir).as_posix()
            by_rel[rel] = item
            by_name[item.name.lower()].append(item)
    return by_rel, by_name


def _resolve_image_path(
    hint: str,
    anchor_dir: Path,
    source_dir: Path,
    by_name: dict[str, list[Path]],
) -> Path | None:
    """Resolve an annotation's referenced image filename safely inside ``source_dir``."""
    clean = hint.replace("\\", "/").strip()
    if not clean:
        return None
    base = Path(clean).name
    candidates = [
        anchor_dir / clean,
        anchor_dir / base,
        anchor_dir / "images" / base,
        anchor_dir.parent / "images" / base,
        anchor_dir.parent.parent / "images" / base,
        source_dir / clean,
    ]
    resolved_root = source_dir.resolve()
    for cand in candidates:
        if cand.is_file():
            try:
                cand.resolve().relative_to(resolved_root)
                return cand
            except ValueError:
                continue

    matches = by_name.get(base.lower(), [])
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        anchor_split = _infer_source_split(anchor_dir.relative_to(source_dir).parts)
        for m in matches:
            if _infer_source_split(m.relative_to(source_dir).parts) == anchor_split:
                return m
        return matches[0]
    return None


def _parse_coco(
    source_dir: Path,
    by_name: dict[str, list[Path]],
) -> tuple[dict[Path, list[RawAnnotation]], set[Path]]:
    ann_map: dict[Path, list[RawAnnotation]] = defaultdict(list)
    seen_images: set[Path] = set()
    coco_files = sorted(
        p for p in source_dir.rglob("*.json")
        if p.name.endswith(".coco.json") or "annotations" in p.name.lower() or "instances" in p.name.lower()
    )
    for coco_path in coco_files:
        try:
            with coco_path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict) or "images" not in payload or "categories" not in payload:
            continue

        cat_by_id = {int(c["id"]): str(c["name"]) for c in payload.get("categories", []) if "id" in c and "name" in c}
        img_by_id: dict[int, Path] = {}
        split_hint = _infer_source_split(coco_path.relative_to(source_dir).parts)

        for img_entry in payload.get("images", []):
            file_name = str(img_entry.get("file_name", ""))
            resolved = _resolve_image_path(file_name, coco_path.parent, source_dir, by_name)
            if resolved is not None and "id" in img_entry:
                img_by_id[int(img_entry["id"])] = resolved
                seen_images.add(resolved)

        for ann in payload.get("annotations", []):
            img_id = ann.get("image_id")
            cat_id = ann.get("category_id")
            if img_id is None or cat_id is None:
                continue
            img_path = img_by_id.get(int(img_id))
            raw_label = cat_by_id.get(int(cat_id))
            if img_path is None or raw_label is None:
                continue
            bbox = ann.get("bbox")
            bbox_tuple = None
            area = None
            if isinstance(bbox, list) and len(bbox) == 4:
                x, y, w, h = (float(v) for v in bbox)
                bbox_tuple = (x, y, w, h)
                area = max(0.0, w * h)
            elif ann.get("area") is not None:
                area = max(0.0, float(ann["area"]))
            ann_map[img_path].append(
                RawAnnotation(
                    raw_label=raw_label,
                    bbox_xywh=bbox_tuple,
                    area=area,
                    normalized_bbox=False,
                    source_split=split_hint,
                )
            )
    return ann_map, seen_images


def _parse_pascal_voc(
    source_dir: Path,
    by_name: dict[str, list[Path]],
) -> tuple[dict[Path, list[RawAnnotation]], set[Path]]:
    ann_map: dict[Path, list[RawAnnotation]] = defaultdict(list)
    seen_images: set[Path] = set()
    for xml_path in sorted(source_dir.rglob("*.xml")):
        try:
            raw_text = xml_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "<!ENTITY" in raw_text.upper():
            continue
        try:
            root = ET.fromstring(raw_text)
        except ET.ParseError:
            continue
        if root.tag != "annotation":
            continue

        filename_el = root.find("filename")
        hint = (filename_el.text or "").strip() if filename_el is not None else ""
        if not hint:
            path_el = root.find("path")
            hint = (path_el.text or "").strip() if path_el is not None else ""
        if not hint:
            hint = f"{xml_path.stem}.jpg"

        resolved = _resolve_image_path(hint, xml_path.parent, source_dir, by_name)
        if resolved is None:
            continue
        seen_images.add(resolved)
        split_hint = _infer_source_split(xml_path.relative_to(source_dir).parts)

        for obj in root.findall("object"):
            name_el = obj.find("name")
            if name_el is None or not (name_el.text or "").strip():
                continue
            raw_label = name_el.text.strip()  # type: ignore[union-attr]
            bbox_el = obj.find("bndbox")
            bbox_tuple = None
            area = None
            if bbox_el is not None:
                try:
                    xmin = float(bbox_el.findtext("xmin", "0"))
                    ymin = float(bbox_el.findtext("ymin", "0"))
                    xmax = float(bbox_el.findtext("xmax", "0"))
                    ymax = float(bbox_el.findtext("ymax", "0"))
                    w = max(0.0, xmax - xmin)
                    h = max(0.0, ymax - ymin)
                    bbox_tuple = (xmin, ymin, w, h)
                    area = w * h
                except ValueError:
                    pass
            ann_map[resolved].append(
                RawAnnotation(
                    raw_label=raw_label,
                    bbox_xywh=bbox_tuple,
                    area=area,
                    normalized_bbox=False,
                    source_split=split_hint,
                )
            )
    return ann_map, seen_images


def _load_yolo_names(source_dir: Path) -> dict[int, str]:
    for yaml_name in ("data.yaml", "data.yml", "dataset.yaml", "dataset.yml"):
        for yaml_path in sorted(source_dir.rglob(yaml_name)):
            if YAML_AVAILABLE and yaml is not None:
                try:
                    payload = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(payload, dict) and "names" in payload:
                    names = payload["names"]
                    if isinstance(names, list):
                        return {i: str(v) for i, v in enumerate(names)}
                    if isinstance(names, dict):
                        return {int(k): str(v) for k, v in names.items()}
            else:
                text = yaml_path.read_text(encoding="utf-8")
                inline = re.search(r"names\s*:\s*\[([^\]]*)\]", text)
                if inline:
                    items = [
                        part.strip().strip("'\"")
                        for part in inline.group(1).split(",")
                        if part.strip()
                    ]
                    return {i: v for i, v in enumerate(items)}
                mapping: dict[int, str] = {}
                in_names = False
                for line in text.splitlines():
                    if re.match(r"^names\s*:\s*$", line):
                        in_names = True
                        continue
                    if in_names:
                        m = re.match(r"^\s+(\d+)\s*:\s*(.+?)\s*$", line)
                        if m:
                            mapping[int(m.group(1))] = m.group(2).strip("'\"")
                        elif line and not line[0].isspace():
                            break
                if mapping:
                    return mapping

    for cls_path in sorted(source_dir.rglob("classes.txt")):
        lines = [ln.strip() for ln in cls_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lines:
            return {i: name for i, name in enumerate(lines)}
    return {}


def _parse_yolo(
    source_dir: Path,
    by_rel: dict[str, Path],
) -> tuple[dict[Path, list[RawAnnotation]], set[Path]]:
    names = _load_yolo_names(source_dir)
    if not names:
        return {}, set()
    ann_map: dict[Path, list[RawAnnotation]] = defaultdict(list)
    seen_images: set[Path] = set()
    for rel, img_path in sorted(by_rel.items()):
        rel_path = Path(rel)
        parts = list(rel_path.parts)
        label_candidates: list[Path] = []
        if "images" in parts:
            idx = len(parts) - 1 - parts[::-1].index("images")
            lbl_parts = parts.copy()
            lbl_parts[idx] = "labels"
            label_candidates.append(source_dir.joinpath(*lbl_parts).with_suffix(".txt"))
        label_candidates.append(img_path.with_suffix(".txt"))
        label_candidates.append(img_path.parent.parent / "labels" / f"{img_path.stem}.txt")

        label_file = next((c for c in label_candidates if c.is_file()), None)
        if label_file is None:
            continue
        seen_images.add(img_path)
        split_hint = _infer_source_split(rel_path.parts)
        for line in label_file.read_text(encoding="utf-8", errors="replace").splitlines():
            tokens = line.strip().split()
            if len(tokens) < 5:
                continue
            try:
                cls_id = int(tokens[0])
                xc, yc, w, h = (float(t) for t in tokens[1:5])
            except ValueError:
                continue
            raw_label = names.get(cls_id, f"yolo_class_{cls_id}")
            ann_map[img_path].append(
                RawAnnotation(
                    raw_label=raw_label,
                    bbox_xywh=(xc, yc, w, h),
                    area=max(0.0, w * h),
                    normalized_bbox=True,
                    source_split=split_hint,
                )
            )
    return ann_map, seen_images


def _parse_csv(
    source_dir: Path,
    by_name: dict[str, list[Path]],
) -> tuple[dict[Path, list[RawAnnotation]], set[Path]]:
    ann_map: dict[Path, list[RawAnnotation]] = defaultdict(list)
    seen_images: set[Path] = set()
    for csv_path in sorted(source_dir.rglob("*.csv")):
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames:
                    continue
                lower_fields = {f.strip().lower(): f for f in reader.fieldnames if f}
                fn_col = next(
                    (lower_fields[k] for k in ("filename", "file_name", "image", "image_path", "path") if k in lower_fields),
                    None,
                )
                lbl_col = next(
                    (lower_fields[k] for k in ("class", "label", "category", "name") if k in lower_fields),
                    None,
                )
                if not fn_col or not lbl_col:
                    continue
                split_col = lower_fields.get("split")
                inc_col = lower_fields.get("incident_id") or lower_fields.get("group_id") or lower_fields.get("track_id")
                for row in reader:
                    hint = (row.get(fn_col) or "").strip()
                    raw_label = (row.get(lbl_col) or "").strip()
                    if not hint or not raw_label:
                        continue
                    resolved = _resolve_image_path(hint, csv_path.parent, source_dir, by_name)
                    if resolved is None:
                        continue
                    seen_images.add(resolved)
                    area = None
                    bbox_tuple = None
                    if all(k in lower_fields for k in ("xmin", "ymin", "xmax", "ymax")):
                        try:
                            xmin = float(row[lower_fields["xmin"]])
                            ymin = float(row[lower_fields["ymin"]])
                            xmax = float(row[lower_fields["xmax"]])
                            ymax = float(row[lower_fields["ymax"]])
                            w, h = max(0.0, xmax - xmin), max(0.0, ymax - ymin)
                            bbox_tuple = (xmin, ymin, w, h)
                            area = w * h
                        except (ValueError, TypeError):
                            pass
                    ann_map[resolved].append(
                        RawAnnotation(
                            raw_label=raw_label,
                            bbox_xywh=bbox_tuple,
                            area=area,
                            normalized_bbox=False,
                            source_split=(row.get(split_col) or "").strip().lower() or None if split_col else None,
                            incident_id=(row.get(inc_col) or "").strip() or None if inc_col else None,
                        )
                    )
        except OSError:
            continue
    return ann_map, seen_images


def _parse_folder(
    by_rel: dict[str, Path],
    source_mapping: dict[str, dict[str, Any]],
) -> tuple[dict[Path, list[RawAnnotation]], set[Path]]:
    """Infer image-level class from parent folder names (e.g. Positive/Clean)."""
    normalized_keys = {normalize_label(k) for k in source_mapping.keys()}
    ann_map: dict[Path, list[RawAnnotation]] = defaultdict(list)
    seen_images: set[Path] = set()
    for rel, img_path in sorted(by_rel.items()):
        rel_parts = Path(rel).parts[:-1]
        if not rel_parts:
            continue
        split_hint = _infer_source_split(rel_parts)
        chosen: str | None = None
        # Prefer the deepest parent folder matching a configured class label.
        for folder in reversed(rel_parts):
            if normalize_label(folder) in normalized_keys:
                chosen = folder
                break
        if chosen is None:
            # Fall back to deepest non-generic folder so unmapped folders stay visible.
            for folder in reversed(rel_parts):
                if folder.lower() not in _GENERIC_FOLDER_NAMES:
                    chosen = folder
                    break
        if chosen is None:
            continue
        seen_images.add(img_path)
        ann_map[img_path].append(
            RawAnnotation(
                raw_label=chosen,
                bbox_xywh=None,
                area=None,
                normalized_bbox=False,
                source_split=split_hint,
            )
        )
    return ann_map, seen_images


def _extract_image_level_labels(
    annotations: list[RawAnnotation],
    source_mapping: dict[str, dict[str, Any]],
    class_defs: dict[str, dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    normalized_map = {normalize_label(k): v for k, v in source_mapping.items()}
    raw_labels: list[str] = []
    mapped_labels: list[str] = []
    unmapped_raw: list[str] = []
    severity_raw: list[str] = []
    severity_hints: list[str] = []
    hard_neg_subtypes: list[str] = []
    area_by_target: dict[str, float] = defaultdict(float)
    serialized_annotations: list[dict[str, Any]] = []

    for ann in annotations:
        raw_labels.append(ann.raw_label)
        norm = normalize_label(ann.raw_label)
        entry = normalized_map.get(norm)
        mapped_cat: str | None = None
        if entry is None:
            if ann.raw_label not in unmapped_raw:
                unmapped_raw.append(ann.raw_label)
        else:
            cat = entry.get("category")
            if cat and cat != "EXCLUDE":
                mapped_cat = cat
                mapped_labels.append(cat)
                if cat in REPORT_CATEGORIES:
                    area_by_target[cat] += ann.area if ann.area is not None else 1.0
                subtype = entry.get("hard_negative_subtype")
                if subtype:
                    hard_neg_subtypes.append(str(subtype))
            hint = entry.get("source_severity_hint")
            if hint:
                severity_raw.append(ann.raw_label)
                if hint in _SEVERITY_RANK:
                    severity_hints.append(hint)

        serialized_annotations.append(
            {
                "raw_label": ann.raw_label,
                "mapped_category": mapped_cat,
                "bbox_xywh": list(ann.bbox_xywh) if ann.bbox_xywh is not None else None,
                "area": round(ann.area, 4) if ann.area is not None else None,
                "normalized_bbox": ann.normalized_bbox,
            }
        )

    distinct_mapped = sorted(set(mapped_labels))
    distinct_targets = sorted(c for c in distinct_mapped if c in REPORT_CATEGORIES)
    has_conflict = False
    conflict_categories: list[str] = []
    category: str | None = None
    label_status = "unlabeled_or_unmapped"

    if not annotations:
        if config.include_background_as_other:
            category = "OTHER"
            label_status = "background_as_other"
        else:
            label_status = "background_empty"
    elif not distinct_mapped:
        label_status = "unmapped_only"
    elif len(distinct_targets) == 0:
        category = "OTHER"
        label_status = "single_class"
    elif len(distinct_targets) == 1:
        category = distinct_targets[0]
        label_status = "target_over_other" if "OTHER" in distinct_mapped else "single_class"
    else:
        has_conflict = True
        conflict_categories = distinct_targets
        if config.multi_target_policy == "largest_area":
            category = max(distinct_targets, key=lambda c: (area_by_target[c], c))
            label_status = "multi_target_resolved_area"
        else:
            category = None
            label_status = "multi_target_conflict"

    best_hint: str | None = None
    if severity_hints:
        best_hint = max(severity_hints, key=lambda lvl: _SEVERITY_RANK[lvl])

    is_report_cat: bool | None = None
    if category is not None:
        is_report_cat = bool(class_defs[category]["is_report_category"])

    hard_neg_subtype = sorted(set(hard_neg_subtypes))[0] if (category == "OTHER" and hard_neg_subtypes) else None

    if category == "OTHER":
        sev_status = "not_applicable"
    elif best_hint is not None:
        sev_status = "source_hint_unverified"
    else:
        sev_status = "unlabeled"

    return {
        "annotations": serialized_annotations,
        "raw_labels": raw_labels,
        "mapped_labels": distinct_mapped,
        "unmapped_raw_labels": sorted(unmapped_raw),
        "category": category,
        "is_report_category": is_report_cat,
        "hard_negative_subtype": hard_neg_subtype,
        "label_status": label_status,
        "has_target_conflict": has_conflict,
        "conflict_categories": conflict_categories,
        "source_severity_raw": sorted(set(severity_raw)),
        "source_severity_hint": best_hint,
        "severity_label": None,
        "severity_verification_status": sev_status,
    }


def parse_source(
    spec: SourceSpec,
    raw_root: Path,
    class_mapping: dict[str, Any],
    config: PipelineConfig,
) -> list[ImageRecord]:
    """Parse all available annotations for a single enabled source directory."""
    if not spec.enabled:
        return []
    source_dir = raw_root / spec.source_id
    if not source_dir.exists() or not source_dir.is_dir():
        return []

    by_rel, by_name = _index_source_images(source_dir)
    if not by_rel:
        return []

    source_mapping = class_mapping.get("source_mappings", {}).get(spec.source_id, {})
    fmt = spec.annotation_format.lower()
    ann_map: dict[Path, list[RawAnnotation]] = {}
    seen_images: set[Path] = set()

    if fmt in ("auto", "coco"):
        c_map, c_seen = _parse_coco(source_dir, by_name)
        if c_seen:
            ann_map, seen_images = c_map, c_seen
    if (not seen_images and fmt == "auto") or fmt == "pascal_voc":
        v_map, v_seen = _parse_pascal_voc(source_dir, by_name)
        if v_seen:
            ann_map, seen_images = v_map, v_seen
    if (not seen_images and fmt == "auto") or fmt == "yolo":
        y_map, y_seen = _parse_yolo(source_dir, by_rel)
        if y_seen:
            ann_map, seen_images = y_map, y_seen
    if (not seen_images and fmt == "auto") or fmt == "csv":
        s_map, s_seen = _parse_csv(source_dir, by_name)
        if s_seen:
            ann_map, seen_images = s_map, s_seen
    if (not seen_images and fmt == "auto") or fmt == "folder":
        f_map, f_seen = _parse_folder(by_rel, source_mapping)
        if f_seen:
            ann_map, seen_images = f_map, f_seen

    class_defs = class_mapping["classes"]
    records: list[ImageRecord] = []

    for rel, img_path in sorted(by_rel.items()):
        rel_from_raw = f"{spec.source_id}/{rel}"
        inferred_split = _infer_source_split(Path(rel).parts)
        anns = ann_map.get(img_path, [])

        if (
            spec.skip_unlabeled_test_splits
            and inferred_split == "test"
            and img_path not in seen_images
            and not anns
        ):
            continue

        extracted = _extract_image_level_labels(anns, source_mapping, class_defs, config)
        explicit_incident = next((a.incident_id for a in anns if a.incident_id), None)
        source_split = next((a.source_split for a in anns if a.source_split), inferred_split)

        in_aug_folder = _matches_excluded_path(rel, spec.exclude_path_patterns)
        record = ImageRecord(
            record_id=make_record_id(spec.source_id, rel_from_raw),
            source_id=spec.source_id,
            relative_path=rel_from_raw,
            filename=img_path.name,
            source_split=source_split,
            explicit_incident_id=explicit_incident,
            augmentation_provenance="source_augmented_folder" if in_aug_folder else "verified_original",
            is_augmented_variant=in_aug_folder,
            **extracted,
        )
        if in_aug_folder and config.exclude_uncertain_augmentations:
            record.split = "excluded"
            record.exclusion_reason = "source_augmented_folder"
        elif record.category is None:
            record.split = "excluded"
            record.exclusion_reason = f"label_excluded:{record.label_status}"
        records.append(record)

    return records


def parse_all_sources(
    sources: dict[str, SourceSpec],
    raw_root: Path,
    class_mapping: dict[str, Any],
    config: PipelineConfig,
) -> list[ImageRecord]:
    """Parse all enabled configured sources present under ``raw_root``."""
    all_records: list[ImageRecord] = []
    for source_id in sorted(sources.keys()):
        all_records.extend(parse_source(sources[source_id], raw_root, class_mapping, config))
    all_records.sort(key=lambda r: r.record_id)
    return all_records

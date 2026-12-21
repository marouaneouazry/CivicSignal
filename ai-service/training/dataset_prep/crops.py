"""Optional training-only bounding-box crop exporter.

Strictly enforces anti-leakage rules:
- Crops are generated ONLY from ``split == "train"`` records.
- ``val``, ``test``, ``quarantined``, ``pool_unused``, and ``excluded`` records
  are NEVER cropped.
- Runs ``verify_no_leakage`` before exporting any crop.
- Preserves parent linkage (``parent_record_id``, ``incident_group_id``,
  ``bbox_xywh``, ``padding_ratio``) in deterministic JSONL/CSV manifests.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .contact_sheets import bbox_to_pixel_xyxy
from .image_backend import PILLOW_AVAILABLE
from .models import ImageRecord, REPORT_CATEGORIES
from .splitting import verify_no_leakage

try:
    from PIL import Image, ImageOps
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]

CROP_CSV_FIELDS: tuple[str, ...] = (
    "crop_id",
    "parent_record_id",
    "incident_group_id",
    "source_id",
    "split",
    "category",
    "raw_label",
    "parent_relative_path",
    "crop_relative_path",
    "bbox_x1",
    "bbox_y1",
    "bbox_x2",
    "bbox_y2",
    "crop_width",
    "crop_height",
    "padding_ratio",
    "image_written",
)


def _pad_xyxy(
    xyxy: tuple[int, int, int, int],
    width: int,
    height: int,
    padding_ratio: float,
) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = xyxy
    bw = max(1, x2 - x1)
    bh = max(1, y2 - y1)
    px = int(round(bw * padding_ratio))
    py = int(round(bh * padding_ratio))
    return (
        max(0, x1 - px),
        max(0, y1 - py),
        min(width, x2 + px),
        min(height, y2 + py),
    )


def export_training_crops(
    records: list[ImageRecord],
    raw_root: Path,
    output_dir: Path,
    *,
    padding_ratio: float = 0.15,
    min_crop_px: int = 32,
    max_crops_per_image: int = 3,
    write_images: bool = True,
) -> dict[str, Any]:
    """Export training-only object crops and deterministic crop manifests."""
    verify_no_leakage(records)

    output_dir.mkdir(parents=True, exist_ok=True)
    crops_dir = output_dir / "images"
    can_write = bool(write_images and PILLOW_AVAILABLE and Image is not None)
    if can_write:
        crops_dir.mkdir(parents=True, exist_ok=True)

    crop_rows: list[dict[str, Any]] = []
    skipped_non_train = 0
    skipped_small = 0

    for rec in sorted(records, key=lambda r: r.record_id):
        if rec.split != "train":
            skipped_non_train += 1
            continue
        if rec.annotation_qa_status in ("quarantined_pending_review", "human_rejected"):
            continue
        if rec.category not in REPORT_CATEGORIES:
            continue

        width = int(rec.validation.get("width") or 0)
        height = int(rec.validation.get("height") or 0)
        if width <= 0 or height <= 0:
            continue

        # Select boxes matching the record's target category, largest first.
        matching: list[tuple[int, dict[str, Any], tuple[int, int, int, int]]] = []
        for ann in rec.annotations:
            if ann.get("mapped_category") != rec.category:
                continue
            xyxy = bbox_to_pixel_xyxy(ann, width, height)
            if xyxy is None:
                continue
            padded = _pad_xyxy(xyxy, width, height, padding_ratio)
            cw = padded[2] - padded[0]
            ch = padded[3] - padded[1]
            if cw < min_crop_px or ch < min_crop_px:
                skipped_small += 1
                continue
            matching.append((cw * ch, ann, padded))

        if not matching:
            continue
        matching.sort(key=lambda item: -item[0])
        chosen = matching[: max(1, max_crops_per_image)]

        pil_rgb = None
        if can_write:
            img_path = raw_root / rec.relative_path
            if img_path.is_file():
                with Image.open(img_path) as raw_im:
                    raw_im.load()
                    pil_rgb = ImageOps.exif_transpose(raw_im).convert("RGB")

        for idx, (_, ann, (x1, y1, x2, y2)) in enumerate(chosen):
            crop_id = f"{rec.record_id}_crop_{idx:02d}"
            rel_crop = f"images/{rec.category}/{crop_id}.jpg"
            written = False
            if pil_rgb is not None:
                dest = output_dir / rel_crop
                dest.parent.mkdir(parents=True, exist_ok=True)
                pil_rgb.crop((x1, y1, x2, y2)).save(dest, format="JPEG", quality=92)
                written = True

            crop_rows.append(
                {
                    "crop_id": crop_id,
                    "parent_record_id": rec.record_id,
                    "incident_group_id": rec.incident_group_id or "",
                    "source_id": rec.source_id,
                    "split": "train",
                    "category": rec.category,
                    "raw_label": str(ann.get("raw_label", "")),
                    "parent_relative_path": rec.relative_path,
                    "crop_relative_path": rel_crop,
                    "bbox_x1": x1,
                    "bbox_y1": y1,
                    "bbox_x2": x2,
                    "bbox_y2": y2,
                    "crop_width": x2 - x1,
                    "crop_height": y2 - y1,
                    "padding_ratio": padding_ratio,
                    "image_written": written,
                }
            )

    jsonl_path = output_dir / "train_crops_manifest.jsonl"
    csv_path = output_dir / "train_crops_manifest.csv"

    with jsonl_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in crop_rows:
            handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False))
            handle.write("\n")

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CROP_CSV_FIELDS)
        writer.writeheader()
        for row in crop_rows:
            writer.writerow(row)

    return {
        "crop_count": len(crop_rows),
        "images_written": sum(1 for r in crop_rows if r["image_written"]),
        "skipped_non_train_records": skipped_non_train,
        "skipped_small_boxes": skipped_small,
        "jsonl_path": str(jsonl_path),
        "csv_path": str(csv_path),
    }

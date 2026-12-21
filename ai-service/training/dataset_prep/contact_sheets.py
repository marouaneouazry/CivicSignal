"""Visual contact sheets showing images, bounding boxes and object crops by source and category.

Generates high-resolution PNG contact sheets (via Pillow in Colab/full installs)
plus a self-contained HTML + JSON index for fast visual auditing of annotation quality.
"""

from __future__ import annotations

import html
import json
import math
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

from .image_backend import PILLOW_AVAILABLE
from .models import ImageRecord

try:
    from PIL import Image, ImageDraw, ImageOps
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]


CATEGORY_COLORS: dict[str, tuple[int, int, int]] = {
    "POTHOLE": (220, 38, 38),
    "WASTE": (217, 119, 6),
    "STREETLIGHT": (37, 99, 235),
    "OTHER": (107, 114, 128),
}


def bbox_to_pixel_xyxy(
    ann: dict[str, Any],
    width: int,
    height: int,
) -> tuple[int, int, int, int] | None:
    """Convert a stored annotation bbox (COCO/VOC pixel xywh or YOLO normalized xc,yc,w,h) to pixel xyxy."""
    bbox = ann.get("bbox_xywh")
    if not bbox or len(bbox) != 4 or width <= 0 or height <= 0:
        return None
    if ann.get("normalized_bbox"):
        xc, yc, w, h = (float(v) for v in bbox)
        x1 = int(round((xc - w / 2.0) * width))
        y1 = int(round((yc - h / 2.0) * height))
        x2 = int(round((xc + w / 2.0) * width))
        y2 = int(round((yc + h / 2.0) * height))
    else:
        x, y, w, h = (float(v) for v in bbox)
        x1 = int(round(x))
        y1 = int(round(y))
        x2 = int(round(x + w))
        y2 = int(round(y + h))
    x1 = max(0, min(width - 1, x1))
    y1 = max(0, min(height - 1, y1))
    x2 = max(x1 + 1, min(width, x2))
    y2 = max(y1 + 1, min(height, y2))
    return (x1, y1, x2, y2)


def _select_primary_box(annotations: list[dict[str, Any]], width: int, height: int) -> tuple[dict[str, Any], tuple[int, int, int, int]] | None:
    candidates: list[tuple[int, dict[str, Any], tuple[int, int, int, int]]] = []
    for ann in annotations:
        xyxy = bbox_to_pixel_xyxy(ann, width, height)
        if xyxy is None:
            continue
        area = (xyxy[2] - xyxy[0]) * (xyxy[3] - xyxy[1])
        candidates.append((area, ann, xyxy))
    if not candidates:
        return None
    candidates.sort(key=lambda item: -item[0])
    _, best_ann, best_xyxy = candidates[0]
    return best_ann, best_xyxy


def _fit_panel(img: Any, box_w: int, box_h: int) -> Any:
    canvas = Image.new("RGB", (box_w, box_h), (245, 245, 245))
    copy = img.copy()
    copy.thumbnail((box_w, box_h), Image.Resampling.BILINEAR)
    ox = (box_w - copy.width) // 2
    oy = (box_h - copy.height) // 2
    canvas.paste(copy, (ox, oy))
    return canvas


def _render_sheet_png(
    group_records: list[ImageRecord],
    raw_root: Path,
    out_path: Path,
    *,
    title: str,
    cols: int = 2,
    panel_size: int = 260,
) -> dict[str, Any]:
    """Render one PNG contact sheet showing [Image+BBoxes | Primary Crop] tiles."""
    header_h = 44
    caption_h = 56
    pad = 12
    tile_w = panel_size * 2 + pad
    tile_h = panel_size + caption_h
    rows = max(1, math.ceil(len(group_records) / cols))

    sheet_w = cols * tile_w + (cols + 1) * pad
    sheet_h = header_h + rows * tile_h + (rows + 1) * pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)
    draw.rectangle([(0, 0), (sheet_w, header_h)], fill=(24, 34, 48))
    draw.text((pad, 14), title, fill=(255, 255, 255))

    rendered_items: list[dict[str, Any]] = []
    for idx, rec in enumerate(group_records):
        r_idx = idx // cols
        c_idx = idx % cols
        tx = pad + c_idx * (tile_w + pad)
        ty = header_h + pad + r_idx * (tile_h + pad)

        draw.rectangle(
            [(tx - 2, ty - 2), (tx + tile_w + 2, ty + tile_h + 2)],
            outline=(200, 205, 212),
            width=1,
        )
        img_path = raw_root / rec.relative_path
        bbox_count = 0
        if img_path.is_file():
            try:
                with Image.open(img_path) as raw_im:
                    raw_im.load()
                    rgb = ImageOps.exif_transpose(raw_im).convert("RGB")
                    w, h = rgb.size
                    annotated = rgb.copy()
                    ann_draw = ImageDraw.Draw(annotated)
                    line_w = max(2, min(w, h) // 160)
                    for ann in rec.annotations:
                        xyxy = bbox_to_pixel_xyxy(ann, w, h)
                        if xyxy is None:
                            continue
                        bbox_count += 1
                        cat = ann.get("mapped_category") or rec.category or "OTHER"
                        color = CATEGORY_COLORS.get(cat, (220, 38, 38))
                        ann_draw.rectangle(xyxy, outline=color, width=line_w)
                        ann_draw.text((xyxy[0] + 3, max(0, xyxy[1] - 12)), str(ann.get("raw_label", "")), fill=color)

                    left_panel = _fit_panel(annotated, panel_size, panel_size)
                    sheet.paste(left_panel, (tx, ty))

                    primary = _select_primary_box(rec.annotations, w, h)
                    if primary is not None:
                        _, (x1, y1, x2, y2) = primary
                        crop = rgb.crop((x1, y1, x2, y2))
                        right_panel = _fit_panel(crop, panel_size, panel_size)
                    else:
                        right_panel = Image.new("RGB", (panel_size, panel_size), (238, 240, 244))
                        rp_draw = ImageDraw.Draw(right_panel)
                        rp_draw.text((16, panel_size // 2 - 8), "Image-level (no bbox)", fill=(90, 96, 106))
                    sheet.paste(right_panel, (tx + panel_size + pad, ty))
            except Exception:  # noqa: BLE001
                err_panel = Image.new("RGB", (tile_w, panel_size), (254, 226, 226))
                ImageDraw.Draw(err_panel).text((12, 12), "Decode error", fill=(153, 27, 27))
                sheet.paste(err_panel, (tx, ty))
        else:
            miss_panel = Image.new("RGB", (tile_w, panel_size), (254, 243, 199))
            ImageDraw.Draw(miss_panel).text((12, 12), "File missing", fill=(146, 64, 14))
            sheet.paste(miss_panel, (tx, ty))

        labels_str = ", ".join(rec.raw_labels[:4])
        if len(rec.raw_labels) > 4:
            labels_str += f" (+{len(rec.raw_labels) - 4})"
        w_val = rec.validation.get("width", "?")
        h_val = rec.validation.get("height", "?")
        line1 = f"{rec.record_id} | {rec.category or 'UNMAPPED'} | {rec.split} | {w_val}x{h_val} | boxes={bbox_count}"
        line2 = f"QA={rec.annotation_qa_status} | raw=[{labels_str[:58]}]"
        line3 = rec.filename[:74]
        draw.text((tx + 4, ty + panel_size + 4), line1, fill=(20, 20, 20))
        draw.text((tx + 4, ty + panel_size + 20), line2, fill=(75, 85, 99))
        draw.text((tx + 4, ty + panel_size + 36), line3, fill=(107, 114, 128))

        rendered_items.append(
            {
                "record_id": rec.record_id,
                "relative_path": rec.relative_path,
                "category": rec.category,
                "split": rec.split,
                "annotation_qa_status": rec.annotation_qa_status,
                "raw_labels": rec.raw_labels,
                "bbox_count": bbox_count,
            }
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, format="PNG")
    return {"sheet_file": out_path.name, "title": title, "record_count": len(rendered_items), "items": rendered_items}


def generate_contact_sheets(
    records: list[ImageRecord],
    raw_root: Path,
    output_dir: Path,
    *,
    max_per_group: int = 24,
    per_page: int = 8,
    seed: int = 42,
    include_splits: tuple[str, ...] = ("train", "val", "test", "quarantined"),
    render_images: bool = True,
) -> dict[str, Any]:
    """Generate contact sheets grouped by ``(source_id, category, bucket)``."""
    rng = random.Random(seed)
    grouped: dict[tuple[str, str, str], list[ImageRecord]] = defaultdict(list)

    for rec in sorted(records, key=lambda r: r.record_id):
        if rec.split not in include_splits:
            continue
        cat = rec.category or "UNMAPPED"
        bucket = "quarantined" if rec.split == "quarantined" else "active"
        grouped[(rec.source_id, cat, bucket)].append(rec)

    output_dir.mkdir(parents=True, exist_ok=True)
    sheets_meta: list[dict[str, Any]] = []
    can_render_png = bool(render_images and PILLOW_AVAILABLE and Image is not None)

    for key in sorted(grouped.keys()):
        source_id, cat, bucket = key
        pool = list(grouped[key])
        rng.shuffle(pool)
        chosen = pool[: max(1, max_per_group)]
        pages = math.ceil(len(chosen) / max(1, per_page))
        for page_idx in range(pages):
            chunk = chosen[page_idx * per_page : (page_idx + 1) * per_page]
            title = f"{source_id} | {cat} ({bucket}) — page {page_idx + 1}/{pages} (n={len(chunk)} of {len(pool)})"
            slug = f"{source_id}__{cat}__{bucket}__page_{page_idx + 1:02d}"
            if can_render_png:
                meta = _render_sheet_png(chunk, raw_root, output_dir / f"{slug}.png", title=title)
            else:
                meta = {
                    "sheet_file": None,
                    "title": title,
                    "record_count": len(chunk),
                    "items": [
                        {
                            "record_id": r.record_id,
                            "relative_path": r.relative_path,
                            "category": r.category,
                            "split": r.split,
                            "annotation_qa_status": r.annotation_qa_status,
                            "raw_labels": r.raw_labels,
                            "bbox_count": sum(1 for a in r.annotations if a.get("bbox_xywh") is not None),
                        }
                        for r in chunk
                    ],
                }
            meta["source_id"] = source_id
            meta["category"] = cat
            meta["bucket"] = bucket
            sheets_meta.append(meta)

    index_payload = {
        "pillow_rendered": can_render_png,
        "group_count": len(grouped),
        "sheet_count": len(sheets_meta),
        "sheets": sheets_meta,
    }
    index_json = output_dir / "contact_sheets_index.json"
    with index_json.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(index_payload, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    html_lines = [
        "<!doctype html>",
        "<html lang='en'><head><meta charset='utf-8'>",
        "<title>CivicSignal Contact Sheets</title>",
        "<style>body{font-family:system-ui,sans-serif;margin:24px;background:#f8fafc;color:#0f172a}"
        "section{background:#fff;border:1px solid #cbd5e1;border-radius:8px;padding:16px;margin-bottom:20px}"
        "img{max-width:100%;height:auto;border:1px solid #e2e8f0}table{border-collapse:collapse;width:100%;font-size:13px}"
        "th,td{border:1px solid #e2e8f0;padding:4px 8px;text-align:left}</style></head><body>",
        f"<h1>CivicSignal Annotation QA Contact Sheets ({len(sheets_meta)} sheets)</h1>",
        f"<p>PNG rendering: <code>{'enabled (Pillow)' if can_render_png else 'index-only (Pillow unavailable)'}</code></p>",
    ]
    for sheet in sheets_meta:
        html_lines.append("<section>")
        html_lines.append(f"<h2>{html.escape(sheet['title'])}</h2>")
        if sheet.get("sheet_file"):
            html_lines.append(f"<img src='{html.escape(sheet['sheet_file'])}' alt='{html.escape(sheet['title'])}'>")
        html_lines.append("<table><thead><tr><th>Record ID</th><th>Path</th><th>Split</th><th>QA Status</th><th>Raw Labels</th><th>Boxes</th></tr></thead><tbody>")
        for item in sheet["items"]:
            html_lines.append(
                "<tr>"
                f"<td><code>{html.escape(item['record_id'])}</code></td>"
                f"<td>{html.escape(item['relative_path'])}</td>"
                f"<td>{html.escape(item['split'])}</td>"
                f"<td>{html.escape(item['annotation_qa_status'])}</td>"
                f"<td>{html.escape(', '.join(item['raw_labels']))}</td>"
                f"<td>{item['bbox_count']}</td>"
                "</tr>"
            )
        html_lines.append("</tbody></table></section>")
    html_lines.append("</body></html>\n")
    index_html = output_dir / "index.html"
    index_html.write_text("\n".join(html_lines), encoding="utf-8")

    return {
        "index_json": str(index_json),
        "index_html": str(index_html),
        "sheet_count": len(sheets_meta),
        "pillow_rendered": can_render_png,
    }

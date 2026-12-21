"""Image decoding, format detection, quality stats and perceptual hashing.

Uses Pillow (with EXIF orientation handling) in Colab and normal environments.
When Pillow is unavailable and ``require_pillow=False``, a strict pure-Python
decoder supports uncompressed/filtered 8-bit non-interlaced PNG images for
lightweight offline unit tests. Non-PNG images are never silently accepted
without Pillow.
"""

from __future__ import annotations

import math
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageOps

    PILLOW_AVAILABLE = True
    Image.MAX_IMAGE_PIXELS = 150_000_000
except ImportError:  # pragma: no cover - exercised when Pillow is absent
    Image = None  # type: ignore[assignment]
    ImageOps = None  # type: ignore[assignment]
    PILLOW_AVAILABLE = False

try:
    import numpy as np

    NUMPY_AVAILABLE = True
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]
    NUMPY_AVAILABLE = False


EXTENSION_TO_FORMAT: dict[str, str] = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".jpe": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".bmp": "BMP",
    ".gif": "GIF",
    ".tif": "TIFF",
    ".tiff": "TIFF",
}

IMAGE_EXTENSIONS: frozenset[str] = frozenset(EXTENSION_TO_FORMAT.keys())


@dataclass(frozen=True)
class DecodedImageStats:
    """Extracted metadata, visual quality metrics, and multi-signal perceptual signatures."""

    width: int
    height: int
    mode: str
    detected_format: str | None
    mean_brightness: float
    std_contrast: float
    sharpness_score: float
    dhash: str
    vhash: str
    ahash: str
    thumb_hex: str
    decoder: str


def detect_magic_format(path: Path) -> str | None:
    """Identify image format from file header magic bytes."""
    with path.open("rb") as handle:
        header = handle.read(16)
    if len(header) >= 3 and header[:3] == b"\xff\xd8\xff":
        return "JPEG"
    if len(header) >= 8 and header[:8] == b"\x89PNG\r\n\x1a\n":
        return "PNG"
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "WEBP"
    if len(header) >= 6 and header[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF"
    if len(header) >= 2 and header[:2] == b"BM":
        return "BMP"
    if len(header) >= 4 and header[:4] in (b"II*\x00", b"MM\x00*"):
        return "TIFF"
    return None


def _compute_stats_from_gray_numpy(gray: Any) -> tuple[float, float, float]:
    arr = np.asarray(gray, dtype=np.float32)
    if arr.size == 0:
        return 0.0, 0.0, 0.0
    mean_val = float(arr.mean())
    std_val = float(arr.std())
    h, w = arr.shape
    if h < 3 or w < 3:
        return mean_val, std_val, 0.0
    # 4-neighbor Laplacian variance as a fast focus/blur proxy.
    lap = (
        arr[:-2, 1:-1]
        + arr[2:, 1:-1]
        + arr[1:-1, :-2]
        + arr[1:-1, 2:]
        - 4.0 * arr[1:-1, 1:-1]
    )
    return mean_val, std_val, float(lap.var())


def _compute_stats_from_gray_rows(rows: list[list[int]]) -> tuple[float, float, float]:
    if NUMPY_AVAILABLE:
        return _compute_stats_from_gray_numpy(rows)
    h = len(rows)
    w = len(rows[0]) if h else 0
    total = h * w
    if total == 0:
        return 0.0, 0.0, 0.0
    s1 = 0.0
    s2 = 0.0
    for row in rows:
        for v in row:
            s1 += v
            s2 += v * v
    mean_val = s1 / total
    var_val = max(0.0, (s2 / total) - mean_val * mean_val)
    if h < 3 or w < 3:
        return mean_val, math.sqrt(var_val), 0.0
    lap_vals: list[float] = []
    for y in range(1, h - 1):
        prev_r = rows[y - 1]
        curr_r = rows[y]
        next_r = rows[y + 1]
        for x in range(1, w - 1):
            lap_vals.append(
                float(prev_r[x] + next_r[x] + curr_r[x - 1] + curr_r[x + 1] - 4 * curr_r[x])
            )
    lap_mean = sum(lap_vals) / len(lap_vals)
    lap_var = sum((v - lap_mean) ** 2 for v in lap_vals) / len(lap_vals)
    return mean_val, math.sqrt(var_val), lap_var


def _dhash_from_9x8(grid: list[list[int]]) -> str:
    bits = 0
    for y in range(8):
        row = grid[y]
        for x in range(8):
            bits = (bits << 1) | (1 if row[x] > row[x + 1] else 0)
    return f"{bits:016x}"


def _vhash_from_8x9(grid: list[list[int]]) -> str:
    """64-bit vertical difference hash (compares top-to-bottom neighbors)."""
    bits = 0
    for y in range(8):
        row_top = grid[y]
        row_bot = grid[y + 1]
        for x in range(8):
            bits = (bits << 1) | (1 if row_top[x] > row_bot[x] else 0)
    return f"{bits:016x}"


def _ahash_and_thumb_from_8x8(grid: list[list[int]]) -> tuple[str, str]:
    """Return 64-bit average hash and 128-hex-char 8x8 grayscale thumbnail."""
    flat = [max(0, min(255, int(v))) for row in grid for v in row]
    mean_val = sum(flat) / len(flat) if flat else 0.0
    bits = 0
    for v in flat:
        bits = (bits << 1) | (1 if v >= mean_val else 0)
    return f"{bits:016x}", bytes(flat).hex()


def _resize_nearest_rows(rows: list[list[int]], new_w: int, new_h: int) -> list[list[int]]:
    src_h = len(rows)
    src_w = len(rows[0]) if src_h else 0
    out: list[list[int]] = []
    for y in range(new_h):
        sy = min(src_h - 1, int((y + 0.5) * src_h / new_h))
        src_row = rows[sy]
        out.append([src_row[min(src_w - 1, int((x + 0.5) * src_w / new_w))] for x in range(new_w)])
    return out


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_stdlib(path: Path) -> tuple[int, int, str, list[list[int]]]:
    """Decode an 8-bit non-interlaced PNG into grayscale rows using stdlib only."""
    data = path.read_bytes()
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    pos = 8
    width = height = bit_depth = color_type = interlace = -1
    idat = bytearray()
    seen_iend = False
    while pos + 8 <= len(data):
        length, chunk_type = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        if pos + length + 4 > len(data):
            raise ValueError("Truncated PNG chunk")
        chunk_data = data[pos : pos + length]
        expected_crc = struct.unpack(">I", data[pos + length : pos + length + 4])[0]
        actual_crc = zlib.crc32(chunk_type + chunk_data) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            raise ValueError(f"Corrupt PNG CRC in chunk {chunk_type!r}")
        pos += length + 4
        if chunk_type == b"IHDR":
            if length != 13:
                raise ValueError("Invalid IHDR chunk length")
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                ">IIBBBBB", chunk_data
            )
            if comp != 0 or filt != 0:
                raise ValueError("Unsupported PNG compression/filter method")
        elif chunk_type == b"IDAT":
            idat.extend(chunk_data)
        elif chunk_type == b"IEND":
            seen_iend = True
            break

    if width <= 0 or height <= 0 or not seen_iend:
        raise ValueError("Incomplete PNG image (missing IHDR or IEND)")
    if bit_depth != 8 or interlace != 0:
        raise RuntimeError(
            "Pillow is required to decode PNG images with bit depth != 8 or interlacing"
        )
    if width * height > 150_000_000:
        raise ValueError("PNG exceeds maximum allowed pixel count")

    channels_map = {0: (1, "L"), 2: (3, "RGB"), 4: (2, "LA"), 6: (4, "RGBA")}
    if color_type not in channels_map:
        raise RuntimeError(f"Pillow is required to decode PNG color_type={color_type}")
    bpp, mode = channels_map[color_type]

    raw = zlib.decompress(bytes(idat))
    stride = width * bpp
    expected_len = height * (1 + stride)
    if len(raw) != expected_len:
        raise ValueError("Decompressed PNG payload size mismatch")

    prev = bytearray(stride)
    gray_rows: list[list[int]] = []
    idx = 0
    for _ in range(height):
        ftype = raw[idx]
        idx += 1
        scan = bytearray(raw[idx : idx + stride])
        idx += stride
        if ftype == 0:
            pass
        elif ftype == 1:
            for i in range(bpp, stride):
                scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                a = scan[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = scan[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + _paeth(a, b, c)) & 0xFF
        else:
            raise ValueError(f"Unsupported PNG filter type {ftype}")
        prev = scan

        if bpp == 1:
            gray_rows.append(list(scan))
        elif bpp == 2:
            gray_rows.append([scan[i] for i in range(0, stride, 2)])
        else:
            row: list[int] = []
            for i in range(0, stride, bpp):
                r, g, b = scan[i], scan[i + 1], scan[i + 2]
                row.append(int(0.299 * r + 0.587 * g + 0.114 * b + 0.5))
            gray_rows.append(row)

    return width, height, mode, gray_rows


def decode_image_stats(path: Path, *, require_pillow: bool = True) -> DecodedImageStats:
    """Decode an image and return geometry, quality metrics, and 64-bit dHash."""
    magic_fmt = detect_magic_format(path)
    if PILLOW_AVAILABLE and Image is not None and ImageOps is not None:
        with Image.open(path) as img:
            detected_fmt = img.format.upper() if img.format else magic_fmt
            img.load()
            transposed = ImageOps.exif_transpose(img)
            width, height = transposed.size
            mode = transposed.mode
            gray_img = transposed.convert("L")
            # Downsample very large images for fast stats/sharpness computation.
            max_side = max(width, height)
            if max_side > 512:
                scale = 512.0 / max_side
                stats_img = gray_img.resize(
                    (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
                    Image.Resampling.BILINEAR,
                )
            else:
                stats_img = gray_img

            if NUMPY_AVAILABLE:
                mean_b, std_c, sharp = _compute_stats_from_gray_numpy(stats_img)
            else:
                sw, sh = stats_img.size
                pixels = list(stats_img.getdata())
                rows = [pixels[y * sw : (y + 1) * sw] for y in range(sh)]
                mean_b, std_c, sharp = _compute_stats_from_gray_rows(rows)

            small_h = gray_img.resize((9, 8), Image.Resampling.BILINEAR)
            small_h_px = list(small_h.getdata())
            grid_9x8 = [small_h_px[y * 9 : (y + 1) * 9] for y in range(8)]
            dhash_hex = _dhash_from_9x8(grid_9x8)

            small_v = gray_img.resize((8, 9), Image.Resampling.BILINEAR)
            small_v_px = list(small_v.getdata())
            grid_8x9 = [small_v_px[y * 8 : (y + 1) * 8] for y in range(9)]
            vhash_hex = _vhash_from_8x9(grid_8x9)

            small_8 = gray_img.resize((8, 8), Image.Resampling.BILINEAR)
            small_8_px = list(small_8.getdata())
            grid_8x8 = [small_8_px[y * 8 : (y + 1) * 8] for y in range(8)]
            ahash_hex, thumb_hex = _ahash_and_thumb_from_8x8(grid_8x8)

        return DecodedImageStats(
            width=width,
            height=height,
            mode=mode,
            detected_format=detected_fmt,
            mean_brightness=round(mean_b, 4),
            std_contrast=round(std_c, 4),
            sharpness_score=round(sharp, 4),
            dhash=dhash_hex,
            vhash=vhash_hex,
            ahash=ahash_hex,
            thumb_hex=thumb_hex,
            decoder="pillow",
        )

    if require_pillow:
        raise RuntimeError(
            "Pillow is required to decode and validate dataset images. "
            "Install ai-service/training/requirements-dataset.txt."
        )
    if magic_fmt != "PNG":
        raise RuntimeError(
            f"Pillow is required to decode {magic_fmt or 'unknown'} images "
            "(stdlib fallback only supports 8-bit non-interlaced PNG)."
        )

    width, height, mode, gray_rows = _decode_png_stdlib(path)
    mean_b, std_c, sharp = _compute_stats_from_gray_rows(gray_rows)
    grid_9x8 = _resize_nearest_rows(gray_rows, 9, 8)
    grid_8x9 = _resize_nearest_rows(gray_rows, 8, 9)
    grid_8x8 = _resize_nearest_rows(gray_rows, 8, 8)
    ahash_hex, thumb_hex = _ahash_and_thumb_from_8x8(grid_8x8)
    return DecodedImageStats(
        width=width,
        height=height,
        mode=mode,
        detected_format="PNG",
        mean_brightness=round(mean_b, 4),
        std_contrast=round(std_c, 4),
        sharpness_score=round(sharp, 4),
        dhash=_dhash_from_9x8(grid_9x8),
        vhash=_vhash_from_8x9(grid_8x9),
        ahash=ahash_hex,
        thumb_hex=thumb_hex,
        decoder="stdlib_png_fallback",
    )

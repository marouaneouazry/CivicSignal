"""Manifest-based dataset loading, split/integrity validation, class weights, and Colab scratch staging.

Consumes existing v2.1_clean split manifests read-only and NEVER regenerates,
reshuffles, oversamples, or mutates validation/test splits.
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import CANONICAL_CLASS_ORDER, CLASS_TO_IDX

SPLIT_NAMES: tuple[str, ...] = ("train", "val", "test")


class SplitIntegrityError(ValueError):
    """Raised when manifests have missing files, invalid classes, or cross-split leakage."""


@dataclass(frozen=True)
class ManifestSample:
    """One image entry loaded from an existing split manifest."""

    record_id: str
    source_id: str
    relative_path: str
    split: str
    category: str
    label_idx: int
    incident_group_id: str | None = None
    sha256: str | None = None


@dataclass(frozen=True)
class SplitBundle:
    """Validated read-only train, validation, and test samples plus manifest checksums."""

    train: tuple[ManifestSample, ...]
    val: tuple[ManifestSample, ...]
    test: tuple[ManifestSample, ...]
    manifest_checksums: dict[str, str]
    summary: dict[str, Any]

    def all_samples(self) -> tuple[ManifestSample, ...]:
        return self.train + self.val + self.test


def _assert_safe_relative_path(rel_path: str) -> str:
    clean = rel_path.replace("\\", "/").strip()
    p = Path(clean)
    if not clean or p.is_absolute() or ".." in p.parts:
        raise SplitIntegrityError(f"Unsafe manifest relative_path: {rel_path!r}")
    return clean


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def _resolve_split_manifest_path(manifests_dir: Path, split_name: str) -> Path:
    csv_path = manifests_dir / f"{split_name}.csv"
    if csv_path.is_file():
        return csv_path
    jsonl_path = manifests_dir / f"{split_name}.jsonl"
    if jsonl_path.is_file():
        return jsonl_path
    raise SplitIntegrityError(
        f"Missing manifest for split '{split_name}' in {manifests_dir} (expected {split_name}.csv or {split_name}.jsonl)"
    )


def load_split_manifest(path: Path, expected_split: str) -> list[ManifestSample]:
    """Load and validate rows from one split CSV or JSONL manifest."""
    rows: list[dict[str, Any]] = []
    if path.suffix.lower() == ".jsonl":
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped:
                    rows.append(json.loads(stripped))
    else:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            rows.extend(reader)

    samples: list[ManifestSample] = []
    for idx, row in enumerate(rows, start=1):
        rid = str(row.get("record_id") or "").strip()
        sid = str(row.get("source_id") or "").strip()
        rel = _assert_safe_relative_path(str(row.get("relative_path") or ""))
        cat = str(row.get("category") or "").strip().upper()
        split_val = str(row.get("split") or expected_split).strip().lower()

        if not rid:
            raise SplitIntegrityError(f"{path.name}: row {idx} missing record_id")
        if split_val != expected_split:
            raise SplitIntegrityError(
                f"{path.name}: row {idx} ({rid}) has split={split_val!r}, expected {expected_split!r}"
            )
        if cat not in CLASS_TO_IDX:
            raise SplitIntegrityError(
                f"{path.name}: row {idx} ({rid}) has invalid category {cat!r}; "
                f"allowed: {', '.join(CANONICAL_CLASS_ORDER)}"
            )

        samples.append(
            ManifestSample(
                record_id=rid,
                source_id=sid or "unknown",
                relative_path=rel,
                split=expected_split,
                category=cat,
                label_idx=CLASS_TO_IDX[cat],
                incident_group_id=(str(row.get("incident_group_id") or "").strip() or None),
                sha256=(str(row.get("sha256") or "").strip() or None),
            )
        )

    samples.sort(key=lambda s: s.record_id)
    return samples


def validate_splits_and_images(
    manifests_dir: Path,
    raw_root: Path,
    *,
    check_files: bool = True,
    verify_decode: bool = False,
) -> SplitBundle:
    """Load train/val/test manifests read-only and verify zero leakage and image integrity."""
    split_lists: dict[str, list[ManifestSample]] = {}
    manifest_checksums: dict[str, str] = {}

    for split_name in SPLIT_NAMES:
        m_path = _resolve_split_manifest_path(manifests_dir, split_name)
        split_lists[split_name] = load_split_manifest(m_path, split_name)
        manifest_checksums[m_path.name] = _sha256_file(m_path)

    for extra_name in ("manifest_all.jsonl", "manifest_all.csv", "manifests_checksums.sha256", "dataset_stats.json"):
        extra_path = manifests_dir / extra_name
        if extra_path.is_file():
            manifest_checksums[extra_name] = _sha256_file(extra_path)

    # Check zero cross-split leakage across record_id, relative_path, sha256, and incident_group_id.
    seen_ids: dict[str, str] = {}
    seen_paths: dict[str, str] = {}
    seen_sha: dict[str, str] = {}
    seen_groups: dict[str, str] = {}
    missing_files: list[str] = []
    empty_files: list[str] = []
    corrupt_files: list[str] = []

    pil_image = None
    if verify_decode:
        try:
            from PIL import Image as _PilImage  # type: ignore[import-not-found]

            pil_image = _PilImage
        except ImportError as exc:
            raise RuntimeError("Pillow is required when verify_decode=True") from exc

    for split_name in SPLIT_NAMES:
        for sample in split_lists[split_name]:
            if sample.record_id in seen_ids:
                raise SplitIntegrityError(
                    f"Duplicate/leaked record_id {sample.record_id} across {seen_ids[sample.record_id]} and {split_name}"
                )
            seen_ids[sample.record_id] = split_name

            if sample.relative_path in seen_paths:
                raise SplitIntegrityError(
                    f"Duplicate/leaked relative_path {sample.relative_path} across {seen_paths[sample.relative_path]} and {split_name}"
                )
            seen_paths[sample.relative_path] = split_name

            if sample.sha256:
                prev = seen_sha.get(sample.sha256)
                if prev is not None and prev != split_name:
                    raise SplitIntegrityError(
                        f"Cross-split SHA-256 leakage ({sample.sha256[:12]}) across {prev} and {split_name}"
                    )
                seen_sha[sample.sha256] = split_name

            if sample.incident_group_id:
                prev_g = seen_groups.get(sample.incident_group_id)
                if prev_g is not None and prev_g != split_name:
                    raise SplitIntegrityError(
                        f"Cross-split incident_group_id leakage ({sample.incident_group_id}) across {prev_g} and {split_name}"
                    )
                seen_groups[sample.incident_group_id] = split_name

            if check_files:
                img_path = raw_root / sample.relative_path
                if not img_path.is_file():
                    missing_files.append(sample.relative_path)
                    continue
                if img_path.stat().st_size == 0:
                    empty_files.append(sample.relative_path)
                    continue
                if pil_image is not None:
                    try:
                        with pil_image.open(img_path) as im:
                            im.load()
                    except Exception:  # noqa: BLE001
                        corrupt_files.append(sample.relative_path)

    errors: list[str] = []
    if missing_files:
        errors.append(f"{len(missing_files)} missing image(s), e.g. {missing_files[:3]}")
    if empty_files:
        errors.append(f"{len(empty_files)} empty image(s), e.g. {empty_files[:3]}")
    if corrupt_files:
        errors.append(f"{len(corrupt_files)} corrupt image(s), e.g. {corrupt_files[:3]}")
    for split_name in SPLIT_NAMES:
        if not split_lists[split_name]:
            errors.append(f"Split '{split_name}' is empty")
    if errors:
        raise SplitIntegrityError("Dataset integrity check failed: " + "; ".join(errors))

    per_split_counts = {
        s: {c: sum(1 for item in split_lists[s] if item.category == c) for c in CANONICAL_CLASS_ORDER}
        for s in SPLIT_NAMES
    }
    per_split_sources = {
        s: dict(sorted(Counter(item.source_id for item in split_lists[s]).items()))
        for s in SPLIT_NAMES
    }
    summary = {
        "total_images": sum(len(split_lists[s]) for s in SPLIT_NAMES),
        "split_totals": {s: len(split_lists[s]) for s in SPLIT_NAMES},
        "split_by_category": per_split_counts,
        "split_by_source": per_split_sources,
        "leakage_verified": True,
        "files_checked": check_files,
        "decode_verified": verify_decode,
    }
    return SplitBundle(
        train=tuple(split_lists["train"]),
        val=tuple(split_lists["val"]),
        test=tuple(split_lists["test"]),
        manifest_checksums=manifest_checksums,
        summary=summary,
    )


def compute_train_class_weights(
    train_samples: tuple[ManifestSample, ...] | list[ManifestSample],
    *,
    power: float = 1.0,
    max_weight: float = 6.0,
) -> dict[str, Any]:
    """Compute class weights EXCLUSIVELY from training split counts.

    Formula: raw_w_c = (N_train / (K * N_train_c)) ** power, capped at max_weight,
    and normalized so mean(weights) == 1.0. Never inspects validation or test splits.
    """
    counts = Counter(s.category for s in train_samples)
    missing = [c for c in CANONICAL_CLASS_ORDER if counts[c] <= 0]
    if missing:
        raise ValueError(f"Training split is missing required class(es): {', '.join(missing)}")

    total = sum(counts[c] for c in CANONICAL_CLASS_ORDER)
    k = len(CANONICAL_CLASS_ORDER)
    raw = {
        c: min(max_weight, (total / (k * counts[c])) ** power)
        for c in CANONICAL_CLASS_ORDER
    }
    mean_raw = sum(raw.values()) / k
    normalized = {c: round(raw[c] / mean_raw, 6) for c in CANONICAL_CLASS_ORDER}
    ordered_weights = [normalized[c] for c in CANONICAL_CLASS_ORDER]
    return {
        "computed_from_split": "train_only",
        "train_total": total,
        "train_counts": {c: int(counts[c]) for c in CANONICAL_CLASS_ORDER},
        "power": power,
        "max_weight": max_weight,
        "weights_by_class": normalized,
        "weights_ordered": ordered_weights,
    }


def stage_selected_images_to_scratch(
    bundle: SplitBundle,
    raw_root: Path,
    scratch_root: Path,
) -> dict[str, Any]:
    """Copy ONLY selected train/val/test images to fast local Colab scratch storage.

    Idempotent: skips files already staged with matching file size. Preserves
    relative paths so manifests work identically against ``scratch_root``.
    """
    scratch_root.mkdir(parents=True, exist_ok=True)
    copied = 0
    skipped_existing = 0
    total_bytes = 0

    for sample in bundle.all_samples():
        src = raw_root / sample.relative_path
        dst = scratch_root / sample.relative_path
        if not src.is_file():
            raise FileNotFoundError(f"Source image missing while staging: {src}")
        src_size = src.stat().st_size
        total_bytes += src_size
        if dst.is_file() and dst.stat().st_size == src_size:
            skipped_existing += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1

    return {
        "total_selected": len(bundle.all_samples()),
        "copied": copied,
        "skipped_existing": skipped_existing,
        "total_bytes": total_bytes,
        "scratch_root": str(scratch_root),
    }


def build_torch_dataset(
    samples: tuple[ManifestSample, ...] | list[ManifestSample],
    image_root: Path,
    transform: Any,
) -> Any:
    """Create a PyTorch Dataset backed by validated ManifestSample entries."""
    try:
        from PIL import Image, ImageOps  # type: ignore[import-not-found]
        from torch.utils.data import Dataset  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch and Pillow are required to instantiate ManifestImageDataset. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    class ManifestImageDataset(Dataset):  # type: ignore[misc]
        def __init__(self) -> None:
            self.samples = list(samples)
            self.image_root = image_root
            self.transform = transform

        def __len__(self) -> int:
            return len(self.samples)

        def __getitem__(self, index: int) -> tuple[Any, int, str]:
            item = self.samples[index]
            img_path = self.image_root / item.relative_path
            with Image.open(img_path) as raw_img:
                rgb = ImageOps.exif_transpose(raw_img).convert("RGB")
            tensor = self.transform(rgb) if self.transform is not None else rgb
            return tensor, item.label_idx, item.record_id

    return ManifestImageDataset()

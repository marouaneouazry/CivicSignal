"""Matplotlib visualizations for training curves, confusion matrices, calibration, and errors."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Sequence

from . import CANONICAL_CLASS_ORDER


def _import_matplotlib() -> Any:
    try:
        import matplotlib  # type: ignore[import-not-found]

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore[import-not-found]

        return plt
    except ImportError as exc:
        raise RuntimeError(
            "matplotlib is required to render evaluation plots. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc


def plot_training_curves(history: list[dict[str, Any]], output_dir: Path) -> dict[str, str]:
    """Save loss curve and accuracy/macro-F1 curve PNGs."""
    plt = _import_matplotlib()
    output_dir.mkdir(parents=True, exist_ok=True)
    if not history:
        return {}

    epochs = [int(h["global_epoch"]) for h in history]
    train_loss = [float(h["train_loss"]) for h in history]
    val_loss = [float(h["val_loss"]) for h in history]
    train_acc = [float(h["train_accuracy"]) for h in history]
    val_acc = [float(h["val_accuracy"]) for h in history]
    val_f1 = [float(h["val_macro_f1"]) for h in history]
    stage2_start = next((int(h["global_epoch"]) for h in history if int(h.get("stage", 1)) == 2), None)

    loss_path = output_dir / "loss_curves.png"
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(epochs, train_loss, marker="o", label="Train loss")
    ax.plot(epochs, val_loss, marker="s", label="Validation loss")
    if stage2_start is not None:
        ax.axvline(stage2_start - 0.5, color="gray", linestyle="--", label="Stage 2 fine-tuning")
    ax.set_xlabel("Epoch")
    ax.set_ylabel("Class-weighted Cross-Entropy Loss")
    ax.set_title("EfficientNet-B0 Training & Validation Loss")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(loss_path, dpi=150)
    plt.close(fig)

    acc_path = output_dir / "accuracy_f1_curves.png"
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(epochs, train_acc, marker="o", label="Train accuracy")
    ax.plot(epochs, val_acc, marker="s", label="Validation accuracy")
    ax.plot(epochs, val_f1, marker="^", linewidth=2, label="Validation macro F1")
    if stage2_start is not None:
        ax.axvline(stage2_start - 0.5, color="gray", linestyle="--", label="Stage 2 fine-tuning")
    ax.set_xlabel("Epoch")
    ax.set_ylabel("Score")
    ax.set_ylim(0.0, 1.02)
    ax.set_title("EfficientNet-B0 Accuracy & Validation Macro F1")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(acc_path, dpi=150)
    plt.close(fig)

    return {"loss_curves": str(loss_path), "accuracy_f1_curves": str(acc_path)}


def plot_confusion_matrix(
    cm: Sequence[Sequence[int]],
    output_path: Path,
    *,
    classes: tuple[str, ...] = CANONICAL_CLASS_ORDER,
    title: str = "Confusion Matrix",
) -> str:
    """Save a labeled confusion matrix PNG with counts and row-normalized percentages."""
    plt = _import_matplotlib()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    k = len(classes)

    row_norm = []
    for row in cm:
        s = sum(row)
        row_norm.append([(v / s) if s > 0 else 0.0 for v in row])

    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    im = ax.imshow(row_norm, interpolation="nearest", cmap="Blues", vmin=0.0, vmax=1.0)
    fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04, label="Row-normalized recall")
    ax.set_xticks(range(k))
    ax.set_yticks(range(k))
    ax.set_xticklabels(classes, rotation=25, ha="right")
    ax.set_yticklabels(classes)
    ax.set_xlabel("Predicted category")
    ax.set_ylabel("True category")
    ax.set_title(title)

    for i in range(k):
        for j in range(k):
            val = cm[i][j]
            pct = row_norm[i][j] * 100.0
            color = "white" if row_norm[i][j] > 0.55 else "black"
            ax.text(j, i, f"{val}\n({pct:.1f}%)", ha="center", va="center", color=color, fontsize=9)

    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return str(output_path)


def plot_reliability_diagram(
    calibration: dict[str, Any],
    output_path: Path,
    *,
    title: str = "Confidence Calibration (Reliability Diagram)",
) -> str:
    """Save a reliability diagram PNG showing confidence vs empirical accuracy per bin."""
    plt = _import_matplotlib()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    bins = calibration.get("reliability_bins", [])
    centers = [(b["bin_lower"] + b["bin_upper"]) / 2.0 for b in bins]
    accs = [b["avg_accuracy"] if b["avg_accuracy"] is not None else 0.0 for b in bins]
    counts = [b["count"] for b in bins]
    width = 1.0 / max(1, len(bins)) * 0.85

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(6.5, 6.5), gridspec_kw={"height_ratios": [3, 1]}, sharex=True)
    ax1.plot([0, 1], [0, 1], linestyle="--", color="gray", label="Perfect calibration")
    ax1.bar(centers, accs, width=width, alpha=0.75, edgecolor="black", label="Empirical accuracy")
    ax1.set_ylabel("Accuracy")
    ax1.set_ylim(0.0, 1.02)
    ax1.set_title(f"{title}\nECE={calibration.get('ece'):.4f} | Brier={calibration.get('brier_score'):.4f}")
    ax1.grid(True, alpha=0.3)
    ax1.legend()

    ax2.bar(centers, counts, width=width, color="steelblue", alpha=0.8)
    ax2.set_xlabel("Predicted confidence")
    ax2.set_ylabel("Count")
    ax2.grid(True, alpha=0.3)

    fig.tight_layout()
    fig.savefig(output_path, dpi=150)
    plt.close(fig)
    return str(output_path)


def plot_misclassifications_grid(
    misclassifications: list[dict[str, Any]],
    image_root: Path,
    output_path: Path,
    *,
    max_items: int = 16,
    title: str = "Top High-Confidence Misclassifications",
) -> str | None:
    """Render a visual grid of top misclassified images for error analysis."""
    if not misclassifications:
        return None
    plt = _import_matplotlib()
    try:
        from PIL import Image, ImageOps  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("Pillow is required to plot misclassification thumbnails") from exc

    subset = misclassifications[:max_items]
    cols = min(4, len(subset))
    rows = math.ceil(len(subset) / cols)
    fig, axes = plt.subplots(rows, cols, figsize=(cols * 3.2, rows * 3.4))
    if rows == 1 and cols == 1:
        axes_list = [axes]
    else:
        axes_list = list(axes.flat)  # type: ignore[union-attr]

    for ax in axes_list:
        ax.axis("off")

    for ax, item in zip(axes_list, subset):
        img_path = image_root / item["relative_path"]
        if img_path.is_file():
            with Image.open(img_path) as raw_im:
                ax.imshow(ImageOps.exif_transpose(raw_im).convert("RGB"))
        ax.set_title(
            f"T:{item['true_category']} / P:{item['predicted_category']} ({item['confidence']:.2f})\n"
            f"{item['source_id'][:22]}",
            fontsize=8,
        )

    fig.suptitle(title, fontsize=11)
    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=140)
    plt.close(fig)
    return str(output_path)

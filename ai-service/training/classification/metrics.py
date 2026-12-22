"""Pure-Python classification evaluation, calibration, threshold tuning, and inference contracts.

Zero external ML dependencies required so full evaluation and calibration logic
runs identically in minimal CI environments and Google Colab.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Sequence

from . import CANONICAL_CLASS_ORDER, IDX_TO_CLASS, REPORT_CATEGORIES
from .dataset import ManifestSample


def softmax_row(logits: Sequence[float], *, temperature: float = 1.0) -> list[float]:
    """Numerically stable softmax with optional temperature scaling."""
    if temperature <= 0.0:
        raise ValueError(f"Temperature must be strictly positive (got {temperature})")
    scaled = [float(x) / temperature for x in logits]
    m = max(scaled)
    exps = [math.exp(x - m) for x in scaled]
    denom = sum(exps)
    return [e / denom for e in exps]


def apply_temperature_to_logits(
    logits_matrix: Sequence[Sequence[float]],
    temperature: float,
) -> list[list[float]]:
    """Convert raw logits to temperature-calibrated probabilities."""
    return [softmax_row(row, temperature=temperature) for row in logits_matrix]


def compute_nll(y_true: Sequence[int], probs: Sequence[Sequence[float]]) -> float:
    """Compute mean negative log-likelihood (cross-entropy)."""
    if not y_true:
        return 0.0
    eps = 1e-12
    total = 0.0
    for yt, row in zip(y_true, probs):
        p = max(eps, min(1.0, float(row[yt])))
        total -= math.log(p)
    return total / len(y_true)


def fit_temperature_scaling(
    val_logits: Sequence[Sequence[float]],
    val_y_true: Sequence[int],
    *,
    t_min: float = 0.25,
    t_max: float = 5.0,
    iterations: int = 40,
) -> dict[str, float]:
    """Fit scalar temperature T > 0 strictly on VALIDATION logits via golden-section search."""
    if not val_logits or len(val_logits) != len(val_y_true):
        raise ValueError("val_logits and val_y_true must be non-empty and equal length")

    nll_before = compute_nll(val_y_true, apply_temperature_to_logits(val_logits, 1.0))

    def obj(temp: float) -> float:
        return compute_nll(val_y_true, apply_temperature_to_logits(val_logits, temp))

    gr = (math.sqrt(5.0) - 1.0) / 2.0
    a, b = t_min, t_max
    c = b - gr * (b - a)
    d = a + gr * (b - a)
    fc, fd = obj(c), obj(d)
    for _ in range(iterations):
        if fc < fd:
            b, d, fd = d, c, fc
            c = b - gr * (b - a)
            fc = obj(c)
        else:
            a, c, fc = c, d, fd
            d = a + gr * (b - a)
            fd = obj(d)
    best_t = (a + b) / 2.0
    nll_after = obj(best_t)
    # Keep T=1.0 if scaling didn't improve NLL.
    if nll_after >= nll_before:
        best_t = 1.0
        nll_after = nll_before
    return {
        "temperature": round(best_t, 6),
        "val_nll_before": round(nll_before, 6),
        "val_nll_after": round(nll_after, 6),
    }


def compute_classification_metrics(
    y_true: Sequence[int],
    y_pred: Sequence[int],
    classes: tuple[str, ...] = CANONICAL_CLASS_ORDER,
) -> dict[str, Any]:
    """Compute confusion matrix, per-class P/R/F1, macro/weighted averages, and balanced accuracy."""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have equal length")
    k = len(classes)
    n = len(y_true)
    cm = [[0 for _ in range(k)] for _ in range(k)]
    for yt, yp in zip(y_true, y_pred):
        cm[int(yt)][int(yp)] += 1

    per_class: dict[str, dict[str, Any]] = {}
    recalls_present: list[float] = []
    macro_p_list: list[float] = []
    macro_r_list: list[float] = []
    macro_f1_list: list[float] = []
    weighted_p = 0.0
    weighted_r = 0.0
    weighted_f1 = 0.0
    correct = 0

    for i, name in enumerate(classes):
        tp = cm[i][i]
        correct += tp
        support = sum(cm[i])
        pred_total = sum(cm[r][i] for r in range(k))
        fp = pred_total - tp
        fn = support - tp

        precision = tp / pred_total if pred_total > 0 else 0.0
        recall = tp / support if support > 0 else 0.0
        f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

        per_class[name] = {
            "precision": round(precision, 6),
            "recall": round(recall, 6),
            "f1": round(f1, 6),
            "support": int(support),
            "tp": int(tp),
            "fp": int(fp),
            "fn": int(fn),
        }
        macro_p_list.append(precision)
        macro_r_list.append(recall)
        macro_f1_list.append(f1)
        if support > 0:
            recalls_present.append(recall)
        if n > 0:
            w = support / n
            weighted_p += w * precision
            weighted_r += w * recall
            weighted_f1 += w * f1

    accuracy = (correct / n) if n > 0 else 0.0
    balanced_accuracy = (sum(recalls_present) / len(recalls_present)) if recalls_present else 0.0

    return {
        "support": int(n),
        "accuracy": round(accuracy, 6),
        "balanced_accuracy": round(balanced_accuracy, 6),
        "macro_precision": round(sum(macro_p_list) / k, 6),
        "macro_recall": round(sum(macro_r_list) / k, 6),
        "macro_f1": round(sum(macro_f1_list) / k, 6),
        "weighted_precision": round(weighted_p, 6),
        "weighted_recall": round(weighted_r, 6),
        "weighted_f1": round(weighted_f1, 6),
        "per_class": per_class,
        "classes": list(classes),
        "confusion_matrix": cm,
    }


def compute_calibration_and_uncertainty(
    y_true: Sequence[int],
    probs: Sequence[Sequence[float]],
    *,
    n_bins: int = 10,
) -> dict[str, Any]:
    """Compute ECE, MCE, Brier score, reliability bins, and entropy uncertainty stats."""
    n = len(y_true)
    if n == 0 or len(probs) != n:
        raise ValueError("y_true and probs must be non-empty and equal length")

    k = len(probs[0])
    max_entropy = math.log(k) if k > 1 else 1.0
    bin_confs: list[list[float]] = [[] for _ in range(n_bins)]
    bin_accs: list[list[float]] = [[] for _ in range(n_bins)]
    correct_confs: list[float] = []
    wrong_confs: list[float] = []
    entropies_correct: list[float] = []
    entropies_wrong: list[float] = []
    brier_sum = 0.0

    for yt, row in zip(y_true, probs):
        pred = max(range(k), key=lambda idx: row[idx])
        conf = float(row[pred])
        is_correct = 1.0 if pred == yt else 0.0

        b_idx = min(n_bins - 1, max(0, int(conf * n_bins)))
        bin_confs[b_idx].append(conf)
        bin_accs[b_idx].append(is_correct)

        ent = -sum(float(p) * math.log(max(1e-12, float(p))) for p in row) / max_entropy
        if pred == yt:
            correct_confs.append(conf)
            entropies_correct.append(ent)
        else:
            wrong_confs.append(conf)
            entropies_wrong.append(ent)

        brier_sum += sum((float(row[c]) - (1.0 if c == yt else 0.0)) ** 2 for c in range(k))

    ece = 0.0
    mce = 0.0
    bins_report: list[dict[str, Any]] = []
    for i in range(n_bins):
        cnt = len(bin_confs[i])
        lo = round(i / n_bins, 4)
        hi = round((i + 1) / n_bins, 4)
        if cnt == 0:
            bins_report.append(
                {"bin_lower": lo, "bin_upper": hi, "count": 0, "avg_confidence": None, "avg_accuracy": None, "gap": None}
            )
            continue
        avg_c = sum(bin_confs[i]) / cnt
        avg_a = sum(bin_accs[i]) / cnt
        gap = abs(avg_a - avg_c)
        ece += (cnt / n) * gap
        mce = max(mce, gap)
        bins_report.append(
            {
                "bin_lower": lo,
                "bin_upper": hi,
                "count": cnt,
                "avg_confidence": round(avg_c, 6),
                "avg_accuracy": round(avg_a, 6),
                "gap": round(gap, 6),
            }
        )

    return {
        "n_bins": n_bins,
        "ece": round(ece, 6),
        "mce": round(mce, 6),
        "brier_score": round(brier_sum / n, 6),
        "nll": round(compute_nll(y_true, probs), 6),
        "mean_confidence_correct": round(sum(correct_confs) / len(correct_confs), 6) if correct_confs else None,
        "mean_confidence_incorrect": round(sum(wrong_confs) / len(wrong_confs), 6) if wrong_confs else None,
        "mean_normalized_entropy_correct": round(sum(entropies_correct) / len(entropies_correct), 6) if entropies_correct else None,
        "mean_normalized_entropy_incorrect": round(sum(entropies_wrong) / len(entropies_wrong), 6) if entropies_wrong else None,
        "reliability_bins": bins_report,
    }


def tune_confidence_threshold(
    val_y_true: Sequence[int],
    val_probs: Sequence[Sequence[float]],
    *,
    target_selective_accuracy: float = 0.85,
    default_threshold: float = 0.60,
    candidates: Sequence[float] = (0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90),
) -> dict[str, Any]:
    """Select confidence threshold EXCLUSIVELY on validation predictions.

    Predictions below threshold are flagged ``requires_manual_review=True`` for
    municipal staff review (NEVER automatically rejecting a citizen report).
    """
    n = len(val_y_true)
    if n == 0 or len(val_probs) != n:
        raise ValueError("val_y_true and val_probs must be non-empty and equal length")

    sweep: list[dict[str, Any]] = []
    chosen: dict[str, Any] | None = None

    for thr in candidates:
        accepted = 0
        accepted_correct = 0
        for yt, row in zip(val_y_true, val_probs):
            pred = max(range(len(row)), key=lambda idx: row[idx])
            conf = float(row[pred])
            if conf >= thr:
                accepted += 1
                if pred == yt:
                    accepted_correct += 1
        coverage = accepted / n
        sel_acc = (accepted_correct / accepted) if accepted > 0 else None
        entry = {
            "threshold": round(float(thr), 4),
            "coverage": round(coverage, 6),
            "manual_review_rate": round(1.0 - coverage, 6),
            "accepted_count": accepted,
            "selective_accuracy": round(sel_acc, 6) if sel_acc is not None else None,
        }
        sweep.append(entry)
        if sel_acc is not None and sel_acc >= target_selective_accuracy and coverage >= 0.50:
            if chosen is None or coverage > chosen["coverage"]:
                chosen = entry

    if chosen is None:
        # Fallback: pick candidate closest to default_threshold with non-empty acceptance.
        non_empty = [e for e in sweep if e["accepted_count"] > 0]
        if non_empty:
            chosen = min(non_empty, key=lambda e: abs(e["threshold"] - default_threshold))
        else:
            chosen = {"threshold": default_threshold, "coverage": 0.0, "selective_accuracy": None}

    return {
        "tuned_on_split": "validation_only",
        "target_selective_accuracy": target_selective_accuracy,
        "recommended_confidence_threshold": chosen["threshold"],
        "selected_operating_point": chosen,
        "threshold_sweep": sweep,
    }


def compute_source_metrics(
    samples: Sequence[ManifestSample],
    y_pred: Sequence[int],
    classes: tuple[str, ...] = CANONICAL_CLASS_ORDER,
) -> dict[str, Any]:
    """Compute per-source accuracy, macro F1 over present classes, and per-class recall."""
    by_src: dict[str, tuple[list[int], list[int]]] = defaultdict(lambda: ([], []))
    for sample, yp in zip(samples, y_pred):
        by_src[sample.source_id][0].append(sample.label_idx)
        by_src[sample.source_id][1].append(int(yp))

    out: dict[str, Any] = {}
    for sid in sorted(by_src.keys()):
        yt, yp = by_src[sid]
        m = compute_classification_metrics(yt, yp, classes=classes)
        present_f1s = [m["per_class"][c]["f1"] for c in classes if m["per_class"][c]["support"] > 0]
        present_macro_f1 = (sum(present_f1s) / len(present_f1s)) if present_f1s else 0.0
        out[sid] = {
            "support": m["support"],
            "accuracy": m["accuracy"],
            "balanced_accuracy": m["balanced_accuracy"],
            "present_classes_macro_f1": round(present_macro_f1, 6),
            "per_class": {
                c: {
                    "support": m["per_class"][c]["support"],
                    "recall": m["per_class"][c]["recall"],
                    "precision": m["per_class"][c]["precision"],
                    "f1": m["per_class"][c]["f1"],
                }
                for c in classes
                if m["per_class"][c]["support"] > 0
            },
        }
    return out


def extract_misclassifications(
    samples: Sequence[ManifestSample],
    y_pred: Sequence[int],
    probs: Sequence[Sequence[float]],
    *,
    top_k: int = 50,
    classes: tuple[str, ...] = CANONICAL_CLASS_ORDER,
) -> list[dict[str, Any]]:
    """Extract misclassified records sorted by highest wrong confidence."""
    wrong: list[dict[str, Any]] = []
    for sample, yp, row in zip(samples, y_pred, probs):
        if int(yp) == sample.label_idx:
            continue
        conf = float(row[int(yp)])
        wrong.append(
            {
                "record_id": sample.record_id,
                "source_id": sample.source_id,
                "relative_path": sample.relative_path,
                "true_category": sample.category,
                "predicted_category": classes[int(yp)],
                "confidence": round(conf, 6),
                "true_class_probability": round(float(row[sample.label_idx]), 6),
                "probabilities": {c: round(float(row[i]), 6) for i, c in enumerate(classes)},
            }
        )
    wrong.sort(key=lambda item: (-item["confidence"], item["record_id"]))
    return wrong[:top_k]


def format_prediction_for_contract(
    probs: Sequence[float],
    *,
    model_version: str,
    confidence_threshold: float,
    classes: tuple[str, ...] = CANONICAL_CLASS_ORDER,
) -> dict[str, Any]:
    """Format a single prediction aligned with CivicSignal API-CONTRACTS.md.

    - ``OTHER`` is model-only (``isReportCategory=False``) and routes to staff review.
    - Predictions below ``confidence_threshold`` route to staff manual review.
    - ``autoRejectReport`` is ALWAYS ``False`` (uncertain predictions never reject a report).
    """
    pred_idx = max(range(len(probs)), key=lambda i: probs[i])
    code = classes[pred_idx]
    confidence = max(0.0, min(1.0, float(probs[pred_idx])))
    is_report_cat = code in REPORT_CATEGORIES
    requires_review = (not is_report_cat) or (confidence < confidence_threshold)

    return {
        "modelVersion": model_version,
        "predictedCategory": {
            "code": code,
            "confidence": round(confidence, 6),
        },
        "isReportCategory": is_report_cat,
        "requiresManualReview": requires_review,
        "autoRejectReport": False,
        "confidenceThreshold": round(float(confidence_threshold), 4),
        "probabilities": {c: round(float(probs[i]), 6) for i, c in enumerate(classes)},
    }

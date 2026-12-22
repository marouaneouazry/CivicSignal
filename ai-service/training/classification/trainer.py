"""Two-stage EfficientNet-B0 PyTorch trainer with AMP, Drive checkpointing/resume, and early stopping.

- Stage 1: frozen feature extractor (train classifier head with AdamW + CosineAnnealingLR).
- Stage 2: unfrozen fine-tuning with lower differential learning rates.
- Class-weighted CrossEntropyLoss computed EXCLUSIVELY from training split counts.
- Early stopping and best-model selection strictly on VALIDATION macro F1.
- Test split is NEVER accessed during training.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from . import CANONICAL_CLASS_ORDER
from .config import ClassificationConfig
from .dataset import ManifestSample, SplitBundle, build_torch_dataset, compute_train_class_weights
from .metrics import compute_classification_metrics, softmax_row
from .model import (
    build_efficientnet_b0,
    count_parameters,
    freeze_feature_extractor,
    set_reproducible_seed,
    unfreeze_for_finetuning,
)
from .transforms import build_eval_transform, build_train_transform


@dataclass
class EarlyStopper:
    """Pure-Python early-stopping tracker monitoring validation macro F1."""

    patience: int = 6
    min_delta: float = 1e-4
    best_score: float = -1.0
    best_epoch: int = 0
    epochs_without_improvement: int = 0

    def step(self, score: float, epoch: int) -> tuple[bool, bool]:
        """Record a validation score and return ``(is_new_best, should_stop)``."""
        if score > self.best_score + self.min_delta:
            self.best_score = float(score)
            self.best_epoch = int(epoch)
            self.epochs_without_improvement = 0
            return True, False
        self.epochs_without_improvement += 1
        return False, self.epochs_without_improvement >= self.patience

    def state_dict(self) -> dict[str, Any]:
        return {
            "patience": self.patience,
            "min_delta": self.min_delta,
            "best_score": self.best_score,
            "best_epoch": self.best_epoch,
            "epochs_without_improvement": self.epochs_without_improvement,
        }

    @classmethod
    def from_state_dict(cls, payload: dict[str, Any]) -> EarlyStopper:
        return cls(
            patience=int(payload.get("patience", 6)),
            min_delta=float(payload.get("min_delta", 1e-4)),
            best_score=float(payload.get("best_score", -1.0)),
            best_epoch=int(payload.get("best_epoch", 0)),
            epochs_without_improvement=int(payload.get("epochs_without_improvement", 0)),
        )


def _select_device(preferred: str | None = None) -> Any:
    import torch  # type: ignore[import-not-found]

    if preferred:
        return torch.device(preferred)
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


def _run_eval_loop(model: Any, loader: Any, criterion: Any, device: Any, use_amp: bool) -> dict[str, Any]:
    import torch  # type: ignore[import-not-found]

    model.eval()
    total_loss = 0.0
    total_count = 0
    y_true: list[int] = []
    y_pred: list[int] = []
    logits_all: list[list[float]] = []

    amp_enabled = bool(use_amp and device.type == "cuda")
    with torch.no_grad():
        for images, labels, _ in loader:
            images = images.to(device, non_blocking=True)
            labels = labels.to(device, non_blocking=True)
            with torch.amp.autocast(device_type=device.type, enabled=amp_enabled):
                logits = model(images)
                loss = criterion(logits, labels)
            bs = int(labels.size(0))
            total_loss += float(loss.item()) * bs
            total_count += bs
            preds = logits.argmax(dim=1)
            y_true.extend(int(v) for v in labels.cpu().tolist())
            y_pred.extend(int(v) for v in preds.cpu().tolist())
            logits_all.extend(logits.float().cpu().tolist())

    metrics = compute_classification_metrics(y_true, y_pred, classes=CANONICAL_CLASS_ORDER)
    return {
        "loss": round(total_loss / max(1, total_count), 6),
        "metrics": metrics,
        "y_true": y_true,
        "y_pred": y_pred,
        "logits": logits_all,
    }


def predict_split(
    model: Any,
    samples: Sequence[ManifestSample],
    image_root: Path,
    config: ClassificationConfig,
    *,
    device_name: str | None = None,
    benchmark_latency: bool = True,
) -> dict[str, Any]:
    """Run deterministic inference on one split (val or test) and measure batch/image latency."""
    try:
        import torch  # type: ignore[import-not-found]
        from torch.utils.data import DataLoader  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch is required for predict_split. Install ai-service/training/requirements-classification.txt."
        ) from exc

    device = _select_device(device_name)
    model = model.to(device)
    model.eval()

    ds = build_torch_dataset(samples, image_root, build_eval_transform(config))
    loader = DataLoader(
        ds,
        batch_size=config.batch_size,
        shuffle=False,
        num_workers=config.num_workers,
        pin_memory=(device.type == "cuda"),
    )

    y_true: list[int] = []
    y_pred: list[int] = []
    logits_all: list[list[float]] = []
    record_ids: list[str] = []
    per_image_ms: list[float] = []
    amp_enabled = bool(config.use_amp and device.type == "cuda")

    with torch.no_grad():
        for images, labels, rids in loader:
            images = images.to(device, non_blocking=True)
            if device.type == "cuda":
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            with torch.amp.autocast(device_type=device.type, enabled=amp_enabled):
                logits = model(images)
            if device.type == "cuda":
                torch.cuda.synchronize()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            bs = int(images.size(0))
            if benchmark_latency and bs > 0:
                per_image_ms.append(elapsed_ms / bs)

            logits_cpu = logits.float().cpu().tolist()
            logits_all.extend(logits_cpu)
            y_true.extend(int(v) for v in labels.tolist())
            y_pred.extend(int(max(range(len(r)), key=lambda i: r[i])) for r in logits_cpu)
            record_ids.extend(list(rids))

    probs_all = [softmax_row(row, temperature=1.0) for row in logits_all]
    latency: dict[str, Any] = {"device": str(device)}
    if per_image_ms:
        sorted_ms = sorted(per_image_ms)
        median_ms = sorted_ms[len(sorted_ms) // 2]
        p95_ms = sorted_ms[min(len(sorted_ms) - 1, int(round(0.95 * (len(sorted_ms) - 1))))]
        latency.update(
            {
                "batch_size": config.batch_size,
                "median_ms_per_image": round(median_ms, 4),
                "p95_ms_per_image": round(p95_ms, 4),
                "throughput_images_per_sec": round(1000.0 / max(1e-6, median_ms), 2),
            }
        )

    return {
        "record_ids": record_ids,
        "y_true": y_true,
        "y_pred": y_pred,
        "logits": logits_all,
        "probs": probs_all,
        "latency": latency,
    }


def train_efficientnet_b0(
    bundle: SplitBundle,
    image_root: Path,
    artifact_dir: Path,
    config: ClassificationConfig,
    *,
    resume: bool = True,
    pretrained: bool = True,
    device_name: str | None = None,
) -> dict[str, Any]:
    """Execute two-stage transfer learning with Drive checkpointing and early stopping.

    NEVER accesses ``bundle.test``.
    """
    try:
        import torch  # type: ignore[import-not-found]
        import torch.nn as nn  # type: ignore[import-not-found]
        from torch.utils.data import DataLoader  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch and torchvision are required to train EfficientNet-B0. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    set_reproducible_seed(config.seed)
    device = _select_device(device_name)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    last_ckpt_path = artifact_dir / "last_checkpoint.pt"
    best_ckpt_path = artifact_dir / "best_model.pt"
    history_path = artifact_dir / "training_history.json"

    # Compute class weights EXCLUSIVELY from train split.
    weight_info = compute_train_class_weights(
        bundle.train,
        power=config.class_weight_power,
        max_weight=config.max_class_weight,
    )
    weight_tensor = torch.tensor(weight_info["weights_ordered"], dtype=torch.float32, device=device)
    criterion = nn.CrossEntropyLoss(weight=weight_tensor, label_smoothing=config.label_smoothing)

    # Validation split has ZERO augmentation and ZERO oversampling.
    train_ds = build_torch_dataset(bundle.train, image_root, build_train_transform(config))
    val_ds = build_torch_dataset(bundle.val, image_root, build_eval_transform(config))

    g = torch.Generator()
    g.manual_seed(config.seed)
    train_loader = DataLoader(
        train_ds,
        batch_size=config.batch_size,
        shuffle=True,
        num_workers=config.num_workers,
        pin_memory=(device.type == "cuda"),
        generator=g,
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=config.batch_size,
        shuffle=False,
        num_workers=config.num_workers,
        pin_memory=(device.type == "cuda"),
    )

    model = build_efficientnet_b0(config, pretrained=pretrained).to(device)
    amp_enabled = bool(config.use_amp and device.type == "cuda")
    scaler = torch.amp.GradScaler(device.type, enabled=amp_enabled)

    history: list[dict[str, Any]] = []
    stopper = EarlyStopper(
        patience=config.early_stopping_patience,
        min_delta=config.early_stopping_min_delta,
    )
    start_stage = 1
    start_stage_epoch = 1
    global_epoch = 0
    resumed_from: str | None = None
    saved_opt_state: dict[str, Any] | None = None
    saved_sched_state: dict[str, Any] | None = None

    if resume and last_ckpt_path.is_file():
        ckpt = torch.load(last_ckpt_path, map_location=device, weights_only=False)
        model.load_state_dict(ckpt["model_state_dict"])
        history = list(ckpt.get("history", []))
        stopper = EarlyStopper.from_state_dict(ckpt.get("early_stopper", {}))
        global_epoch = int(ckpt.get("global_epoch", 0))
        prev_stage = int(ckpt.get("stage", 1))
        prev_stage_epoch = int(ckpt.get("stage_epoch", 0))
        if "scaler_state_dict" in ckpt and amp_enabled:
            scaler.load_state_dict(ckpt["scaler_state_dict"])
        saved_opt_state = ckpt.get("optimizer_state_dict")
        saved_sched_state = ckpt.get("scheduler_state_dict")

        if prev_stage == 1 and prev_stage_epoch >= config.stage1_epochs:
            start_stage = 2
            start_stage_epoch = 1
            saved_opt_state = None
            saved_sched_state = None
        else:
            start_stage = prev_stage
            start_stage_epoch = prev_stage_epoch + 1
        resumed_from = str(last_ckpt_path)

    stage_specs = [
        (1, config.stage1_epochs),
        (2, config.stage2_epochs),
    ]
    stopped_early = False

    for stage, stage_epochs in stage_specs:
        if stage < start_stage or stage_epochs <= 0 or stopped_early:
            continue

        if stage == 1:
            freeze_feature_extractor(model)
            optimizer = torch.optim.AdamW(
                [p for p in model.classifier.parameters() if p.requires_grad],
                lr=config.stage1_lr,
                weight_decay=config.weight_decay,
            )
        else:
            # Start fine-tuning from the best Stage-1 weights when transitioning freshly.
            if stage > start_stage and best_ckpt_path.is_file():
                best_blob = torch.load(best_ckpt_path, map_location=device, weights_only=False)
                model.load_state_dict(best_blob["model_state_dict"])
            backbone_params, head_params = unfreeze_for_finetuning(
                model, unfreeze_all=config.stage2_unfreeze_all
            )
            optimizer = torch.optim.AdamW(
                [
                    {"params": backbone_params, "lr": config.stage2_backbone_lr},
                    {"params": head_params, "lr": config.stage2_head_lr},
                ],
                weight_decay=config.weight_decay,
            )

        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
            optimizer, T_max=max(1, stage_epochs), eta_min=1e-6
        )

        if stage == start_stage and saved_opt_state is not None:
            optimizer.load_state_dict(saved_opt_state)
            saved_opt_state = None
        if stage == start_stage and saved_sched_state is not None:
            scheduler.load_state_dict(saved_sched_state)
            saved_sched_state = None

        first_ep = start_stage_epoch if stage == start_stage else 1
        param_counts = count_parameters(model)

        for stage_ep in range(first_ep, stage_epochs + 1):
            global_epoch += 1
            t_ep = time.perf_counter()
            model.train()
            tr_loss_sum = 0.0
            tr_correct = 0
            tr_total = 0

            for images, labels, _ in train_loader:
                images = images.to(device, non_blocking=True)
                labels = labels.to(device, non_blocking=True)
                optimizer.zero_grad(set_to_none=True)

                with torch.amp.autocast(device_type=device.type, enabled=amp_enabled):
                    logits = model(images)
                    loss = criterion(logits, labels)

                scaler.scale(loss).backward()
                if config.grad_clip_norm > 0:
                    scaler.unscale_(optimizer)
                    nn.utils.clip_grad_norm_(model.parameters(), config.grad_clip_norm)
                scaler.step(optimizer)
                scaler.update()

                bs = int(labels.size(0))
                tr_loss_sum += float(loss.item()) * bs
                tr_correct += int((logits.argmax(dim=1) == labels).sum().item())
                tr_total += bs

            scheduler.step()
            val_out = _run_eval_loop(model, val_loader, criterion, device, amp_enabled)
            val_m = val_out["metrics"]
            val_macro_f1 = float(val_m["macro_f1"])
            ep_sec = round(time.perf_counter() - t_ep, 2)

            is_best, should_stop = stopper.step(val_macro_f1, global_epoch)
            lrs = [round(float(pg["lr"]), 7) for pg in optimizer.param_groups]
            row = {
                "global_epoch": global_epoch,
                "stage": stage,
                "stage_epoch": stage_ep,
                "trainable_params": param_counts["trainable"],
                "lrs": lrs,
                "train_loss": round(tr_loss_sum / max(1, tr_total), 6),
                "train_accuracy": round(tr_correct / max(1, tr_total), 6),
                "val_loss": val_out["loss"],
                "val_accuracy": val_m["accuracy"],
                "val_balanced_accuracy": val_m["balanced_accuracy"],
                "val_macro_f1": val_macro_f1,
                "val_streetlight_recall": val_m["per_class"]["STREETLIGHT"]["recall"],
                "is_best": is_best,
                "elapsed_sec": ep_sec,
            }
            history.append(row)

            ckpt_payload = {
                "model_version": config.model_version,
                "architecture": config.architecture,
                "classes": list(config.classes),
                "stage": stage,
                "stage_epoch": stage_ep,
                "global_epoch": global_epoch,
                "model_state_dict": model.state_dict(),
                "optimizer_state_dict": optimizer.state_dict(),
                "scheduler_state_dict": scheduler.state_dict(),
                "scaler_state_dict": scaler.state_dict(),
                "early_stopper": stopper.state_dict(),
                "class_weights": weight_info,
                "config": config.to_dict(),
                "history": history,
            }
            torch.save(ckpt_payload, last_ckpt_path)
            if is_best:
                torch.save(
                    {
                        "model_version": config.model_version,
                        "architecture": config.architecture,
                        "classes": list(config.classes),
                        "best_epoch": global_epoch,
                        "best_stage": stage,
                        "best_val_macro_f1": val_macro_f1,
                        "class_weights": weight_info,
                        "config": config.to_dict(),
                        "model_state_dict": model.state_dict(),
                    },
                    best_ckpt_path,
                )

            history_path.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")
            print(
                f"[Stage {stage} | Ep {stage_ep:02d}/{stage_epochs:02d} | Global {global_epoch:02d}] "
                f"train_loss={row['train_loss']:.4f} val_loss={row['val_loss']:.4f} "
                f"val_acc={row['val_accuracy']:.4f} val_macro_f1={val_macro_f1:.4f} "
                f"sl_rec={row['val_streetlight_recall']:.4f} ({ep_sec}s)"
                + (" *BEST*" if is_best else "")
            )

            # Only early-stop during Stage 2 fine-tuning so Stage 1 always completes warmup.
            if stage == 2 and should_stop:
                stopped_early = True
                print(
                    f"Early stopping triggered at global epoch {global_epoch} "
                    f"(best val_macro_f1={stopper.best_score:.4f} at epoch {stopper.best_epoch})."
                )
                break

    return {
        "device": str(device),
        "amp_enabled": amp_enabled,
        "resumed_from": resumed_from,
        "best_checkpoint": str(best_ckpt_path),
        "last_checkpoint": str(last_ckpt_path),
        "history_path": str(history_path),
        "epochs_completed": global_epoch,
        "stopped_early": stopped_early,
        "best_val_macro_f1": round(stopper.best_score, 6),
        "best_epoch": stopper.best_epoch,
        "class_weights": weight_info,
    }

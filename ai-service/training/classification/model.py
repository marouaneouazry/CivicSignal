"""EfficientNet-B0 transfer learning model construction, freezing/unfreezing, and reproducibility."""

from __future__ import annotations

import os
import random
from typing import Any

from .config import ClassificationConfig


def set_reproducible_seed(seed: int) -> None:
    """Seed Python, NumPy (when available), and PyTorch RNGs deterministically."""
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    try:
        import numpy as np  # type: ignore[import-not-found]

        np.random.seed(seed)
    except ImportError:
        pass
    try:
        import torch  # type: ignore[import-not-found]

        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
        torch.backends.cudnn.deterministic = True
        torch.backends.cudnn.benchmark = False
    except ImportError:
        pass


def build_efficientnet_b0(
    config: ClassificationConfig,
    *,
    pretrained: bool = True,
) -> Any:
    """Build torchvision EfficientNet-B0 with a 4-class classification head."""
    try:
        import torch.nn as nn  # type: ignore[import-not-found]
        from torchvision import models  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "PyTorch and torchvision are required to construct EfficientNet-B0. "
            "Install ai-service/training/requirements-classification.txt."
        ) from exc

    weights = models.EfficientNet_B0_Weights.IMAGENET1K_V1 if pretrained else None
    model = models.efficientnet_b0(weights=weights)
    in_features = model.classifier[1].in_features
    model.classifier = nn.Sequential(
        nn.Dropout(p=config.dropout, inplace=True),
        nn.Linear(in_features, len(config.classes)),
    )
    return model


def freeze_feature_extractor(model: Any) -> None:
    """Stage 1: freeze convolutional feature extractor; keep classifier head trainable."""
    for param in model.features.parameters():
        param.requires_grad = False
    for param in model.classifier.parameters():
        param.requires_grad = True


def unfreeze_for_finetuning(model: Any, *, unfreeze_all: bool = True) -> tuple[list[Any], list[Any]]:
    """Stage 2: unfreeze feature extractor for lower-LR fine-tuning.

    Returns ``(backbone_params, head_params)`` for differential learning rates.
    """
    if unfreeze_all:
        for param in model.features.parameters():
            param.requires_grad = True
    else:
        # Unfreeze top 3 MBConv stages + final conv head if partial fine-tuning requested.
        total_blocks = len(model.features)
        cutoff = max(0, total_blocks - 3)
        for idx, block in enumerate(model.features):
            requires = idx >= cutoff
            for param in block.parameters():
                param.requires_grad = requires

    for param in model.classifier.parameters():
        param.requires_grad = True

    backbone_params = [p for p in model.features.parameters() if p.requires_grad]
    head_params = [p for p in model.classifier.parameters() if p.requires_grad]
    return backbone_params, head_params


def count_parameters(model: Any) -> dict[str, int]:
    """Count total, trainable, and frozen model parameters."""
    total = sum(p.numel() for p in model.parameters())
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    return {"total": int(total), "trainable": int(trainable), "frozen": int(total - trainable)}

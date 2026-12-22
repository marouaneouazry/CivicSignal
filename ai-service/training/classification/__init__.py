"""Offline EfficientNet-B0 image classification pipeline for CivicSignal AI (Issue #20).

Stays strictly outside the FastAPI serving application (`ai-service/app`) and
does not train or consume severity labels (Issue #21).
"""

from __future__ import annotations

__all__ = [
    "__version__",
    "SCHEMA_VERSION",
    "CANONICAL_CLASS_ORDER",
    "REPORT_CATEGORIES",
    "MODEL_ONLY_CATEGORIES",
    "CLASS_TO_IDX",
    "IDX_TO_CLASS",
]

__version__ = "1.0.0"
SCHEMA_VERSION = "1.0.0"

REPORT_CATEGORIES: tuple[str, ...] = ("POTHOLE", "WASTE", "STREETLIGHT")
MODEL_ONLY_CATEGORIES: tuple[str, ...] = ("OTHER",)
CANONICAL_CLASS_ORDER: tuple[str, ...] = REPORT_CATEGORIES + MODEL_ONLY_CATEGORIES
CLASS_TO_IDX: dict[str, int] = {name: idx for idx, name in enumerate(CANONICAL_CLASS_ORDER)}
IDX_TO_CLASS: dict[int, str] = {idx: name for idx, name in enumerate(CANONICAL_CLASS_ORDER)}

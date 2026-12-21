"""Data models for the CivicSignal AI dataset preparation pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any

REPORT_CATEGORIES: tuple[str, ...] = ("POTHOLE", "WASTE", "STREETLIGHT")
MODEL_ONLY_CATEGORIES: tuple[str, ...] = ("OTHER",)
CANONICAL_CATEGORIES: tuple[str, ...] = REPORT_CATEGORIES + MODEL_ONLY_CATEGORIES

SEVERITY_LEVELS: tuple[str, ...] = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
SEVERITY_TO_BASE_PRIORITY: dict[str, str] = {
    "LOW": "P4",
    "MEDIUM": "P3",
    "HIGH": "P2",
    "CRITICAL": "P1",
}
REVIEW_ALLOWED_LABELS: tuple[str, ...] = SEVERITY_LEVELS + ("NOT_APPLICABLE", "UNCERTAIN")

SEVERITY_STATUSES: tuple[str, ...] = (
    "unlabeled",
    "source_hint_unverified",
    "pending_human_review",
    "human_verified",
    "disputed",
    "not_applicable",
)

QA_STATUSES: tuple[str, ...] = (
    "unreviewed_active",
    "quarantined_pending_review",
    "human_approved",
    "human_rejected",
    "human_relabeled",
)
QA_ALLOWED_DECISIONS: tuple[str, ...] = ("APPROVE", "REJECT", "RELABEL", "UNCERTAIN")

AUGMENTATION_PROVENANCES: tuple[str, ...] = (
    "verified_original",
    "explicit_augmented_variant",
    "uncertain_roboflow_augmentation",
    "source_augmented_folder",
)

SPLIT_NAMES: tuple[str, ...] = ("train", "val", "test")


@dataclass(frozen=True)
class SourceSpec:
    """Metadata and acquisition instructions for one external dataset source."""

    source_id: str
    display_name: str
    url: str
    platform: str
    annotation_format: str
    auth_required: bool
    auth_instructions: str
    env_vars: tuple[str, ...] = ()
    enabled: bool = True
    priority_tier: int = 1
    selective_acquisition: bool = False
    max_samples_recommended: int | None = None
    no_augmentation: bool = False
    exclude_path_patterns: tuple[str, ...] = ()
    quarantined_categories: tuple[str, ...] = ()
    quarantined_raw_labels: tuple[str, ...] = ()
    license_name: str = "pending_verification"
    license_url: str | None = None
    license_verified: bool = False
    license_notes: str = ""
    repo_license_name: str | None = None
    archive_url: str | None = None
    roboflow_workspace: str | None = None
    roboflow_project: str | None = None
    roboflow_version: int | None = None
    roboflow_export_format: str = "coco"
    kaggle_dataset: str | None = None
    hf_dataset: str | None = None
    skip_unlabeled_test_splits: bool = True
    skip_reason: str | None = None
    notes: str = ""


@dataclass(frozen=True)
class RawAnnotation:
    """A single object- or image-level annotation parsed from a source dataset."""

    raw_label: str
    bbox_xywh: tuple[float, float, float, float] | None = None
    area: float | None = None
    normalized_bbox: bool = False
    source_split: str | None = None
    incident_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationInfo:
    """Image file validation and visual quality metrics."""

    is_valid: bool = False
    rejection_reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    size_bytes: int | None = None
    exceeds_upload_limit: bool = False
    extension: str | None = None
    detected_format: str | None = None
    width: int | None = None
    height: int | None = None
    mode: str | None = None
    aspect_ratio: float | None = None
    mean_brightness: float | None = None
    std_contrast: float | None = None
    sharpness_score: float | None = None
    is_blurry: bool = False
    decoder: str | None = None


@dataclass
class ImageRecord:
    """Canonical pipeline record representing one source image."""

    record_id: str
    source_id: str
    relative_path: str  # POSIX path relative to raw_root; never contains local usernames
    filename: str
    source_split: str | None = None
    annotations: list[dict[str, Any]] = field(default_factory=list)
    raw_labels: list[str] = field(default_factory=list)
    mapped_labels: list[str] = field(default_factory=list)
    unmapped_raw_labels: list[str] = field(default_factory=list)
    category: str | None = None
    is_report_category: bool | None = None
    hard_negative_subtype: str | None = None
    label_status: str = "unlabeled_or_unmapped"
    has_target_conflict: bool = False
    conflict_categories: list[str] = field(default_factory=list)
    annotation_qa_status: str = "unreviewed_active"
    annotation_qa_reason: str | None = None
    annotation_qa_reviewed_by: str | None = None
    annotation_qa_notes: str = ""
    source_severity_raw: list[str] = field(default_factory=list)
    source_severity_hint: str | None = None
    severity_label: str | None = None  # ONLY populated when human_verified
    severity_verification_status: str = "unlabeled"
    severity_agreement_status: str | None = None
    severity_reviewed_by: list[str] = field(default_factory=list)
    explicit_incident_id: str | None = None
    sequence_group_key: str | None = None
    base_stem: str | None = None
    is_augmented_variant: bool = False
    augmentation_provenance: str = "verified_original"
    validation: dict[str, Any] = field(default_factory=dict)
    sha256: str | None = None
    dhash: str | None = None
    vhash: str | None = None
    ahash: str | None = None
    thumb_hex: str | None = None
    exact_dup_cluster_id: str | None = None
    is_exact_duplicate_non_canonical: bool = False
    near_dup_cluster_id: str | None = None
    near_dup_anchor_id: str | None = None
    is_near_duplicate_non_canonical: bool = False
    incident_group_id: str | None = None
    split: str = "unassigned"  # train | val | test | pool_unused | quarantined | excluded | unassigned
    exclusion_reason: str | None = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ImageRecord:
        valid_names = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in payload.items() if k in valid_names}
        return cls(**filtered)


@dataclass
class PipelineConfig:
    """Configurable thresholds, quarantine policies, dedup confirmation, and readiness gate."""

    dataset_version: str = "v1"
    seed: int = 42
    split_ratios: dict[str, float] = field(
        default_factory=lambda: {"train": 0.70, "val": 0.15, "test": 0.15}
    )
    target_counts: dict[str, int] = field(
        default_factory=lambda: {
            "POTHOLE": 800,
            "WASTE": 800,
            "STREETLIGHT": 400,
            "OTHER": 600,
        }
    )
    apply_target_caps: bool = True
    drop_exact_duplicates: bool = True
    drop_near_duplicates: bool = False
    drop_augmented_in_eval: bool = True
    exclude_uncertain_augmentations: bool = False
    apply_quarantine_rules: bool = False
    quarantine_conflicting_duplicates: bool = True
    quarantine_ambiguous_streetlight_not_working: bool = False
    streetlight_daytime_brightness_warn: float = 115.0
    source_bias_warning_threshold: float = 0.75
    upload_limit_bytes: int = 5 * 1024 * 1024  # API-CONTRACTS.md photo upload limit
    max_file_bytes: int = 50 * 1024 * 1024
    min_dimension: int = 128
    max_dimension: int = 12000
    min_aspect_ratio: float = 0.25
    max_aspect_ratio: float = 4.0
    allowed_formats: tuple[str, ...] = ("JPEG", "PNG", "WEBP")
    min_brightness_reject: float = 5.0
    min_brightness_warn: float = 20.0
    max_brightness_reject: float = 250.0
    max_brightness_warn: float = 240.0
    min_contrast_reject: float = 3.0
    blur_warn_threshold: float = 15.0
    blur_reject_threshold: float | None = None
    dhash_hamming_threshold: int = 4
    vhash_hamming_threshold: int = 4
    ahash_hamming_threshold: int = 6
    near_dup_min_aspect_similarity: float = 0.85
    near_dup_max_thumb_mad: float = 12.0
    near_dup_min_thumb_corr: float = 0.92
    max_near_dup_cluster_size: int = 25
    multi_target_policy: str = "exclude_for_review"  # "exclude_for_review" | "largest_area"
    include_background_as_other: bool = False
    enforce_readiness_gate: bool = False
    required_categories: tuple[str, ...] = CANONICAL_CATEGORIES
    min_independent_groups_per_class: int = 20
    min_train_per_class: int = 10
    min_val_per_class: int = 2
    min_test_per_class: int = 2

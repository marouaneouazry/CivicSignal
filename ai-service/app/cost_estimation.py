"""Local indicative repair cost estimation in Moroccan Dirhams (MAD).

Design invariants:
- Calculates costs locally and deterministically from a configurable unit-price catalog
  (materials, labor, equipment, transport).
- NEVER invents authoritative Moroccan market prices; explicitly labels synthetic/demonstration
  catalog values (``isDemonstrationEstimate``, ``authoritativeMarketPrices=false``).
- NEVER treats estimates as approved municipal budgets (``approvedBudget=false``,
  ``manualValidationStatus="REQUIRES_MANAGER_REVIEW"``).
- Follows ``API-CONTRACTS.md`` ``CostEstimate{currency,minimum?,maximum?,source?,available}``:
  when measurements or catalog rates are unavailable, returns ``available=false`` omitting bounds.
"""

from __future__ import annotations

import json
import math
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Sequence


def _fmt_mad(value: float) -> str:
    return str(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class CostCatalog:
    """Loaded configurable local unit-price catalog in MAD."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.catalog_version: str = str(payload.get("catalog_version") or "unknown")
        self.currency: str = str(payload.get("currency") or "MAD").upper()
        self.catalog_type: str = str(payload.get("catalog_type") or "DEMONSTRATION_SYNTHETIC")
        self.authoritative_market_prices: bool = bool(payload.get("authoritative_market_prices", False))
        self.disclaimer: str = str(payload.get("disclaimer") or "")
        self.items: dict[str, dict[str, Any]] = dict(payload.get("items") or {})
        self.templates: dict[str, dict[str, Any]] = dict(payload.get("intervention_templates") or {})

    @classmethod
    def load(cls, path: Path) -> CostCatalog:
        if not path.is_file():
            raise FileNotFoundError(f"Cost catalog file not found: {path}")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
            raise ValueError("Invalid cost catalog JSON structure")
        return cls(data)

    @property
    def is_demonstration(self) -> bool:
        return (not self.authoritative_market_prices) or ("DEMO" in self.catalog_type.upper())


class LocalCostEstimator:
    """Deterministic local MAD repair cost calculator backed by a configurable catalog."""

    def __init__(self, catalog: CostCatalog | None, *, allow_demo_fallback: bool = True) -> None:
        self._catalog = catalog
        self._allow_demo_fallback = allow_demo_fallback

    @property
    def catalog(self) -> CostCatalog | None:
        return self._catalog

    def _unavailable(
        self,
        *,
        reasons: Sequence[str],
        intervention_type: str | None = None,
    ) -> dict[str, Any]:
        cat = self._catalog
        return {
            "available": False,
            "currency": cat.currency if cat else "MAD",
            "minimum": None,
            "maximum": None,
            "source": None,
            "catalogVersion": cat.catalog_version if cat else None,
            "catalogType": cat.catalog_type if cat else "UNAVAILABLE",
            "isDemonstrationEstimate": cat.is_demonstration if cat else True,
            "authoritativeMarketPrices": cat.authoritative_market_prices if cat else False,
            "approvedBudget": False,
            "manualValidationStatus": "REQUIRES_MANAGER_REVIEW",
            "interventionType": intervention_type,
            "itemizedBreakdown": [],
            "quantityAssumptions": [],
            "unitPriceAssumptions": [],
            "informationRequiringConfirmation": list(reasons),
        }

    def estimate(
        self,
        *,
        intervention_type: str | None,
        proposed_materials: Sequence[dict[str, Any]] | None = None,
        missing_information: Sequence[str] | None = None,
        category_code: str | None = None,
    ) -> dict[str, Any]:
        """Compute an indicative MAD repair cost range and itemized breakdown."""
        if self._catalog is None:
            return self._unavailable(
                reasons=["Le barème local de coûts unitaires n’est pas configuré."],
                intervention_type=intervention_type,
            )
        if self._catalog.is_demonstration and not self._allow_demo_fallback:
            return self._unavailable(
                reasons=[
                    "Aucun barème municipal vérifié n’est disponible pour estimer ce coût."
                ],
                intervention_type=intervention_type,
            )

        clean_type = (intervention_type or "").strip().upper()
        if not clean_type or clean_type in {"UNKNOWN", "INSPECTION_ONLY"}:
            reasons = list(missing_information or [])
            reasons.append(
                "Les éléments disponibles ne permettent pas de déterminer une intervention chiffrable ; une inspection sur place est requise."
            )
            return self._unavailable(reasons=reasons, intervention_type=clean_type or "UNKNOWN")

        if category_code == "OTHER":
            return self._unavailable(
                reasons=["La catégorie détectée nécessite une qualification municipale préalable avant toute estimation de coût."],
                intervention_type=clean_type,
            )

        template = self._catalog.templates.get(clean_type)
        if template is None:
            return self._unavailable(
                reasons=["Aucun modèle d’intervention chiffrable n’est disponible pour ce type de travaux."],
                intervention_type=clean_type,
            )

        breakdown: list[dict[str, Any]] = []
        qty_assumptions: list[str] = []
        price_assumptions: list[str] = []
        confirm_items: list[str] = list(missing_information or [])

        def _add_line(item_code: str, qty_min: float, qty_max: float, assumption: str) -> bool:
            entry = self._catalog.items.get(item_code) if self._catalog else None
            if entry is None:
                return False
            if not (math.isfinite(qty_min) and math.isfinite(qty_max)) or qty_min <= 0 or qty_max < qty_min:
                return False
            p_min = float(entry["unit_price_min_mad"])
            p_max = float(entry["unit_price_max_mad"])
            line_min = qty_min * p_min
            line_max = qty_max * p_max
            breakdown.append(
                {
                    "costCategory": str(entry["category"]),
                    "itemCode": item_code,
                    "label": str(entry["label"]),
                    "unit": str(entry["unit"]),
                    "quantityMin": round(float(qty_min), 3),
                    "quantityMax": round(float(qty_max), 3),
                    "unitPriceMin": _fmt_mad(p_min),
                    "unitPriceMax": _fmt_mad(p_max),
                    "subtotalMin": _fmt_mad(line_min),
                    "subtotalMax": _fmt_mad(line_max),
                    "assumption": assumption,
                }
            )
            qty_assumptions.append(f"{entry['label']}: {qty_min:g}–{qty_max:g} {entry['unit']} ({assumption})")
            price_assumptions.append(
                f"{entry['label']}: {_fmt_mad(p_min)}–{_fmt_mad(p_max)} {self._catalog.currency}/{entry['unit']} "
                f"({self._catalog.catalog_type})"
            )
            return True

        # 1. Match Gemini-proposed materials against the local catalog (never let Gemini invent prices!)
        matched_material = False
        for mat in (proposed_materials or []):
            code = str(mat.get("item_code") or "").strip()
            q_min = float(mat.get("estimated_quantity_min") or 0.0)
            q_max = float(mat.get("estimated_quantity_max") or 0.0)
            basis = str(mat.get("evidence_basis") or "Estimé à partir de la photo ; à confirmer sur place").strip()
            if code and q_min > 0 and q_max >= q_min:
                if _add_line(code, q_min, q_max, basis):
                    matched_material = True
                else:
                    confirm_items.append(
                        "Un matériau proposé ne figure pas dans le barème local et n’a pas été inclus dans l’estimation."
                    )

        # If no valid catalog material quantity was supported by evidence, apply template default material
        # ONLY with an explicit unmeasured-assumption warning (or return unavailable if demo fallback disabled).
        if not matched_material:
            default_mat = template.get("default_material")
            if isinstance(default_mat, dict):
                _add_line(
                    str(default_mat["item_code"]),
                    float(default_mat["qty_min"]),
                    float(default_mat["qty_max"]),
                    str(default_mat["assumption"]),
                )
                confirm_items.append(
                    "Les dimensions exactes n’étant pas mesurables sur la photo, des quantités indicatives par défaut ont été utilisées."
                )

        # 2. Add labor, equipment, and transport lines from template
        for base in template.get("base_lines", []):
            _add_line(
                str(base["item_code"]),
                float(base["qty_min"]),
                float(base["qty_max"]),
                str(base["assumption"]),
            )

        if not breakdown:
            return self._unavailable(
                reasons=["Impossible de calculer une estimation indicative à partir des éléments disponibles."],
                intervention_type=clean_type,
            )

        total_min = sum(float(line["subtotalMin"]) for line in breakdown)
        total_max = sum(float(line["subtotalMax"]) for line in breakdown)

        if self._catalog.is_demonstration:
            confirm_items.append(
                "Estimation indicative de démonstration basée sur des prix unitaires synthétiques — ne reflète pas des tarifs officiels et ne constitue pas un budget approuvé."
            )
        confirm_items.append("Une vérification par le gestionnaire municipal et un relevé sur place sont requis avant toute budgétisation.")

        source_label = (
            f"local_catalog:{self._catalog.catalog_version} ({self._catalog.catalog_type.lower()})"
        )
        return {
            "available": True,
            "currency": self._catalog.currency,
            "minimum": _fmt_mad(total_min),
            "maximum": _fmt_mad(total_max),
            "source": source_label,
            "catalogVersion": self._catalog.catalog_version,
            "catalogType": self._catalog.catalog_type,
            "isDemonstrationEstimate": self._catalog.is_demonstration,
            "authoritativeMarketPrices": self._catalog.authoritative_market_prices,
            "approvedBudget": False,
            "manualValidationStatus": "REQUIRES_MANAGER_REVIEW",
            "interventionType": clean_type,
            "interventionLabel": str(template.get("label") or clean_type),
            "itemizedBreakdown": breakdown,
            "quantityAssumptions": qty_assumptions,
            "unitPriceAssumptions": price_assumptions,
            "informationRequiringConfirmation": list(dict.fromkeys(confirm_items)),
        }

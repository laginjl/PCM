"""The representational frame: every rule that decides a score apart from performance.

PCM Version 2, Chapter 16 and Articles 17 to 22. A frame is immutable. Changing any value
means issuing a new version that takes effect from the next cycle (Articles 22 and 25).
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field

CLINICAL, SAFETY, OPERATIONS, FINANCE, EXPERIENCE = "clinical", "safety", "operations", "finance", "experience"
PILLARS = (CLINICAL, SAFETY, OPERATIONS, FINANCE, EXPERIENCE)  # Article 7: fixed, five, no more
PILLAR_LABELS = {
    CLINICAL: "Clinical Quality Outcomes",
    SAFETY: "Safety and Governance",
    OPERATIONS: "Operational Efficiency",
    FINANCE: "Financial Stability",
    EXPERIENCE: "Patient and Staff Experience",
}

CRITICAL_CARE, WARD, CLINICAL_SUPPORT, NON_CLINICAL = "critical_care", "ward", "clinical_support", "non_clinical"
CLINICAL_UNIT_TYPES = frozenset({CRITICAL_CARE, WARD, CLINICAL_SUPPORT})


@dataclass(frozen=True)
class Frame:
    """Scoring constants. Every default below is marked provisional in the Charter."""

    version: str = "GGB-2.0-P1"
    status: str = "provisional"  # becomes "approved" only after the Article 18 sign off
    epsilon: float = 0.05  # Article 17, second rule
    pillar_floor: Mapping[str, float] = field(default_factory=lambda: {
        SAFETY: 0.60, CLINICAL: 0.50, OPERATIONS: 0.40, FINANCE: 0.40, EXPERIENCE: 0.40})
    pillar_cap: Mapping[str, float] = field(default_factory=lambda: {
        SAFETY: 0.69, CLINICAL: 0.69, OPERATIONS: 0.84, FINANCE: 0.84, EXPERIENCE: 0.84})
    # Article 17, third rule. The Charter states no minimum for non clinical units (open question OQ-05).
    safety_minimum: Mapping[str, float] = field(default_factory=lambda: {
        CRITICAL_CARE: 0.30, WARD: 0.20, CLINICAL_SUPPORT: 0.20})
    on_track: float = 0.85
    watch: float = 0.70
    completeness_minimum: float = 0.80  # Article 12
    interval_confidence: float = 0.90  # Article 18, step 1
    tier_widening: Mapping[int, float] = field(default_factory=lambda: {1: 0.0, 2: 0.0, 3: 0.10, 4: 0.20})
    adjustment_minimum: float = 0.5  # Article 20
    adjustment_maximum: float = 2.0
    containment_hours: int = 24  # Article 8
    review_days: int = 7
    small_group: int = 20  # Article 15

    def to_dict(self) -> dict:
        d = asdict(self)
        d["tier_widening"] = {str(k): v for k, v in self.tier_widening.items()}
        return d

    @classmethod
    def from_dict(cls, d: Mapping) -> Frame:
        d = dict(d)
        d["tier_widening"] = {int(k): v for k, v in d["tier_widening"].items()}
        return cls(**d)

    def fingerprint(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()


def weight_errors(weights: Mapping[str, float], unit_type: str, frame: Frame,
                  not_applicable: frozenset[str] = frozenset()) -> list[str]:
    """Why a set of pillar weights is not admissible (Chapter 13.3, Articles 17 and 19)."""
    errors = []
    unknown = set(weights) - set(PILLARS)
    if unknown:
        errors.append("Only the five PCM pillars can carry a weight.")
    needed = [p for p in PILLARS if p not in not_applicable]
    if any(not (weights.get(p, 0) > 0) for p in needed):
        errors.append("Every applicable pillar needs a weight above zero.")
    if abs(sum(weights.get(p, 0) for p in PILLARS) - 1) > 1e-6:
        errors.append("The weights must add up to 100%.")
    minimum = frame.safety_minimum.get(unit_type, 0.0)
    if weights.get(SAFETY, 0) + 1e-9 < minimum:
        errors.append(f"Safety must carry at least {minimum:.0%} for this kind of unit.")
    if SAFETY in not_applicable and unit_type in CLINICAL_UNIT_TYPES:
        errors.append("Safety can never be marked not applicable for a clinical unit.")
    return errors

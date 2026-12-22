"""PCM v2.0 scoring engine: Gate, Grade and Band.

Pure functions with no database access, so every score can be recomputed
and tested in isolation. The rules implement the "PCM v2.0 - Unified
Framework and PrecisionGate Blueprint" proposal. Values marked
DEFAULT below are founder decisions that are still open (see
docs/DECISIONS.md).
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TypedDict

PILLARS = ("safety", "clinical", "operations", "experience", "finance")
PILLAR_LABELS = {
    "safety": "Safety and Governance",
    "clinical": "Clinical Quality Outcomes",
    "operations": "Operational Efficiency",
    "experience": "Patient and Staff Experience",
    "finance": "Financial Stability",
}

# DEFAULT (decision 8): lower bound for a pillar value in the geometric mean.
GEOMETRIC_FLOOR = 0.01
# DEFAULT (decision 3): minimum safety weight per department template.
SAFETY_WEIGHT_FLOOR = {"critical_care": 0.30, "clinical_ward": 0.20, "clinical_support": 0.20, "non_clinical": 0.0}
# DEFAULT (decision 4): critical-event deadlines. Hospitals may shorten, never lengthen.
CONTAINMENT_DEADLINE = timedelta(hours=24)
REVIEW_DEADLINE = timedelta(days=7)
# DEFAULT: completeness below this greys the grade out as "not reliable".
RELIABLE_COMPLETENESS = 0.80

# DEFAULT: verdict tiers for a grade. Shown with an icon and a word, never colour alone.
class Tier(TypedDict):
    key: str
    label: str
    min: float


TIERS: list[Tier] = [
    {"key": "strong", "label": "On track", "min": 85},
    {"key": "watch", "label": "Watch", "min": 70},
    {"key": "act", "label": "Act now", "min": 0},
]


def tier(grade: float | None) -> str | None:
    """Verdict tier for a grade (None when there is no grade)."""
    if grade is None:
        return None
    return next(t["key"] for t in TIERS if grade >= t["min"])


# ---------------------------------------------------------------- KPI level

def normalise(value: float, target: float, floor: float) -> float:
    """Map a KPI value to 0..1: target scores 1, floor scores 0, linear between.

    Works for higher-is-better (target > floor) and lower-is-better
    (target < floor) KPIs alike.
    """
    if target == floor:
        raise ValueError("target and floor must differ")
    x = (value - floor) / (target - floor)
    return min(1.0, max(0.0, x))


@dataclass
class KpiResult:
    """One KPI's state for a period."""

    kpi_id: int
    pillar: str
    weight: float
    state: str  # submitted | overdue | not_applicable | not_due | insufficient
    value: float | None = None
    x: float | None = None  # normalised value, set only when scored
    trust_tier: int = 3
    volume: int = 0


def kpi_state(volume: int, min_volume: int, *, not_applicable: bool = False, due: bool = True) -> str:
    if not_applicable:
        return "not_applicable"
    if volume == 0:
        return "overdue" if due else "not_due"
    if volume < min_volume:
        return "insufficient"
    return "submitted"


# ------------------------------------------------------------- department

def pillar_values(kpis: Iterable[KpiResult]) -> dict[str, float]:
    """Weighted mean of scored KPI values within each pillar."""
    sums: dict[str, float] = {}
    weights: dict[str, float] = {}
    for k in kpis:
        if k.state != "submitted" or k.x is None or k.weight <= 0:
            continue
        sums[k.pillar] = sums.get(k.pillar, 0.0) + k.weight * k.x
        weights[k.pillar] = weights.get(k.pillar, 0.0) + k.weight
    return {p: sums[p] / weights[p] for p in sums}


def geometric_grade(values: Mapping[str, float], weights: Mapping[str, float]) -> float | None:
    """Weighted geometric mean over the pillars present, scaled to 0..100.

    Weights are renormalised over the pillars that have a value, so an
    approved not-applicable pillar drops out without needing a zero weight.
    """
    present = [p for p in values if weights.get(p, 0) > 0]
    if not present:
        return None
    total = sum(weights[p] for p in present)
    log_sum = sum(weights[p] / total * math.log(max(values[p], GEOMETRIC_FLOOR)) for p in present)
    return 100.0 * math.exp(log_sum)


def completeness(kpis: Iterable[KpiResult]) -> float | None:
    """Share of applicable, due KPIs that have data this period."""
    counted = [k for k in kpis if k.state in ("submitted", "insufficient", "overdue")]
    if not counted:
        return None
    present = sum(1 for k in counted if k.state != "overdue")
    return present / len(counted)


def band(grade: float | None, kpis: list[KpiResult], comp: float | None) -> tuple[float, float] | None:
    """Uncertainty band around a grade.

    DEFAULT heuristic (to be calibrated in the pilot): a 2-point base,
    widened by missing data, low-trust data (tiers 3-4) and low volume.
    """
    if grade is None:
        return None
    scored = [k for k in kpis if k.state == "submitted"]
    low_trust = (sum(1 for k in scored if k.trust_tier >= 3) / len(scored)) if scored else 1.0
    small = (sum(1 for k in scored if k.volume < 10) / len(scored)) if scored else 1.0
    half = 2.0 + (1.0 - (comp if comp is not None else 0.0)) * 20.0 + low_trust * 4.0 + small * 4.0
    return max(0.0, grade - half), min(100.0, grade + half)


def check_weights(weights: Mapping[str, float], template: str) -> list[str]:
    """Validation errors for a department's pillar weights."""
    errors = []
    if any(w < 0 for w in weights.values()):
        errors.append("Weights cannot be negative.")
    total = sum(weights.values())
    if total <= 0:
        errors.append("At least one pillar needs a positive weight.")
        return errors
    floor = SAFETY_WEIGHT_FLOOR.get(template, 0.0)
    if weights.get("safety", 0) / total + 1e-9 < floor:
        errors.append(f"Safety weight must be at least {floor:.0%} for this department type.")
    return errors


# ------------------------------------------------------------------- gate

@dataclass
class CriticalEvent:
    occurred_at: datetime
    contained_at: datetime | None = None
    reviewed_at: datetime | None = None
    containment_deadline: timedelta = CONTAINMENT_DEADLINE
    review_deadline: timedelta = REVIEW_DEADLINE

    def status(self, now: datetime) -> str:
        """closed | open | breach."""
        if self.contained_at and self.reviewed_at:
            return "closed"
        if self.contained_at is None and now > self.occurred_at + self.containment_deadline:
            return "breach"
        if self.reviewed_at is None and now > self.occurred_at + self.review_deadline:
            return "breach"
        return "open"


@dataclass
class Gate:
    open: int = 0
    breach: int = 0
    events_this_period: int = 0

    @property
    def status(self) -> str:
        if self.breach:
            return "breach"
        if self.open:
            return "open"
        return "clear"

    def __add__(self, other: Gate) -> Gate:
        return Gate(self.open + other.open, self.breach + other.breach,
                    self.events_this_period + other.events_this_period)


def gate_for(events: Iterable[CriticalEvent], now: datetime, period_start: datetime | None = None) -> Gate:
    g = Gate()
    for e in events:
        s = e.status(now)
        if s == "open":
            g.open += 1
        elif s == "breach":
            g.breach += 1
        if period_start is None or e.occurred_at >= period_start:
            g.events_this_period += 1
    return g


# ------------------------------------------------------------------ units

@dataclass
class UnitScore:
    unit_id: int
    name: str
    pillars: dict[str, float]
    grade: float | None
    band: tuple[float, float] | None
    completeness: float | None
    gate: Gate
    kpis: list[KpiResult] = field(default_factory=list)
    children: list[UnitScore] = field(default_factory=list)

    @property
    def reliable(self) -> bool:
        return self.completeness is not None and self.completeness >= RELIABLE_COMPLETENESS


def score_department(unit_id: int, name: str, kpis: list[KpiResult], weights: Mapping[str, float],
                     gate: Gate) -> UnitScore:
    pv = pillar_values(kpis)
    grade = geometric_grade(pv, weights)
    comp = completeness(kpis)
    return UnitScore(unit_id, name, pv, grade, band(grade, kpis, comp), comp, gate, kpis)


def roll_up(unit_id: int, name: str, children: list[UnitScore], weights: Mapping[str, float],
            lambdas: Mapping[int, Mapping[str, float]], own_gate: Gate | None = None) -> UnitScore:
    """Combine children pillar by pillar with lambda weights, then grade.

    The parent's grade is NOT an average of child grades. Gate counts add
    up, so any breach anywhere below is visible at the parent.
    """
    pv: dict[str, float] = {}
    for p in PILLARS:
        num = den = 0.0
        for c in children:
            if p in c.pillars:
                lam = lambdas.get(c.unit_id, {}).get(p, 1.0)
                if lam <= 0:
                    raise ValueError("Every child needs a positive lambda in each pillar that applies to it.")
                num += lam * c.pillars[p]
                den += lam
        if den:
            pv[p] = num / den
    grade = geometric_grade(pv, weights)
    gate = sum((c.gate for c in children), own_gate or Gate())
    comps = [c.completeness for c in children if c.completeness is not None]
    comp = sum(comps) / len(comps) if comps else None
    if grade is None:
        b = None
    else:
        # DEFAULT: children's uncertainties combine like independent errors, so a
        # parent built from many units is surer than any one of them:
        # half = sqrt(sum((w_i * h_i)^2)) / sum(w_i), with w_i the child's mean lambda.
        # A 1-point floor allows for errors the units share. Calibrate in the pilot.
        parts = []
        for c in children:
            if c.band:
                child_lambdas = lambdas.get(c.unit_id, {})
                w = sum(child_lambdas.get(p, 1.0) for p in c.pillars) / len(c.pillars) if c.pillars else 1.0
                parts.append((w, (c.band[1] - c.band[0]) / 2))
        tw = sum(w for w, _ in parts)
        half = max(1.0, math.sqrt(sum((w * h) ** 2 for w, h in parts)) / tw) if tw else 10.0
        b = (max(0.0, grade - half), min(100.0, grade + half))
    return UnitScore(unit_id, name, pv, grade, b, comp, gate, [], children)


def rank_worst_first(units: list[UnitScore], shortfall: Mapping[int, float] | None = None) -> list[UnitScore]:
    """Gate first, then distance below own targets, then grade."""
    order = {"breach": 0, "open": 1, "clear": 2}
    shortfall = shortfall or {}
    return sorted(units, key=lambda u: (order[u.gate.status], -shortfall.get(u.unit_id, 0.0),
                                        u.grade if u.grade is not None else 101.0))


def shortfall(unit: UnitScore) -> float:
    """Mean shortfall of scored KPIs from full marks (0 = all on target)."""
    xs = [k.x for k in unit.kpis if k.state == "submitted" and k.x is not None]
    if not xs:
        return 0.0
    return sum(1 - x for x in xs) / len(xs)

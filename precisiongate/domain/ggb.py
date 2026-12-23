"""The PCM Gate Grade Band method (GGB): Chapter 13 and Articles 17 to 21.

Deterministic, free of side effects and independent of the interface and of any AI component.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from .frame import PILLARS, Frame
from .measure import Evaluated

CLEAR, OPEN, BREACH = "clear", "open", "breach"
ON_TRACK, WATCH, ACT_NOW = "on_track", "watch", "act_now"
VERDICT_LABELS = {ON_TRACK: "On track", WATCH: "Watch", ACT_NOW: "Act now"}


@dataclass(frozen=True)
class GateCount:
    """Gate with counts. Counts add up the hierarchy (Article 20)."""

    breaches: int = 0
    open_events: int = 0

    @property
    def status(self) -> str:
        return BREACH if self.breaches else OPEN if self.open_events else CLEAR

    @property
    def compliant(self) -> int:
        """K(u): 0 in breach, 1 when open or clear."""
        return 0 if self.breaches else 1

    def __add__(self, other: GateCount) -> GateCount:
        return GateCount(self.breaches + other.breaches, self.open_events + other.open_events)


@dataclass(frozen=True)
class Grade:
    value: float  # A(u), 0 to 1, after the floor rule
    uncapped: float  # the weighted geometric mean before the floor rule
    capped_by: tuple[str, ...]  # pillars whose floor set the cap that applied

    @property
    def points(self) -> float:
        return 100 * self.value


@dataclass(frozen=True)
class Result:
    """What every unit at every level carries, always together (Article 17)."""

    gate: GateCount
    grade: Grade | None  # None when an applicable pillar has no evidence: never a default value
    band: tuple[float, float]
    pillars: Mapping[str, float]
    pillars_low: Mapping[str, float]
    pillars_high: Mapping[str, float]
    due: int
    received: int
    not_applicable: frozenset[str] = frozenset()
    capped_below: int = 0  # units beneath this one held down by the floor rule (display only)

    @property
    def completeness(self) -> float:
        return self.received / self.due if self.due else 0.0

    def reliable(self, frame: Frame) -> bool:
        return self.grade is not None and self.due > 0 and self.completeness + 1e-9 >= frame.completeness_minimum

    @property
    def missing_pillars(self) -> tuple[str, ...]:
        return tuple(p for p in PILLARS if p not in self.not_applicable and p not in self.pillars)


def grade(pillars: Mapping[str, float], weights: Mapping[str, float], frame: Frame) -> Grade:
    """Formulas (1) and (2) of Chapter 13. Weights of absent pillars are shared out in proportion."""
    if not pillars or any(not (weights.get(p, 0) > 0) for p in pillars):
        raise ValueError("Every pillar in the grade needs a weight above zero")
    total = math.fsum(weights[p] for p in pillars)
    raw = math.exp(math.fsum(weights[p] / total * math.log(max(x, frame.epsilon)) for p, x in pillars.items()))
    raw = min(1.0, raw)
    below = [p for p in pillars if pillars[p] < frame.pillar_floor[p]]
    cap = min((frame.pillar_cap[p] for p in below), default=1.0)
    if cap >= raw:
        return Grade(raw, raw, ())
    return Grade(cap, raw, tuple(p for p in below if frame.pillar_cap[p] == cap))


def verdict(g: Grade | None, frame: Frame) -> str | None:
    if g is None:
        return None
    # Compare on the 0 to 1 scale with a rounding guard, so 0.85 computed as 0.8499999 is still On track.
    x = g.value + 1e-9
    return ON_TRACK if x >= frame.on_track else WATCH if x >= frame.watch else ACT_NOW


def _pillar_means(items: Iterable[Evaluated], pick: Callable[[Evaluated], float | None]) -> dict[str, float]:
    total: dict[str, float] = {}
    share: dict[str, float] = {}
    for k in items:
        x = pick(k)
        if x is None:
            continue
        if not k.weight > 0:
            raise ValueError(f"KPI {k.key} needs a weight above zero")
        total[k.pillar] = total.get(k.pillar, 0.0) + k.weight * x
        share[k.pillar] = share.get(k.pillar, 0.0) + k.weight
    return {p: total[p] / share[p] for p in PILLARS if p in total}


def _bounds(k: Evaluated) -> tuple[float, float] | None:
    """Lower and upper value of one KPI (Article 18, steps 1 to 3).

    A KPI that is due but missing enters at 0 and 1. A KPI below its minimum volume is not scored; it
    also enters at 0 and 1, which keeps the grade inside its own band (assumption AS-03).
    """
    if not k.due:
        return None
    if k.scored:
        return k.low, k.high  # type: ignore[return-value]
    return 0.0, 1.0


def score_unit(items: Sequence[Evaluated], weights: Mapping[str, float], gate: GateCount, frame: Frame,
               not_applicable: frozenset[str] = frozenset()) -> Result:
    """Score a unit at the bottom of the tree from its own KPIs."""
    items = [k for k in items if k.pillar not in not_applicable]
    mid = _pillar_means(items, lambda k: k.attainment if k.scored else None)
    low = _pillar_means(items, lambda k: b[0] if (b := _bounds(k)) else None)
    high = _pillar_means(items, lambda k: b[1] if (b := _bounds(k)) else None)
    due = [k for k in items if k.due]
    received = sum(1 for k in due if k.applicability == "submitted")
    return _assemble(mid, low, high, weights, gate, len(due), received, frame, not_applicable, 0)


def _assemble(mid: dict, low: dict, high: dict, weights: Mapping[str, float], gate: GateCount, due: int, received: int,
              frame: Frame, na: frozenset[str], capped_below: int) -> Result:
    applicable = [p for p in PILLARS if p not in na]
    # A pillar with nothing due at all has unknown standing: 0 to 1, never a default (Article 12).
    low = {p: low.get(p, 0.0) for p in applicable}
    high = {p: high.get(p, 1.0) for p in applicable}
    g = grade(mid, weights, frame) if all(p in mid for p in applicable) else None
    band = grade(low, weights, frame).points, grade(high, weights, frame).points
    return Result(gate, g, band, mid, low, high, due, received, na, capped_below)


def reweight(r: Result, weights: Mapping[str, float], frame: Frame) -> Result:
    """The same pillar profile under other weights, for a comparison on common weights (Article 19)."""
    return _assemble(dict(r.pillars), dict(r.pillars_low), dict(r.pillars_high), weights, r.gate, r.due, r.received, frame,
                     r.not_applicable, r.capped_below)


@dataclass(frozen=True)
class Child:
    result: Result
    activity: float  # in the parent's common activity unit
    adjustment: float = 1.0


def roll_up(children: Sequence[Child], weights: Mapping[str, float], frame: Frame, own_gate: GateCount | None = None,
            adjusted: bool = True) -> Result:
    """Score a parent (Chapter 15, Article 20): pillar by pillar, never by averaging grades."""
    if not children:
        raise ValueError("A parent needs at least one child")
    for c in children:
        if not c.activity > 0:
            raise ValueError("Every child needs activity above zero")
        if not frame.adjustment_minimum <= c.adjustment <= frame.adjustment_maximum:
            raise ValueError("Adjustments must lie between 0.5 and 2")

    def combine(pick: Callable[[Result], Mapping[str, float]]) -> dict[str, float]:
        out = {}
        for p in PILLARS:
            pairs = [(c.activity * (c.adjustment if adjusted else 1.0), pick(c.result)[p])
                     for c in children if p in pick(c.result)]
            if pairs:
                out[p] = math.fsum(w * x for w, x in pairs) / math.fsum(w for w, _ in pairs)
        return out

    na = frozenset.intersection(*(c.result.not_applicable for c in children))
    gate = sum((c.result.gate for c in children), own_gate or GateCount())
    capped = sum(c.result.capped_below + (1 if c.result.grade and c.result.grade.capped_by else 0) for c in children)
    return _assemble(combine(lambda r: r.pillars), combine(lambda r: r.pillars_low), combine(lambda r: r.pillars_high),
                     weights, gate, sum(c.result.due for c in children), sum(c.result.received for c in children),
                     frame, na, capped)


# ------------------------------------------------------------------ ordering

def standing_key(r: Result) -> tuple[int, float]:
    """Rule (3): gate first, grade second. Open and clear stand level. Larger is better."""
    return r.gate.compliant, round(r.grade.value, 12) if r.grade else -1.0


def attention_key(r: Result) -> tuple[int, float]:
    """What needs action: breaches, then open events, then the lowest grades. Smaller comes first."""
    return {BREACH: 0, OPEN: 1, CLEAR: 2}[r.gate.status], r.grade.value if r.grade else -1.0


def meaningful_difference(a: Result, b: Result) -> bool:
    """Article 18: a difference that lies inside both bands is not meaningful."""
    if a.grade is None or b.grade is None:
        return False
    x, y = a.grade.points, b.grade.points
    inside = a.band[0] <= y <= a.band[1] and b.band[0] <= x <= b.band[1]
    return x != y and not inside


# --------------------------------------------------------------- sensitivity

@dataclass(frozen=True)
class Sensitivity:
    """Does a ranking hold under other reasonable weights? (Article 19, condition F5)"""

    schemes: int
    same_order: int
    rank_range: Mapping[str, tuple[int, int]] = field(default_factory=dict)

    @property
    def holds(self) -> bool:
        return self.schemes == self.same_order


def alternative_weights(weights: Mapping[str, float], safety_minimum: float, step: float = 0.25) -> list[dict[str, float]]:
    """Move each pillar weight up and down by a quarter of itself and rescale the rest.

    The size of the step is a proposal (assumption AS-07). Sets under the safety minimum are left out.
    """
    out = []
    for p in weights:
        for sign in (1, -1):
            w = {q: v * (1 + sign * step) if q == p else v for q, v in weights.items()}
            total = sum(w.values())
            w = {q: v / total for q, v in w.items()}
            if w.get("safety", 0.0) + 1e-9 >= safety_minimum:
                out.append(w)
    return out


def ranking_sensitivity(results: Mapping[str, Result], weights: Mapping[str, float], frame: Frame,
                        safety_minimum: float = 0.0) -> Sensitivity:
    def order(w: Mapping[str, float]) -> list[str]:
        rows = {k: (r.gate.compliant, round(grade(r.pillars, w, frame).value, 12) if r.grade else -1.0)
                for k, r in results.items()}
        return sorted(rows, key=lambda k: (rows[k], k), reverse=True)

    base = order(weights)
    ranks = {k: [base.index(k) + 1] for k in results}
    same = 0
    alts = alternative_weights(weights, safety_minimum)
    for w in alts:
        o = order(w)
        same += o == base
        for i, k in enumerate(o, 1):
            ranks[k].append(i)
    return Sensitivity(len(alts), same, {k: (min(v), max(v)) for k, v in ranks.items()})

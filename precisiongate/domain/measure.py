"""From data to a measured construct, and from a construct to an evaluation.

Chapters 7 to 9 and Articles 11, 12 and 15. The construct is a number, the evaluation is a verdict:
the two are different types here so that neither can stand in for the other.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import median

from .frame import Frame
from .intervals import median_order, poisson_exact, wilson

PROPORTION, COUNT_RATE, TIME_MEDIAN, VALUE = "proportion", "count_rate", "time_median", "value"
MEASURE_KINDS = {
    PROPORTION: "Share of cases (numerator out of denominator)",
    COUNT_RATE: "Events for each unit of exposure",
    TIME_MEDIAN: "Median of individual times",
    VALUE: "Single figure from a system of record",
}

BELOW_FLOOR, BETWEEN, AT_TARGET = "below_floor", "between", "at_target"
STATE_LABELS = {BELOW_FLOOR: "Below floor", BETWEEN: "Between floor and target", AT_TARGET: "At or beyond target"}

SUBMITTED, NOT_SUBMITTED, NOT_APPLICABLE, PENDING = "submitted", "not_submitted", "not_applicable", "pending"
APPLICABILITY_LABELS = {SUBMITTED: "Submitted", NOT_SUBMITTED: "Not submitted",
                        NOT_APPLICABLE: "Approved as not applicable", PENDING: "Pending, not yet due"}


@dataclass(frozen=True)
class Construct:
    """A measured construct: the number a metric specification produces, with its interval."""

    value: float
    n: float  # denominator, exposure or number of values
    low: float
    high: float
    interval_method: str


def measure(kind: str, data: Mapping[str, float | Sequence[float]], multiplier: float, frame: Frame) -> Construct:
    """Apply a metric specification to its data elements."""
    c = frame.interval_confidence
    if kind == PROPORTION:
        num, den = float(data["numerator"]), float(data["denominator"])  # type: ignore[arg-type]
        lo, hi = wilson(num, den, c)
        return Construct(num / den * multiplier, den, lo * multiplier, hi * multiplier, "Wilson")
    if kind == COUNT_RATE:
        num, den = float(data["numerator"]), float(data["denominator"])  # type: ignore[arg-type]
        if den <= 0:
            raise ValueError("The exposure must be above zero")
        lo, hi = poisson_exact(int(num), c)
        return Construct(num / den * multiplier, den, lo / den * multiplier, hi / den * multiplier, "Exact Poisson")
    if kind == TIME_MEDIAN:
        values = [float(v) for v in data["values"]]  # type: ignore[union-attr]
        lo, hi = median_order(values, c)
        return Construct(float(median(values)), len(values), lo, hi, "Median order statistics")
    if kind == VALUE:
        v = float(data["value"])  # type: ignore[arg-type]
        return Construct(v, 1, v, v, "None: no sampling interval defined")
    raise ValueError(f"Unknown kind of measure: {kind}")


def attainment(value: float, floor: float, target: float) -> float:
    """Graded position: 0 at the floor, 1 at the target, in a straight line between (Article 15)."""
    if floor == target:
        raise ValueError("Floor and target must differ")
    return min(1.0, max(0.0, (value - floor) / (target - floor)))


def performance_state(value: float, floor: float, target: float) -> str:
    higher = target > floor
    if (value >= target) if higher else (value <= target):
        return AT_TARGET
    if (value < floor) if higher else (value > floor):
        return BELOW_FLOOR
    return BETWEEN


@dataclass(frozen=True)
class Evaluated:
    """One KPI in one cycle, ready for the scoring engine."""

    key: str
    pillar: str
    weight: float
    applicability: str
    attainment: float | None = None
    low: float | None = None
    high: float | None = None
    trust_tier: int = 1
    too_few: bool = False
    state: str | None = None

    @property
    def due(self) -> bool:
        return self.applicability in (SUBMITTED, NOT_SUBMITTED)

    @property
    def scored(self) -> bool:
        return self.applicability == SUBMITTED and not self.too_few and self.attainment is not None


def evaluate(key: str, pillar: str, weight: float, construct: Construct, floor: float, target: float,
             trust_tier: int, minimum_volume: float, frame: Frame) -> Evaluated:
    """Apply a standard to a KPI. Lower trust tiers widen the interval (Article 18, step 2)."""
    x = attainment(construct.value, floor, target)
    ends = sorted((attainment(construct.low, floor, target), attainment(construct.high, floor, target)))
    widen = frame.tier_widening[trust_tier]
    low, high = max(0.0, min(ends[0], x) - widen), min(1.0, max(ends[1], x) + widen)
    too_few = construct.n < minimum_volume
    return Evaluated(key, pillar, weight, SUBMITTED, x, low, high, trust_tier, too_few,
                     performance_state(construct.value, floor, target))

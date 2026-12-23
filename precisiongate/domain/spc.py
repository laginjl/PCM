"""Statistical process control (Article 13).

STATUS: provisional. The method for each indicator is chosen and approved by a person and stored in
its metric specification; this module never guesses a chart from the shape of the data. The rule set
and the 12 point baseline wait for the healthcare statistician's review.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import fmean, median

METHODS = {
    "p": "p chart: share of cases, limits follow the denominator",
    "u": "u chart: events for each unit of exposure",
    "c": "c chart: event counts with equal exposure",
    "xmr": "XmR chart: single figures, limits from the moving range",
    "run": "Run chart: median only, for very low volume",
}
RULE_SET = "PG-SPC-1 (provisional)"
RUN_LENGTH = 8
BASELINE = 12


@dataclass(frozen=True)
class Point:
    label: str
    value: float
    n: float = 1.0


@dataclass(frozen=True)
class Signal:
    index: int
    rule: str
    favourable: bool
    reason: str


@dataclass(frozen=True)
class Chart:
    method: str
    centre: float | None
    lower: list[float | None]
    upper: list[float | None]
    signals: list[Signal] = field(default_factory=list)
    note: str = ""

    def at(self, index: int) -> list[Signal]:
        return [s for s in self.signals if s.index == index]


def analyse(points: Sequence[Point], method: str, higher_is_better: bool, scale: float = 1.0,
            baseline: int = BASELINE) -> Chart:
    """Limits from the first `baseline` points, signals over the whole series.

    `scale` is the multiplier of the specification (100 for a percentage, 1,000 for a rate).
    """
    if method not in METHODS:
        raise ValueError(f"Unknown control chart method: {method}")
    n = len(points)
    blank: list[float | None] = [None] * n
    if n < baseline:
        return Chart(method, None, blank, blank, [], f"Needs {baseline} periods for a baseline; {n} so far.")
    base = points[:baseline]
    lower, upper = list(blank), list(blank)
    if method == "run":
        centre = median(p.value for p in base)
    elif method == "xmr":
        centre = fmean(p.value for p in base)
        spread = 2.66 * fmean(abs(b.value - a.value) for a, b in zip(base, base[1:], strict=False))
        lower, upper = [centre - spread] * n, [centre + spread] * n
    else:
        exposure = math.fsum(p.n for p in base)
        centre = math.fsum(p.value * p.n for p in base) / exposure
        q = centre / scale
        for i, p in enumerate(points):
            variance = max(0.0, q * (1 - q)) / p.n if method == "p" else q / p.n
            half = 3 * math.sqrt(variance) * scale
            lower[i] = max(0.0, centre - half)
            upper[i] = min(scale, centre + half) if method == "p" else centre + half

    signals = []
    run, side = 0, 0
    for i, p in enumerate(points):
        lo, hi = lower[i], upper[i]
        if lo is not None and hi is not None and (p.value > hi + 1e-12 or p.value < lo - 1e-12):
            up = p.value > hi
            signals.append(Signal(i, "limit", up == higher_is_better,
                                  f"{p.label}: {p.value:.4g} is {'above the upper' if up else 'below the lower'} "
                                  f"control limit of {hi if up else lo:.4g}."))
        s = (p.value > centre) - (p.value < centre)
        run = run + 1 if s and s == side else (1 if s else 0)
        side = s
        if run == RUN_LENGTH:
            signals.append(Signal(i, "run", (s > 0) == higher_is_better,
                                  f"{p.label}: {RUN_LENGTH} periods in a row "
                                  f"{'above' if s > 0 else 'below'} the usual level of {centre:.4g}."))
    return Chart(method, centre, lower, upper, signals)


def effect_confirmed(points: Sequence[Point], method: str, higher_is_better: bool, acted_after: int,
                     scale: float = 1.0) -> Signal | None:
    """Article 29: has measuring again shown the intended effect as a signal?

    Limits come only from periods up to and including `acted_after` (an index), so the action
    cannot move its own yardstick.
    """
    if acted_after + 1 < BASELINE:
        return None  # not enough history to know what ordinary variation looks like
    chart = analyse(points, method, higher_is_better, scale, baseline=acted_after + 1)
    return next((s for s in chart.signals if s.index > acted_after and s.favourable
                 and (s.rule == "limit" or s.index - RUN_LENGTH + 1 > acted_after)), None)

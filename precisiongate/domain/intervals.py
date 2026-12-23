"""Interval methods for Article 18, step 1.

STATUS: provisional. Only the Wilson interval is named by the Charter. The exact Poisson and
order statistic intervals are engineering proposals that wait for a healthcare statistician
(Appendix A, open question A). No third party library is needed, so results are easy to audit.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import NormalDist


def wilson(successes: float, n: float, confidence: float = 0.90) -> tuple[float, float]:
    """Wilson score interval for a proportion."""
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError("Wilson interval needs 0 <= numerator <= denominator and a positive denominator")
    z = NormalDist().inv_cdf(0.5 + confidence / 2)
    p = successes / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    # At the ends the exact limit is the observed value itself; avoid rounding it past p.
    return (0.0 if successes == 0 else max(0.0, centre - half)), (1.0 if successes == n else min(1.0, centre + half))


def _poisson_cdf(k: int, mu: float) -> float:
    if mu <= 0:
        return 1.0
    return math.fsum(math.exp(i * math.log(mu) - mu - math.lgamma(i + 1)) for i in range(k + 1))


def _solve(f, lo: float, hi: float) -> float:
    for _ in range(80):
        mid = (lo + hi) / 2
        if f(mid) > 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


def poisson_exact(count: int, confidence: float = 0.90) -> tuple[float, float]:
    """Exact (Garwood) interval for a count, by bisection on the Poisson distribution."""
    if count < 0 or count != int(count):
        raise ValueError("A count must be a whole number, zero or more")
    count, a = int(count), (1 - confidence) / 2
    top = count + 10 * math.sqrt(count + 1) + 20
    lower = 0.0 if count == 0 else _solve(lambda m: (1 - _poisson_cdf(count - 1, m)) - a, 0.0, count)
    upper = _solve(lambda m: a - _poisson_cdf(count, m), count, top)
    return lower, upper


def median_order(values: Sequence[float], confidence: float = 0.90) -> tuple[float, float]:
    """Distribution free interval for a median, from order statistics.

    With too few values to reach the stated confidence it returns the full observed range.
    """
    xs = sorted(values)
    n = len(xs)
    if n == 0:
        raise ValueError("A median needs at least one value")
    a = (1 - confidence) / 2
    cdf, k = 0.0, 0
    for i in range(n):
        cdf += math.comb(n, i) / 2**n
        if cdf > a:
            break
        k = i + 1
    k = max(1, k)
    return xs[k - 1], xs[n - k]

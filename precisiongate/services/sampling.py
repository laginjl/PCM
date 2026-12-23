"""Which figures a verification audit should open (Articles 10 and 26): a random draw, aimed at weaker evidence and unusual patterns.

The draw uses the month and the seal of each figure, so anyone can repeat it and get the same list, and nobody chooses it.
The size and the leaning are provisional: a healthcare statistician has to settle them.
"""
from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import clock
from ..models import Evidence, Kpi

SHARE, SMALLEST = 0.10, 5
LEAN = {1: 1.0, 2: 2.0, 3: 4.0, 4: 6.0}
UNUSUAL = 2.0
REPEATS = 3


@dataclass(frozen=True)
class Pick:
    evidence: Evidence
    reasons: tuple[str, ...]


def draw(db: Session, tenant_id: int, period: str, unit_ids: Iterable[int]) -> tuple[list[Pick], int]:
    """The figures to open for this month, and how many there were to draw from."""
    first = clock.shift(period, 1 - REPEATS)
    rows = db.scalars(select(Evidence).join(Kpi).where(Evidence.tenant_id == tenant_id, Evidence.period >= first, Evidence.period <= period, Kpi.unit_id.in_(list(unit_ids)))
                      .options(selectinload(Evidence.validations), selectinload(Evidence.kpi).selectinload(Kpi.unit)).order_by(Evidence.id)).all()
    latest = {(e.kpi_id, e.period): e for e in rows}
    now = [e for (_, p), e in latest.items() if p == period]
    ranked = []
    for e in now:
        tier = e.validations[-1].trust_tier
        run = [latest.get((e.kpi_id, clock.shift(period, -i))) for i in range(REPEATS)]
        odd = []
        if all(x is not None and x.content_hash == e.content_hash for x in run):
            odd.append(f"The same figure {REPEATS} months running")
        if e.supersedes_id and e.recorded_by_id:
            odd.append("Corrected after it was first sent")
        weight = LEAN[tier] * (UNUSUAL if odd else 1)
        luck = (int(hashlib.sha256(f"{tenant_id}|{period}|{e.kpi_id}|{e.content_hash}".encode()).hexdigest()[:13], 16) + 1) / (16**13 + 1)
        ranked.append((math.log(luck) / weight, e.id, Pick(e, tuple(odd))))  # a weighted draw without replacement
    ranked.sort(key=lambda r: r[:2], reverse=True)
    size = min(len(now), max(SMALLEST, math.ceil(SHARE * len(now))))
    return [p for *_, p in ranked[:size]], len(now)

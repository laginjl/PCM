"""What runs after anything that can move a result: compute, measure again, refresh attention."""
from __future__ import annotations

from sqlalchemy.orm import Session

from .. import clock
from . import compute, intelligence


def refresh(db: Session, tenant_id: int, period: str | None = None, by: int | None = None) -> int:
    period = period or clock.review_period()
    n = compute.run(db, tenant_id, period, by)
    intelligence.measure_again(db, tenant_id, period)
    intelligence.refresh(db, tenant_id, period)
    return n

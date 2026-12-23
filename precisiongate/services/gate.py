"""Reads the ratified Critical Requirements against events, licences and signals (Article 8)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.frame import Frame
from ..domain.ggb import GateCount
from ..models import CriticalEvent, CriticalRequirement, Licence


@dataclass(frozen=True)
class GateFact:
    status: str  # breach | open
    unit_id: int
    requirement: str
    statement: str
    event_id: int | None = None
    due: datetime | None = None


def ratified(db: Session, tenant_id: int, period: str) -> dict[str, CriticalRequirement]:
    rows = db.scalars(select(CriticalRequirement).where(
        CriticalRequirement.tenant_id == tenant_id, CriticalRequirement.status == "ratified",
        CriticalRequirement.effective_cycle <= period).order_by(CriticalRequirement.id)).all()
    return {r.code: r for r in rows}


def event_status(e: CriticalEvent, at: datetime, frame: Frame, kinds: set[str]) -> tuple[str, str | None, datetime | None]:
    """(clear|open|breach, which step, its deadline) for one event at one moment.

    A breach stands while the late step is still missing and clears when it is done; the lateness
    stays in the record (assumption AS-04).
    """
    if not e.critical or e.reported_at > at:
        return "clear", None, None
    contained = e.contained_at is not None and e.contained_at <= at
    reviewed = e.reviewed_at is not None and e.reviewed_at <= at
    contain_by = e.occurred_at + timedelta(hours=frame.containment_hours)
    review_by = e.occurred_at + timedelta(days=frame.review_days)
    if not contained and at > contain_by and "containment" in kinds:
        return "breach", "containment", contain_by
    if not reviewed and at > review_by and "review" in kinds:
        return "breach", "review", review_by
    if contained and reviewed:
        return "clear", None, None
    return "open", "review" if contained else "containment", review_by if contained else contain_by


def facts(db: Session, tenant_id: int, period: str, at: datetime, frame: Frame,
          limit_breaches: list[tuple[int, str, str]] | None = None) -> dict[int, list[GateFact]]:
    """Gate facts by owning unit. `limit_breaches`: (unit, requirement code, statement) found by SPC."""
    reqs = ratified(db, tenant_id, period)
    kinds = {r.kind for r in reqs.values()}
    by_kind = {r.kind: r.code for r in reqs.values()}
    out: dict[int, list[GateFact]] = {}
    for e in db.scalars(select(CriticalEvent).where(CriticalEvent.tenant_id == tenant_id, CriticalEvent.critical)):
        status, step, due = event_status(e, at, frame, kinds)
        if status == "clear" or step is None:
            continue
        text = {"breach": f"{e.title}: {step} is overdue", "open": f"{e.title}: being handled, {step} pending"}[status]
        out.setdefault(e.unit_id, []).append(GateFact(status, e.unit_id, by_kind.get(step, ""), text, e.id, due))
    if "licence" in kinds:
        rows = db.scalars(select(Licence).where(Licence.tenant_id == tenant_id)).all()
        renewed = {x.replaces_id for x in rows if x.recorded_at is None or x.recorded_at <= at}
        for lic in rows:
            if lic.valid_to >= at.date() or lic.id in renewed or (lic.recorded_at and lic.recorded_at > at):
                continue
            out.setdefault(lic.unit_id, []).append(GateFact(
                "breach", lic.unit_id, by_kind["licence"], f"{lic.name} lapsed on {lic.valid_to:%d %b %Y}"))
    for unit_id, code, statement in limit_breaches or []:
        out.setdefault(unit_id, []).append(GateFact("breach", unit_id, code, statement))
    return out


def count(items: list[GateFact]) -> GateCount:
    return GateCount(sum(f.status == "breach" for f in items), sum(f.status == "open" for f in items))

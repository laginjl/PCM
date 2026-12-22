"""Glue between the database and the pure scoring engine."""
from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import permissions as perm
from . import scoring as sc
from .models import Action, AuditEvent, ChangeRequest, Entry, Flag, Incident, Kpi, Unit, User
from .permissions import ancestors, in_scope  # noqa: F401  (re-exported for existing callers)


def now() -> datetime:
    """Single clock for the app; tests monkeypatch this."""
    return datetime.now().replace(microsecond=0)


def period_of(d: date | datetime) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def period_start(period: str) -> datetime:
    y, m = map(int, period.split("-"))
    return datetime(y, m, 1)


def previous_periods(period: str, n: int) -> list[str]:
    y, m = map(int, period.split("-"))
    out = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def audit(db: Session, user: User | None, action: str, object_type: str, object_id: int | None = None, *,
          unit_id: int | None, **detail):
    """Append an audit event. ``unit_id`` is required (keyword-only) so every caller decides which unit's
    log the event belongs to; None means group-wide, visible only to group-level users."""
    db.add(AuditEvent(at=now(), user_id=user.id if user else None, role=user.role if user else None,
                      action=action, object_type=object_type, object_id=object_id, unit_id=unit_id, detail=detail))


def unit_ids_under(db: Session, unit: Unit) -> set[int]:
    """Ids of ``unit`` and every unit below it, from one query (a large chain has thousands of units)."""
    children: dict[int, list[int]] = {}
    for uid, parent_id in db.execute(select(Unit.id, Unit.parent_id)):
        if parent_id is not None:
            children.setdefault(parent_id, []).append(uid)
    out, todo = set(), [unit.id]
    while todo:
        u = todo.pop()
        out.add(u)
        todo.extend(children.get(u, []))
    return out


def audit_rows(db: Session, user: User, limit: int | None = None) -> list[AuditEvent]:
    """The audit events a user may see: everything for group-level users, otherwise their own scope only."""
    q = select(AuditEvent)
    if user.unit.parent_id is not None:
        q = q.where(AuditEvent.unit_id.in_(unit_ids_under(db, user.unit)))
    if limit:
        return list(db.scalars(q.order_by(AuditEvent.id.desc()).limit(limit)))
    return list(db.scalars(q.order_by(AuditEvent.id)))


# ------------------------------------------------------------------ scope

def can_enter(user: User, kpi: Kpi) -> bool:
    return perm.can(user, "entry.write", kpi.unit, kpi)


def departments_under(unit: Unit) -> list[Unit]:
    if unit.level == "department":
        return [unit]
    out = []
    for c in unit.children:
        out.extend(departments_under(c))
    return out


# ---------------------------------------------------------------- entries

def current_entries(db: Session, kpi_ids: list[int], period: str | None = None) -> list[Entry]:
    """Entries not superseded by a later correction."""
    if not kpi_ids:
        return []
    q = select(Entry).where(Entry.kpi_id.in_(kpi_ids))
    if period:
        q = q.where(Entry.period == period)
    rows = db.scalars(q.order_by(Entry.entry_date, Entry.id)).all()
    superseded = {e.supersedes_id for e in rows if e.supersedes_id}
    # A correction may supersede an entry from the same KPI and period only, so this is complete.
    return [e for e in rows if e.id not in superseded]


def entry_history(db: Session, entry: Entry) -> list[Entry]:
    """The chain of versions for one logical entry, oldest first."""
    chain = [entry]
    while chain[0].supersedes is not None:
        chain.insert(0, chain[0].supersedes)
    nxt = entry
    while True:
        later = db.scalars(select(Entry).where(Entry.supersedes_id == nxt.id)).first()
        if not later:
            break
        chain.append(later)
        nxt = later
    return chain


@dataclass
class KpiView:
    kpi: Kpi
    result: sc.KpiResult
    entries: list[Entry]
    below_floor: bool
    has_incident: bool
    last_entry: Entry | None


def aggregate(kpi: Kpi, values: list[float]) -> float | None:
    if not values:
        return None
    return statistics.median(values) if kpi.aggregation == "median" else statistics.fmean(values)


def is_due(kpi: Kpi, period: str, at: datetime | None = None) -> bool:
    """Whether a KPI with no entries counts as overdue yet.

    Closed months: always. The open month: daily KPIs after day 1, weekly after
    day 7, monthly only once the month closes.
    """
    at = at or now()
    if period != period_of(at):
        return period < period_of(at)
    freq = getattr(kpi, "frequency", None) or "daily"
    return {"daily": at.day > 1, "weekly": at.day > 7}.get(freq, False)


def kpi_view(db: Session, kpi: Kpi, period: str, entries: list[Entry] | None = None,
             incidents: Sequence[Incident] | None = None) -> KpiView:
    if entries is None:
        entries = current_entries(db, [kpi.id], period)
    na = kpi.not_applicable or kpi.pillar in (kpi.unit.na_pillars or [])
    state = sc.kpi_state(len(entries), kpi.min_volume, not_applicable=na, due=is_due(kpi, period))
    value = aggregate(kpi, [e.value for e in entries])
    x = sc.normalise(value, kpi.target, kpi.floor) if state == "submitted" and value is not None else None
    tier = max((e.trust_tier for e in entries), default=kpi.trust_tier)
    res = sc.KpiResult(kpi.id, kpi.pillar, kpi.weight, state, value=value, x=x, trust_tier=tier, volume=len(entries))
    floor_entries = [e for e in entries if sc.normalise(e.value, kpi.target, kpi.floor) == 0.0]
    if incidents is None:
        incidents = db.scalars(select(Incident).where(Incident.unit_id == kpi.unit_id)).all()
    linked = {eid for i in incidents for eid in (i.linked_entry_ids or [])}
    linked_kpis = {kid for i in incidents for kid in (i.linked_kpi_ids or [])}
    has_incident = all(e.id in linked for e in floor_entries) if floor_entries else kpi.id in linked_kpis
    return KpiView(kpi, res, entries, bool(floor_entries), has_incident,
                   max(entries, key=lambda e: e.entered_at) if entries else None)


# ---------------------------------------------------------------- scoring

def critical_events(db: Session, unit: Unit) -> Sequence[Incident]:
    return db.scalars(select(Incident).where(Incident.unit_id == unit.id, Incident.priority == "P1")).all()


def unit_gate(db: Session, unit: Unit, period: str, at: datetime) -> sc.Gate:
    events = [sc.CriticalEvent(i.occurred_at, i.contained_at, i.reviewed_at) for i in critical_events(db, unit)]
    return sc.gate_for(events, at, period_start(period))


def score_unit(db: Session, unit: Unit, period: str, at: datetime | None = None) -> sc.UnitScore:
    at = at or now()
    if unit.level == "department":
        kpis = db.scalars(select(Kpi).where(Kpi.unit_id == unit.id).order_by(Kpi.id)).all()
        entries = current_entries(db, [k.id for k in kpis], period)
        incidents = db.scalars(select(Incident).where(Incident.unit_id == unit.id)).all()
        by_kpi: dict[int, list[Entry]] = {}
        for e in entries:
            by_kpi.setdefault(e.kpi_id, []).append(e)
        results = [kpi_view(db, k, period, by_kpi.get(k.id, []), incidents).result for k in kpis]
        return sc.score_department(unit.id, unit.name, results, unit.weights or {}, unit_gate(db, unit, period, at))
    return _score_bulk(db, unit, period, at)


def _score_bulk(db: Session, root: Unit, period: str, at: datetime) -> sc.UnitScore:
    """Score a whole subtree with a handful of queries (large chains score in well under a second).

    Gives the same result as scoring each department on its own.
    """
    units = db.scalars(select(Unit)).all()
    kids: dict[int | None, list[Unit]] = {}
    for u in units:
        kids.setdefault(u.parent_id, []).append(u)
    for v in kids.values():
        v.sort(key=lambda u: u.id)
    depts, stack = [], [root]
    while stack:
        u = stack.pop()
        if u.level == "department":
            depts.append(u.id)
        stack.extend(kids.get(u.id, []))
    kpis_by_unit: dict[int, list[Kpi]] = {}
    for k in db.scalars(select(Kpi).where(Kpi.unit_id.in_(depts)).order_by(Kpi.id)).all():
        kpis_by_unit.setdefault(k.unit_id, []).append(k)
    kpi_ids = [k.id for ks in kpis_by_unit.values() for k in ks]
    rows = db.execute(select(Entry.id, Entry.kpi_id, Entry.value, Entry.trust_tier, Entry.supersedes_id)
                      .where(Entry.kpi_id.in_(kpi_ids), Entry.period == period)).all() if kpi_ids else []
    superseded = {r.supersedes_id for r in rows if r.supersedes_id}
    vals: dict[int, list] = {}
    for r in rows:
        if r.id not in superseded:
            vals.setdefault(r.kpi_id, []).append(r)
    events: dict[int, list] = {}
    for i in db.scalars(select(Incident).where(Incident.unit_id.in_(depts), Incident.priority == "P1")).all():
        events.setdefault(i.unit_id, []).append(sc.CriticalEvent(i.occurred_at, i.contained_at, i.reviewed_at))
    pstart = period_start(period)

    def rec(u: Unit) -> sc.UnitScore:
        if u.level == "department":
            results = []
            for k in kpis_by_unit.get(u.id, []):
                es = vals.get(k.id, [])
                na = k.not_applicable or k.pillar in (u.na_pillars or [])
                state = sc.kpi_state(len(es), k.min_volume, not_applicable=na, due=is_due(k, period, at))
                value = aggregate(k, [e.value for e in es])
                x = sc.normalise(value, k.target, k.floor) if state == "submitted" and value is not None else None
                tier = max((e.trust_tier for e in es), default=k.trust_tier)
                results.append(sc.KpiResult(k.id, k.pillar, k.weight, state, value=value, x=x, trust_tier=tier,
                                            volume=len(es)))
            return sc.score_department(u.id, u.name, results, u.weights or {},
                                       sc.gate_for(events.get(u.id, []), at, pstart))
        ch = kids.get(u.id, [])
        return sc.roll_up(u.id, u.name, [rec(c) for c in ch], u.weights or {}, {c.id: (c.lambdas or {}) for c in ch})

    return rec(root)


def shortfall_of(u: sc.UnitScore) -> float:
    if u.kpis:
        return sc.shortfall(u)
    return 1 - (u.grade or 0) / 100


def ranked_children(score: sc.UnitScore) -> list[sc.UnitScore]:
    return sc.rank_worst_first(score.children, {c.unit_id: shortfall_of(c) for c in score.children})


# ------------------------------------------------------------------ brief

@dataclass
class BriefItem:
    rank: int
    text: str
    link: str


def morning_brief(db: Session, user: User, period: str, at: datetime | None = None) -> list[BriefItem]:
    """Rules-based ranked list for a role (v2.0 'Governance Intelligence')."""
    at = at or now()
    depts = [d for d in departments_under(user.unit)]
    items: list[BriefItem] = []
    for d in depts:
        nested = user.unit.level != "department" and d.parent_id != user.unit_id
        name = f"{d.parent.name} · {d.name}" if nested and d.parent is not None else d.name
        for inc in critical_events(db, d):
            ev = sc.CriticalEvent(inc.occurred_at, inc.contained_at, inc.reviewed_at)
            st = ev.status(at)
            if st == "breach":
                what = "containment" if inc.contained_at is None else "review"
                items.append(BriefItem(1, f"{name}: critical event “{inc.title}” is past its {what} deadline.",
                                       f"/incidents/{inc.id}"))
            elif st == "open":
                if inc.contained_at is None:
                    left = inc.occurred_at + sc.CONTAINMENT_DEADLINE - at
                    if left < timedelta(hours=6):
                        items.append(BriefItem(2, f"{name}: containment due within {_hours(left)} for “{inc.title}”.",
                                               f"/incidents/{inc.id}"))
                elif inc.reviewed_at is None:
                    left = inc.occurred_at + sc.REVIEW_DEADLINE - at
                    if left < timedelta(hours=48):
                        items.append(BriefItem(2, f"{name}: critical-event review due within {_hours(left)} for “{inc.title}”.",
                                               f"/incidents/{inc.id}"))
        kpis = db.scalars(select(Kpi).where(Kpi.unit_id == d.id)).all()
        incidents = db.scalars(select(Incident).where(Incident.unit_id == d.id)).all()
        for k in kpis:
            v = kpi_view(db, k, period, incidents=incidents)
            if v.below_floor and not v.has_incident:
                items.append(BriefItem(4, f"{name}: {k.name} reached its floor with no incident report filed.",
                                       f"/kpi/{k.id}"))
            if v.result.state == "overdue":
                items.append(BriefItem(6, f"{name}: no entries yet this month for {k.name}.", f"/kpi/{k.id}"))
        score = score_unit(db, d, period, at)
        if score.completeness is not None and score.completeness < sc.RELIABLE_COMPLETENESS:
            items.append(BriefItem(6, f"{name}: data completeness {score.completeness:.0%}; grade not reliable.",
                                   f"/unit/{d.id}"))
    unit_ids = [d.id for d in depts]
    for f in db.scalars(select(Flag).where(Flag.unit_id.in_(unit_ids), Flag.answer.is_(None))).all():
        if at - f.raised_at > timedelta(hours=72):
            items.append(BriefItem(5, f"{f.unit.name}: flag from {f.raised_by.name} unanswered for over 72 hours.",
                                   f"/unit/{f.unit_id}#flags"))
    for a in db.scalars(select(Action).where(Action.unit_id.in_(unit_ids), Action.closed_at.is_(None))).all():
        if a.due_date < at.date():
            items.append(BriefItem(5, f"{a.unit.name}: corrective action “{a.title}” overdue (owner {a.owner.name}).",
                                   f"/unit/{a.unit_id}#actions"))
    if user.role in ("director", "ceo", "quality"):
        pending = db.scalars(select(ChangeRequest).where(ChangeRequest.status == "pending")).all()
        mine = [c for c in pending if in_scope(user, c.unit) and c.proposed_by_id != user.id]
        if mine:
            items.append(BriefItem(5, f"{len(mine)} configuration change(s) waiting for approval.", "/changes"))
    items.sort(key=lambda i: i.rank)
    limit = {"ceo": 5, "director": 10}.get(user.role)
    return items[:limit] if limit else items


def _hours(td: timedelta) -> str:
    h = max(0, int(td.total_seconds() // 3600))
    return f"{h} h" if h < 48 else f"{h // 24} days"

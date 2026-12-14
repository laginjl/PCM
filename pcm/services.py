"""Glue between the database and the pure scoring engine."""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from . import scoring as sc
from .models import AccessGrant, Action, AuditEvent, ChangeRequest, Entry, Flag, Incident, Kpi, Unit, User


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


def audit(db: Session, user: User | None, action: str, object_type: str, object_id: int | None = None, **detail):
    db.add(AuditEvent(at=now(), user_id=user.id if user else None, role=user.role if user else None,
                      action=action, object_type=object_type, object_id=object_id, detail=detail))


# ------------------------------------------------------------------ scope

def ancestors(unit: Unit) -> list[Unit]:
    out = []
    u = unit
    while u is not None:
        out.append(u)
        u = u.parent
    return out


# Who sees what (founder rules, 14 Dec 2026):
# - Group CEO: the whole chain. Grants chain-level people (senior leadership) access to any
#   hospitals, and grants hospital directors access to other hospitals. Cannot grant anyone
#   who works inside a hospital: that is the hospital director's call.
# - Hospital director: the whole hospital, and sole authority over access inside it.
# - HOD: their own department.
# - Staff (KPI owners): no dashboards at all. They enter their KPIs, report incidents and
#   answer questions put to them.
# - Senior leadership and hospital managers (ops, finance...): only what was granted.
DEFAULT_SCOPE_ROLES = {"ceo", "director", "hod", "quality", "reviewer", "auditor"}


def _db_of(user: User) -> Session:
    return object_session(user)


def active_grants(db: Session, user: User, kind: str | None = None) -> list[AccessGrant]:
    q = select(AccessGrant).where(AccessGrant.user_id == user.id, AccessGrant.revoked_at.is_(None))
    if kind:
        q = q.where(AccessGrant.kind == kind)
    return db.scalars(q.order_by(AccessGrant.id)).all()


def view_roots(user: User) -> list[Unit]:
    """The top units a person may see, before restrictions."""
    db = _db_of(user)
    roots = [user.unit] if user.role in DEFAULT_SCOPE_ROLES else []
    if db is not None:
        roots += [g.unit for g in active_grants(db, user, "view")]
    out, seen = [], set()
    for r in roots:  # drop roots already covered by another root
        if r.id in seen or any(a.id in {x.id for x in roots if x.id != r.id} for a in ancestors(r)[1:]):
            continue
        seen.add(r.id)
        out.append(r)
    return out


def restricted_ids(user: User) -> set[int]:
    db = _db_of(user)
    return {g.unit_id for g in active_grants(db, user, "restrict")} if db is not None else set()


def in_scope(user: User, unit: Unit) -> bool:
    """May this person see scores, graphs and records for ``unit``?"""
    chain = {a.id for a in ancestors(unit)}
    if chain & restricted_ids(user):
        return False
    return any(r.id in chain for r in view_roots(user))


def sees_scores(user: User) -> bool:
    return bool(view_roots(user))


def can_report(user: User, unit: Unit) -> bool:
    """Everyone may raise an incident where they work, and wherever they can see."""
    return any(a.id == user.unit_id for a in ancestors(unit)) or in_scope(user, unit)


def hospital_of(unit: Unit) -> Unit | None:
    return next((a for a in ancestors(unit) if a.level == "hospital"), None)


def directs(user: User, unit: Unit) -> bool:
    """Is ``user`` the director of the hospital that ``unit`` belongs to?"""
    h = hospital_of(unit)
    return user.role == "director" and h is not None and user.unit_id == h.id


def grant_refusal(granter: User, grantee: User, unit: Unit, kind: str = "view") -> str | None:
    """Why ``granter`` may not give (or take away) this access; None when allowed."""
    if grantee.id == granter.id:
        return "Nobody changes their own access."
    if kind not in ("view", "kpi_weights", "restrict"):
        return "Unknown access type."
    grantee_h = hospital_of(grantee.unit)
    if granter.role == "ceo":
        if grantee_h is not None and grantee.role != "director":
            return (f"{grantee.name} works inside {grantee_h.name}. Access for hospital staff is decided by "
                    f"that hospital's director.")
        if kind == "kpi_weights":
            return "Permission to change KPI weights is given by the hospital director."
        if grantee.role == "director" and grantee_h is not None and hospital_of(unit) is not None \
                and hospital_of(unit).id == grantee_h.id and kind == "view":
            return "A director already sees their own hospital."
        return None
    if granter.role == "director":
        h = granter.unit
        if grantee_h is None or grantee_h.id != h.id:
            return f"You can give access only to people who work in {h.name}."
        if not any(a.id == h.id for a in ancestors(unit)):
            return f"You can give access only inside {h.name}. Access to other hospitals is given by the group CEO."
        if kind == "kpi_weights" and (unit.level != "department" or grantee.role != "hod"):
            return "Weight-editing permission is for an HOD, on a department."
        return None
    return "Only the group CEO and hospital directors can give or remove access."


def people_manageable_by(db: Session, granter: User) -> list[User]:
    users = db.scalars(select(User).order_by(User.unit_id, User.id)).all()
    if granter.role == "ceo":
        return [u for u in users if u.id != granter.id and (hospital_of(u.unit) is None or u.role == "director")]
    if granter.role == "director":
        return [u for u in users if u.id != granter.id and (h := hospital_of(u.unit)) is not None
                and h.id == granter.unit_id]
    return []


def can_edit_kpi_weights(user: User, unit: Unit) -> bool:
    """Director: always, inside their hospital. HOD: only with the director's permission."""
    if directs(user, unit):
        return True
    db = _db_of(user)
    return user.role == "hod" and user.unit_id == unit.id and db is not None and any(
        g.unit_id == unit.id for g in active_grants(db, user, "kpi_weights"))


def can_set_unit_weight(user: User, unit: Unit) -> bool:
    """Hospital weight in the chain and hospital pillar weights: the CEO only.
    Department weight in the hospital and department pillar weights: that hospital's director only."""
    if unit.level == "hospital":
        return user.role == "ceo"
    if unit.level == "department":
        return directs(user, unit)
    return False


def can_view_entry(user: User, kpi: Kpi) -> bool:
    return in_scope(user, kpi.unit) or (user.role == "owner" and kpi.owner_id == user.id)


def can_enter(user: User, kpi: Kpi) -> bool:
    if user.role == "owner":
        return kpi.owner_id == user.id
    return user.role in ("hod", "reviewer") and in_scope(user, kpi.unit)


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
             incidents: list[Incident] | None = None) -> KpiView:
    if entries is None:
        entries = current_entries(db, [kpi.id], period)
    na = kpi.not_applicable or kpi.pillar in (kpi.unit.na_pillars or [])
    state = sc.kpi_state(len(entries), kpi.min_volume, not_applicable=na, due=is_due(kpi, period))
    value = aggregate(kpi, [e.value for e in entries])
    x = sc.normalise(value, kpi.target, kpi.floor) if state == "submitted" else None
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

def critical_events(db: Session, unit: Unit) -> list[Incident]:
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
                x = sc.normalise(value, k.target, k.floor) if state == "submitted" else None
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
        name = d.name if user.unit.level == "department" or d.parent_id == user.unit_id else f"{d.parent.name} · {d.name}"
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

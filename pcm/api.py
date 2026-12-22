"""JSON feed for the visual command view.

One call returns the user's whole scope (group -> hospitals -> departments
-> KPIs) for the current month, plus a short trend and an attention list.
Results are cached per scope and month and dropped whenever any data
changes (see ``bump``), so a 150-hospital chain stays fast.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import scoring as sc
from . import services as sv
from .catalogue import HOSPITAL_TYPES, TEMPLATE_LABELS
from .models import Incident, Kpi, Unit, User

TREND_MONTHS = 6
SERIES_WEEKS = 26

_lock = threading.Lock()
_version = 0
_cache: dict[tuple, dict] = {}


def bump() -> None:
    """Call after any write; cached views are rebuilt on next read."""
    global _version
    with _lock:
        _version += 1
        _cache.clear()


def _r(v, nd=1):
    return None if v is None else round(v, nd)


def _node(u: sc.UnitScore, units: dict[int, Unit], kpis: dict[int, Kpi], trend: dict[Any, list]) -> dict:
    unit = units[u.unit_id]
    d = {
        "id": u.unit_id, "name": u.name, "level": unit.level, "region": unit.region, "city": unit.city,
        "template": unit.template, "kind": unit.kind, "beds": unit.beds,
        "grade": _r(u.grade), "band": [_r(u.band[0]), _r(u.band[1])] if u.band else None,
        "tier": sc.tier(u.grade), "reliable": u.reliable,
        "completeness": _r(u.completeness, 3),
        "gate": {"status": u.gate.status, "open": u.gate.open, "breach": u.gate.breach,
                 "events": u.gate.events_this_period},
        "pillars": {p: _r(v, 3) for p, v in u.pillars.items()},
        "pillars_prev": trend.get(("p", u.unit_id)),
        "weights": unit.weights or {},
        "na": unit.na_pillars or [],
        "trend": trend.get(u.unit_id, []),
    }
    if u.children:
        d["children"] = [_node(c, units, kpis, trend) for c in u.children]
    if u.kpis:
        rows = []
        for k in u.kpis:
            meta = kpis[k.kpi_id]
            rows.append({
                "id": k.kpi_id, "code": meta.code, "name": meta.name, "pillar": k.pillar, "unit": meta.unit_label,
                "target": meta.target, "floor": meta.floor, "lower_is_better": meta.lower_is_better,
                "value": _r(k.value, 2), "score": _r(k.x, 3), "state": k.state, "volume": k.volume,
                "min_volume": meta.min_volume, "illustrative": meta.illustrative,
                "cls": meta.kpi_class, "ref": meta.standard,
                "owner": meta.owner.name if meta.owner else None,
                "trend": trend.get(("k", k.kpi_id), []),
            })
        d["kpis"] = rows
    return d


def _collect_trend(u: sc.UnitScore, out: dict, idx: int, n: int) -> None:
    out.setdefault(u.unit_id, [None] * n)[idx] = _r(u.grade)
    if idx == n - 2:  # last month's pillars, for the comparison marker
        out[("p", u.unit_id)] = {p: _r(v, 3) for p, v in u.pillars.items()}
    for k in u.kpis:
        out.setdefault(("k", k.kpi_id), [None] * n)[idx] = _r(k.value, 2)
    for c in u.children:
        _collect_trend(c, out, idx, n)


def _walk(u: sc.UnitScore):
    yield u
    for c in u.children:
        yield from _walk(c)


def _attention(db: Session, root: sc.UnitScore, units: dict[int, Unit], trend: dict, at: datetime) -> list[dict]:
    """Rules-based, worst first. Short on purpose: alarm fatigue kills dashboards."""
    def label(uid):
        u = units[uid]
        if u.level == "department" and u.parent and u.parent.level == "hospital" and u.parent_id != root.unit_id:
            return f"{u.parent.name} · {u.name}"
        return u.name

    dept_ids = [s.unit_id for s in _walk(root) if units[s.unit_id].level == "department"]
    items: list[dict[str, Any]] = []
    incs = db.scalars(select(Incident).where(Incident.priority == "P1", Incident.unit_id.in_(dept_ids))).all()
    for inc in incs:
        st = sc.CriticalEvent(inc.occurred_at, inc.contained_at, inc.reviewed_at).status(at)
        step = "containment" if inc.contained_at is None else "review"
        due = inc.occurred_at + (sc.CONTAINMENT_DEADLINE if step == "containment" else sc.REVIEW_DEADLINE)
        if st == "breach":
            days = max(1, (at - due).days)
            items.append({"rank": 1, "kind": "breach", "unit": inc.unit_id, "link": f"/incidents/{inc.id}",
                          "text": f"{label(inc.unit_id)}: {step} of “{inc.title}” is {days} day{'s' if days > 1 else ''} overdue."})
        elif st == "open" and due - at < timedelta(hours=12 if step == "containment" else 48):
            hrs = max(1, int((due - at).total_seconds() // 3600))
            items.append({"rank": 2, "kind": "due", "unit": inc.unit_id, "link": f"/incidents/{inc.id}",
                          "text": f"{label(inc.unit_id)}: {step} of “{inc.title}” due in {hrs} h."})
    # biggest month-on-month falls among the root's direct children
    drops = []
    for c in root.children:
        t = trend.get(c.unit_id) or []
        if len(t) >= 2 and t[-1] is not None and t[-2] is not None and t[-1] - t[-2] <= -5:
            drops.append((t[-1] - t[-2], c))
    for delta, c in sorted(drops, key=lambda x: x[0])[:3]:
        items.append({"rank": 3, "kind": "drop", "unit": c.unit_id, "link": None,
                      "text": f"{label(c.unit_id)} fell {abs(delta):.0f} points since last month (now {c.grade:.0f})."})
    low = [s for s in _walk(root) if units[s.unit_id].level == "department" and s.completeness is not None
           and s.completeness < sc.RELIABLE_COMPLETENESS]
    if low:
        worst = min(low, key=lambda s: s.completeness)
        more = f" and {len(low) - 1} other department{'s' if len(low) > 2 else ''}" if len(low) > 1 else ""
        items.append({"rank": 4, "kind": "data", "unit": worst.unit_id, "link": None,
                      "text": f"{label(worst.unit_id)}{more}: data incomplete ({worst.completeness:.0%}), grade not reliable."})
    items.sort(key=lambda i: i["rank"])
    # Never hide a breach, but don't let them crowd out everything else either.
    breaches = [i for i in items if i["kind"] == "breach"]
    rest = [i for i in items if i["kind"] != "breach"]
    if len(breaches) > 3:
        extra = len(breaches) - 3
        breaches = breaches[:3] + [{"rank": 1, "kind": "breach", "unit": None, "link": None,
                                    "text": f"{extra} more critical event{'s' if extra > 1 else ''} overdue. "
                                            "Each is marked on its hospital below."}]
    return breaches + rest[:4]


def tree(db: Session, user: User, period: str | None = None, at: datetime | None = None) -> dict:
    at = at or sv.now()
    period = period or sv.period_of(at)
    key = (user.unit_id, period, _version)
    with _lock:
        if key in _cache:
            return _cache[key]
    root_unit = user.unit
    periods = list(reversed(sv.previous_periods(period, TREND_MONTHS)))
    scores = [sv.score_unit(db, root_unit, p, at) for p in periods]
    trend: dict = {}
    for i, s in enumerate(scores):
        _collect_trend(s, trend, i, len(periods))
    units = {u.id: u for u in db.scalars(select(Unit)).all()}
    kpis = {k.id: k for k in db.scalars(select(Kpi)).all()}
    root = scores[-1]
    data = {
        "generated": at.isoformat(timespec="minutes"), "period": period, "periods": periods,
        "pillars": [{"key": p, "label": sc.PILLAR_LABELS[p]} for p in sc.PILLARS],
        "tiers": sc.TIERS, "reliable_completeness": sc.RELIABLE_COMPLETENESS,
        "templates": TEMPLATE_LABELS, "kinds": {k: v["label"] for k, v in HOSPITAL_TYPES.items()},
        "user": {"name": user.name, "role": user.role},
        "attention": _attention(db, root, units, trend, at),
        "root": _node(root, units, kpis, trend),
    }
    with _lock:
        _cache[key] = data
    return data


def series(db: Session, unit: Unit, at: datetime | None = None, weeks: int = SERIES_WEEKS) -> dict:
    """Weekly series for every KPI under ``unit``, for the KPI trend chart.

    Each point is [week start (YYYY-MM-DD), mean or median of that week's
    entries, number of entries, partial week?]. Corrections replace the
    entries they supersede. The chart computes control limits client-side.
    """
    from datetime import date as _date

    from .models import Entry
    at = at or sv.now()
    today = at.date() if isinstance(at, datetime) else at
    this_monday = today - timedelta(days=today.weekday())
    first = this_monday - timedelta(weeks=weeks - 1)
    ids = [unit.id]
    frontier = [unit.id]
    while frontier:
        kids = list(db.scalars(select(Unit.id).where(Unit.parent_id.in_(frontier))).all())
        ids += kids
        frontier = kids
    kpis = db.scalars(select(Kpi).where(Kpi.unit_id.in_(ids))).all()
    by_kpi = {k.id: k for k in kpis}
    rows = db.execute(select(Entry.id, Entry.kpi_id, Entry.entry_date, Entry.value, Entry.supersedes_id)
                      .where(Entry.kpi_id.in_(list(by_kpi)), Entry.entry_date >= first, Entry.entry_date <= today)).all()
    superseded = {r.supersedes_id for r in rows if r.supersedes_id}
    buckets: dict[int, dict[_date, list[float]]] = {}
    for r in rows:
        if r.id in superseded:
            continue
        wk = r.entry_date - timedelta(days=r.entry_date.weekday())
        buckets.setdefault(r.kpi_id, {}).setdefault(wk, []).append(r.value)
    out = {}
    for kid, b in buckets.items():
        k = by_kpi[kid]
        out[str(kid)] = [[wk.isoformat(), _r(sv.aggregate(k, vals), 2), len(vals), wk == this_monday]
                         for wk, vals in sorted(b.items())]
    return {"weeks": weeks, "today": today.isoformat(), "kpis": out}

"""Files of figures, the monthly report and the audit draw. They read what is stored, like every other page."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import selectinload
from starlette.responses import Response as Raw

from .. import clock
from ..models import (
    CareAction,
    ChangeRequest,
    CriticalEvent,
    Evidence,
    GiItem,
    Import,
    Judgement,
    Kpi,
    Unit,
)
from ..services import (
    access,
    compute,
    cycle,
    gate,
    importing,
    intelligence,
    sampling,
)
from ..services.errors import RuleError
from .core import (
    Ctx,
    Missing,
    Response,
    cards,
    go,
    pick_period,
    pick_view,
    trends,
    weakest_first,
)

SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ------------------------------------------------------------ files of figures

def import_page(c: Ctx) -> Response:
    access.require(c.user, "evidence.enter")
    return c.render("import.html", figures=importing.mine(c.db, c.user, c.period), past=importing.recent(c.db, c.user), columns=importing.COLUMNS)


def import_sheet(c: Ctx) -> Response:
    data = importing.template(c.db, c.user, c.period)
    return Raw(data, media_type=SHEET, headers={"Content-Disposition": f'attachment; filename="PrecisionGate figures {c.period}.xlsx"'})


def import_read(c: Ctx) -> Response:
    if c.file is None or not c.file[1]:
        raise RuleError("Choose a file first.")
    i = importing.read(c.db, c.user, c.period, *c.file)
    return go(f"/evidence/import/{i.id}")


def import_review(c: Ctx) -> Response:
    i = c.get(Import)
    if i.user_id != c.user.id:
        raise Missing
    order = {"wrong": 0, "ready": 1, "same": 2, "empty": 3}
    return c.render("import_review.html", i=i, rows=sorted(i.rows, key=lambda r: order[r["state"]]), n={s: sum(r["state"] == s for r in i.rows) for s in order})


def import_save(c: Ctx) -> Response:
    i = c.get(Import)
    importing.confirm(c.db, c.user, i)
    cycle.refresh(c.db, c.user.tenant_id, i.period, c.user.id)
    return go("/evidence", "imported")


# --------------------------------------------------------- the monthly report

def report(c: Ctx) -> Response:
    u = c.get(Unit)
    access.require(c.user, "scores.view", u)
    p, v = pick_period(c), pick_view(c)
    x = next(iter(cards(c, [u], p, v)), None)
    if x is None:
        raise Missing
    seen = {d.id for d in access.visible_units(c.user)}
    inside = {d.id for d in access.descendants(u)} & seen
    start, end = clock.period_end(clock.shift(p, -1)), clock.period_end(clock.shift(p, 1))  # the month itself and the month in which it is reviewed
    cyc = compute.Cycle(c.db, u.tenant_id, p)
    due = [k for k in cyc.kpis if k.unit_id in inside and k.id not in cyc.na and not k.indicator.held_out]
    unchecked = [k for k in due if k.id in cyc.evidence and cyc.evidence[k.id][1].trust_tier > 2]
    at = min(clock.now(), end)
    facts = [(c.db.get(Unit, uid), f) for uid, fs in gate.facts(c.db, u.tenant_id, p, at, x["frame"], cyc.limit_breaches()).items() for f in fs if uid in inside]
    happened = c.db.scalars(select(CriticalEvent).where(CriticalEvent.tenant_id == u.tenant_id, CriticalEvent.unit_id.in_(inside), CriticalEvent.critical,
                                                        CriticalEvent.occurred_at >= start, CriticalEvent.occurred_at < end).order_by(CriticalEvent.occurred_at)).all()
    decided = c.db.scalars(select(ChangeRequest).where(ChangeRequest.tenant_id == u.tenant_id, ChangeRequest.unit_id.in_(inside), ChangeRequest.decided_at >= start,
                                                       ChangeRequest.decided_at < end).order_by(ChangeRequest.decided_at)).all()
    actions = [a for a in c.db.scalars(select(CareAction).join(GiItem, CareAction.item_id == GiItem.id).where(CareAction.tenant_id == u.tenant_id, CareAction.unit_id.in_(inside), GiItem.period <= p)
                                       .order_by(CareAction.id))
               if a.closed_at is None or a.closed_at >= start]
    signs = [(d, j) for d in access.descendants(u) if d.id in inside for j in c.db.scalars(
        select(Judgement).where(Judgement.unit_id == d.id, Judgement.period == p, Judgement.current).options(selectinload(Judgement.signed_by)))]
    cycles = c.db.scalars(select(Judgement.period).where(Judgement.unit_id == u.id).distinct().order_by(Judgement.period.desc())).all()
    return c.render("report.html", u=u, x=x, cycle=p, cycles=cycles, view=v, prev=next(iter(cards(c, [u], clock.shift(p, -1), v)), None),
                    kids=weakest_first(cards(c, [d for d in u.children if d.id in seen], p, v)), facts=sorted(facts, key=lambda f: f[1].status != "breach"), happened=happened,
                    items=[i for i in intelligence.visible_items(c.db, c.user, p) if i.unit_id in inside and i.status == "open"] if p == c.period else [], actions=actions, decided=decided,
                    due=len(due), missing=[k for k in due if k.id not in cyc.evidence], unchecked=unchecked, signs=signs, trends=trends(c, [u], p, v), made=clock.now())


# -------------------------------------------------------------- the audit draw

def sample(c: Ctx) -> Response:
    access.require(c.user, "audit.view")
    p = pick_period(c)
    picks, total = sampling.draw(c.db, c.user.tenant_id, p, [u.id for u in access.visible_units(c.user)])
    cycles = c.db.scalars(select(Judgement.period).where(Judgement.tenant_id == c.user.tenant_id).distinct().order_by(Judgement.period.desc())).all()
    return c.render("sample.html", picks=picks, total=total, cycle=p, cycles=cycles)


def entry_minutes(c: Ctx, unit_ids: set[int]) -> dict | None:
    """What reporting costs (Article 5). Shown only for a group of people, so that it never measures one of them."""
    rows = c.db.execute(select(Evidence.seconds, Evidence.recorded_by_id).join(Kpi).where(Evidence.tenant_id == c.user.tenant_id, Evidence.period == c.period,
                                                                                         Kpi.unit_id.in_(unit_ids), Evidence.seconds.is_not(None))).all()
    if len({r[1] for r in rows}) < 3:
        return None
    return {"figures": len(rows), "minutes": max(1, round(sum(r[0] or 0 for r in rows) / 60))}


ROUTES = [
    ("GET", "/evidence/import", import_page), ("GET", "/evidence/import/sheet", import_sheet), ("POST", "/evidence/import", import_read),
    ("GET", "/evidence/import/{id:int}", import_review), ("POST", "/evidence/import/{id:int}", import_save),
    ("GET", "/report/{id:int}", report), ("GET", "/audit/sample", sample),
]

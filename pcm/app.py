"""PrecisionGate - pilot MVP web application.

Run:  python -m pcm.seed  &&  uvicorn pcm.app:app --reload
"""
from __future__ import annotations

import csv
import io
import os
import random
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from starlette.middleware.sessions import SessionMiddleware

from . import api as pcm_api
from . import db as dbm
from . import scoring as sc
from . import services as sv
from .models import (ROLES, Action, AuditEvent, Base, ChangeRequest, Entry, Flag, Incident, Kpi, SourceCheck, Unit,
                     User)

HERE = Path(__file__).parent
app = FastAPI(title="PrecisionGate (pilot MVP)")
app.add_middleware(SessionMiddleware, secret_key=os.environ.get("PCM_SECRET", "dev-only-change-me"))
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(PILLARS=sc.PILLARS, PILLAR_LABELS=sc.PILLAR_LABELS, ROLES=ROLES, sees_scores=sv.sees_scores)


@app.middleware("http")
async def _invalidate_cache(request: Request, call_next):
    response = await call_next(request)
    if request.method == "POST":
        pcm_api.bump()  # any write may change a score
    return response


@app.on_event("startup")
def _startup():
    Base.metadata.create_all(dbm.engine())


def get_db():
    s = dbm.session()
    try:
        yield s
    finally:
        s.close()


class LoginRequired(Exception):
    pass


@app.exception_handler(LoginRequired)
def _login_redirect(request: Request, exc: LoginRequired):
    return RedirectResponse("/login", status_code=303)


def current_user(request: Request, db=Depends(get_db)) -> User:
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    if not user:
        raise LoginRequired()
    return user


def render(request: Request, name: str, user: User | None, **ctx):
    return templates.TemplateResponse(request, name, {"user": user, "period": sv.period_of(sv.now()), **ctx})


def require_scope(user: User, unit: Unit):
    if not sv.in_scope(user, unit):
        raise HTTPException(403, "Outside your scope")


def fmt(v, unit_label=""):
    if v is None:
        return "—"
    return f"{v:.1f}{'%' if unit_label == '%' else ''}" if isinstance(v, float) else str(v)


templates.env.filters["fmt"] = fmt


# ------------------------------------------------------------ sign-in (demo)

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db=Depends(get_db)):
    users = db.scalars(select(User).order_by(User.unit_id, User.id)).all()
    return render(request, "login.html", None, users=users)


@app.post("/login")
def login(request: Request, user_id: int = Form(...), db=Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404)
    request.session["uid"] = user.id
    sv.audit(db, user, "login", "user", user.id)
    db.commit()
    return RedirectResponse("/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/")
def home(user: User = Depends(current_user)):
    if user.role == "owner":
        return RedirectResponse(f"/grid/{user.unit_id}", status_code=303)
    if not sv.sees_scores(user):
        return RedirectResponse("/inbox", status_code=303)
    if user.role == "hod":
        return RedirectResponse(f"/team/{user.unit_id}", status_code=303)
    return RedirectResponse("/command", status_code=303)


def require_dashboards(user: User):
    """Staff enter data and report incidents; they do not see scores or graphs."""
    if not sv.sees_scores(user):
        raise HTTPException(403, "Your access covers data entry, incident reporting and questions only.")


@app.get("/command", response_class=HTMLResponse)
def command(request: Request, user=Depends(current_user)):
    """The visual command view: chain -> hospital -> department -> KPI."""
    require_dashboards(user)
    return render(request, "command.html", user)


@app.get("/api/tree")
def api_tree(period: str | None = None, user=Depends(current_user), db=Depends(get_db)):
    require_dashboards(user)
    return pcm_api.tree(db, user, period)


@app.get("/api/series/{unit_id}")
def api_series(unit_id: int, user=Depends(current_user), db=Depends(get_db)):
    """Weekly KPI series for one hospital or department (KPI trend charts)."""
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    return pcm_api.series(db, unit)


# ---------------------------------------------------------------- drill-down

@app.get("/unit/{unit_id}", response_class=HTMLResponse)
def unit_page(unit_id: int, request: Request, period: str | None = None, user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    period = period or sv.period_of(sv.now())
    score = sv.score_unit(db, unit, period)
    ctx = dict(unit=unit, score=score, sel_period=period, periods=sv.previous_periods(sv.period_of(sv.now()), 3),
               breadcrumbs=list(reversed(sv.ancestors(unit))))
    if unit.level == "department":
        kpis = db.scalars(select(Kpi).where(Kpi.unit_id == unit.id).order_by(Kpi.id)).all()
        incidents = db.scalars(select(Incident).where(Incident.unit_id == unit.id).order_by(Incident.occurred_at.desc())).all()
        views = [sv.kpi_view(db, k, period, incidents=incidents) for k in kpis]
        order = {"submitted": 0, "insufficient": 1, "overdue": 2, "not_applicable": 3, "not_due": 4}
        views.sort(key=lambda v: (not v.below_floor, order[v.result.state], v.result.x if v.result.x is not None else 2))
        ctx.update(views=views, incidents=incidents, now=sv.now(),
                   flags=db.scalars(select(Flag).where(Flag.unit_id == unit.id).order_by(Flag.raised_at.desc())).all(),
                   actions=db.scalars(select(Action).where(Action.unit_id == unit.id).order_by(Action.due_date)).all(),
                   staff=db.scalars(select(User).where(User.unit_id == unit.id)).all(),
                   weight_errors=sc.check_weights(unit.weights or {}, unit.template or ""))
    else:
        ctx.update(children=sv.ranked_children(score), units={c.id: c for c in unit.children})
    return render(request, "unit.html", user, **ctx)


def _404():
    raise HTTPException(404)


@app.get("/kpi/{kpi_id}", response_class=HTMLResponse)
def kpi_page(kpi_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    kpi = db.get(Kpi, kpi_id) or _404()
    require_scope(user, kpi.unit)
    period = sv.period_of(sv.now())
    view = sv.kpi_view(db, kpi, period)
    trend = []
    for p in reversed(sv.previous_periods(period, 3)):
        v = sv.kpi_view(db, kpi, p)
        trend.append((p, v.result))
    all_rows = db.scalars(select(Entry).where(Entry.kpi_id == kpi.id, Entry.period == period)
                          .order_by(Entry.entry_date.desc(), Entry.id.desc())).all()
    corrections = [e for e in all_rows if e.supersedes_id]
    incidents = [i for i in db.scalars(select(Incident).where(Incident.unit_id == kpi.unit_id)).all()
                 if kpi.id in (i.linked_kpi_ids or []) or set(i.linked_entry_ids or []) & {e.id for e in all_rows}]
    return render(request, "kpi.html", user, kpi=kpi, view=view, trend=trend, corrections=corrections,
                  incidents=incidents, current=view.entries[::-1],
                  changes=db.scalars(select(ChangeRequest).where(ChangeRequest.kpi_id == kpi.id)
                                     .order_by(ChangeRequest.proposed_at.desc())).all())


@app.get("/entry/{entry_id}", response_class=HTMLResponse)
def entry_page(entry_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    e = db.get(Entry, entry_id) or _404()
    if not sv.can_view_entry(user, e.kpi):
        raise HTTPException(403, "Outside your scope")
    return render(request, "entry.html", user, entry=e, history=sv.entry_history(db, e),
                  can_correct=sv.can_enter(user, e.kpi))


# --------------------------------------------------------------- entry grid

@app.get("/grid/{unit_id}", response_class=HTMLResponse)
def grid(unit_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    if not (sv.in_scope(user, unit) or user.unit_id == unit.id):
        raise HTTPException(403, "Outside your scope")
    kpis = [k for k in db.scalars(select(Kpi).where(Kpi.unit_id == unit.id).order_by(Kpi.id)).all()
            if sv.can_enter(user, k)]
    period = sv.period_of(sv.now())
    recent = [e for e in sv.current_entries(db, [k.id for k in kpis], period)][-40:][::-1]
    return render(request, "grid.html", user, unit=unit, kpis=kpis, recent=recent, today=sv.now().date())


@app.post("/entries")
def add_entries(request: Request, unit_id: int = Form(...), kpi_id: list[int] = Form(...),
                entry_date: list[str] = Form(...), case_ref: list[str] = Form(...), value: list[str] = Form(...),
                user=Depends(current_user), db=Depends(get_db)):
    saved = 0
    for kid, d, ref, val in zip(kpi_id, entry_date, case_ref, value):
        if not val.strip():
            continue
        kpi = db.get(Kpi, kid)
        if not kpi or not sv.can_enter(user, kpi):
            raise HTTPException(403, "You are not an owner of this KPI")
        ed = date.fromisoformat(d)
        t = sv.now()
        late = t > datetime.combine(ed, datetime.min.time()) + timedelta(days=1, hours=23, minutes=59)  # due within 24h of day end
        e = Entry(kpi_id=kpi.id, period=sv.period_of(ed), entry_date=ed, case_ref=ref.strip() or None,
                  value=float(val), entered_by_id=user.id, entered_at=t, source=kpi.source,
                  trust_tier=kpi.trust_tier, late=late)
        db.add(e)
        db.flush()
        sv.audit(db, user, "entry.create", "entry", e.id, kpi=kpi.code, value=e.value, late=late)
        saved += 1
    db.commit()
    return RedirectResponse(f"/grid/{unit_id}?saved={saved}", status_code=303)


@app.post("/entries/{entry_id}/correct")
def correct_entry(entry_id: int, value: float = Form(...), reason_code: str = Form(...), reason: str = Form(""),
                  user=Depends(current_user), db=Depends(get_db)):
    old = db.get(Entry, entry_id) or _404()
    if not sv.can_enter(user, old.kpi):
        raise HTTPException(403)
    if db.scalars(select(Entry).where(Entry.supersedes_id == old.id)).first():
        raise HTTPException(409, "This entry was already corrected; correct the latest version.")
    full_reason = f"{reason_code}: {reason}".strip(": ")
    if not reason.strip() and reason_code == "Other":
        raise HTTPException(400, "A reason is required.")
    new = Entry(kpi_id=old.kpi_id, period=old.period, entry_date=old.entry_date, case_ref=old.case_ref, value=value,
                entered_by_id=user.id, entered_at=sv.now(), source=old.source, trust_tier=old.trust_tier,
                supersedes_id=old.id, correction_reason=full_reason)
    db.add(new)
    db.flush()
    sv.audit(db, user, "entry.correct", "entry", new.id, was=old.value, now=value, reason=full_reason)
    db.commit()
    return RedirectResponse(f"/entry/{new.id}", status_code=303)


# ---------------------------------------------------------------- incidents

@app.get("/incidents/new", response_class=HTMLResponse)
def incident_form(request: Request, unit_id: int, entry_id: int | None = None, kpi_id: int | None = None,
                  user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    if not sv.can_report(user, unit):
        raise HTTPException(403, "Outside your scope")
    return render(request, "incident_new.html", user, unit=unit, entry_id=entry_id, kpi_id=kpi_id,
                  now=sv.now().strftime("%Y-%m-%dT%H:%M"))


@app.post("/incidents")
def create_incident(unit_id: int = Form(...), priority: str = Form(...), title: str = Form(...),
                    description: str = Form(""), occurred_at: str = Form(...), entry_id: str = Form(""),
                    kpi_id: str = Form(""), user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    if not sv.can_report(user, unit):
        raise HTTPException(403, "Outside your scope")
    if priority not in ("P1", "P2", "P3", "P4"):
        raise HTTPException(400)
    inc = Incident(unit_id=unit.id, priority=priority, title=title, description=description, reported_by_id=user.id,
                   reported_at=sv.now(), occurred_at=datetime.fromisoformat(occurred_at),
                   linked_entry_ids=[int(entry_id)] if entry_id else [], linked_kpi_ids=[int(kpi_id)] if kpi_id else [])
    db.add(inc)
    db.flush()
    sv.audit(db, user, "incident.create", "incident", inc.id, priority=priority, title=title)
    db.commit()
    return RedirectResponse(f"/incidents/{inc.id}", status_code=303)


@app.get("/incidents/{inc_id}", response_class=HTMLResponse)
def incident_page(inc_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    inc = db.get(Incident, inc_id) or _404()
    if not (sv.in_scope(user, inc.unit) or inc.reported_by_id == user.id):
        raise HTTPException(403, "Outside your scope")
    ev = sc.CriticalEvent(inc.occurred_at, inc.contained_at, inc.reviewed_at)
    entries = [db.get(Entry, i) for i in inc.linked_entry_ids or []]
    return render(request, "incident.html", user, inc=inc, sees=sv.in_scope(user, inc.unit), status=ev.status(sv.now()) if inc.critical else None,
                  containment_due=inc.occurred_at + sc.CONTAINMENT_DEADLINE,
                  review_due=inc.occurred_at + sc.REVIEW_DEADLINE, entries=[e for e in entries if e],
                  kpis=[db.get(Kpi, k) for k in inc.linked_kpi_ids or []])


@app.post("/incidents/{inc_id}/{step}")
def incident_step(inc_id: int, step: str, user=Depends(current_user), db=Depends(get_db)):
    inc = db.get(Incident, inc_id) or _404()
    require_scope(user, inc.unit)
    if user.role not in ("hod", "quality", "director"):
        raise HTTPException(403, "Only the HOD, quality head or director can record this step.")
    if step == "contain" and inc.contained_at is None:
        inc.contained_at, inc.contained_by_id = sv.now(), user.id
    elif step == "review" and inc.reviewed_at is None:
        if inc.contained_at is None:
            raise HTTPException(400, "Record containment first.")
        inc.reviewed_at, inc.reviewed_by_id = sv.now(), user.id
    else:
        raise HTTPException(400)
    sv.audit(db, user, f"incident.{step}", "incident", inc.id)
    db.commit()
    return RedirectResponse(f"/incidents/{inc.id}", status_code=303)


# -------------------------------------------------------- flags and actions

@app.post("/flags")
def raise_flag(request: Request, unit_id: int = Form(...), question: str = Form(...), kpi_id: str = Form(""),
               to_user_id: str = Form(""), incident_id: str = Form(""), back: str = Form(""),
               user=Depends(current_user), db=Depends(get_db)):
    """A question from someone who can see the unit, to a named person in it (default: the HOD)."""
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    if not question.strip():
        raise HTTPException(400, "Write a question.")
    to = db.get(User, int(to_user_id)) if to_user_id else None
    if to is not None and not any(a.id == to.unit_id for a in sv.ancestors(unit)) and to.unit_id != unit.id \
            and not sv.in_scope(to, unit):
        raise HTTPException(400, f"{to.name} does not work in {unit.name}.")
    if to is not None and to.id == user.id:
        raise HTTPException(400, "You cannot ask yourself.")
    f = Flag(unit_id=unit.id, kpi_id=int(kpi_id) if kpi_id else None, raised_by_id=user.id, raised_at=sv.now(),
             question=question.strip(), to_user_id=to.id if to else None,
             incident_id=int(incident_id) if incident_id else None)
    db.add(f)
    db.flush()
    sv.audit(db, user, "flag.raise", "flag", f.id, question=question, to=to.name if to else "HOD")
    db.commit()
    if request.headers.get("accept", "").startswith("application/json"):
        return {"ok": True, "id": f.id}
    return RedirectResponse(back if back.startswith("/") else f"/unit/{unit.id}#flags", status_code=303)


def answerer_ok(user: User, f: Flag) -> bool:
    if f.to_user_id is not None:
        return f.to_user_id == user.id
    return user.unit_id == f.unit_id and user.role == "hod"


@app.post("/flags/{flag_id}/answer")
def answer_flag(request: Request, flag_id: int, answer: str = Form(...), back: str = Form(""),
                user=Depends(current_user), db=Depends(get_db)):
    f = db.get(Flag, flag_id) or _404()
    if not answerer_ok(user, f):
        raise HTTPException(403, "Only the person asked can answer this question.")
    if f.answer is not None:
        raise HTTPException(409, "Already answered.")
    if not answer.strip():
        raise HTTPException(400, "Write an answer.")
    f.answer, f.answered_by_id, f.answered_at = answer.strip(), user.id, sv.now()
    sv.audit(db, user, "flag.answer", "flag", f.id)
    db.commit()
    if request.headers.get("accept", "").startswith("application/json"):
        return {"ok": True}
    return RedirectResponse(back if back.startswith("/") else "/inbox", status_code=303)


@app.post("/actions")
def create_action(unit_id: int = Form(...), title: str = Form(...), owner_id: int = Form(...),
                  due_date: str = Form(...), kpi_id: str = Form(""), user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    a = Action(unit_id=unit.id, title=title, owner_id=owner_id, due_date=date.fromisoformat(due_date),
               kpi_id=int(kpi_id) if kpi_id else None)
    db.add(a)
    db.flush()
    sv.audit(db, user, "action.create", "action", a.id, title=title)
    db.commit()
    return RedirectResponse(f"/unit/{unit.id}#actions", status_code=303)


@app.post("/actions/{action_id}/advance")
def advance_action(action_id: int, user=Depends(current_user), db=Depends(get_db)):
    a = db.get(Action, action_id) or _404()
    require_scope(user, a.unit)
    stages = ["calibrate", "analyse", "refine", "execute", "closed"]
    i = stages.index(a.stage)
    if i < len(stages) - 1:
        a.stage = stages[i + 1]
        if a.stage == "closed":
            a.closed_at = sv.now()
    sv.audit(db, user, "action.advance", "action", a.id, stage=a.stage)
    db.commit()
    return RedirectResponse(f"/unit/{a.unit_id}#actions", status_code=303)


# -------------------------------------------------- configuration changes

@app.get("/changes", response_class=HTMLResponse)
def changes(request: Request, user=Depends(current_user), db=Depends(get_db)):
    require_dashboards(user)
    rows = [c for c in db.scalars(select(ChangeRequest).order_by(ChangeRequest.proposed_at.desc())).all()
            if sv.in_scope(user, c.unit)]
    return render(request, "changes.html", user, rows=rows, can_decide={c.id: sv.directs(user, c.unit) for c in rows})


@app.post("/changes")
def propose_change(unit_id: int = Form(...), kind: str = Form(...), kpi_id: str = Form(""), reason: str = Form(...),
                   new_value: str = Form(""), back: str = Form(""), user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    if user.role not in ("hod", "quality"):
        raise HTTPException(403, "Changes are proposed by the HOD or quality head.")
    if not reason.strip():
        raise HTTPException(400, "A reason is required.")
    kpi = db.get(Kpi, int(kpi_id)) if kpi_id else None
    if kind in ("kpi_target", "kpi_floor", "kpi_weight"):
        field = kind.split("_")[1]
        old, new = {field: getattr(kpi, field)}, {field: float(new_value)}
        if field in ("target", "floor"):
            t = new["target"] if field == "target" else kpi.target
            f = new["floor"] if field == "floor" else kpi.floor
            if t == f:
                raise HTTPException(400, "Target and floor must differ.")
    elif kind == "kpi_na":
        old, new = {"not_applicable": kpi.not_applicable}, {"not_applicable": not kpi.not_applicable}
    elif kind == "pillar_weights":
        weights = {}
        for part in new_value.split(","):
            if part.strip():
                p, v = part.split("=")
                if p.strip() not in sc.PILLARS:
                    raise HTTPException(400, f"Unknown pillar {p}")
                weights[p.strip()] = float(v)
        errs = sc.check_weights(weights, unit.template or "")
        if errs:
            raise HTTPException(400, " ".join(errs))
        old, new = {"weights": unit.weights}, {"weights": weights}
    else:
        raise HTTPException(400, "Unknown change type")
    if kpi is not None and kpi.unit_id != unit.id:
        raise HTTPException(400, "That KPI belongs to another department.")
    if kind == "kpi_weight" and new["weight"] <= 0:
        raise HTTPException(400, "A weight must be above zero.")
    c = ChangeRequest(unit_id=unit.id, kind=kind, kpi_id=kpi.id if kpi else None, old_value=old, new_value=new,
                      reason=reason, proposed_by_id=user.id, proposed_at=sv.now())
    db.add(c)
    db.flush()
    sv.audit(db, user, "config.propose", "change_request", c.id, kind=kind, old=old, new=new, reason=reason)
    db.commit()
    return RedirectResponse(back if back.startswith("/") else "/changes", status_code=303)


@app.post("/changes/{cid}/{decision}")
def decide_change(cid: int, decision: str, note: str = Form(""), user=Depends(current_user), db=Depends(get_db)):
    c = db.get(ChangeRequest, cid) or _404()
    require_scope(user, c.unit)
    if not sv.directs(user, c.unit):
        raise HTTPException(403, "Only the director of this hospital approves changes inside it.")
    if c.proposed_by_id == user.id:
        raise HTTPException(403, "Nobody approves their own change.")
    if c.status != "pending" or decision not in ("approve", "refuse"):
        raise HTTPException(400)
    c.status = "approved" if decision == "approve" else "refused"
    c.decided_by_id, c.decided_at, c.decision_note = user.id, sv.now(), note
    if c.status == "approved":
        if c.kind.startswith("kpi_") and c.kind != "kpi_na":
            field = c.kind.split("_")[1]
            setattr(c.kpi, field, c.new_value[field])
            c.kpi.config_version += 1
        elif c.kind == "kpi_na":
            c.kpi.not_applicable = c.new_value["not_applicable"]
            c.kpi.na_reason = c.reason if c.kpi.not_applicable else None
            c.kpi.config_version += 1
        elif c.kind == "pillar_weights":
            c.unit.weights = c.new_value["weights"]
    sv.audit(db, user, f"config.{c.status}", "change_request", c.id, note=note)
    db.commit()
    return RedirectResponse("/changes", status_code=303)


# ------------------------------------------------------------- source check

@app.get("/source-check/{unit_id}", response_class=HTMLResponse)
def source_check(unit_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    period = sv.period_of(sv.now())
    kpis = db.scalars(select(Kpi).where(Kpi.unit_id == unit.id)).all()
    entries = sv.current_entries(db, [k.id for k in kpis], period)
    checked_ids = {c.entry_id for c in db.scalars(select(SourceCheck)).all()}
    pool = [e for e in entries if e.id not in checked_ids and e.entered_by_id != user.id]
    n = min(len(pool), max(5, round(len(entries) * 0.05)))
    sample = random.Random(f"{unit.id}-{period}").sample(pool, n) if pool else []
    done = [c for c in db.scalars(select(SourceCheck)).all() if c.entry.kpi.unit_id == unit.id and c.entry.period == period]
    rate = (sum(c.matches for c in done) / len(done)) if done else None
    return render(request, "source_check.html", user, unit=unit, sample=sample, done=done, rate=rate)


@app.post("/source-check/{entry_id}")
def record_check(entry_id: int, matches: str = Form(...), note: str = Form(""), user=Depends(current_user),
                 db=Depends(get_db)):
    e = db.get(Entry, entry_id) or _404()
    require_scope(user, e.kpi.unit)
    if user.role not in ("reviewer", "hod", "quality"):
        raise HTTPException(403)
    if e.entered_by_id == user.id:
        raise HTTPException(403, "You cannot check your own entry.")
    db.add(SourceCheck(entry_id=e.id, checked_by_id=user.id, checked_at=sv.now(), matches=matches == "yes", note=note))
    sv.audit(db, user, "source_check", "entry", e.id, matches=matches == "yes")
    db.commit()
    return RedirectResponse(f"/source-check/{e.kpi.unit_id}", status_code=303)


# --------------------------------------------------------- brief and exports

@app.get("/brief", response_class=HTMLResponse)
def brief(request: Request, user=Depends(current_user), db=Depends(get_db)):
    require_dashboards(user)
    if user.role in ("leader", "manager"):
        return RedirectResponse("/command", status_code=303)  # their scope is only what was granted
    period = sv.period_of(sv.now())
    items = sv.morning_brief(db, user, period)
    score = sv.score_unit(db, user.unit, period)
    return render(request, "brief.html", user, items=items, score=score)


@app.get("/audit", response_class=HTMLResponse)
def audit_page(request: Request, user=Depends(current_user), db=Depends(get_db)):
    if user.role not in ("director", "ceo", "quality", "auditor"):
        raise HTTPException(403)
    rows = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(300)).all()
    return render(request, "audit.html", user, rows=rows)


def _csv(rows, header, filename):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.get("/audit.csv")
def audit_csv(user=Depends(current_user), db=Depends(get_db)):
    if user.role not in ("director", "ceo", "quality", "auditor"):
        raise HTTPException(403)
    rows = db.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()
    return _csv([(r.id, r.at.isoformat(), r.user.name if r.user else "", r.role or "", r.action, r.object_type,
                  r.object_id or "", r.detail) for r in rows],
                ["id", "at", "user", "role", "action", "object", "object_id", "detail"], "pcm-audit.csv")


@app.get("/export/{unit_id}.csv")
def export_entries(unit_id: int, user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    kpis = db.scalars(select(Kpi).where(Kpi.unit_id == unit.id)).all()
    rows = []
    for e in sv.current_entries(db, [k.id for k in kpis], sv.period_of(sv.now())):
        x = sc.normalise(e.value, e.kpi.target, e.kpi.floor)
        flag = "green" if x >= 1 else ("red" if x <= 0 else "amber")
        rows.append((e.kpi.code, e.kpi.name, e.case_ref or "", e.entry_date.isoformat(), e.value, flag,
                     e.entered_by.name, e.entered_at.isoformat(), "yes" if e.supersedes_id else "", e.correction_reason or ""))
    return _csv(rows, ["kpi", "name", "case_ref", "date", "value", "flag", "entered_by", "entered_at", "corrected",
                       "correction_reason"], f"{unit.name.lower()}-entries.csv")


from . import governance  # noqa: E402  (routes for access, weights, team view, questions and the coordinator)

app.include_router(governance.router)

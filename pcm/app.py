"""PrecisionGate - pilot MVP web application.

Run:  python -m pcm.seed  &&  uvicorn pcm.app:app --reload
"""
from __future__ import annotations

import csv
import io
import os
import random
from collections.abc import Collection
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from starlette.middleware.sessions import SessionMiddleware

from . import api as pcm_api
from . import db as dbm
from . import permissions as perm
from . import scoring as sc
from . import services as sv
from .models import ROLES, Action, ChangeRequest, Entry, Flag, Incident, Kpi, SourceCheck, Unit, User

HERE = Path(__file__).parent
DEV_SECRET = "dev-only-change-me"


def session_secret(env=os.environ) -> str:
    """The session-signing key. Fails closed: outside development (PCM_ENV=dev) a real key is required."""
    secret = env.get("PCM_SECRET", "")
    if env.get("PCM_ENV") == "dev":
        return secret or DEV_SECRET
    if len(secret) < 32 or secret == DEV_SECRET:
        raise RuntimeError("Set PCM_SECRET to a random key of at least 32 characters "
                           "(or PCM_ENV=dev for local development only).")
    return secret


def trusted_hosts(env=os.environ) -> set[str]:
    """Extra host[:port] values a form may be posted from, e.g. the public name behind a reverse proxy."""
    return {h.strip().lower() for h in env.get("PCM_TRUSTED_HOSTS", "").split(",") if h.strip()}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Refuse to start unless the database is at the latest migration. Never upgrade it here: changing a
    hospital's database is a deliberate step taken after a backup (docs/MIGRATIONS.md)."""
    problem = dbm.schema_problem()
    if problem:
        raise RuntimeError(problem)
    yield


app = FastAPI(title="PrecisionGate (pilot MVP)", lifespan=lifespan)
# SameSite=strict: the browser never sends the session cookie on a request started by another site.
app.add_middleware(SessionMiddleware, secret_key=session_secret(), same_site="strict",
                   https_only=os.environ.get("PCM_HTTPS_ONLY") == "1")
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
templates.env.globals.update(PILLARS=sc.PILLARS, PILLAR_LABELS=sc.PILLAR_LABELS, ROLES=ROLES, can=perm.can)


def same_origin(request: Request, extra_hosts: Collection[str] = ()) -> bool:
    """CSRF defence: a state-changing request must come from a page on this site.

    Browsers send Origin (or at least Referer) on every cross-site POST, so a missing or foreign value is refused.
    Requests with neither header are not from a browser form and cannot carry a victim's cookie; they are allowed.
    """
    source = request.headers.get("origin") or request.headers.get("referer")
    if source is None:
        return True
    netloc = urlsplit(source).netloc.lower()  # "null" (opaque origin) gives ""
    return bool(netloc) and (netloc == request.headers.get("host", "").lower() or netloc in extra_hosts)


@app.middleware("http")
async def _csrf_origin_check(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS") and not same_origin(request, trusted_hosts()):
        return PlainTextResponse("Cross-site request refused.", status_code=403)
    return await call_next(request)


@app.middleware("http")
async def _invalidate_cache(request: Request, call_next):
    response = await call_next(request)
    if request.method == "POST":
        pcm_api.bump()  # any write may change a score
    return response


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


def require(user: User, action: str, unit: Unit, obj=None):
    """Refuse with 403 unless pcm.permissions allows ``action`` (role, scope and object rules)."""
    if not sv.in_scope(user, unit):
        raise HTTPException(403, "Outside your scope")
    if not perm.can(user, action, unit, obj):
        raise HTTPException(403, perm.DENIED[action])


def _opt_int(raw: str, what: str) -> int | None:
    """An optional id from a form field: blank means none; anything else must be a whole number."""
    if not raw.strip():
        return None
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(400, f"Invalid {what}.") from None


def _kpi_in(db, kpi_id: int | None, unit: Unit) -> Kpi | None:
    """The KPI, which must belong to ``unit``; ids from forms are never trusted."""
    if kpi_id is None:
        return None
    kpi = db.get(Kpi, kpi_id)
    if kpi is None or kpi.unit_id != unit.id:
        raise HTTPException(400, "That KPI does not belong to this unit.")
    return kpi


def _parse(fn, raw: str, what: str):
    try:
        return fn(raw)
    except ValueError:
        raise HTTPException(400, f"Invalid {what}.") from None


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
    sv.audit(db, user, "login", "user", user.id, unit_id=user.unit_id)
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
    return RedirectResponse("/command", status_code=303)


@app.get("/command", response_class=HTMLResponse)
def command(request: Request, user=Depends(current_user)):
    """The visual command view: chain -> hospital -> department -> KPI."""
    return render(request, "command.html", user)


@app.get("/api/tree")
def api_tree(period: str | None = None, user=Depends(current_user), db=Depends(get_db)):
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
    require_scope(user, e.kpi.unit)
    return render(request, "entry.html", user, entry=e, history=sv.entry_history(db, e),
                  can_correct=sv.can_enter(user, e.kpi))


# --------------------------------------------------------------- entry grid

@app.get("/grid/{unit_id}", response_class=HTMLResponse)
def grid(unit_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    kpis = [k for k in db.scalars(select(Kpi).where(Kpi.unit_id == unit.id).order_by(Kpi.id)).all()
            if sv.can_enter(user, k)]
    period = sv.period_of(sv.now())
    recent = [e for e in sv.current_entries(db, [k.id for k in kpis], period)][-40:][::-1]
    return render(request, "grid.html", user, unit=unit, kpis=kpis, recent=recent, today=sv.now().date())


@app.post("/entries")
def add_entries(request: Request, unit_id: int = Form(...), kpi_id: list[int] = Form(...),
                entry_date: list[str] = Form(...), case_ref: list[str] = Form(...), value: list[str] = Form(...),
                user=Depends(current_user), db=Depends(get_db)):
    if not len(kpi_id) == len(entry_date) == len(case_ref) == len(value):
        # Each grid row sends one of each; uneven lists mean a malformed form. Refuse rather than pair them up
        # wrongly or silently drop the extras.
        raise HTTPException(400, "Every row needs a KPI, date, case reference and value.")
    saved = 0
    for kid, d, ref, val in zip(kpi_id, entry_date, case_ref, value, strict=True):
        if not val.strip():
            continue
        kpi = db.get(Kpi, kid)
        if not kpi or not sv.can_enter(user, kpi):
            raise HTTPException(403, perm.DENIED["entry.write"])
        ed = _parse(date.fromisoformat, d, "entry date")
        t = sv.now()
        late = t > datetime.combine(ed, datetime.min.time()) + timedelta(days=1, hours=23, minutes=59)  # due within 24h of day end
        e = Entry(kpi_id=kpi.id, period=sv.period_of(ed), entry_date=ed, case_ref=ref.strip() or None,
                  value=_parse(float, val, "value"), entered_by_id=user.id, entered_at=t, source=kpi.source,
                  trust_tier=kpi.trust_tier, late=late)
        db.add(e)
        db.flush()
        sv.audit(db, user, "entry.create", "entry", e.id, unit_id=kpi.unit_id, kpi=kpi.code, value=e.value, late=late)
        saved += 1
    db.commit()
    return RedirectResponse(f"/grid/{unit_id}?saved={saved}", status_code=303)


@app.post("/entries/{entry_id}/correct")
def correct_entry(entry_id: int, value: float = Form(...), reason_code: str = Form(...), reason: str = Form(""),
                  user=Depends(current_user), db=Depends(get_db)):
    old = db.get(Entry, entry_id) or _404()
    if not sv.can_enter(user, old.kpi):
        raise HTTPException(403, perm.DENIED["entry.write"])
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
    sv.audit(db, user, "entry.correct", "entry", new.id, unit_id=old.kpi.unit_id, was=old.value, now=value, reason=full_reason)
    db.commit()
    return RedirectResponse(f"/entry/{new.id}", status_code=303)


# ---------------------------------------------------------------- incidents

@app.get("/incidents/new", response_class=HTMLResponse)
def incident_form(request: Request, unit_id: int, entry_id: int | None = None, kpi_id: int | None = None,
                  user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require(user, "incident.report", unit)
    return render(request, "incident_new.html", user, unit=unit, entry_id=entry_id, kpi_id=kpi_id,
                  now=sv.now().strftime("%Y-%m-%dT%H:%M"))


@app.post("/incidents")
def create_incident(unit_id: int = Form(...), priority: str = Form(...), title: str = Form(...),
                    description: str = Form(""), occurred_at: str = Form(...), entry_id: str = Form(""),
                    kpi_id: str = Form(""), user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require(user, "incident.report", unit)
    if priority not in ("P1", "P2", "P3", "P4"):
        raise HTTPException(400)
    occurred = _parse(datetime.fromisoformat, occurred_at, "time of occurrence")
    kpi = _kpi_in(db, _opt_int(kpi_id, "KPI"), unit)
    eid = _opt_int(entry_id, "entry")
    if eid is not None:
        entry = db.get(Entry, eid)
        if entry is None or entry.kpi.unit_id != unit.id:
            raise HTTPException(400, "That entry does not belong to this unit.")
    inc = Incident(unit_id=unit.id, priority=priority, title=title, description=description, reported_by_id=user.id,
                   reported_at=sv.now(), occurred_at=occurred,
                   linked_entry_ids=[eid] if eid is not None else [], linked_kpi_ids=[kpi.id] if kpi else [])
    db.add(inc)
    db.flush()
    sv.audit(db, user, "incident.create", "incident", inc.id, unit_id=unit.id, priority=priority, title=title)
    db.commit()
    return RedirectResponse(f"/incidents/{inc.id}", status_code=303)


@app.get("/incidents/{inc_id}", response_class=HTMLResponse)
def incident_page(inc_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    inc = db.get(Incident, inc_id) or _404()
    require_scope(user, inc.unit)
    ev = sc.CriticalEvent(inc.occurred_at, inc.contained_at, inc.reviewed_at)
    entries = [db.get(Entry, i) for i in inc.linked_entry_ids or []]
    return render(request, "incident.html", user, inc=inc, status=ev.status(sv.now()) if inc.critical else None,
                  containment_due=inc.occurred_at + sc.CONTAINMENT_DEADLINE,
                  review_due=inc.occurred_at + sc.REVIEW_DEADLINE, entries=[e for e in entries if e],
                  kpis=[db.get(Kpi, k) for k in inc.linked_kpi_ids or []])


@app.post("/incidents/{inc_id}/{step}")
def incident_step(inc_id: int, step: str, user=Depends(current_user), db=Depends(get_db)):
    inc = db.get(Incident, inc_id) or _404()
    require(user, "incident.step", inc.unit)
    if step == "contain" and inc.contained_at is None:
        inc.contained_at, inc.contained_by_id = sv.now(), user.id
    elif step == "review" and inc.reviewed_at is None:
        if inc.contained_at is None:
            raise HTTPException(400, "Record containment first.")
        inc.reviewed_at, inc.reviewed_by_id = sv.now(), user.id
    else:
        raise HTTPException(400)
    sv.audit(db, user, f"incident.{step}", "incident", inc.id, unit_id=inc.unit_id)
    db.commit()
    return RedirectResponse(f"/incidents/{inc.id}", status_code=303)


# -------------------------------------------------------- flags and actions

@app.post("/flags")
def raise_flag(unit_id: int = Form(...), question: str = Form(...), kpi_id: str = Form(""),
               user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require(user, "flag.raise", unit)
    kpi = _kpi_in(db, _opt_int(kpi_id, "KPI"), unit)
    f = Flag(unit_id=unit.id, kpi_id=kpi.id if kpi else None, raised_by_id=user.id, raised_at=sv.now(),
             question=question)
    db.add(f)
    db.flush()
    sv.audit(db, user, "flag.raise", "flag", f.id, unit_id=unit.id, question=question)
    db.commit()
    return RedirectResponse(f"/unit/{unit.id}#flags", status_code=303)


@app.post("/flags/{flag_id}/answer")
def answer_flag(flag_id: int, answer: str = Form(...), user=Depends(current_user), db=Depends(get_db)):
    f = db.get(Flag, flag_id) or _404()
    require(user, "flag.answer", f.unit)
    f.answer, f.answered_by_id, f.answered_at = answer, user.id, sv.now()
    sv.audit(db, user, "flag.answer", "flag", f.id, unit_id=f.unit_id)
    db.commit()
    return RedirectResponse(f"/unit/{f.unit_id}#flags", status_code=303)


@app.post("/actions")
def create_action(unit_id: int = Form(...), title: str = Form(...), owner_id: int = Form(...),
                  due_date: str = Form(...), kpi_id: str = Form(""), user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require(user, "action.create", unit)
    owner = db.get(User, owner_id)
    if owner is None or owner.role == "auditor" or not sv.in_scope(owner, unit):
        raise HTTPException(400, "The action's owner must work in or above this unit.")
    kpi = _kpi_in(db, _opt_int(kpi_id, "KPI"), unit)
    a = Action(unit_id=unit.id, title=title, owner_id=owner.id, due_date=_parse(date.fromisoformat, due_date, "due date"),
               kpi_id=kpi.id if kpi else None)
    db.add(a)
    db.flush()
    sv.audit(db, user, "action.create", "action", a.id, unit_id=unit.id, title=title)
    db.commit()
    return RedirectResponse(f"/unit/{unit.id}#actions", status_code=303)


@app.post("/actions/{action_id}/advance")
def advance_action(action_id: int, user=Depends(current_user), db=Depends(get_db)):
    a = db.get(Action, action_id) or _404()
    require(user, "action.advance", a.unit, a)
    stages = ["calibrate", "analyse", "refine", "execute", "closed"]
    i = stages.index(a.stage)
    if i < len(stages) - 1:
        a.stage = stages[i + 1]
        if a.stage == "closed":
            a.closed_at = sv.now()
    sv.audit(db, user, "action.advance", "action", a.id, unit_id=a.unit_id, stage=a.stage)
    db.commit()
    return RedirectResponse(f"/unit/{a.unit_id}#actions", status_code=303)


# -------------------------------------------------- configuration changes

@app.get("/changes", response_class=HTMLResponse)
def changes(request: Request, user=Depends(current_user), db=Depends(get_db)):
    rows = [c for c in db.scalars(select(ChangeRequest).order_by(ChangeRequest.proposed_at.desc())).all()
            if sv.in_scope(user, c.unit)]
    return render(request, "changes.html", user, rows=rows)


@app.post("/changes")
def propose_change(unit_id: int = Form(...), kind: str = Form(...), kpi_id: str = Form(""), reason: str = Form(...),
                   new_value: str = Form(""), user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require(user, "change.propose", unit)
    if not reason.strip():
        raise HTTPException(400, "A reason is required.")
    kpi = _kpi_in(db, _opt_int(kpi_id, "KPI"), unit)
    if kind.startswith("kpi_") and kpi is None:
        raise HTTPException(400, "Choose the KPI to change.")
    if kind in ("kpi_target", "kpi_floor", "kpi_weight"):
        assert kpi is not None  # guaranteed by the check above
        field = kind.split("_")[1]
        old, new = {field: getattr(kpi, field)}, {field: _parse(float, new_value, "value")}
        if field in ("target", "floor"):
            t = new["target"] if field == "target" else kpi.target
            f = new["floor"] if field == "floor" else kpi.floor
            if t == f:
                raise HTTPException(400, "Target and floor must differ.")
    elif kind == "kpi_na":
        assert kpi is not None
        old, new = {"not_applicable": kpi.not_applicable}, {"not_applicable": not kpi.not_applicable}
    elif kind == "pillar_weights":
        weights = {}
        for part in new_value.split(","):
            if part.strip():
                p, sep, v = part.partition("=")
                if not sep or p.strip() not in sc.PILLARS:
                    raise HTTPException(400, f"Unknown pillar {p}")
                weights[p.strip()] = _parse(float, v, f"weight for {p.strip()}")
        errs = sc.check_weights(weights, unit.template or "")
        if errs:
            raise HTTPException(400, " ".join(errs))
        old, new = {"weights": unit.weights}, {"weights": weights}
    else:
        raise HTTPException(400, "Unknown change type")
    c = ChangeRequest(unit_id=unit.id, kind=kind, kpi_id=kpi.id if kpi else None, old_value=old, new_value=new,
                      reason=reason, proposed_by_id=user.id, proposed_at=sv.now())
    db.add(c)
    db.flush()
    sv.audit(db, user, "config.propose", "change_request", c.id, unit_id=unit.id, kind=kind, old=old, new=new, reason=reason)
    db.commit()
    return RedirectResponse("/changes", status_code=303)


@app.post("/changes/{cid}/{decision}")
def decide_change(cid: int, decision: str, note: str = Form(""), user=Depends(current_user), db=Depends(get_db)):
    c = db.get(ChangeRequest, cid) or _404()
    require(user, "change.decide", c.unit, c)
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
    sv.audit(db, user, f"config.{c.status}", "change_request", c.id, unit_id=c.unit_id, note=note)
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
    require(user, "source_check", e.kpi.unit, e)
    db.add(SourceCheck(entry_id=e.id, checked_by_id=user.id, checked_at=sv.now(), matches=matches == "yes", note=note))
    sv.audit(db, user, "source_check", "entry", e.id, unit_id=e.kpi.unit_id, matches=matches == "yes")
    db.commit()
    return RedirectResponse(f"/source-check/{e.kpi.unit_id}", status_code=303)


# --------------------------------------------------------- brief and exports

@app.get("/brief", response_class=HTMLResponse)
def brief(request: Request, user=Depends(current_user), db=Depends(get_db)):
    period = sv.period_of(sv.now())
    items = sv.morning_brief(db, user, period)
    score = sv.score_unit(db, user.unit, period)
    return render(request, "brief.html", user, items=items, score=score)


@app.get("/audit", response_class=HTMLResponse)
def audit_page(request: Request, user=Depends(current_user), db=Depends(get_db)):
    require(user, "audit.view", user.unit)
    rows = sv.audit_rows(db, user, limit=300)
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
    require(user, "audit.view", user.unit)
    rows = sv.audit_rows(db, user)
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

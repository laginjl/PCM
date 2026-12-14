"""Access control, weights, the HOD department view, questions and the AI coordinator.

Rules (founder, 14 Dec 2026), enforced in services.py:
- The group CEO controls chain-level access, cross-hospital access for directors,
  and each hospital's weight in the chain.
- Each hospital director is the sole authority inside their hospital: who sees what,
  department weights, and approval of HOD requests.
- HODs see their own department, set up KPIs and request weight changes; the director
  approves, or lets that HOD change KPI weights directly.
- Staff enter their KPIs, report incidents and answer questions. No scores, no graphs.
- The scoring formula itself is fixed in code and cannot be edited by anyone in the app.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Body, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from . import coordinator as ai
from . import scoring as sc
from . import services as sv
from .app import _404, current_user, get_db, render, require_dashboards, require_scope
from .models import AccessGrant, AiSuggestion, ChangeRequest, Entry, Flag, Incident, Kpi, Unit, User

router = APIRouter()

KIND_LABELS = {"view": "Can see", "kpi_weights": "May change KPI weights", "restrict": "Blocked from"}


# ------------------------------------------------------------------ access

def _hospital_units(db, granter: User) -> list[Unit]:
    """Units a granter may hand out, as a flat indented list."""
    top = granter.unit if granter.role in ("ceo", "director") else None
    if top is None:
        return []
    out = []

    def walk(u, depth):
        out.append((u, depth))
        if depth < 2:
            for c in u.children:
                walk(c, depth + 1)
    walk(top, 0)
    return out


@router.get("/access", response_class=HTMLResponse)
def access_page(request: Request, user=Depends(current_user), db=Depends(get_db)):
    if user.role not in ("ceo", "director"):
        raise HTTPException(403, "Only the group CEO and hospital directors manage access.")
    people = sv.people_manageable_by(db, user)
    grants = db.scalars(select(AccessGrant).where(AccessGrant.revoked_at.is_(None))).all()
    by_user: dict[int, list[AccessGrant]] = {}
    for g in grants:
        by_user.setdefault(g.user_id, []).append(g)
    history = db.scalars(select(AccessGrant).where(AccessGrant.granted_by_id == user.id)
                         .order_by(AccessGrant.id.desc()).limit(20)).all()
    rows = []
    for p in people:
        default = "Whole hospital" if p.role == "director" else (
            "Own department" if p.role == "hod" else (("Whole group" if p.unit.level == "group" else "Own hospital")
                                                    if p.role == "quality" else
                                                    ("Entry only" if p.role == "owner" else "Nothing yet")))
        rows.append({"user": p, "default": default, "grants": by_user.get(p.id, [])})
    groups: dict[str, list] = {}
    for r in rows:
        u = r["user"]
        h = sv.hospital_of(u.unit)
        if user.role == "ceo":
            key = "Group leadership" if h is None else "Hospital directors"
        else:
            key = "Hospital management" if u.unit.level == "hospital" else u.unit.name
        groups.setdefault(key, []).append(r)
    return render(request, "access.html", user, groups=groups, units=_hospital_units(db, user),
                  history=history, KIND_LABELS=KIND_LABELS)


@router.post("/access/grant")
def grant(user_id: int = Form(...), unit_id: int = Form(...), kind: str = Form("view"), note: str = Form(""),
          user=Depends(current_user), db=Depends(get_db)):
    grantee = db.get(User, user_id) or _404()
    unit = db.get(Unit, unit_id) or _404()
    why = sv.grant_refusal(user, grantee, unit, kind)
    if why:
        raise HTTPException(403, why)
    dup = db.scalars(select(AccessGrant).where(AccessGrant.user_id == grantee.id, AccessGrant.unit_id == unit.id,
                                               AccessGrant.kind == kind, AccessGrant.revoked_at.is_(None))).first()
    if not dup:
        g = AccessGrant(user_id=grantee.id, unit_id=unit.id, kind=kind, granted_by_id=user.id, granted_at=sv.now(),
                        note=note.strip() or None)
        db.add(g)
        db.flush()
        sv.audit(db, user, f"access.{kind}", "access_grant", g.id, to=grantee.name, unit=unit.name, note=note)
        db.commit()
    return RedirectResponse("/access", status_code=303)


@router.post("/access/{gid}/revoke")
def revoke(gid: int, user=Depends(current_user), db=Depends(get_db)):
    g = db.get(AccessGrant, gid) or _404()
    why = sv.grant_refusal(user, g.user, g.unit, g.kind)
    if why:
        raise HTTPException(403, why)
    if g.revoked_at is None:
        g.revoked_at, g.revoked_by_id = sv.now(), user.id
        sv.audit(db, user, "access.revoke", "access_grant", g.id, to=g.user.name, unit=g.unit.name, kind=g.kind)
        db.commit()
    return RedirectResponse("/access", status_code=303)


# ----------------------------------------------------------------- weights

@router.get("/weights/{unit_id}", response_class=HTMLResponse)
def weights_page(unit_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    ctx = dict(unit=unit, breadcrumbs=list(reversed(sv.ancestors(unit))))
    if unit.level == "department":
        kpis = db.scalars(select(Kpi).where(Kpi.unit_id == unit.id).order_by(Kpi.pillar, Kpi.id)).all()
        pending = db.scalars(select(ChangeRequest).where(ChangeRequest.unit_id == unit.id,
                                                        ChangeRequest.status == "pending")).all()
        ctx.update(kpis=kpis, direct=sv.can_edit_kpi_weights(user, unit),
                   can_request=user.role in ("hod", "quality") and user.unit_id in {a.id for a in sv.ancestors(unit)},
                   pending={c.kpi_id: c for c in pending if c.kind == "kpi_weight"},
                   own_weight_editable=sv.can_set_unit_weight(user, unit),
                   weight_errors=sc.check_weights(unit.weights or {}, unit.template or ""))
    else:
        ctx.update(children=list(unit.children), child_editable={c.id: sv.can_set_unit_weight(user, c)
                                                                 for c in unit.children},
                   own_weight_editable=sv.can_set_unit_weight(user, unit))
    ctx["who_sets"] = ("the group CEO" if unit.level == "hospital" else
                       "the hospital director" if unit.level == "department" else "the board")
    return render(request, "weights.html", user, **ctx)


def _lam(u: Unit) -> float:
    vals = list((u.lambdas or {}).values())
    return round(100 * (sum(vals) / len(vals) if vals else 1.0))


@router.post("/weights/{unit_id}/importance")
def set_importance(unit_id: int, weight: float = Form(...), reason: str = Form(""), user=Depends(current_user),
                   db=Depends(get_db)):
    """A hospital's weight in the chain (CEO) or a department's weight in its hospital (director)."""
    unit = db.get(Unit, unit_id) or _404()
    if not sv.can_set_unit_weight(user, unit):
        who = "the group CEO" if unit.level == "hospital" else "this hospital's director"
        raise HTTPException(403, f"Only {who} sets the weight of {unit.name}.")
    if not 1 <= weight <= 300:
        raise HTTPException(400, "Weight must be between 1 and 300 (100 = standard).")
    old = _lam(unit)
    unit.lambdas = {p: weight / 100 for p in sc.PILLARS}
    sv.audit(db, user, "weight.importance", "unit", unit.id, unit=unit.name, old=old, new=weight, reason=reason)
    db.commit()
    return RedirectResponse(f"/weights/{unit.parent_id}", status_code=303)


@router.post("/weights/{unit_id}/pillars")
async def set_pillars(unit_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    form = await request.form()
    unit = db.get(Unit, unit_id) or _404()
    if not sv.can_set_unit_weight(user, unit):
        raise HTTPException(403, f"You cannot change the pillar weights of {unit.name}.")
    try:
        raw = {p: float(form.get(p, 0) or 0) for p in sc.PILLARS}
    except ValueError:
        raise HTTPException(400, "Weights must be numbers.")
    total = sum(raw.values())
    if total <= 0:
        raise HTTPException(400, "At least one pillar needs weight.")
    weights = {p: round(v / total, 4) for p, v in raw.items() if v > 0}
    errs = sc.check_weights(weights, unit.template or "") if unit.level == "department" else []
    if errs:
        raise HTTPException(400, " ".join(errs))
    old = unit.weights
    unit.weights = weights
    sv.audit(db, user, "weight.pillars", "unit", unit.id, unit=unit.name, old=old, new=weights,
             reason=form.get("reason", ""))
    db.commit()
    return RedirectResponse(f"/weights/{unit.id}", status_code=303)


@router.post("/weights/kpi/{kpi_id}")
def set_kpi_weight(kpi_id: int, weight: float = Form(...), reason: str = Form(""), user=Depends(current_user),
                   db=Depends(get_db)):
    """Director (or an HOD the director has allowed) changes a KPI weight directly."""
    kpi = db.get(Kpi, kpi_id) or _404()
    if not sv.can_edit_kpi_weights(user, kpi.unit):
        raise HTTPException(403, "Send a request instead: the hospital director approves weight changes.")
    if weight <= 0:
        raise HTTPException(400, "A weight must be above zero.")
    old = kpi.weight
    kpi.weight, kpi.config_version = weight, kpi.config_version + 1
    sv.audit(db, user, "weight.kpi", "kpi", kpi.id, kpi=kpi.code, old=old, new=weight, reason=reason)
    db.commit()
    return RedirectResponse(f"/weights/{kpi.unit_id}", status_code=303)


# ------------------------------------------------------- HOD department view

@router.get("/team/{unit_id}", response_class=HTMLResponse)
def team_page(unit_id: int, request: Request, user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    if unit.level != "department":
        return RedirectResponse(f"/unit/{unit.id}", status_code=303)
    period = sv.period_of(sv.now())
    score = sv.score_unit(db, unit, period)
    kpis = db.scalars(select(Kpi).where(Kpi.unit_id == unit.id).order_by(Kpi.id)).all()
    incidents = db.scalars(select(Incident).where(Incident.unit_id == unit.id)).all()
    views = [sv.kpi_view(db, k, period, incidents=incidents) for k in kpis]
    # importance of each KPI = its share of the department grade: pillar weight x KPI weight within its pillar
    pw = {p: (unit.weights or {}).get(p, 0) for p in sc.PILLARS}
    in_pillar: dict[str, float] = {}
    for k in kpis:
        if not k.not_applicable:
            in_pillar[k.pillar] = in_pillar.get(k.pillar, 0) + k.weight
    rows = []
    for v in views:
        k = v.kpi
        share = 0 if k.not_applicable or not in_pillar.get(k.pillar) else pw.get(k.pillar, 0) * k.weight / in_pillar[k.pillar]
        rows.append({"v": v, "share": share})
    tot = sum(r["share"] for r in rows) or 1
    for r in rows:
        r["share"] = r["share"] / tot
    rows.sort(key=lambda r: -r["share"])
    # who is doing what: per person this month
    entries = sv.current_entries(db, [k.id for k in kpis], period)
    staff = db.scalars(select(User).where(User.unit_id == unit.id)).all()
    team = []
    for u in staff:
        mine = [e for e in entries if e.entered_by_id == u.id]
        owned = [k for k in kpis if k.owner_id == u.id]
        if not mine and not owned:
            continue
        on_time = sum(not e.late for e in mine)
        in_target = sum(sc.normalise(e.value, e.kpi.target, e.kpi.floor) >= 1 for e in mine)
        at_floor = sum(sc.normalise(e.value, e.kpi.target, e.kpi.floor) <= 0 for e in mine)
        overdue = [k for k in owned if next((v for v in views if v.kpi.id == k.id)).result.state == "overdue"]
        team.append({"u": u, "owned": owned, "n": len(mine), "on_time": on_time / len(mine) if mine else None,
                     "in_target": in_target / len(mine) if mine else None, "at_floor": at_floor,
                     "overdue": overdue,
                     "corrections": sum(1 for e in mine if e.supersedes_id)})
    flags = db.scalars(select(Flag).where(Flag.unit_id == unit.id).order_by(Flag.raised_at.desc()).limit(8)).all()
    return render(request, "team.html", user, unit=unit, score=score, rows=rows, team=team, flags=flags,
                  breadcrumbs=list(reversed(sv.ancestors(unit))), incidents=incidents[:6], now=sv.now(),
                  direct=sv.can_edit_kpi_weights(user, unit))


# ---------------------------------------------------------------- questions

def _to_me(db, user: User) -> list[Flag]:
    rows = db.scalars(select(Flag).where(Flag.answer.is_(None)).order_by(Flag.raised_at)).all()
    return [f for f in rows if f.to_user_id == user.id or (f.to_user_id is None and user.role == "hod"
                                                          and f.unit_id == user.unit_id)]


SENIOR = {"ceo": 0, "leader": 1, "director": 2, "manager": 3, "quality": 3, "hod": 4}


@router.get("/api/inbox")
def api_inbox(user=Depends(current_user), db=Depends(get_db)):
    out = []
    for f in _to_me(db, user):
        out.append({"id": f.id, "question": f.question, "from": f.raised_by.name,
                    "from_role": f.raised_by.role, "senior": SENIOR.get(f.raised_by.role, 9) <= 2,
                    "about": f.kpi.name if f.kpi else (f"incident #{f.incident_id}" if f.incident_id else f.unit.name),
                    "unit": f.unit.name, "at": f.raised_at.isoformat(timespec="minutes"), "seen": f.seen_at is not None})
    out.sort(key=lambda x: (not x["senior"], x["at"]))
    return {"items": out}


@router.post("/api/inbox/{fid}/seen")
def inbox_seen(fid: int, user=Depends(current_user), db=Depends(get_db)):
    f = db.get(Flag, fid) or _404()
    if f in _to_me(db, user) and f.seen_at is None:
        f.seen_at = sv.now()
        sv.audit(db, user, "flag.seen", "flag", f.id)
        db.commit()
    return {"ok": True}


@router.get("/inbox", response_class=HTMLResponse)
def inbox(request: Request, user=Depends(current_user), db=Depends(get_db)):
    asked = db.scalars(select(Flag).where(Flag.raised_by_id == user.id).order_by(Flag.raised_at.desc()).limit(30)).all()
    answered = db.scalars(select(Flag).where(Flag.answered_by_id == user.id).order_by(Flag.answered_at.desc())
                          .limit(10)).all()
    return render(request, "inbox.html", user, to_me=_to_me(db, user), asked=asked, answered=answered, now=sv.now())


@router.get("/api/people/{unit_id}")
def people_for_unit(unit_id: int, user=Depends(current_user), db=Depends(get_db)):
    """Who a question about this unit can go to."""
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    ids = [unit.id] + ([unit.parent_id] if unit.parent_id else [])
    ppl = db.scalars(select(User).where(User.unit_id.in_(ids))).all()
    return [{"id": p.id, "name": p.name, "role": p.role} for p in ppl if p.id != user.id
            and p.role in ("hod", "owner", "reviewer", "quality", "director", "manager")]


# --------------------------------------------------------------- coordinator

@router.get("/coordinator", response_class=HTMLResponse)
def coordinator_page(request: Request, user=Depends(current_user)):
    return render(request, "coordinator.html", user, st=ai.status())


@router.get("/api/coordinator/status")
def ai_status(user=Depends(current_user)):
    return ai.status()


@router.get("/api/coordinator/digest")
def ai_digest(user=Depends(current_user), db=Depends(get_db)):
    s = ai.digest(db, user)
    db.commit()
    return s.to_dict()


@router.get("/api/coordinator/kpi/{kpi_id}")
def ai_kpi(kpi_id: int, user=Depends(current_user), db=Depends(get_db)):
    kpi = db.get(Kpi, kpi_id) or _404()
    require_scope(user, kpi.unit)
    s = ai.explain_kpi(db, user, kpi)
    db.commit()
    return s.to_dict()


@router.get("/api/coordinator/change/{cid}")
def ai_change(cid: int, user=Depends(current_user), db=Depends(get_db)):
    c = db.get(ChangeRequest, cid) or _404()
    require_scope(user, c.unit)
    s = ai.review_change(db, user, c)
    db.commit()
    return s.to_dict()


@router.get("/api/coordinator/question")
def ai_question(unit_id: int, kpi_id: int | None = None, incident_id: int | None = None,
                user=Depends(current_user), db=Depends(get_db)):
    unit = db.get(Unit, unit_id) or _404()
    require_scope(user, unit)
    s = ai.draft_question(db, user, unit, db.get(Kpi, kpi_id) if kpi_id else None,
                          db.get(Incident, incident_id) if incident_id else None)
    db.commit()
    return s.to_dict()


@router.post("/api/coordinator/triage")
def ai_triage(payload: dict = Body(...), user=Depends(current_user), db=Depends(get_db)):
    s = ai.triage_incident(db, user, str(payload.get("text", ""))[:4000])
    db.commit()
    return s.to_dict()


@router.post("/api/coordinator/{sid}/outcome")
def ai_outcome(sid: int, payload: dict = Body(...), user=Depends(current_user), db=Depends(get_db)):
    row = db.get(AiSuggestion, sid) or _404()
    if row.user_id != user.id or payload.get("outcome") not in ("used", "edited", "dismissed"):
        raise HTTPException(400)
    row.outcome = payload["outcome"]
    sv.audit(db, user, "ai.outcome", "ai_suggestion", row.id, outcome=row.outcome, task=row.task)
    db.commit()
    return {"ok": True}

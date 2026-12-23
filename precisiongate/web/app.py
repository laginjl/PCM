"""The everyday pages. Views read stored results and call services; they never compute a score."""
from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .. import clock
from ..domain import ggb, spc
from ..domain.frame import PILLARS
from ..models import (
    AuditEvent,
    CareAction,
    ChangeRequest,
    CriticalEvent,
    CriticalRequirement,
    Evaluation,
    Evidence,
    GiItem,
    Indicator,
    Judgement,
    Kpi,
    Licence,
    MetricSpec,
    RoleAssignment,
    Score,
    Tenant,
    Unit,
    User,
    WeightSet,
)
from ..services import (
    access,
    audit,
    auth,
    changes,
    compute,
    cycle,
    events,
    evidence,
    gate,
    intelligence,
    judging,
    setup,
)
from ..services.errors import Forbidden, RuleError
from . import admin
from .core import (
    COOKIE,
    HERE,
    Ctx,
    Missing,
    cards,
    crashed,
    env,
    go,
    opens,
    place,
    refused,
    view,
)

# ------------------------------------------------------------------- sign in

PERSONAS = [
    ("The group", ["ceo", "gquality", "council", "auditor", "board", "it"]),
    ("City hospital", ["director.city", "quality.city", "hod.emergency.city", "hod.intensive.city"]),
    ("Riverside hospital", ["director.riverside", "quality.riverside", "hod.internal.riverside", "staff.internal.riverside"]),
    ("Teaching hospital", ["director.teaching", "hod.laboratory.teaching"]),
]


def personas(c: Ctx) -> list[tuple[str, list[User]]]:
    """The people a visitor of the demonstration can be, and anyone added during the visit."""
    if not auth.demo_mode():
        return []
    rows = {u.login: u for u in c.db.scalars(select(User).where(User.login.in_([w for _, want in PERSONAS for w in want]), User.active))}
    added = c.db.scalars(select(User).join(Tenant, Tenant.id == User.tenant_id).where(User.must_change, User.active, Tenant.synthetic).order_by(User.id)).all()
    return [(title, [rows[w] for w in want if w in rows]) for title, want in PERSONAS] + [("Added by you", list(added))]


def signin_page(c: Ctx) -> Response:
    if c.user_or_none:
        return go("/")
    return c.render("signin.html", groups=personas(c), failed=False)


def signin(c: Ctx) -> Response:
    if auth.demo_mode() and "persona" in c.form:
        u = c.db.scalar(select(User).where(User.login == c.form["persona"], User.active))
        token = auth.open_session(c.db, u, "demo persona") if u and c.db.get(Tenant, u.tenant_id).synthetic else None  # type: ignore[union-attr]
    else:
        token = auth.sign_in(c.db, c.form.get("login", ""), c.form.get("password", ""))
    if token is None:
        c.db.commit()
        return c.render("signin.html", 401, groups=[], failed=True)
    if c.token:
        auth.sign_out(c.db, c.token)
    r = go("/")
    r.set_cookie(COOKIE, token, httponly=True, samesite="strict", secure=c.request.url.scheme == "https", path="/")
    return r


def signout(c: Ctx) -> Response:
    auth.sign_out(c.db, c.token)
    r = go("/signin")
    r.delete_cookie(COOKIE, path="/")
    return r


def password_page(c: Ctx) -> Response:
    if auth.demo_mode():
        return go("/")
    return c.render("password.html", failed="")


def password(c: Ctx) -> Response:
    f = c.form
    try:
        auth.change_password(c.db, c.user, f.get("old", ""), f.get("new", ""), f.get("again", ""))
    except RuleError as e:
        return c.render("password.html", 400, failed=str(e))
    return go("/", "password")


# --------------------------------------------------------------------- reading

def pick_view(c: Ctx) -> str:
    return "management" if c.query.get("view") == "management" else "league"


def pick_period(c: Ctx) -> str:
    p = c.query.get("cycle", c.period)
    known = c.db.scalars(select(Judgement.period).where(Judgement.tenant_id == c.user.tenant_id).distinct()).all()
    return p if p in known else c.period


def waiting(c: Ctx) -> dict:
    u = c.user
    mine = c.db.scalars(select(Judgement).join(Unit, Judgement.unit_id == Unit.id).where(
        Judgement.period == c.period, Judgement.current, Judgement.signed_by_id.is_(None), Unit.owner_id == u.id)).all()
    disputes = [j for j in c.db.scalars(select(Judgement).where(Judgement.tenant_id == u.tenant_id, Judgement.disagrees, Judgement.current,
                                                                Judgement.disagreement_decision == "")) if judging.may_decide(u, j)]
    props = [r for r in c.db.scalars(select(ChangeRequest).where(ChangeRequest.tenant_id == u.tenant_id, ChangeRequest.status == "pending"))
             if changes.may_decide(u, r)]
    return {"sign": [j for j in mine if judging.may_sign(u, j)], "disputes": disputes, "proposals": props, "verify": evidence.waiting(c.db, u)}


def task(cls: str, label: str, title: str, href: str, where: str = "", due: date | None = None) -> dict:
    return {"cls": cls, "label": label, "title": title, "href": href, "where": where, "due": due}


def entries(c: Ctx) -> tuple[list[dict], list]:
    """Figures this person still has to enter, and those already sent."""
    enter, sent = [], []
    for k in compute.Cycle(c.db, c.user.tenant_id, c.period).kpis:
        if k.enterer_id != c.user.id:
            continue
        e = evidence.newest(c.db, k, c.period)
        if e is None:
            enter.append(task("pending", "Enter", k.indicator.spec.name, f"/evidence/kpi/{k.id}", place(k.unit), clock.due_date(c.period, k.due_day)))
        elif not e.validations[-1].accepted:
            enter.insert(0, task("below_floor", "Sent back", k.indicator.spec.name, f"/evidence/kpi/{k.id}", e.validations[-1].note, clock.due_date(c.period, k.due_day)))
        else:
            sent.append((k, e))
    return enter, sent


def my_tasks(c: Ctx, mine: list[GiItem]) -> list[dict]:
    """One list, in the order of importance: the gate, what only this person can sign or approve, then the rest."""
    def item(i: GiItem) -> dict:
        cls, label = (("breach", "Breach") if i.detail["rule"] == "breach" else ("open", "Open event")) if i.basis == "gate" else (
            ("watch", "Missing data") if i.detail["rule"] == "incomplete" else {"level": ("below_floor", "Low result"), "change": ("watch", "Got worse"), "record": ("watch", "Hidden"),
                                                                                "escalation": ("below_floor", "Overdue")}[i.basis])
        return task(cls, label, i.headline, f"/item/{i.id}", place(i.unit), i.deadline)
    todo = waiting(c)
    out = [item(i) for i in mine if i.basis in ("gate", "escalation")]
    out += [task("pending", "Decide", f"{j.signed_by.name} disagrees with the result", f"/unit/{j.unit_id}", j.unit.name) for j in todo["disputes"] if j.signed_by]
    out += [task("pending", "Approve", f"{changes.KINDS[r.kind][0]}: {r.kpi.indicator.spec.name if r.kpi else r.new.get('name') or r.unit.name}", f"/change/{r.id}",
                 f"{place(r.unit)}. From {r.proposed_by.name}") for r in todo["proposals"]]
    if n := len(todo["verify"]):
        out.append(task("pending", "Check", f"{n} figure{'s' if n > 1 else ''} to check against the source", "/evidence", ", ".join(sorted({e.kpi.unit.name for e in todo["verify"]}))))
    out += [task("pending", "Sign", f"The result of {j.unit.name}", f"/unit/{j.unit_id}", clock.label(j.period)) for j in todo["sign"]]
    actions = c.db.scalars(select(CareAction).where(CareAction.owner_id == c.user.id, CareAction.stage.in_(("calibrate", "analyze", "refine", "execute"))))
    out += [task("pending", "Improve", a.action or a.kpi.indicator.spec.name, f"/care/{a.id}", place(a.unit), a.deadline if a.stage in ("refine", "execute") else None) for a in actions]
    return out + [item(i) for i in mine if i.basis not in ("gate", "escalation")]


def recently(c: Ctx) -> list[tuple]:
    """The last things that were finished, decided or reported where this person can see."""
    ids = {u.id for u in access.visible_units(c.user)}
    t = c.user.tenant_id
    out: list = []
    for a in c.db.scalars(select(CareAction).where(CareAction.tenant_id == t, CareAction.closed_at.is_not(None)).order_by(CareAction.closed_at.desc()).limit(20)):
        out.append((a.closed_at, f"Proven and closed: {a.action}", f"/care/{a.id}", a.unit))
    for r in c.db.scalars(select(ChangeRequest).where(ChangeRequest.tenant_id == t, ChangeRequest.decided_at.is_not(None)).order_by(ChangeRequest.decided_at.desc()).limit(20)):
        out.append((r.decided_at, f"{changes.KINDS[r.kind][0]} {r.status}", f"/change/{r.id}", r.unit))
    for e in c.db.scalars(select(CriticalEvent).where(CriticalEvent.tenant_id == t, CriticalEvent.critical).order_by(CriticalEvent.reported_at.desc()).limit(20)):
        when, what = max((x, n) for x, n in ((e.reported_at, "Reported"), (e.contained_at, "Contained"), (e.reviewed_at, "Reviewed")) if x)
        out.append((when, f"{what}: {e.title}", f"/event/{e.id}", e.unit))
    return [(d, text, href, place(u)) for d, text, href, u in sorted((x for x in out if x[3].id in ids), key=lambda x: x[0], reverse=True)[:5]]


def headline(x: dict | None, n: int) -> str:
    """The position in one sentence, without a number."""
    if x is None:
        return "No result yet. It appears after the first month of figures."
    g = x["r"].gate
    state = ("too few figures have arrived to judge the rest" if not x["reliable"] else
             {ggb.ON_TRACK: "the rest is on track", ggb.WATCH: "the rest needs watching", ggb.ACT_NOW: "the rest needs action now"}[x["verdict"]])
    if g.breaches:
        return f"{g.breaches} critical requirement{'s have' if g.breaches > 1 else ' has'} failed, and {state}."
    text = state.replace("the rest is", "On track,").replace("the rest needs", "Needs").replace("to judge the rest", "to judge the result")
    text = {"On track, on track": "On track"}.get(text, text)
    return text[0].upper() + text[1:] + (". No critical requirement has failed." if not g.open_events else f", with {g.open_events} critical event{'s' if g.open_events > 1 else ''} being handled.")


MONTHS = 6


def trends(c: Ctx, units: list[Unit], period: str, v: str) -> dict[int, tuple[list, frozenset[str]]]:
    """The last months of each unit's grade, and the months in which its rules changed."""
    past: dict[int, list[Judgement]] = {}
    for j in c.db.scalars(select(Judgement).where(Judgement.unit_id.in_([u.id for u in units]), Judgement.current, Judgement.period <= period,
                                                  Judgement.period > clock.shift(period, -MONTHS)).options(selectinload(Judgement.scores)).order_by(Judgement.period)):
        past.setdefault(j.unit_id, []).append(j)
    return {uid: ([(j.period, s.grade, s.band_low, s.band_high) for j in js for s in j.scores if s.view == v], rule_breaks(js, v)) for uid, js in past.items()}


def weakest_first(rows: list[dict]) -> list[dict]:
    """The Charter's order turned round: a breach first, then the lowest grade. A withheld grade comes before a known one."""
    return sorted(rows, key=lambda x: (not x["r"].gate.breaches, x["r"].grade.points if x["r"].grade else -1))


def overview(c: Ctx) -> Response:
    if not opens(c.user, None):
        return go("/admin/system") if c.can("system.view") else c.render("message.html", 403, title="No access", text="Your access has ended. Ask the hospital director.")
    if not access.sees_scores(c.user):
        enter, sent = entries(c)
        ids = {u.id for u in access.visible_units(c.user, "event.report")}
        f = compute.frame_for(c.db, c.user.tenant_id, c.period)
        rows = [(e, *gate.event_status(e, clock.now(), f, {"containment", "review"})) for e in c.db.scalars(
            select(CriticalEvent).where(CriticalEvent.tenant_id == c.user.tenant_id).order_by(CriticalEvent.occurred_at.desc()).limit(100)) if e.unit_id in ids]
        top = access.home_unit(c.user)
        return c.render("today.html", place=place(top) if top else "", enter=enter, sent=sent, events=rows, may_report=c.can("event.report"))
    top = access.home_unit(c.user)
    assert top is not None
    items = [i for i in intelligence.visible_items(c.db, c.user, c.period) if i.status == "open"]
    mine = [i for i in items if i.owner_id == c.user.id]
    me = next(iter(cards(c, [top], c.period, "league")), None)
    tasks = my_tasks(c, mine)
    return c.render("overview.html", top=top, me=me, prev=next(iter(cards(c, [top], clock.shift(c.period, -1), "league")), None), headline=headline(me, len(tasks)), tasks=tasks,
                    others=[i for i in items if i.owner_id != c.user.id], below=weakest_first(cards(c, list(top.children), c.period, "league")), trends=trends(c, [top, *top.children], c.period, "league"), recent=recently(c),
                    **indicator_rows(c, top, c.period, "league"))


def indicator_rows(c: Ctx, u: Unit, p: str, v: str) -> dict:
    evs = {e.kpi_id: e for e in c.db.scalars(select(Evaluation).join(Kpi).where(Kpi.unit_id == u.id, Evaluation.period == p, Evaluation.view == v)
                                             .options(selectinload(Evaluation.performance), selectinload(Evaluation.construct),
                                                      selectinload(Evaluation.standard)).order_by(Evaluation.id))}
    kpis = c.db.scalars(select(Kpi).join(Indicator).join(MetricSpec).where(Kpi.unit_id == u.id, MetricSpec.effective_cycle <= p)
                        .options(selectinload(Kpi.indicator).selectinload(Indicator.spec))).all()
    return {"evs": evs, "kpis": [k for k in kpis if not k.indicator.held_out and (k.indicator.core or v == "management")], "held": [k for k in kpis if k.indicator.held_out]}


def performance(c: Ctx) -> Response:
    top = access.home_unit(c.user)
    if top is None or not c.can("scores.view", top):
        raise Forbidden("You do not see results in this product.")
    if not cards(c, [top], c.period, "league"):
        return c.render("message.html", title="No results yet", text="Results appear here after the first month of figures.")
    return go(f"/unit/{top.id}")


def unit_page(c: Ctx) -> Response:
    u = c.get(Unit)
    access.require(c.user, "scores.view", u)
    p, v = pick_period(c), pick_view(c)
    got = cards(c, [u], p, v)
    if not got:
        raise Missing
    x = got[0]
    kids = weakest_first(cards(c, list(u.children), p, v))
    past = c.db.scalars(select(Judgement).where(Judgement.unit_id == u.id, Judgement.current, Judgement.period <= p)
                        .options(selectinload(Judgement.scores)).order_by(Judgement.period)).all()
    hist = [(j.period, s.grade, s.band_low, s.band_high) for j in past for s in j.scores if s.view == v]
    old = clock.shift(p, -1)
    items = [i for i in intelligence.visible_items(c.db, c.user, p) if i.status == "open" and i.unit_id in {d.id for d in access.descendants(u)}] if p == c.period else []
    facts = []
    if p == c.period and not items:
        at = min(clock.now(), clock.period_end(clock.shift(p, 1)))
        inside = {d.id for d in access.descendants(u)}
        cyc = compute.Cycle(c.db, u.tenant_id, p)
        for uid, fs in gate.facts(c.db, u.tenant_id, p, at, x["frame"], cyc.limit_breaches()).items():
            facts += [(c.db.get(Unit, uid), f) for f in fs if uid in inside]
    cycles = c.db.scalars(select(Judgement.period).where(Judgement.unit_id == u.id).distinct().order_by(Judgement.period.desc())).all()
    revisions = c.db.scalars(select(Judgement).where(Judgement.unit_id == u.id, Judgement.period == p).order_by(Judgement.revision.desc())).all()
    trail = [a for a in reversed(access.lineage(u)) if c.can("scores.view", a)]
    return c.render("unit.html", x=x, u=u, kids=kids, trends=trends(c, [u, *u.children], p, v), prev=next(iter(cards(c, [u], old, v)), None), items=items, breaks=rule_breaks(past, v), can_propose=c.can("local.propose", u) and u.level != "hospital",
                    **indicator_rows(c, u, p, v), hist=hist, facts=sorted(facts, key=lambda t: t[1].status != "breach"), view=v, cycle=p, cycles=cycles,
                    revisions=revisions, trail=trail, may_sign=judging.may_sign(c.user, x["j"]), may_decide=judging.may_decide(c.user, x["j"]))


def rule_breaks(past, v: str) -> frozenset[str]:
    """Months in which the frame, the weights, the standards or the set of indicators differ from the month before (Article 22)."""
    out, last = set(), None
    for j in past:
        s = next(x for x in j.scores if x.view == v)
        rules = (j.frame_id, sorted(s.weights.items()), sorted((i["key"], i.get("standard_id")) for i in s.inputs.get("items", [])),
                 sorted((i["unit_id"], i["activity"], i["adjustment"]) for i in s.inputs.get("children", [])))
        if last is not None and rules != last:
            out.add(j.period)
        last = rules
    return frozenset(out)


def judgement_sign(c: Ctx) -> Response:
    j = c.get(Judgement)
    judging.sign(c.db, c.user, j, c.form.get("explanation", ""), c.form.get("disagrees") == "yes")
    return go(f"/unit/{j.unit_id}", "signed")


def judgement_decide(c: Ctx) -> Response:
    j = c.get(Judgement)
    judging.decide(c.db, c.user, j, c.form.get("decision", ""))
    return go(f"/unit/{j.unit_id}", "decided")


def score_page(c: Ctx) -> Response:
    s = c.db.get(Score, int(c.request.path_params["id"]))
    if s is None or s.judgement.tenant_id != c.user.tenant_id:
        raise Missing
    access.require(c.user, "scores.view", s.judgement.unit)
    f = compute.Frame.from_dict(s.judgement.frame.constants)
    items = s.inputs.get("items", [])
    kpis = {str(k.id): k for k in c.db.scalars(select(Kpi).where(Kpi.id.in_([int(i["key"]) for i in items])))}
    kids = {x["unit_id"]: c.db.get(Unit, x["unit_id"]) for x in s.inputs.get("children", [])}
    return c.render("score.html", s=s, j=s.judgement, frame=f, again=compute.rebuild(s, f), same=compute.matches(s, f), kpis=kpis, kids=kids)


def kpi_page(c: Ctx) -> Response:
    k = c.get(Kpi)
    access.require(c.user, "scores.view", k.unit)
    pts, ch = compute.chart(c.db, k, c.period)
    cyc = compute.Cycle(c.db, k.tenant_id, c.period)
    held = k.indicator.held_out
    now = dict.fromkeys(compute.VIEWS) if held else {v: c.db.scalar(select(Evaluation).where(Evaluation.kpi_id == k.id, Evaluation.period == c.period, Evaluation.view == v)
                                          .order_by(Evaluation.id.desc()).limit(1)) for v in compute.VIEWS}
    ev = c.db.scalars(select(Evidence).where(Evidence.kpi_id == k.id).order_by(Evidence.id.desc()).limit(8)).all()
    cons = dict(compute.series(c.db, k, c.period))
    care = c.db.scalars(select(CareAction).where(CareAction.kpi_id == k.id).order_by(CareAction.id.desc())).all()
    item = next((i for i in intelligence.visible_items(c.db, c.user, c.period) if i.kpi_id == k.id and i.status == "open"), None)
    return c.render("kpi.html", trail=[a for a in reversed(access.lineage(k.unit)) if c.can("scores.view", a)], item=item, running=next((a for a in care if a.stage != "closed"), None),
                    can_propose=c.can("local.propose", k.unit), k=k, sp=k.indicator.spec, pts=pts, ch=ch, std=cyc.standard(k, "league"), local=cyc.standard(k, "management"), now=now,
                    evidence=ev, cons=cons, care=care, held=held, rules=spc.RULE_SET)


# -------------------------------------------------------------------- evidence

def evidence_page(c: Ctx) -> Response:
    enter, sent = entries(c)
    rows, missing, total, q = [], [], 0, c.query.get("q", "").strip()
    if c.can("scores.view"):
        ids = {u.id for u in access.visible_units(c.user)}
        rows = [e for e in c.db.scalars(select(Evidence).where(Evidence.tenant_id == c.user.tenant_id, Evidence.period == c.period).options(
            selectinload(Evidence.validations), selectinload(Evidence.kpi).selectinload(Kpi.unit)).order_by(Evidence.id.desc())) if e.kpi.unit_id in ids]
        cyc = compute.Cycle(c.db, c.user.tenant_id, c.period)
        due = [k for k in cyc.kpis if k.unit_id in ids and k.id not in cyc.na]
        total, missing = len(due), [k for k in due if k.id not in cyc.evidence]
    found = [e for e in rows if q.lower() in f"{e.kpi.unit.name} {e.kpi.indicator.spec.name} {e.source_system}".lower()]
    shown = found if c.query.get("all") else found[:25]
    return c.render("evidence.html", enter=enter, sent=sent, check=evidence.waiting(c.db, c.user), rows=shown, hidden=len(found) - len(shown), missing=missing, total=total,
                    rows_all=total - len(missing), q=q)


def evidence_form(c: Ctx) -> Response:
    k = c.get(Kpi)
    if k.enterer_id != c.user.id:
        raise Forbidden("This indicator is assigned to another person.")
    return c.render("evidence_form.html", k=k, sp=k.indicator.spec, old=evidence.newest(c.db, k, c.period))


def evidence_submit(c: Ctx) -> Response:
    evidence.submit(c.db, c.user, c.get(Kpi), c.period, c.form, c.form.get("reference", ""), c.form.get("correction", ""))
    cycle.refresh(c.db, c.user.tenant_id, c.period, c.user.id)
    return go("/evidence", "entered")


def evidence_verify(c: Ctx) -> Response:
    e = c.get(Evidence)
    evidence.verify(c.db, c.user, e, c.form.get("accept") == "yes", c.form.get("note", ""))
    cycle.refresh(c.db, c.user.tenant_id, e.period, c.user.id)
    return go("/evidence", "checked")


# ------------------------------------------------------------------------ gate

def gate_page(c: Ctx) -> Response:
    if not any(r.role != "it_admin" for r in access.active_roles(c.user)):
        raise Forbidden("Your role does not open this page.")
    f = compute.frame_for(c.db, c.user.tenant_id, c.period)
    kinds = {r.kind for r in gate.ratified(c.db, c.user.tenant_id, c.period).values()}
    seen = {u.id for u in access.visible_units(c.user, "event.report")} | {u.id for u in access.visible_units(c.user)}
    rows = [(e, *gate.event_status(e, clock.now(), f, kinds)) for e in c.db.scalars(
        select(CriticalEvent).where(CriticalEvent.tenant_id == c.user.tenant_id).order_by(CriticalEvent.occurred_at.desc()).limit(200)) if e.unit_id in seen]
    rank = {"breach": 0, "open": 1, "clear": 2}
    rows.sort(key=lambda r: rank[r[1]])
    lic = [x for x in c.db.scalars(select(Licence).where(Licence.tenant_id == c.user.tenant_id).order_by(Licence.valid_to)) if x.unit_id in seen]
    reqs = c.db.scalars(select(CriticalRequirement).where(CriticalRequirement.tenant_id == c.user.tenant_id).order_by(CriticalRequirement.code)).all()
    lic = current(lic)
    soon = clock.now().date() + timedelta(days=60)
    return c.render("gate.html", rows=rows, licences=lic, soon_count=sum(x.valid_to < soon for x in lic), may_licence=c.can("licence.propose"), reqs=reqs, soon=soon,
                    may_report=c.can("event.report"), scores=access.sees_scores(c.user))


def current(rows: list[Licence]) -> list[Licence]:
    replaced = {x.replaces_id for x in rows}
    return [x for x in rows if x.id not in replaced]


def event_form(c: Ctx) -> Response:
    units = [u for u in access.visible_units(c.user, "event.report") if u.level != "group" and setup.active(u, clock.next_cycle())]
    if not units:
        raise Forbidden("Your role does not report incidents.")
    return c.render("event_form.html", units=units, now=clock.now() + clock.LOCAL_OFFSET)


def event_report(c: Ctx) -> Response:
    try:
        when = datetime.fromisoformat(c.form.get("occurred", "")).replace(tzinfo=None) - clock.LOCAL_OFFSET
    except ValueError:
        raise RuleError("Give the date and time of the event.") from None
    events.report(c.db, c.user, c.unit(c.form.get("unit")), c.form.get("title", ""), c.form.get("description", ""), when, c.form.get("critical") == "yes",
                  c.form.get("unnamed") == "yes")
    cycle.refresh(c.db, c.user.tenant_id, c.period, c.user.id if c.form.get("unnamed") != "yes" else None)
    return go("/gate", "reported")


def event_page(c: Ctx) -> Response:
    e = c.get(CriticalEvent)
    if not (c.can("scores.view", e.unit) or c.can("event.report", e.unit)):
        raise Missing
    f = compute.frame_for(c.db, c.user.tenant_id, c.period)
    return c.render("event.html", e=e, state=gate.event_status(e, clock.now(), f, {"containment", "review"}), reporter=c.db.get(User, e.reported_by_id) if e.reported_by_id else None,
                    contained_by=c.db.get(User, e.contained_by_id) if e.contained_by_id else None, reviewed_by=c.db.get(User, e.reviewed_by_id) if e.reviewed_by_id else None)


def event_step(c: Ctx) -> Response:
    e = c.get(CriticalEvent)
    (events.contain if c.form.get("step") == "contain" else events.review)(c.db, c.user, e, c.form.get("note", ""))
    cycle.refresh(c.db, c.user.tenant_id, c.period, c.user.id)
    return go(f"/event/{e.id}", "updated")


# --------------------------------------------------------- attention and CARE

def attention(c: Ctx) -> Response:
    if not c.can("scores.view"):
        raise Forbidden("Your role does not open this page.")
    rows = intelligence.visible_items(c.db, c.user, c.period)
    status, basis, where = c.query.get("status", "open"), c.query.get("basis", ""), c.query.get("unit", "")
    seen = access.visible_units(c.user)
    inside = {d.id for u in seen if str(u.id) == where for d in access.descendants(u)} or {u.id for u in seen}
    rows = [i for i in rows if (status == "all" or i.status == status) and (not basis or i.basis == basis) and i.unit_id in inside]
    groups = [("Safety gate", [i for i in rows if i.basis == "gate"]), ("Overdue actions", [i for i in rows if i.basis == "escalation"]),
              ("Results and signals", [i for i in rows if i.basis not in ("gate", "escalation")])]
    cyc = compute.Cycle(c.db, c.user.tenant_id, c.period)
    missing = [k for k in cyc.kpis if k.unit_id in inside and k.id not in cyc.evidence and k.id not in cyc.na] if status in ("open", "all") and basis in ("", "record") else []
    return c.render("attention.html", groups=[g for g in groups if g[1]], status=status, basis=basis, missing=missing, place=where, places=[(u.id, place(u)) for u in seen],
                    policy=intelligence.policy(c.db, c.user.tenant_id, c.period))


def item_page(c: Ctx) -> Response:
    i = c.get(GiItem)
    access.require(c.user, "scores.view", i.unit)
    x = next(iter(cards(c, [i.unit], i.period, "league")), None)
    return c.render("item.html", i=i, x=x, may_start=i.kpi is not None and i.status == "open" and c.can("care.manage", i.unit),
                    may_aside=i.basis != "gate" and i.status == "open" and c.can("item.set_aside", i.unit))


def item_step(c: Ctx) -> Response:
    i = c.get(GiItem)
    if c.form.get("do") == "start":
        a = intelligence.start(c.db, c.user, i)
        return go(f"/care/{a.id}", "care")
    intelligence.set_aside(c.db, c.user, i, c.form.get("reason", ""))
    return go(f"/item/{i.id}", "updated")


def care_page(c: Ctx) -> Response:
    ids = {u.id for u in access.visible_units(c.user)}
    if not ids:
        raise Forbidden("Your role does not open this page.")
    rows = [a for a in c.db.scalars(select(CareAction).where(CareAction.tenant_id == c.user.tenant_id).order_by(CareAction.id.desc())) if a.unit_id in ids]
    late = [a for a in rows if a.stage in intelligence.STAGES[:4]]
    late.sort(key=lambda a: a.deadline or date.max)
    return c.render("care.html", live=late, measuring=[a for a in rows if a.stage == "measure"], closed=[a for a in rows if a.stage == "closed"])


def care_one(c: Ctx) -> Response:
    a = c.get(CareAction)
    access.require(c.user, "scores.view", a.unit)
    pts, ch = compute.chart(c.db, a.kpi, c.period)
    above = {u.id for u in access.lineage(a.unit)}
    owners = c.db.scalars(select(User).join(RoleAssignment, RoleAssignment.user_id == User.id).where(
        User.active, RoleAssignment.unit_id.in_(above), RoleAssignment.ends.is_(None),
        RoleAssignment.role.in_(intelligence.OWNER_ROLES)).distinct().order_by(User.name)).all()
    std = compute.Cycle(c.db, a.tenant_id, c.period).standard(a.kpi, "league")
    return c.render("care_one.html", a=a, pts=pts, ch=ch, std=std, owners=owners, may=c.can("care.manage", a.unit) and a.stage in intelligence.STAGES[:4])


def care_step(c: Ctx) -> Response:
    a, f = c.get(CareAction), c.form
    owner = deadline = None
    if a.stage == "refine":
        try:
            owner, deadline = c.db.get(User, int(f.get("owner", "0"))), date.fromisoformat(f.get("deadline", ""))
        except ValueError:
            raise RuleError("Choose an owner and a deadline.") from None
    intelligence.advance(c.db, c.user, a, f.get("note", ""), action=f.get("action", ""), expected=f.get("expected", ""), owner=owner, deadline=deadline)
    return go(f"/care/{a.id}", "care")


# ----------------------------------------------------------- compare, registry

def compare(c: Ctx) -> Response:
    access.require(c.user, "league.view")
    seen = [u for u in access.visible_units(c.user, "league.view")]
    kinds = ["Hospitals", *sorted({u.template for u in seen if u.level == "department"})]
    what = c.query.get("what", "Hospitals")
    what = what if what in kinds else "Hospitals"
    units = [u for u in seen if (u.level == "hospital" if what == "Hospitals" else u.level == "department" and u.template == what)]
    f = compute.frame_for(c.db, c.user.tenant_id, c.period)
    template = "group" if what == "Hospitals" else what
    ws = c.db.scalars(select(WeightSet).where(WeightSet.tenant_id == c.user.tenant_id, WeightSet.template == template, WeightSet.effective_cycle <= c.period)
                      .order_by(WeightSet.effective_cycle, WeightSet.id)).all()[-1]
    xs = {x["unit"].id: x | {"r": ggb.reweight(x["r"], ws.weights, f)} for x in cards(c, units, c.period, "league")}
    for x in xs.values():
        x["verdict"], x["reliable"] = ggb.verdict(x["r"].grade, f), x["r"].reliable(f)
    fair = {i: x for i, x in xs.items() if x["reliable"]}
    order = sorted(fair.values(), key=lambda x: ggb.standing_key(x["r"]), reverse=True)
    sens = ggb.ranking_sensitivity({str(i): x["r"] for i, x in fair.items()}, ws.weights, f,
                                   f.safety_minimum.get(units[0].unit_type, 0.0) if units else 0.0) if len(fair) > 1 else None
    clear_gap = [ggb.meaningful_difference(a["r"], b["r"]) or a["r"].gate.compliant != b["r"].gate.compliant for a, b in zip(order, order[1:], strict=False)]
    return c.render("compare.html", kinds=kinds, what=what, order=order, apart=[x for i, x in xs.items() if i not in fair], sens=sens, gaps=clear_gap, ws=ws)


def registry(c: Ctx) -> Response:
    access.require(c.user, "scores.view")
    q, pillar = c.query.get("q", "").strip(), c.query.get("pillar", "")
    st = select(Indicator).join(MetricSpec).where(MetricSpec.tenant_id == c.user.tenant_id).options(selectinload(Indicator.spec)).order_by(Indicator.template, Indicator.id)
    if q:
        st = st.where(or_(func.lower(MetricSpec.name).contains(q.lower(), autoescape=True), func.lower(Indicator.template).contains(q.lower(), autoescape=True)))
    if pillar in PILLARS:
        st = st.where(Indicator.pillar == pillar)
    rows = c.db.scalars(st).all()
    ids = {u.id for u in access.visible_units(c.user)}
    where: dict[int, list[Kpi]] = {}
    for k in c.db.scalars(select(Kpi).where(Kpi.tenant_id == c.user.tenant_id, Kpi.indicator_id.in_([i.id for i in rows]))):
        if k.unit_id in ids:
            where.setdefault(k.indicator_id, []).append(k)
    std = compute.Cycle(c.db, c.user.tenant_id, c.period).standards
    return c.render("registry.html", rows=rows, where=where, std=std, q=q, pillar=pillar)


def audit_page(c: Ctx) -> Response:
    access.require(c.user, "audit.view")
    st = select(AuditEvent).where(AuditEvent.tenant_id == c.user.tenant_id)
    if not c.can("audit.view", access.lineage(access.home_unit(c.user))[-1]):  # type: ignore[arg-type]
        st = st.where(AuditEvent.unit_id.in_([u.id for u in access.visible_units(c.user, "audit.view")]))
    kind = c.query.get("kind", "")
    if kind:
        st = st.where(AuditEvent.action.startswith(kind, autoescape=True))
    page = max(1, min(10000, int(c.query["page"]) if c.query.get("page", "").isdigit() else 1))
    rows = c.db.scalars(st.order_by(AuditEvent.id.desc()).offset((page - 1) * 50).limit(51)).all()
    checked = audit.verify(c.db, c.user.tenant_id) if c.query.get("check") else None
    names = {u.id: u.name for u in c.db.scalars(select(Unit).where(Unit.tenant_id == c.user.tenant_id))}
    return c.render("audit.html", rows=rows[:50], more=len(rows) > 50, page=page, kind=kind, checked=checked, head=audit.head(c.db, c.user.tenant_id), names=names,
                    kinds=[("evidence", "Figures"), ("judgement", "Signatures"), ("change", "Decisions"), ("event", "Critical events"), ("care", "Improvement actions"),
                           ("item", "Attention items"), ("access", "Access"), ("setup", "Setup"), ("cycle", "Calculations"), ("session", "Signing in")])


def search(c: Ctx) -> Response:
    q = c.query.get("q", "").strip()
    units: list = []
    kpis: list = []
    if len(q) >= 2 and c.can("scores.view"):
        seen = access.visible_units(c.user)
        units = [u for u in seen if q.lower() in u.name.lower()][:20]
        kpis = list(c.db.scalars(select(Kpi).join(Indicator).join(MetricSpec).where(Kpi.unit_id.in_([u.id for u in seen]),
                            func.lower(MetricSpec.name).contains(q.lower(), autoescape=True)).limit(40)))
    return c.render("search.html", q=q, units=units, kpis=kpis)


def health(c: Ctx) -> Response:
    c.db.execute(select(Tenant.id).limit(1))
    return Response("ok", media_type="text/plain")


ROUTES: list[tuple[str, str, Callable]] = [
    ("GET", "/", overview), ("POST", "/signout", signout), ("GET", "/password", password_page), ("POST", "/password", password),
    ("GET", "/command", lambda c: go("/")), ("GET", "/organisation", lambda c: go("/performance")), ("GET", "/performance", performance),
    ("GET", "/unit/{id:int}", unit_page), ("POST", "/judgement/{id:int}/sign", judgement_sign), ("POST", "/judgement/{id:int}/decide", judgement_decide),
    ("GET", "/score/{id:int}", score_page), ("GET", "/kpi/{id:int}", kpi_page), ("GET", "/evidence", evidence_page),
    ("GET", "/evidence/kpi/{id:int}", evidence_form), ("POST", "/evidence/kpi/{id:int}", evidence_submit), ("POST", "/evidence/{id:int}/verify", evidence_verify),
    ("GET", "/gate", gate_page), ("GET", "/event/new", event_form), ("POST", "/event/new", event_report), ("GET", "/event/{id:int}", event_page),
    ("POST", "/event/{id:int}", event_step), ("GET", "/attention", attention), ("GET", "/item/{id:int}", item_page), ("POST", "/item/{id:int}", item_step),
    ("GET", "/care", care_page), ("GET", "/care/{id:int}", care_one), ("POST", "/care/{id:int}", care_step), ("GET", "/compare", compare), ("GET", "/registry", registry),
    ("GET", "/audit", audit_page), ("GET", "/search", search), *admin.ROUTES,
]


def static_version() -> str:
    return hashlib.sha256(b"".join(p.read_bytes() for p in sorted((HERE / "static").glob("*.[cj]s")))).hexdigest()[:10]


def create_app() -> Starlette:
    env.globals["asset"] = static_version()
    routes = [Route(p, view(fn), methods=[m]) for m, p, fn in ROUTES]
    routes += [Route("/signin", view(signin_page, public=True), methods=["GET"]), Route("/signin", view(signin, public=True), methods=["POST"]),
               Route("/health", view(health, public=True), methods=["GET"])]
    return Starlette(routes=[*routes, Mount("/static", StaticFiles(directory=HERE / "static"))],
                     exception_handlers={HTTPException: refused, Exception: crashed})


app = create_app()

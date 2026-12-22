"""The web interface. Views read stored results and call services; they never compute a score."""
from __future__ import annotations

import hashlib
import math
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload
from starlette import concurrency
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .. import clock
from .. import db as database
from ..domain import ggb, spc
from ..domain.frame import PILLAR_LABELS, PILLARS
from ..domain.measure import APPLICABILITY_LABELS, MEASURE_KINDS, STATE_LABELS
from ..models import (
    AttentionPolicy,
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
)
from ..services.errors import Forbidden, RuleError
from . import figures

HERE = Path(__file__).parent
COOKIE = "pg_session"
OK = {
    "signed": "Signed. Your name and the time are in the record.",
    "decided": "Decision recorded.",
    "proposed": "Proposal sent for a decision. Nothing changes until it is approved, and then only from the next cycle.",
    "entered": "Figure recorded. The quality head will check it against the source.",
    "checked": "Check recorded. Results have been worked out again.",
    "reported": "Thank you. The event is reported. Reporting never lowers a unit's standing.",
    "updated": "Recorded.",
    "care": "Recorded. The action has moved on.",
    "access": "Access updated.",
}
env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(), undefined=StrictUndefined,
                  trim_blocks=True, lstrip_blocks=True)
env.globals.update(PILLARS=PILLARS, PILLAR_LABELS=PILLAR_LABELS, STATE_LABELS=STATE_LABELS, APPLICABILITY_LABELS=APPLICABILITY_LABELS,
                   VERDICT_LABELS=ggb.VERDICT_LABELS, BASIS_LABELS=intelligence.BASIS_LABELS, ROLES=access.ROLES, KINDS=changes.KINDS,
                   ADJUSTMENT_REASONS=changes.ADJUSTMENT_REASONS, STAGES=intelligence.STAGES, MEASURE_KINDS=MEASURE_KINDS,
                   SPC_METHODS=spc.METHODS, fig=figures, clock=clock, ggb=ggb)
env.filters["num"] = figures.fmt
env.filters["period"] = clock.label
env.filters["pillar_names"] = lambda ps: " and ".join(PILLAR_LABELS[p] for p in ps)
env.filters["day"] = lambda d: f"{d.day} {d:%b %Y}" if d else ""
env.filters["when"] = lambda d: f"{(d + clock.LOCAL_OFFSET).day} {d + clock.LOCAL_OFFSET:%b %Y, %H:%M}" if d else ""
env.filters["points"] = lambda g: math.floor(g + 1e-6)


class Ctx:
    def __init__(self, db: Session, request: Request, user: User | None, form: dict[str, str]):
        self.db, self.request, self.user_or_none, self.form = db, request, user, form
        self.period = clock.review_period()
        self.token: str | None = None

    @property
    def user(self) -> User:
        assert self.user_or_none is not None
        return self.user_or_none

    @property
    def query(self):
        return self.request.query_params

    def get(self, model, name: str = "id"):
        """A record by the number in the address, only inside the person's own organisation."""
        try:
            row = self.db.get(model, int(self.request.path_params[name]))
        except (OverflowError, ValueError):
            row = None
        if row is None or getattr(row, "tenant_id", self.user.tenant_id) != self.user.tenant_id:
            raise Missing
        return row

    def can(self, action: str, unit: Unit | None = None) -> bool:
        return access.can(self.user, action, unit)

    def unit(self, uid: str | None) -> Unit:
        try:
            u = self.db.get(Unit, int(uid or 0))
        except (ValueError, OverflowError):
            u = None
        if u is None or u.tenant_id != self.user.tenant_id:
            raise Missing
        return u

    def render(self, template: str, code: int = 200, /, **kw) -> Response:
        u = self.user_or_none
        base = {"ctx": self, "user": u, "period": self.period, "path": self.request.url.path, "ok": OK.get(self.query.get("ok", "")),
                "tenant": self.db.get(Tenant, u.tenant_id) if u else None, "nav": nav(u) if u else [], "demo": auth.demo_mode(),
                "frame": compute.frame_for(self.db, u.tenant_id, self.period) if u else None}
        return HTMLResponse(env.get_template(template).render(base | kw), code)


class Missing(Exception):
    pass


NAV = [
    ("Decide", [("/command", "Command centre", "scores.view"), ("/attention", "Attention", "scores.view"), ("/care", "Improvement actions", "scores.view"),
                ("/changes", "Proposals", "scores.view")]),
    ("Watch", [("/organisation", "Organisation", "scores.view"), ("/gate", "Critical gate", None), ("/compare", "League comparison", "league.view")]),
    ("Evidence", [("/evidence", "Evidence", None), ("/registry", "Indicator registry", "scores.view")]),
    ("Govern", [("/rules", "Rules and authority", "scores.view"), ("/people", "People and access", "people"), ("/audit", "Audit trail", "audit.view")]),
]


def nav(user: User) -> list:
    def show(need: str | None) -> bool:
        if need == "people":
            return access.can(user, "access.hospital") or access.can(user, "access.group") or access.can(user, "audit.view")
        if need is None:
            return any(r.role != "it_admin" for r in access.active_roles(user))
        return access.can(user, need)
    return [(g, kept) for g, items in NAV if (kept := [(p, n) for p, n, need in items if show(need)])]


def headers(r: Response) -> Response:
    r.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; form-action 'self'; "
                                            "base-uri 'none'; frame-ancestors 'none'")
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Cache-Control"] = "no-store"
    return r


def same_origin(request: Request) -> bool:
    src = request.headers.get("origin") or request.headers.get("referer") or ""
    return urlsplit(src).netloc == request.headers.get("host", "")


def view(fn: Callable[[Ctx], Response], public: bool = False):
    """One transaction for each request: it commits only when the view succeeds."""
    async def endpoint(request: Request) -> Response:
        form: dict[str, str] = {}
        if request.method == "POST":
            if not same_origin(request):
                return headers(HTMLResponse("This request did not come from PrecisionGate.", 403))
            form = {k: v for k, v in (await request.form(max_files=0, max_fields=200)).items() if isinstance(v, str)}
        return headers(await concurrency.run_in_threadpool(handle, request, form))

    def handle(request: Request, form: dict[str, str]) -> Response:
        with database.session() as db:
            token = request.cookies.get(COOKIE)
            user = auth.current_user(db, token)
            ctx = Ctx(db, request, user, form)
            ctx.token = token
            if user is None and not public:
                return RedirectResponse("/signin", 303)
            try:
                if user is not None:
                    db.commit()  # keeps the session alive even when the action itself is refused
                r = fn(ctx)
                db.commit()
                return r
            except Missing:
                db.rollback()
                return ctx.render("message.html", 404, title="Not found", text="There is nothing at this address that you can open.")
            except Forbidden as e:
                db.rollback()
                return ctx.render("message.html", 403, title="Not allowed", text=str(e))
            except RuleError as e:
                db.rollback()
                return ctx.render("message.html", 400, title="Not recorded", text=str(e))
    return endpoint


def go(path: str, ok: str = "") -> Response:
    return RedirectResponse(path + (("&" if "?" in path else "?") + "ok=" + ok if ok else ""), 303)


# ------------------------------------------------------------------- sign in

def signin_page(c: Ctx) -> Response:
    if c.user_or_none:
        return go("/")
    people = []
    if auth.demo_mode():
        want = ["ceo", "gquality", "council", "board", "director.city", "quality.city", "hod.emergency.city", "hod.intensive.city", "director.riverside",
                "quality.riverside", "hod.internal.riverside", "staff.internal.riverside", "director.teaching", "hod.laboratory.teaching", "auditor"]
        rows = {u.login: u for u in c.db.scalars(select(User).where(User.login.in_(want)))}
        people = [rows[w] for w in want if w in rows]
    return c.render("signin.html", people=people, failed=False)


def signin(c: Ctx) -> Response:
    if auth.demo_mode() and "persona" in c.form:
        u = c.db.scalar(select(User).where(User.login == c.form["persona"], User.active))
        token = auth.open_session(c.db, u, "demo persona") if u and c.db.get(Tenant, u.tenant_id).synthetic else None  # type: ignore[union-attr]
    else:
        token = auth.sign_in(c.db, c.form.get("login", ""), c.form.get("password", ""))
    if token is None:
        c.db.commit()
        return c.render("signin.html", 401, people=[], failed=True)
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


def home(c: Ctx) -> Response:
    if not nav(c.user):
        return c.render("message.html", title="System administration", text="Your role keeps the system running. It does not open governance results or change them.")
    return go("/command" if access.sees_scores(c.user) else "/evidence")


# --------------------------------------------------------------------- reading

def pick_view(c: Ctx) -> str:
    return "management" if c.query.get("view") == "management" else "league"


def pick_period(c: Ctx) -> str:
    p = c.query.get("cycle", c.period)
    known = c.db.scalars(select(Judgement.period).where(Judgement.tenant_id == c.user.tenant_id).distinct()).all()
    return p if p in known else c.period


def cards(c: Ctx, units: list[Unit], period: str, view_name: str) -> list[dict]:
    """Everything a GGB panel needs, for many units at once."""
    js = {j.unit_id: j for j in c.db.scalars(select(Judgement).where(
        Judgement.unit_id.in_([u.id for u in units]), Judgement.period == period, Judgement.current)
        .options(selectinload(Judgement.scores), selectinload(Judgement.frame)))}
    return [card(c, u, js[u.id], view_name) for u in units if u.id in js]


def card(c: Ctx, u: Unit, j: Judgement, view_name: str) -> dict:
    s = next(x for x in j.scores if x.view == view_name)
    f = compute.Frame.from_dict(j.frame.constants)
    r = compute.result_of(s)
    return {"unit": u, "j": j, "s": s, "r": r, "frame": f, "verdict": ggb.verdict(r.grade, f), "reliable": r.reliable(f)}


def waiting(c: Ctx) -> dict:
    u = c.user
    mine = c.db.scalars(select(Judgement).join(Unit, Judgement.unit_id == Unit.id).where(
        Judgement.period == c.period, Judgement.current, Judgement.signed_by_id.is_(None), Unit.owner_id == u.id)).all()
    disputes = [j for j in c.db.scalars(select(Judgement).where(Judgement.tenant_id == u.tenant_id, Judgement.disagrees, Judgement.current,
                                                                Judgement.disagreement_decision == "")) if judging.may_decide(u, j)]
    props = [r for r in c.db.scalars(select(ChangeRequest).where(ChangeRequest.tenant_id == u.tenant_id, ChangeRequest.status == "pending"))
             if changes.may_decide(u, r)]
    return {"sign": [j for j in mine if judging.may_sign(u, j)], "disputes": disputes, "proposals": props, "verify": evidence.waiting(c.db, u)}


def command(c: Ctx) -> Response:
    top = access.home_unit(c.user)
    if top is None or not c.can("scores.view", top):
        raise Forbidden("You do not see results in this product.")
    v = pick_view(c)
    me = cards(c, [top], c.period, v)
    items = [i for i in intelligence.visible_items(c.db, c.user, c.period) if i.status == "open"]
    return c.render("command.html", top=top, me=me[0] if me else None, below=cards(c, list(top.children), c.period, v), items=items[:6],
                    total=len(items), todo=waiting(c), view=v)


def organisation(c: Ctx) -> Response:
    units = access.visible_units(c.user)
    if not units:
        raise Forbidden("You do not see results in this product.")
    q = c.query.get("q", "").strip().lower()
    by = {x["unit"].id: x for x in cards(c, units, c.period, "league")}
    ids = {u.id for u in units}
    rows = []

    def walk(u: Unit, depth: int) -> None:
        if u.id in by and (not q or q in u.name.lower()):
            rows.append((0 if q else depth, by[u.id]))
        for k in u.children:
            walk(k, depth + 1)
    for u in units:
        if u.parent_id not in ids:
            walk(u, 0)
    return c.render("organisation.html", rows=rows, q=q)


def unit_page(c: Ctx) -> Response:
    u = c.get(Unit)
    access.require(c.user, "scores.view", u)
    p, v = pick_period(c), pick_view(c)
    got = cards(c, [u], p, v)
    if not got:
        raise Missing
    x = got[0]
    kids = cards(c, list(u.children), p, v)
    evs = {e.kpi_id: e for e in c.db.scalars(select(Evaluation).join(Kpi).where(Kpi.unit_id == u.id, Evaluation.period == p, Evaluation.view == v)
                                             .options(selectinload(Evaluation.performance), selectinload(Evaluation.construct),
                                                      selectinload(Evaluation.standard)).order_by(Evaluation.id))}
    kpis = c.db.scalars(select(Kpi).where(Kpi.unit_id == u.id).options(selectinload(Kpi.indicator).selectinload(Indicator.spec))).all()
    past = c.db.scalars(select(Judgement).where(Judgement.unit_id == u.id, Judgement.current, Judgement.period <= p)
                        .options(selectinload(Judgement.scores)).order_by(Judgement.period)).all()
    hist = [(j.period, s.grade, s.band_low, s.band_high) for j in past for s in j.scores if s.view == v]
    facts = []
    if p == c.period:
        at = min(clock.now(), clock.period_end(clock.shift(p, 1)))
        inside = {d.id for d in access.descendants(u)}
        cyc = compute.Cycle(c.db, u.tenant_id, p)
        for uid, fs in gate.facts(c.db, u.tenant_id, p, at, x["frame"], cyc.limit_breaches()).items():
            facts += [(c.db.get(Unit, uid), f) for f in fs if uid in inside]
    cycles = c.db.scalars(select(Judgement.period).where(Judgement.unit_id == u.id).distinct().order_by(Judgement.period.desc())).all()
    revisions = c.db.scalars(select(Judgement).where(Judgement.unit_id == u.id, Judgement.period == p).order_by(Judgement.revision.desc())).all()
    trail = [a for a in reversed(access.lineage(u)) if c.can("scores.view", a)]
    return c.render("unit.html", x=x, u=u, kids=kids, evs=evs, kpis=[k for k in kpis if not k.indicator.held_out], held=[k for k in kpis if k.indicator.held_out],
                    hist=hist, facts=sorted(facts, key=lambda t: t[1].status != "breach"), view=v, cycle=p, cycles=cycles,
                    revisions=revisions, trail=trail, may_sign=judging.may_sign(c.user, x["j"]), may_decide=judging.may_decide(c.user, x["j"]))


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
    now = {} if held else {v: c.db.scalar(select(Evaluation).where(Evaluation.kpi_id == k.id, Evaluation.period == c.period, Evaluation.view == v)
                                          .order_by(Evaluation.id.desc()).limit(1)) for v in compute.VIEWS}
    ev = c.db.scalars(select(Evidence).where(Evidence.kpi_id == k.id).order_by(Evidence.id.desc()).limit(8)).all()
    cons = dict(compute.series(c.db, k, c.period))
    care = c.db.scalars(select(CareAction).where(CareAction.kpi_id == k.id).order_by(CareAction.id.desc())).all()
    return c.render("kpi.html", k=k, sp=k.indicator.spec, pts=pts, ch=ch, std=cyc.standard(k, "league"), local=cyc.standard(k, "management"), now=now,
                    evidence=ev, cons=cons, care=care, held=held, rules=spc.RULE_SET)


# -------------------------------------------------------------------- evidence

def evidence_page(c: Ctx) -> Response:
    mine = c.db.scalars(select(Kpi).where(Kpi.enterer_id == c.user.id).options(selectinload(Kpi.indicator).selectinload(Indicator.spec))).all()
    got = {k.id: evidence.newest(c.db, k, c.period) for k in mine}
    rows = []
    if c.can("scores.view"):
        ids = {u.id for u in access.visible_units(c.user)}
        q = c.query.get("q", "").strip().lower()
        for e in c.db.scalars(select(Evidence).where(Evidence.tenant_id == c.user.tenant_id, Evidence.period == c.period)
                              .options(selectinload(Evidence.validations), selectinload(Evidence.kpi).selectinload(Kpi.unit)).order_by(Evidence.id.desc())):
            if e.kpi.unit_id in ids and (not q or q in f"{e.kpi.unit.name} {e.kpi.indicator.spec.name} {e.source_system}".lower()):
                rows.append(e)
    cyc = compute.Cycle(c.db, c.user.tenant_id, c.period)
    ids = {u.id for u in access.visible_units(c.user)} if c.can("scores.view") else set()
    missing = [k for k in cyc.kpis if k.unit_id in ids and k.id not in cyc.evidence and k.id not in cyc.na]
    return c.render("evidence.html", mine=mine, got=got, check=evidence.waiting(c.db, c.user), rows=rows, missing=missing, q=c.query.get("q", ""))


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
    return c.render("gate.html", rows=rows, licences=lic, reqs=reqs, today=clock.now().date(), soon=clock.now().date() + timedelta(days=60),
                    may_report=c.can("event.report"), scores=access.sees_scores(c.user))


def event_form(c: Ctx) -> Response:
    units = [u for u in access.visible_units(c.user, "event.report") if u.level != "group"]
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
    status, basis = c.query.get("status", "open"), c.query.get("basis", "")
    return c.render("attention.html", items=[i for i in rows if (status == "all" or i.status == status) and (not basis or i.basis == basis)], status=status,
                    basis=basis, policy=intelligence.policy(c.db, c.user.tenant_id, c.period))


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
    return c.render("care.html", rows=rows, today=clock.now().date())


def care_one(c: Ctx) -> Response:
    a = c.get(CareAction)
    access.require(c.user, "scores.view", a.unit)
    pts, ch = compute.chart(c.db, a.kpi, c.period)
    above = {u.id for u in access.lineage(a.unit)}
    owners = c.db.scalars(select(User).join(RoleAssignment, RoleAssignment.user_id == User.id).where(
        User.active, RoleAssignment.unit_id.in_(above), RoleAssignment.ends.is_(None),
        RoleAssignment.role.in_(intelligence.OWNER_ROLES)).distinct().order_by(User.name)).all()
    std = compute.Cycle(c.db, a.tenant_id, c.period).standard(a.kpi, "league")
    return c.render("care_one.html", a=a, pts=pts, ch=ch, std=std, owners=owners, may=c.can("care.manage", a.unit) and a.stage in intelligence.STAGES[:4],
                    today=clock.now().date())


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


# ------------------------------------------------------------------- proposals

def changes_page(c: Ctx) -> Response:
    ids = {u.id for u in access.visible_units(c.user)}
    if not ids:
        raise Forbidden("Your role does not open this page.")
    rows = [r for r in c.db.scalars(select(ChangeRequest).where(ChangeRequest.tenant_id == c.user.tenant_id).order_by(ChangeRequest.id.desc())) if r.unit_id in ids]
    return c.render("changes.html", pending=[r for r in rows if r.status == "pending"], decided=[r for r in rows if r.status != "pending"],
                    may_decide={r.id for r in rows if changes.may_decide(c.user, r)}, kinds=my_kinds(c))


def my_kinds(c: Ctx) -> list[str]:
    return [k for k, (_, group) in changes.KINDS.items() if c.can(group + ".propose")]


def change_page(c: Ctx) -> Response:
    r = c.get(ChangeRequest)
    access.require(c.user, "scores.view", r.unit)
    effect = None
    x = next(iter(cards(c, [r.unit], c.period, "management")), None)
    if r.kind == "weights" and x:
        effect = (x, ggb.reweight(x["r"], r.new, x["frame"]))
    return c.render("change.html", r=r, may=changes.may_decide(c.user, r), effect=effect)


def change_decide(c: Ctx) -> Response:
    r = c.get(ChangeRequest)
    changes.decide(c.db, c.user, r, c.form.get("approve") == "yes", c.form.get("note", ""))
    return go(f"/change/{r.id}", "decided")


def change_form(c: Ctx) -> Response:
    kind = c.query.get("kind", "")
    if kind not in my_kinds(c):
        raise Forbidden("Your role does not propose this kind of change.")
    units = access.visible_units(c.user, changes.KINDS[kind][1] + ".propose")
    levels = {"hospital_adjustment": {"hospital"}, "requirement": {"group"}}.get(kind, {"department", "sub_department", "unit"})
    units = [u for u in units if u.level in levels]
    chosen = next((u for u in units if str(u.id) == c.query.get("unit")), units[0] if len(units) == 1 else None)
    cyc = compute.Cycle(c.db, c.user.tenant_id, clock.next_cycle())
    kpis = [k for k in cyc.kpis if chosen and k.unit_id == chosen.id and not k.indicator.held_out]
    reqs = c.db.scalars(select(CriticalRequirement).where(CriticalRequirement.tenant_id == c.user.tenant_id, CriticalRequirement.status == "candidate")).all()
    return c.render("change_form.html", kind=kind, units=units, chosen=chosen, kpis=kpis, standards={k.id: cyc.standard(k, "management") for k in kpis},
                    weights=cyc.weight_set(chosen, "management") if chosen and kind == "weights" else None, reqs=reqs, next=clock.next_cycle(),
                    expiries=[clock.shift(clock.next_cycle(), i) for i in range(1, 13)])


def change_propose(c: Ctx) -> Response:
    f = c.form
    k = c.db.get(Kpi, int(f["kpi"])) if f.get("kpi", "").isdigit() else None
    r = changes.propose(c.db, c.user, f.get("kind", ""), c.unit(f.get("unit")), f, f.get("reason", ""), k)
    return go(f"/change/{r.id}", "proposed")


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


def rules(c: Ctx) -> Response:
    access.require(c.user, "scores.view")
    ws = c.db.scalars(select(WeightSet).where(WeightSet.tenant_id == c.user.tenant_id, WeightSet.template.is_not(None)).order_by(WeightSet.id)).all()
    return c.render("rules.html", row=compute.frame_row(c.db, c.user.tenant_id, c.period), templates=ws, matrix=access.MATRIX,
                    policies=c.db.scalars(select(AttentionPolicy).where(AttentionPolicy.tenant_id == c.user.tenant_id)).all(), rule_set=spc.RULE_SET, spc=spc)


# ----------------------------------------------------------- people and record

def people(c: Ctx) -> Response:
    if not any(p == "/people" for _, items in nav(c.user) for p, _ in items):
        raise Forbidden("Your role does not open this page.")
    top = access.home_unit(c.user)
    assert top is not None
    ids = {u.id for u in access.descendants(top)}
    q = c.query.get("q", "").strip().lower()
    names = {u.id: u for u in c.db.scalars(select(Unit).where(Unit.tenant_id == c.user.tenant_id))}
    users = [u for u in c.db.scalars(select(User).where(User.tenant_id == c.user.tenant_id).order_by(User.name))
             if any(r.unit_id in ids for r in u.roles) and (not q or q in u.name.lower() or q in u.title.lower())]
    roles = (["staff", "hod", "quality_head"] if c.can("access.hospital") else []) + (["hospital_director", "group_quality", "council", "auditor"] if c.can("access.group") else [])
    return c.render("people.html", users=users, names=names, roles=roles, units=[u for u in access.descendants(top)], q=q, active=access.active_roles)


def people_change(c: Ctx) -> Response:
    f = c.form
    if f.get("do") == "end":
        r = c.db.get(RoleAssignment, int(f.get("assignment", "0")))
        if r is None or r.user.tenant_id != c.user.tenant_id:
            raise Missing
        access.end_grant(c.db, c.user, r)
    else:
        u = c.db.get(User, int(f.get("user", "0") or 0))
        if u is None:
            raise Missing
        access.grant(c.db, c.user, u, f.get("role", ""), c.unit(f.get("unit")))
    return go("/people", "access")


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
                    kinds=["evidence", "judgement", "change", "event", "care", "item", "access", "cycle", "session"])


def search(c: Ctx) -> Response:
    q = c.query.get("q", "").strip()
    units, kpis = [], []
    if len(q) >= 2 and c.can("scores.view"):
        seen = access.visible_units(c.user)
        units = [u for u in seen if q.lower() in u.name.lower()][:20]
        kpis = c.db.scalars(select(Kpi).join(Indicator).join(MetricSpec).where(Kpi.unit_id.in_([u.id for u in seen]),
                            func.lower(MetricSpec.name).contains(q.lower(), autoescape=True)).limit(40)).all()
    return c.render("search.html", q=q, units=units, kpis=kpis)


def health(c: Ctx) -> Response:
    c.db.execute(select(Tenant.id).limit(1))
    return Response("ok", media_type="text/plain")


ROUTES: list[tuple[str, str, Callable]] = [
    ("GET", "/", home), ("POST", "/signout", signout), ("GET", "/command", command), ("GET", "/organisation", organisation),
    ("GET", "/unit/{id:int}", unit_page), ("POST", "/judgement/{id:int}/sign", judgement_sign), ("POST", "/judgement/{id:int}/decide", judgement_decide),
    ("GET", "/score/{id:int}", score_page), ("GET", "/kpi/{id:int}", kpi_page), ("GET", "/evidence", evidence_page),
    ("GET", "/evidence/kpi/{id:int}", evidence_form), ("POST", "/evidence/kpi/{id:int}", evidence_submit), ("POST", "/evidence/{id:int}/verify", evidence_verify),
    ("GET", "/gate", gate_page), ("GET", "/event/new", event_form), ("POST", "/event/new", event_report), ("GET", "/event/{id:int}", event_page),
    ("POST", "/event/{id:int}", event_step), ("GET", "/attention", attention), ("GET", "/item/{id:int}", item_page), ("POST", "/item/{id:int}", item_step),
    ("GET", "/care", care_page), ("GET", "/care/{id:int}", care_one), ("POST", "/care/{id:int}", care_step), ("GET", "/changes", changes_page),
    ("GET", "/change/new", change_form), ("POST", "/change/new", change_propose), ("GET", "/change/{id:int}", change_page),
    ("POST", "/change/{id:int}", change_decide), ("GET", "/compare", compare), ("GET", "/registry", registry), ("GET", "/rules", rules),
    ("GET", "/people", people), ("POST", "/people", people_change), ("GET", "/audit", audit_page), ("GET", "/search", search),
]


def static_version() -> str:
    return hashlib.sha256(b"".join(p.read_bytes() for p in sorted((HERE / "static").glob("*.*s")))).hexdigest()[:10]


def create_app() -> Starlette:
    env.globals["asset"] = static_version()
    routes = [Route(p, view(fn), methods=[m]) for m, p, fn in ROUTES]
    routes += [Route("/signin", view(signin_page, public=True), methods=["GET"]), Route("/signin", view(signin, public=True), methods=["POST"]),
               Route("/health", view(health, public=True), methods=["GET"])]
    return Starlette(routes=[*routes, Mount("/static", StaticFiles(directory=HERE / "static"))])


app = create_app()

"""Decisions, people and the setup of a hospital. Everything that can move a result goes through change control."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from .. import clock
from ..domain import ggb, spc
from ..domain.frame import PILLAR_LABELS, PILLARS
from ..domain.measure import MEASURE_KINDS
from ..models import (
    AttentionPolicy,
    AuditEvent,
    ChangeRequest,
    CriticalRequirement,
    Indicator,
    Kpi,
    Licence,
    LoginSession,
    MetricSpec,
    RoleAssignment,
    Unit,
    User,
    WeightSet,
)
from ..services import access, auth, changes, compute, cycle, setup
from ..services.errors import Forbidden, RuleError
from .core import Ctx, Missing, Response, cards, env, go, opens, place

GROUP_KINDS = {"requirement", "core_indicator", "group_standard", "group_weights", "hospital_new"}
HOSPITAL_ONLY = {"hospital_adjustment", "unit_new"}


# ------------------------------------------------------------------- decisions

def deciders(kind: str, proposer: User | None) -> str:
    """Who decides this kind of change, in words, leaving out the proposer's own role."""
    own = {r.role for r in access.active_roles(proposer)} if proposer else set()
    who = access.MATRIX[changes.KINDS[kind][1] + ".decide"][1]
    return "the " + " or the ".join(access.ROLES[r].lower() for r in access.ROLES if r in ((who - own) or who))


def my_kinds(c: Ctx) -> list[str]:
    return [k for k, (_, group) in changes.KINDS.items() if c.can(group + ".propose")]


def changes_page(c: Ctx) -> Response:
    access.require(c.user, "scores.view")
    ids = {u.id for u in access.visible_units(c.user)}
    rows = [r for r in c.db.scalars(select(ChangeRequest).where(ChangeRequest.tenant_id == c.user.tenant_id).order_by(ChangeRequest.id.desc())) if r.unit_id in ids]
    mine = [r for r in rows if changes.may_decide(c.user, r)]
    return c.render("changes.html", mine=mine, pending=[r for r in rows if r.status == "pending" and r not in mine], decided=[r for r in rows if r.status != "pending"],
                    kinds=my_kinds(c), next=clock.next_cycle())


FIELDS = {"floor": "Floor", "target": "Target", "factor": "Adjustment", "reason_code": "Ground", "status": "Status", "expires": "Applies again from", "statement": "Requirement",
          "name": "Name", "template": "Kind", "activity": "Activity a month", "head": "Accountable head", "enters figures": "Enters the figures", "definition": "Definition",
          "pillar": "Pillar", "kind": "Kind of figure", "numerator": "What is counted", "denominator": "Out of", "unit_label": "Unit", "better": "Better when",
          "source_system": "Data source", "minimum_volume": "Smallest volume to score", "risk_adjustment": "Adjustment for expected risk", "relevance": "Why it matters",
          "chart": "Control chart", "indicator": "Indicator", "authority": "Issued by", "valid_to": "Valid until", "reference": "Document number"}


def in_words(r: ChangeRequest) -> list[tuple[str, str, str]]:
    """(what, now, proposed), one line for each thing that a person would recognise."""
    num, period = env.filters["num"], env.filters["period"]

    def say(key: str, v) -> str:
        if v is None or v == "":
            return ""
        if key in PILLARS:
            return f"{num(100 * v)}%"
        if key == "expires":
            return period(v)
        if key == "reason_code":
            return changes.ADJUSTMENT_REASONS.get(v, v)
        if key == "pillar":
            return PILLAR_LABELS[v]
        if key == "chart":
            return spc.METHODS[v]
        if key == "template":
            return env.filters["template_name"](v)
        if key == "kind":
            return MEASURE_KINDS[v]
        return num(v) if isinstance(v, (int, float)) else str(v)
    labels = {p: PILLAR_LABELS[p] for p in PILLARS} | FIELDS
    return [(label, say(k, r.old.get(k)), say(k, r.new[k])) for k, label in labels.items() if k in r.new and say(k, r.new[k])]


def change_page(c: Ctx) -> Response:
    r = c.get(ChangeRequest)
    access.require(c.user, "scores.view", r.unit)
    effect = None
    x = next(iter(cards(c, [r.unit], c.period, "management")), None)
    if r.kind == "weights" and x:
        effect = (x, ggb.reweight(x["r"], r.new, x["frame"]))
    return c.render("change.html", r=r, rows=in_words(r), has_old=bool(r.old), may=changes.may_decide(c.user, r), decider=deciders(r.kind, r.proposed_by), effect=effect)


def change_decide(c: Ctx) -> Response:
    r = c.get(ChangeRequest)
    changes.decide(c.db, c.user, r, c.form.get("approve") == "yes", c.form.get("note", ""))
    if r.status == "approved" and r.kind in changes.AT_ONCE:
        cycle.refresh(c.db, c.user.tenant_id, c.period)
    return go(f"/change/{r.id}", "decided")


def change_form(c: Ctx) -> Response:
    kind, q = c.query.get("kind", ""), c.query
    if kind not in my_kinds(c):
        raise Forbidden("Your role does not propose this kind of change.")
    coming = clock.next_cycle()
    levels = {"group"} if kind in GROUP_KINDS else {"hospital"} if kind in HOSPITAL_ONLY else {"department", "sub_department", "unit"}
    if kind in ("unit_activity", "licence"):
        levels = levels | {"hospital"}
    units = [u for u in access.visible_units(c.user, changes.KINDS[kind][1] + ".propose") if u.level in levels and setup.active(u, coming)]
    licence = c.db.get(Licence, int(q["licence"])) if kind == "licence" and q.get("licence", "").isdigit() else None
    if licence is not None:
        units = [u for u in units if u.id == licence.unit_id]
    chosen = next((u for u in units if str(u.id) == q.get("unit")), units[0] if len(units) == 1 else None)
    cyc = compute.Cycle(c.db, c.user.tenant_id, coming)
    kw: dict = {"weights": None, "template": "", "templates": [], "kpis": [], "standards": {}, "core": [], "reqs": [], "dept_kinds": [], "people": [], "staff": [],
                "activity": 0, "minimum": 0, "blocked": ""}
    if chosen:
        kw |= form_parts(c, kind, chosen, cyc)
    return c.render("change_form.html", kind=kind, units=units, units_named=[(u.id, place(u)) for u in units], chosen=chosen, decider=deciders(kind, c.user), next=coming,
                    licence=licence, expiries=[clock.shift(coming, i) for i in range(1, 13)], **kw)


def form_parts(c: Ctx, kind: str, u: Unit, cyc: compute.Cycle) -> dict:
    """The lists that one form offers. A form that could only fail says why instead."""
    def named(people: list[User]) -> list[tuple[int, str]]:
        return [(p.id, f"{p.name}, {p.title}") for p in people]
    out: dict = {}
    if kind == "weights":
        out |= {"weights": cyc.weight_set(u, "management"), "minimum": cyc.frame.safety_minimum.get(u.unit_type, 0)}
    elif kind == "group_weights":
        templates = sorted(t for t, unit in cyc.weights if t and unit is None)
        t = c.query.get("template", "")
        t = t if t in templates else templates[0]
        ws = cyc.weights[t, None]
        out |= {"template": t, "templates": [x for x in templates if x != t], "weights": ws, "minimum": cyc.frame.safety_minimum.get(ws.unit_type or "", 0)}
    elif kind in ("standard", "not_applicable"):
        kpis = [k for k in cyc.kpis if k.unit_id == u.id and not k.indicator.held_out]
        out |= {"kpis": kpis, "standards": {k.id: cyc.standard(k, "management") for k in kpis}, "blocked": "" if kpis else "This unit has no indicators of its own."}
    elif kind == "group_standard":
        rows = c.db.scalars(select(Indicator).join(MetricSpec).where(MetricSpec.tenant_id == u.tenant_id, Indicator.core, ~Indicator.held_out).order_by(Indicator.template, MetricSpec.name)).all()
        out["core"] = [(i.id, f"{i.template}: {i.spec.name} (floor {s.floor:g}, target {s.target:g})") for i in rows if (s := cyc.standards.get((i.id, None)))]
    elif kind == "requirement":
        out["reqs"] = c.db.scalars(select(CriticalRequirement).where(CriticalRequirement.tenant_id == u.tenant_id, CriticalRequirement.status == "candidate")).all()
        out["blocked"] = "" if out["reqs"] else "Every candidate has been decided."
    elif kind == "unit_activity":
        out["activity"] = cyc.activity(u)
    if kind in ("unit_new", "core_indicator"):
        out["dept_kinds"] = [(t, t) for t in sorted(setup.department_kinds(c.db, u.tenant_id, cyc.period))]
    if kind == "unit_new":
        out["people"] = named(setup.colleagues(c.db, u))
    if kind == "indicator":
        out["staff"] = named(setup.holders(c.db, u, "staff"))
        out["blocked"] = "" if out["staff"] else "Nobody enters figures for this department yet. The hospital director gives that role first."
    if kind in ("unit_new", "indicator"):
        try:
            setup.oversight(c.db, u)
        except RuleError as e:
            out["blocked"] = str(e)
    return out


def change_propose(c: Ctx) -> Response:
    f = dict(c.form)
    kind = f.get("kind", "")
    k = c.db.get(Kpi, int(f["kpi"])) if f.get("kpi", "").isdigit() else None
    r = changes.propose(c.db, c.user, kind, c.unit(f.get("unit")), f | {"kind": f.get("kind_of_figure", "")}, f.get("reason", ""), k)
    return go(f"/change/{r.id}", "proposed")


# ----------------------------------------------------------------------- setup

def need(c: Ctx, what: str) -> None:
    if not opens(c.user, what):
        raise Forbidden("Your role does not open this page.")


def my_hospitals(c: Ctx) -> list[Unit]:
    return [u for u in access.visible_units(c.user) if u.level == "hospital"]


def setup_page(c: Ctx) -> Response:
    need(c, "setup")
    rows = []
    doors = {"/people": "people", "/admin/units": "setup", "/admin/indicators": "admin", "/admin/licences": "admin", "/evidence": None}
    for h in my_hospitals(c):
        steps = [s | {"open": opens(c.user, doors[s["go"].split("?")[0]])} for s in setup.progress(c.db, h, c.period)]
        rows.append((h, steps, sum(s["done"] < s["of"] for s in steps)))
    return c.render("admin.html", hospitals=rows)


def units_page(c: Ctx) -> Response:
    need(c, "setup")
    today = clock.now().date()
    rows = [(h, [u for u in access.descendants(h) if u.effective_to is None or u.effective_to > today]) for h in my_hospitals(c)]
    may: dict[int, list] = {}
    for _, units in rows:
        for u in units:
            hospital = u.level == "hospital"
            allowed = c.can("access.group" if hospital else "access.hospital", u)
            may[u.id] = [(p.id, p.name) for p in setup.holders(c.db, u, "hospital_director" if hospital else "hod")] if allowed else []
    asked = c.query.get("hospital", "")
    return c.render("admin_units.html", hospitals=rows, open=int(asked) if asked.isdigit() else 0, may_name=may, activity=compute.Cycle(c.db, c.user.tenant_id, clock.next_cycle()).activity,
                    next=clock.next_cycle(), reviewed=clock.period_end(c.period).date())


def units_change(c: Ctx) -> Response:
    u = c.unit(c.form.get("unit"))
    setup.set_owner(c.db, c.user, u, c.form.get("owner", ""))
    h = setup.hospital_of(u)
    return go(f"/admin/units?hospital={h.id if h else 0}", "named")


ACTIONS = [("indicator", "Add an indicator"), ("standard", "Change a floor or target"), ("weights", "Change pillar weights"), ("not_applicable", "Mark as not applicable"),
           ("core_indicator", "Add a core indicator"), ("group_standard", "Change a group standard"), ("group_weights", "Change group weights")]


def indicators_page(c: Ctx) -> Response:
    need(c, "admin")
    coming = clock.next_cycle()
    units = [u for u in access.visible_units(c.user) if u.level not in ("group", "hospital") and setup.active(u, coming)]
    chosen = next((u for u in units if str(u.id) == c.query.get("unit")), units[0] if units else None)
    cyc = compute.Cycle(c.db, c.user.tenant_id, coming)
    kpis = sorted((k for k in cyc.kpis if chosen and k.unit_id == chosen.id), key=lambda k: (k.indicator.held_out, PILLARS.index(k.indicator.pillar), k.indicator.spec.name))
    kinds = my_kinds(c)
    return c.render("admin_indicators.html", units=[(u.id, place(u)) for u in units], chosen=chosen, actions=[(k, n) for k, n in ACTIONS if k in kinds], kpis=kpis,
                    std={k.id: cyc.standard(k, "management") for k in kpis}, may=bool(chosen and c.can("access.hospital", chosen)),
                    staff=[(p.id, p.name) for p in setup.holders(c.db, chosen, "staff")] if chosen else [],
                    quality=[(p.id, p.name) for p in setup.holders(c.db, chosen, "quality_head")] if chosen else [])


def indicators_change(c: Ctx) -> Response:
    k = c.db.get(Kpi, int(c.form["kpi"])) if c.form.get("kpi", "").isdigit() else None
    if k is None or k.tenant_id != c.user.tenant_id:
        raise Missing
    setup.set_people(c.db, c.user, k, c.form.get("enterer", ""), c.form.get("reviewer", ""))
    return go(f"/admin/indicators?unit={k.unit_id}", "named")


def licences_page(c: Ctx) -> Response:
    need(c, "admin")
    ids = {u.id for u in access.visible_units(c.user)}
    rows = [x for x in c.db.scalars(select(Licence).where(Licence.tenant_id == c.user.tenant_id).order_by(Licence.valid_to)) if x.unit_id in ids]
    old = {x.replaces_id for x in rows}
    return c.render("admin_licences.html", licences=[x for x in rows if x.id not in old], replaced=[x for x in rows if x.id in old], may_licence=c.can("licence.propose"),
                    soon=clock.now().date() + timedelta(days=60))


def rules(c: Ctx) -> Response:
    access.require(c.user, "scores.view")  # not in every menu, but anyone who sees a result may read the rules behind it
    ws = c.db.scalars(select(WeightSet).where(WeightSet.tenant_id == c.user.tenant_id, WeightSet.template.is_not(None), WeightSet.effective_cycle <= c.period).order_by(WeightSet.id)).all()
    return c.render("rules.html", row=compute.frame_row(c.db, c.user.tenant_id, c.period), templates=list({t.template: t for t in ws}.values()), matrix=access.MATRIX,
                    policies=c.db.scalars(select(AttentionPolicy).where(AttentionPolicy.tenant_id == c.user.tenant_id)).all(), rule_set=spc.RULE_SET, spc=spc)


# What this version can and cannot do, said on screen so that nobody has to guess.
ABILITIES = [
    ("Gate, Grade and Band", "Working", "Calculated as the Charter says. The band method still needs a healthcare statistician's approval."),
    ("Evidence, checks and history", "Working", "Every result can be followed back to the figure it came from."),
    ("Decisions and change control", "Working", "A second person approves, and a change counts from the next cycle."),
    ("Improvement actions", "Working", "An action closes only when a later figure proves it."),
    ("Setting up hospitals and people", "Working", "Without help from a developer."),
    ("Audit history", "Working", "Sealed record by record. An operator keeps a copy of the newest seal outside the system."),
    ("Sign in", "Working", "Password, and a code from a phone for everyone who sees results. The demonstration skips both."),
    ("Monthly report for meetings", "Working", "Opened from any result and ready to print."),
    ("Figures from Excel", "Working", "Every row is checked and shown before it is saved. The quality head still checks each figure."),
    ("Verification audits", "Partly", "The random draw works. Findings are not recorded here yet."),
    ("Direct links to hospital systems", "Planned", "Each one needs a hospital and its supplier."),
    ("Comparison between groups of patients", "Planned", "The adjustment method needs a statistician first."),
    ("Email and phone notifications", "Planned", ""),
    ("AI assistance", "Planned", "Last, after everything else is stable. It will only suggest."),
]


def system_page(c: Ctx) -> Response:
    access.require(c.user, "system.view")
    t = c.user.tenant_id
    people = select(func.count(func.distinct(LoginSession.user_id))).join(User, User.id == LoginSession.user_id)
    live = c.db.scalar(people.where(User.tenant_id == t, LoginSession.ended_at.is_(None), LoginSession.last_seen_at > clock.now() - auth.IDLE))
    engine = {"postgresql": "PostgreSQL", "sqlite": "SQLite, for the demonstration only"}.get(c.db.get_bind().dialect.name, "Other")
    return c.render("system.html", mode="Demonstration" if auth.demo_mode() else "In use", engine=engine, sessions=live,
                    records=c.db.scalar(select(func.count(AuditEvent.id)).where(AuditEvent.tenant_id == t)), abilities=ABILITIES)


# ---------------------------------------------------------------------- people

def people(c: Ctx) -> Response:
    need(c, "people")
    top = access.home_unit(c.user)
    assert top is not None
    ids = {u.id for u in access.descendants(top)}
    q = c.query.get("q", "").strip().lower()
    names = {u.id: u for u in c.db.scalars(select(Unit).where(Unit.tenant_id == c.user.tenant_id))}
    users = [u for u in c.db.scalars(select(User).where(User.tenant_id == c.user.tenant_id).order_by(User.name))
             if any(r.unit_id in ids for r in u.roles) and (not q or q in u.name.lower() or q in u.title.lower())]
    roles = (["staff", "hod", "quality_head"] if c.can("access.hospital") else []) + (["hospital_director", "group_quality", "council", "auditor"] if c.can("access.group") else [])
    units = [u for u in access.descendants(top) if setup.active(u, clock.next_cycle())]
    return c.render("people.html", users=users, names=names, roles=roles, units=units, q=c.query.get("q", ""), active=access.active_roles)


def people_change(c: Ctx) -> Response:
    f, do = c.form, c.form.get("do")
    if do == "add":
        person, password = setup.add_person(c.db, c.user, f.get("name", ""), f.get("title", ""), f.get("login", ""), f.get("role", ""), c.unit(f.get("unit")))
        return c.render("person_added.html", person=person, password=password)
    if do == "end":
        r = c.db.get(RoleAssignment, int(f["assignment"])) if f.get("assignment", "").isdigit() else None
        if r is None or r.user.tenant_id != c.user.tenant_id:
            raise Missing
        access.end_grant(c.db, c.user, r)
        return go("/people", "access")
    u = c.db.get(User, int(f["user"])) if f.get("user", "").isdigit() else None
    if u is None or u.tenant_id != c.user.tenant_id:
        raise Missing
    if do == "reset":
        return c.render("person_added.html", person=u, password=setup.reset_password(c.db, c.user, u))
    if do == "phone":
        setup.reset_second_step(c.db, c.user, u)
        return go("/people", "phone")
    access.grant(c.db, c.user, u, f.get("role", ""), c.unit(f.get("unit")))
    return go("/people", "access")


ROUTES = [
    ("GET", "/changes", changes_page), ("GET", "/change/new", change_form), ("POST", "/change/new", change_propose), ("GET", "/change/{id:int}", change_page),
    ("POST", "/change/{id:int}", change_decide), ("GET", "/admin", setup_page), ("GET", "/admin/units", units_page), ("POST", "/admin/units", units_change),
    ("GET", "/admin/indicators", indicators_page), ("POST", "/admin/indicators", indicators_change), ("GET", "/admin/licences", licences_page),
    ("GET", "/admin/system", system_page), ("GET", "/rules", rules), ("GET", "/people", people), ("POST", "/people", people_change),
]

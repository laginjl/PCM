"""Setting up a hospital without touching the program (Articles 6, 8, 11, 14, 19 and 23 to 25).

Two kinds of step live here. Whatever can move a result (a unit, an indicator, a standard, a licence)
is a proposal that another person approves: `CHECKS` cleans it and `APPLY` writes it, both called by
`changes`. Naming people is done at once by whoever already gives access there, and is recorded.
"""
from __future__ import annotations

import secrets
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import clock
from ..domain import measure as m
from ..domain.frame import PILLARS, weight_errors
from ..models import (
    ChangeRequest,
    Evidence,
    Indicator,
    Kpi,
    Licence,
    MetricSpec,
    RoleAssignment,
    Standard,
    Unit,
    UnitActivity,
    User,
    WeightSet,
)
from . import access, audit, auth, gate, second
from .compute import Cycle
from .errors import Forbidden, RuleError

HOSPITAL_KINDS = {"hospital_corporate": "Corporate", "hospital_trust": "Trust", "hospital_government": "Government or medical college"}
# Charts that can be used for each kind of figure. A person chooses among them; a statistician confirms (Article 13).
CHARTS = {m.PROPORTION: ("p", "run"), m.COUNT_RATE: ("u", "run"), m.TIME_MEDIAN: ("xmr", "run"), m.VALUE: ("xmr", "run")}


# ------------------------------------------------------------------ small checks

def _text(new: dict, name: str, what: str, least: int, most: int) -> str:
    v = " ".join(str(new.get(name, "")).split())
    if not least <= len(v) <= most:
        raise RuleError(f"{what} needs between {least} and {most} letters.")
    return v


def _number(new: dict, name: str, what: str, above: float | None = None) -> float:
    try:
        v = float(new.get(name, ""))
    except (TypeError, ValueError):
        raise RuleError(f"{what} must be a number.") from None
    if v != v or abs(v) == float("inf") or abs(v) > 1e12:
        raise RuleError(f"{what} must be a number.")
    if above is not None and v <= above:
        raise RuleError(f"{what} must be more than {above:g}.")
    return v


def hospital_of(unit: Unit) -> Unit | None:
    return next((u for u in access.lineage(unit) if u.level == "hospital"), None)


def active(unit: Unit, cycle: str) -> bool:
    end = clock.period_end(cycle).date()
    return unit.effective_from <= end and (unit.effective_to is None or unit.effective_to > end)


def holders(db: Session, unit: Unit, role: str, exact: bool = False) -> list[User]:
    """People who hold a role here, or in a unit above when `exact` is false."""
    ids = [unit.id] if exact else [u.id for u in access.lineage(unit)]
    rows = db.scalars(select(User).join(RoleAssignment, RoleAssignment.user_id == User.id).where(
        User.active, RoleAssignment.role == role, RoleAssignment.unit_id.in_(ids)).distinct().order_by(User.name)).all()
    return [u for u in rows if any(r.role == role and r.unit_id in ids for r in access.active_roles(u))]


def _person(db: Session, raw, unit: Unit, role: str, what: str) -> User:
    u = db.get(User, int(raw)) if str(raw).isdigit() else None
    if u is None or u not in holders(db, unit, role):
        raise RuleError(f"{what} must be a person who already has that role here. Give access first.")
    return u


def _four(enterer: User | None, owner: User, reviewer: User, approver: User) -> None:
    ids = [x.id for x in (enterer, owner, reviewer, approver) if x]
    if len(set(ids)) != len(ids):
        raise RuleError("The people who enter, own, review and approve an indicator must all be different (Article 24).")


def oversight(db: Session, unit: Unit) -> tuple[User, User]:
    """The quality head and the director of the unit's hospital."""
    h = hospital_of(unit)
    quality = holders(db, h, "quality_head", exact=True) if h else []
    director = h.owner if h else None
    if not quality:
        raise RuleError("This hospital has no quality head yet. Give that role first, because someone must review the figures.")
    if director is None:
        raise RuleError("This hospital has no accountable director yet. The group chief executive names one first.")
    return quality[0], director


# ------------------------------------------------- proposals: check, then apply

def _hospital_new(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level != "group":
        raise RuleError("A hospital is added to the group.")
    name = _text(new, "name", "The name", 3, 120)
    if any(u.name.lower() == name.lower() for u in unit.children):
        raise RuleError("A hospital with this name already exists.")
    if new.get("template") not in HOSPITAL_KINDS or (new["template"], None) not in c.weights:
        raise RuleError("Choose the kind of hospital.")
    return {}, {"name": name, "template": new["template"], "activity": _number(new, "activity", "The activity", 0)}


def _hospital_new_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    db.add(Unit(tenant_id=r.tenant_id, parent_id=r.unit_id, level="hospital", name=r.new["name"], unit_type="hospital", template=r.new["template"],
                activity=r.new["activity"], activity_basis=_basis(r.unit), effective_from=_first_day(cycle)))


def _first_day(cycle: str) -> date:
    y, mth = map(int, cycle.split("-"))
    return date(y, mth, 1)


def _basis(unit: Unit) -> str:
    return next((u.activity_basis for u in unit.children if u.activity_basis), "Weighted patient days a month (provisional conversion)")


def department_kinds(db: Session, tenant_id: int, cycle: str) -> dict[str, WeightSet]:
    """The kinds of department for which the group has a template with a core set."""
    c = Cycle(db, tenant_id, cycle)
    return {t: w for (t, _), w in c.weights.items() if t and w.unit_type not in (None, "group", "hospital")}


def _unit_new(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level != "hospital":
        raise RuleError("Choose the hospital that gets the new department.")
    name = _text(new, "name", "The name", 3, 120)
    if any(u.name.lower() == name.lower() and active(u, c.period) for u in unit.children):
        raise RuleError("This hospital already has a unit with this name.")
    if new.get("template") not in department_kinds(db, unit.tenant_id, c.period):
        raise RuleError("Choose the kind of department.")
    reviewer, approver = oversight(db, unit)
    owner, enterer = _colleague(db, new.get("owner"), unit, "The head of department"), _colleague(db, new.get("enterer"), unit, "The person who enters figures")
    _four(enterer, owner, reviewer, approver)
    return {}, {"name": name, "template": new["template"], "activity": _number(new, "activity", "The activity", 0), "owner_id": owner.id,
                "enterer_id": enterer.id, "head": owner.name, "enters figures": enterer.name}


def colleagues(db: Session, hospital: Unit) -> list[User]:
    """Everyone with access inside this hospital."""
    ids = {u.id for u in access.descendants(hospital)}
    return [u for u in db.scalars(select(User).where(User.tenant_id == hospital.tenant_id, User.active).order_by(User.name))
            if any(r.unit_id in ids for r in access.active_roles(u))]


def _colleague(db: Session, raw, hospital: Unit, what: str) -> User:
    u = db.get(User, int(raw)) if str(raw).isdigit() else None
    if u is None or u not in colleagues(db, hospital):
        raise RuleError(f"{what} must already have access in this hospital. Add the person first.")
    return u


def _unit_new_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    """The unit, its core set from the group's template, and access for the two people named."""
    n, hospital, c = r.new, r.unit, Cycle(db, r.tenant_id, cycle)
    kind = c.weights[n["template"], None].unit_type
    reviewer, approver = oversight(db, hospital)
    owner, enterer = _colleague(db, n["owner_id"], hospital, "The head of department"), _colleague(db, n["enterer_id"], hospital, "The person who enters figures")
    _four(enterer, owner, reviewer, approver)
    before = c.activity(hospital)
    u = Unit(tenant_id=r.tenant_id, parent_id=hospital.id, level="department", name=n["name"], unit_type=kind, template=n["template"], owner_id=owner.id,
             activity=n["activity"], activity_basis=_basis(hospital), effective_from=_first_day(cycle))
    db.add(u)
    db.flush()
    for person, role in ((owner, "hod"), (enterer, "staff")):
        db.add(RoleAssignment(user_id=person.id, role=role, unit_id=u.id, starts=clock.now(), granted_by_id=r.proposed_by_id))
        audit.record(db, r.tenant_id, r.proposed_by_id, "access.granted", "user", person.id, u.id, role=role, person=person.name, with_unit=u.name)
    db.flush()
    for person in (owner, enterer):
        db.refresh(person, ["roles"])
    for i in _core(db, r.tenant_id, n["template"], cycle):
        db.add(Kpi(tenant_id=r.tenant_id, indicator_id=i.id, unit_id=u.id, enterer_id=enterer.id, owner_id=owner.id, reviewer_id=reviewer.id, approver_id=approver.id))
    siblings = [k for k in hospital.children if k.id != u.id and active(k, cycle)]
    db.add(UnitActivity(unit_id=hospital.id, activity=before + n["activity"] if siblings else n["activity"], effective_cycle=cycle, change_id=r.id))


def _core(db: Session, tenant_id: int, template: str, cycle: str) -> list[Indicator]:
    return list(db.scalars(select(Indicator).join(MetricSpec).where(MetricSpec.tenant_id == tenant_id, MetricSpec.status == "approved",
                MetricSpec.effective_cycle <= cycle, Indicator.template == template, Indicator.core).order_by(Indicator.id)))


def _unit_close(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level in ("group", "hospital"):
        raise RuleError("Only a department or a unit inside a hospital can be closed here.")
    if not active(unit, c.period):
        raise RuleError("This unit is already closed from the next cycle.")
    if any(active(k, c.period) for k in unit.children):
        raise RuleError("Close the units beneath it first.")
    if gate.facts(db, unit.tenant_id, c.period, clock.now(), c.frame).get(unit.id):
        raise RuleError("This unit has an open event or a breach. Close that first. A closed unit cannot take a breach with it.")
    return {"status": "open"}, {"status": "closed", "name": unit.name}


def _unit_close_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    c = Cycle(db, r.tenant_id, cycle)
    _unit_close(db, r.unit, r.new, c)  # an event may have been reported since the proposal
    if r.unit.parent:
        db.add(UnitActivity(unit_id=r.unit.parent.id, activity=max(0.0, c.activity(r.unit.parent) - c.activity(r.unit)), effective_cycle=cycle, change_id=r.id))
    r.unit.effective_to = _first_day(cycle)


def _unit_activity(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level == "group":
        raise RuleError("The group has nothing above it, so its activity is not used.")
    return {"activity": c.activity(unit)}, {"activity": _number(new, "activity", "The activity", 0)}


def _unit_activity_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    c = Cycle(db, r.tenant_id, cycle)
    db.add(UnitActivity(unit_id=r.unit_id, activity=r.new["activity"], effective_cycle=cycle, change_id=r.id))
    if r.unit.level != "hospital" and r.unit.parent:
        db.add(UnitActivity(unit_id=r.unit.parent.id, activity=c.activity(r.unit.parent) + r.new["activity"] - c.activity(r.unit), effective_cycle=cycle, change_id=r.id))


def _spec(new: dict) -> dict:
    """A written specification with every part Article 11 asks for."""
    kind = new.get("kind")
    if kind not in m.MEASURE_KINDS:
        raise RuleError("Choose the kind of figure.")
    if new.get("chart") not in CHARTS[kind]:
        raise RuleError("That control chart does not suit this kind of figure.")
    if new.get("pillar") not in PILLARS:
        raise RuleError("Choose one of the five pillars.")
    if new.get("better") not in ("higher", "lower"):
        raise RuleError("Say whether higher or lower is better.")
    d = {"name": _text(new, "name", "The name", 5, 120), "definition": _text(new, "definition", "The definition", 15, 600), "pillar": new["pillar"], "kind": kind,
         "better": new["better"], "source_system": _text(new, "source_system", "The data source", 3, 120), "chart": new["chart"],
         "minimum_volume": _number(new, "minimum_volume", "The smallest volume", 0), "risk_adjustment": _text(new, "risk_adjustment", "The note on expected risk", 4, 400),
         "relevance": _text(new, "relevance", "Why it matters", 10, 400), "floor": _number(new, "floor", "The floor"), "target": _number(new, "target", "The target"),
         "multiplier": 1.0, "numerator": "", "denominator": ""}
    if kind in (m.PROPORTION, m.COUNT_RATE):
        d |= {"numerator": _text(new, "numerator", "What is counted", 3, 200), "denominator": _text(new, "denominator", "What it is out of", 3, 200)}
    if kind == m.PROPORTION:
        d |= {"multiplier": 100.0, "unit_label": "%"}
        if not (0 <= d["floor"] <= 100 and 0 <= d["target"] <= 100):
            raise RuleError("A share lies between 0 and 100.")
    elif kind == m.COUNT_RATE:
        per = _number(new, "per", "The exposure", 0)
        d |= {"multiplier": per, "unit_label": f"per {per:,.0f}"}
    else:
        d["unit_label"] = _text(new, "unit_label", "The unit of measurement", 1, 30)
    if d["floor"] == d["target"] or (d["target"] > d["floor"]) != (d["better"] == "higher"):
        raise RuleError("The target must be better than the floor.")
    return d


def _same_name(db: Session, tenant_id: int, name: str, template: str) -> None:
    if db.scalar(select(Indicator.id).join(MetricSpec).where(MetricSpec.tenant_id == tenant_id, Indicator.template == template, func.lower(MetricSpec.name) == name.lower())):
        raise RuleError("This kind of department already has an indicator with that name.")


def _indicator(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level in ("group", "hospital") or any(active(k, c.period) for k in unit.children):
        raise RuleError("An indicator belongs to one department or unit.")
    d = _spec(new)
    _same_name(db, unit.tenant_id, d["name"], unit.template)
    if unit.owner is None:
        raise RuleError("Name the accountable owner of this unit first.")
    enterer = _person(db, new.get("enterer"), unit, "staff", "The person who enters the figure")
    _four(enterer, unit.owner, *oversight(db, unit))
    return {}, d | {"enterer_id": enterer.id, "enters figures": enterer.name}


def _write_indicator(db: Session, r: ChangeRequest, cycle: str, template: str, core: bool) -> Indicator:
    n = r.new
    s = MetricSpec(tenant_id=r.tenant_id, code=f"{'C' if core else 'L'}{r.id:04d}", name=n["name"], definition=n["definition"], kind=n["kind"], numerator=n["numerator"],
                   denominator=n["denominator"], multiplier=n["multiplier"], unit_label=n["unit_label"], higher_is_better=n["better"] == "higher",
                   source_system=n["source_system"], minimum_volume=n["minimum_volume"], risk_adjustment=n["risk_adjustment"], spc_method=n["chart"],
                   reference=f"{'Council' if core else 'Hospital'} decision, change {r.id}", effective_cycle=cycle)
    db.add(s)
    db.flush()
    i = Indicator(spec_id=s.id, pillar=n["pillar"], template=template, relevance=n["relevance"], core=core)
    db.add(i)
    db.flush()
    db.add(Standard(tenant_id=r.tenant_id, indicator_id=i.id, floor=n["floor"], target=n["target"], source=f"Set with the indicator, change {r.id}",
                    effective_cycle=cycle, change_id=r.id))
    return i


def _indicator_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    owner, (reviewer, approver) = r.unit.owner, oversight(db, r.unit)
    enterer = _person(db, r.new["enterer_id"], r.unit, "staff", "The person who enters the figure")
    if owner is None:
        raise RuleError("Name the accountable owner of this unit first.")
    _four(enterer, owner, reviewer, approver)
    i = _write_indicator(db, r, cycle, r.unit.template, core=False)
    db.add(Kpi(tenant_id=r.tenant_id, indicator_id=i.id, unit_id=r.unit_id, enterer_id=enterer.id, owner_id=owner.id, reviewer_id=reviewer.id, approver_id=approver.id))


def _core_indicator(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level != "group":
        raise RuleError("A core set is the same for the whole group.")
    if new.get("template") not in department_kinds(db, unit.tenant_id, c.period):
        raise RuleError("Choose the kind of department.")
    d = _spec(new)
    if d["pillar"] in c.weights[new["template"], None].not_applicable:
        raise RuleError("That pillar is not applicable to this kind of department.")
    _same_name(db, unit.tenant_id, d["name"], new["template"])
    return {}, d | {"template": new["template"]}


def _core_indicator_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    i = _write_indicator(db, r, cycle, r.new["template"], core=True)
    for u in db.scalars(select(Unit).where(Unit.tenant_id == r.tenant_id, Unit.template == r.new["template"])).all():
        if active(u, cycle) and u.owner:
            reviewer, approver = oversight(db, u)
            db.add(Kpi(tenant_id=r.tenant_id, indicator_id=i.id, unit_id=u.id, owner_id=u.owner.id, reviewer_id=reviewer.id, approver_id=approver.id))


def _group_standard(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level != "group":
        raise RuleError("A group standard is the same for the whole group.")
    i = db.get(Indicator, int(new["indicator_id"])) if str(new.get("indicator_id", "")).isdigit() else None
    if i is None or i.spec.tenant_id != unit.tenant_id or not i.core:
        raise RuleError("Choose a core indicator.")
    s, f, t = c.standards[i.id, None], _number(new, "floor", "The floor"), _number(new, "target", "The target")
    if f == t or (t > f) != i.spec.higher_is_better:
        raise RuleError("The target must be better than the floor.")
    return {"floor": s.floor, "target": s.target}, {"floor": f, "target": t, "indicator_id": i.id, "indicator": f"{i.spec.name}, {i.template}"}


def _group_standard_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    v = db.scalar(select(func.count(Standard.id)).where(Standard.indicator_id == r.new["indicator_id"], Standard.unit_id.is_(None))) or 0
    db.add(Standard(tenant_id=r.tenant_id, indicator_id=r.new["indicator_id"], floor=r.new["floor"], target=r.new["target"], source=f"Group decision, change {r.id}",
                    version=v + 1, effective_cycle=cycle, change_id=r.id))


def _group_weights(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level != "group":
        raise RuleError("League weights are the same for the whole group.")
    ws = c.weights.get((new.get("template"), None))
    if ws is None:
        raise RuleError("Choose the template.")
    w = {p: round(_number(new, p, "Each weight") / 100, 6) for p in PILLARS}
    errors = weight_errors(w, ws.unit_type or "", c.frame, frozenset(ws.not_applicable))
    if errors:
        raise RuleError(" ".join(errors))
    return dict(ws.weights), w | {"template": new["template"]}


def _group_weights_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    c = Cycle(db, r.tenant_id, cycle)
    old = c.weights[r.new["template"], None]
    _group_weights(db, r.unit, {**{p: 100 * r.new[p] for p in PILLARS}, "template": r.new["template"]}, c)
    db.add(WeightSet(tenant_id=r.tenant_id, template=r.new["template"], unit_type=old.unit_type, weights={p: r.new[p] for p in PILLARS}, not_applicable=old.not_applicable,
                     version=old.version + 1, effective_cycle=cycle, change_id=r.id))


def _licence(db: Session, unit: Unit, new: dict, c: Cycle) -> tuple[dict, dict]:
    if unit.level == "group":
        raise RuleError("A licence belongs to a hospital or to a unit inside it.")
    try:
        until = date.fromisoformat(str(new.get("valid_to", "")))
    except ValueError:
        raise RuleError("Give the date until which the licence is valid.") from None
    if until <= clock.now().date():
        raise RuleError("The new date must be in the future.")
    ref = _text(new, "reference", "The document number", 3, 200)
    if str(new.get("licence_id", "")).isdigit():
        old = db.get(Licence, int(new["licence_id"]))
        if old is None or old.unit_id != unit.id or db.scalar(select(Licence.id).where(Licence.replaces_id == old.id)):
            raise RuleError("Choose a licence of this unit that has not been renewed yet.")
        if until <= old.valid_to:
            raise RuleError("A renewal must run longer than the licence it replaces.")
        return {"valid_to": str(old.valid_to)}, {"valid_to": str(until), "name": old.name, "authority": old.authority, "reference": ref, "licence_id": old.id}
    return {}, {"valid_to": str(until), "name": _text(new, "name", "The name", 4, 160), "authority": _text(new, "authority", "The authority", 3, 160), "reference": ref}


def _licence_apply(db: Session, r: ChangeRequest, cycle: str) -> None:
    n = r.new
    if n.get("licence_id") and db.scalar(select(Licence.id).where(Licence.replaces_id == n["licence_id"])):
        raise RuleError("This licence has already been renewed.")
    db.add(Licence(tenant_id=r.tenant_id, unit_id=r.unit_id, name=n["name"], authority=n["authority"], valid_to=date.fromisoformat(n["valid_to"]),
                   reference=n["reference"], replaces_id=n.get("licence_id"), recorded_at=clock.now(), change_id=r.id))


CHECKS = {"hospital_new": _hospital_new, "unit_new": _unit_new, "unit_close": _unit_close, "unit_activity": _unit_activity, "indicator": _indicator,
          "core_indicator": _core_indicator, "group_standard": _group_standard, "group_weights": _group_weights, "licence": _licence}
APPLY = {"hospital_new": _hospital_new_apply, "unit_new": _unit_new_apply, "unit_close": _unit_close_apply, "unit_activity": _unit_activity_apply,
         "indicator": _indicator_apply, "core_indicator": _core_indicator_apply, "group_standard": _group_standard_apply, "group_weights": _group_weights_apply,
         "licence": _licence_apply}


# ----------------------------------------------- naming people, done at once

def _may_name(actor: User, unit: Unit) -> None:
    if unit.level == "group":
        raise RuleError("The owner of the group is set outside the product.")
    access.require(actor, "access.group" if unit.level == "hospital" else "access.hospital", unit)


def set_owner(db: Session, actor: User, unit: Unit, raw) -> None:
    """The accountable owner signs the unit's judgement and owns its indicators."""
    _may_name(actor, unit)
    hospital = unit.level == "hospital"
    person = _person(db, raw, unit, "hospital_director" if hospital else "hod", "The accountable owner")
    if person.id == unit.owner_id:
        raise RuleError("That person is already the accountable owner.")
    mine = db.scalars(select(Kpi).where(Kpi.approver_id == unit.owner_id if hospital else Kpi.unit_id == unit.id)).all() if unit.owner_id or not hospital else []
    for k in mine:
        if hospital and hospital_of(k.unit) is not unit:
            continue
        _four(k.enterer, k.owner if hospital else person, k.reviewer, person if hospital else k.approver)
        if hospital:
            k.approver_id = person.id
        else:
            k.owner_id = person.id
    old, unit.owner_id = unit.owner_id, person.id
    db.flush()
    db.expire(unit, ["owner"])
    audit.record(db, unit.tenant_id, actor.id, "setup.owner_named", "unit", unit.id, unit.id, old=old, new=person.id, person=person.name)


def set_people(db: Session, actor: User, k: Kpi, enterer_id, reviewer_id) -> None:
    access.require(actor, "access.hospital", k.unit)
    enterer = _person(db, enterer_id, k.unit, "staff", "The person who enters the figure") if enterer_id else None
    reviewer = _person(db, reviewer_id, k.unit, "quality_head", "The reviewer")
    if enterer is None and not k.automatic:
        raise RuleError("Choose who enters this figure.")
    if enterer is not None and k.automatic:
        raise RuleError("This figure comes from a source system. Nobody enters it by hand.")
    _four(enterer, k.owner, reviewer, k.approver)
    old = {"enterer": k.enterer_id, "reviewer": k.reviewer_id}
    now = {"enterer": enterer.id if enterer else None, "reviewer": reviewer.id}
    if old == now:
        raise RuleError("Nothing was changed.")
    k.enterer_id, k.reviewer_id = now["enterer"], reviewer.id
    audit.record(db, k.tenant_id, actor.id, "setup.people_named", "kpi", k.id, k.unit_id, old=old, new=now)


def add_person(db: Session, actor: User, name: str, title: str, login: str, role: str, unit: Unit) -> tuple[User, str]:
    """A new account with one role and a first password that must be changed at the first sign in."""
    f = {"name": name, "title": title}
    login = login.strip().lower()
    if not 3 <= len(login) <= 120 or not all(ch.isalnum() or ch in "._@" for ch in login):
        raise RuleError("A sign in name has at least three letters, numbers, dots or underscores, and no spaces.")
    if db.scalar(select(User.id).where(User.login == login)):
        raise RuleError("This sign in name is taken.")
    u = User(tenant_id=actor.tenant_id, login=login, name=_text(f, "name", "The name", 3, 120), title=_text(f, "title", "The job title", 2, 120), must_change=True)
    db.add(u)
    db.flush()
    audit.record(db, actor.tenant_id, actor.id, "access.person_added", "user", u.id, unit.id, person=u.name, login=login)
    access.grant(db, actor, u, role, unit)  # refuses when the actor may not give this role here
    return u, first_password(u)


def first_password(u: User) -> str:
    u.must_change = True
    if auth.demo_mode():  # the demo has no passwords; people are chosen from a list
        return ""
    p = "-".join(secrets.token_hex(3) for _ in range(3))
    u.password_hash = auth.hash_password(p)
    return p


def reset_password(db: Session, actor: User, u: User) -> str:
    """Never silently: the person must choose a new one."""
    unit = _may_reset(db, actor, u)
    auth.end_sessions(db, u)
    audit.record(db, u.tenant_id, actor.id, "access.password_reset", "user", u.id, unit, person=u.name)
    return first_password(u)


def reset_second_step(db: Session, actor: User, u: User) -> None:
    """For a lost phone without spare codes. The person sets it up again before anything else opens."""
    unit = _may_reset(db, actor, u)
    if not u.second_step:
        raise RuleError("This person has no second step to clear.")
    auth.end_sessions(db, u)
    second.clear(u)
    audit.record(db, u.tenant_id, actor.id, "access.second_step_cleared", "user", u.id, unit, person=u.name)


def _may_reset(db: Session, actor: User, u: User) -> int:
    """Only someone who gives every one of that person's roles. Returns the place it is recorded under."""
    roles = access.active_roles(u)
    if u.tenant_id != actor.tenant_id or u.id == actor.id or not roles:
        raise Forbidden("You cannot reset this account.")
    for r in roles:
        unit = db.get(Unit, r.unit_id)
        assert unit is not None
        access.require(actor, "access.hospital" if r.role in access.INSIDE else "access.group", unit)
    return roles[0].unit_id


# --------------------------------------------------------- how far setup has come

def progress(db: Session, hospital: Unit, period: str) -> list[dict]:
    """The steps from an empty hospital to a first cycle, counted from what is really stored."""
    coming = clock.next_cycle()
    units = [u for u in access.descendants(hospital) if u.id != hospital.id and active(u, coming)]
    c = Cycle(db, hospital.tenant_id, coming)
    ids = {u.id for u in units}
    kpis = [k for k in c.kpis if k.unit_id in ids]
    named = [k for k in kpis if k.automatic or (k.enterer and k.enterer in holders(db, k.unit, "staff"))]
    owned = [u for u in units if u.owner and u.owner in holders(db, u, "hod")]
    lic = db.scalars(select(Licence.id).where(Licence.unit_id.in_([hospital.id, *ids]))).all()
    now = Cycle(db, hospital.tenant_id, period)
    due = [k for k in now.kpis if k.unit_id in ids]
    got = db.scalars(select(Evidence.kpi_id).where(Evidence.kpi_id.in_([k.id for k in due]), Evidence.period == period).distinct()).all()
    director = hospital.owner is not None and hospital.owner in holders(db, hospital, "hospital_director", exact=True)
    return [
        {"name": "Director appointed and named accountable", "done": int(director), "of": 1, "go": "/people"},
        {"name": "Quality head appointed", "done": min(1, len(holders(db, hospital, "quality_head", exact=True))), "of": 1, "go": "/people"},
        {"name": "Departments added", "done": len(units), "of": max(1, len(units)), "go": f"/admin/units?hospital={hospital.id}"},
        {"name": "Every department has an accountable head", "done": len(owned), "of": max(1, len(units)), "go": f"/admin/units?hospital={hospital.id}"},
        {"name": "Every indicator has someone or a system that supplies it", "done": len(named), "of": max(1, len(kpis)), "go": "/admin/indicators"},
        {"name": "Statutory licences recorded", "done": len(lic), "of": max(1, len(lic)), "go": "/admin/licences"},
        {"name": f"Figures received for {clock.label(period)}", "done": len(got), "of": max(1, len(due)), "go": "/evidence"},
    ]

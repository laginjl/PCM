"""The authority matrix of Article 23, in one table.

The interface asks this module what to show and the services ask it again before acting. Extra rules
that depend on the record (nobody approves their own proposal, only the owner signs) sit in the
service that owns the record.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..models import RoleAssignment, Unit, User
from .errors import Forbidden

ROLES = {
    "group_ceo": "Group chief executive",
    "group_quality": "Group quality lead",
    "council": "Group clinical and quality council",
    "standards_board": "Interim standards board",
    "hospital_director": "Hospital director",
    "quality_head": "Quality head",
    "hod": "Head of department",
    "staff": "Staff",
    "auditor": "Auditor, read only",
    "it_admin": "System administrator",
}
INSIDE = ("staff", "hod", "quality_head")  # given by the hospital director; all other roles by the group chief executive
LEADERS = {"group_ceo", "group_quality", "council", "standards_board", "hospital_director", "quality_head", "hod", "auditor"}

MATRIX: dict[str, tuple[str, set[str]]] = {
    "scores.view": ("See gates, grades and bands", LEADERS),
    "league.view": ("Compare hospitals in the League view",
                    {"group_ceo", "group_quality", "council", "standards_board", "auditor"}),
    "evidence.enter": ("Enter evidence for assigned indicators", {"staff"}),
    "evidence.verify": ("Verify evidence as the named reviewer", {"quality_head"}),
    "event.report": ("Report an incident", set(ROLES) - {"auditor", "it_admin"}),
    "event.contain": ("Record containment of a critical event", {"hod", "quality_head", "hospital_director"}),
    "event.review": ("Record the review of a critical event", {"quality_head", "hospital_director"}),
    "judgement.sign": ("Sign the judgement of a unit they own", {"hod", "hospital_director", "group_ceo"}),
    "judgement.decide": ("Decide a recorded disagreement one level up", {"hospital_director", "group_ceo"}),
    "local.propose": ("Propose local indicators, weights, targets, floors and not applicable status", {"hod", "quality_head"}),
    "local.decide": ("Approve or refuse local indicators, weights, targets, floors and not applicable status", {"hospital_director"}),
    "department_adjustment.propose": ("Propose a department's roll up adjustment", {"hospital_director"}),
    "department_adjustment.decide": ("Approve or refuse a department's adjustment", {"group_quality"}),
    "hospital_adjustment.propose": ("Propose a hospital's roll up adjustment", {"group_ceo"}),
    "hospital_adjustment.decide": ("Approve or refuse a hospital's adjustment", {"standards_board"}),
    "requirement.propose": ("Propose a Critical Requirement or a core indicator", {"group_quality"}),
    "requirement.decide": ("Ratify Critical Requirements and core indicators", {"council"}),
    "template.propose": ("Propose League weights and group standards", {"group_ceo", "group_quality"}),
    "template.decide": ("Approve League weights and group standards the other one proposed", {"group_ceo", "group_quality"}),
    "structure.propose": ("Propose a new, changed or closed department", {"hospital_director"}),
    "structure.decide": ("Approve or refuse a change to a hospital's departments", {"group_quality"}),
    "network.propose": ("Propose a new hospital", {"group_ceo"}),
    "network.decide": ("Approve or refuse a new hospital", {"group_quality"}),
    "licence.propose": ("Record a statutory licence or its renewal", {"quality_head"}),
    "licence.decide": ("Confirm a licence against its document", {"hospital_director"}),
    "care.manage": ("Move an improvement action through CARE", {"hod", "quality_head", "hospital_director"}),
    "item.set_aside": ("Set an attention item aside with a reason", {"hod", "hospital_director", "group_ceo"}),
    "access.hospital": ("Give and end access inside a hospital", {"hospital_director"}),
    "access.group": ("Give and end access at group level and to hospital directors", {"group_ceo"}),
    "system.view": ("See the state of the system, without results", {"it_admin", "auditor", "group_ceo", "hospital_director"}),
    "audit.view": ("Read the audit trail", {"auditor", "group_quality", "group_ceo", "hospital_director"}),
}


def active_roles(user: User) -> list[RoleAssignment]:
    t = clock.now()
    return [r for r in user.roles if r.starts <= t and (r.ends is None or r.ends > t)]


def lineage(unit: Unit) -> list[Unit]:
    """The unit and everything above it."""
    out: list[Unit] = []
    u: Unit | None = unit
    while u is not None:
        out.append(u)
        u = u.parent
    return out


def can(user: User, action: str, unit: Unit | None = None) -> bool:
    roles = MATRIX[action][1]
    if not user.active:
        return False
    if unit is None:
        return any(r.role in roles for r in active_roles(user))
    if unit.tenant_id != user.tenant_id:
        return False
    above = {u.id for u in lineage(unit)}
    return any(r.role in roles and r.unit_id in above for r in active_roles(user))


def require(user: User, action: str, unit: Unit | None = None) -> None:
    if not can(user, action, unit):
        raise Forbidden(f"Your role does not allow this here: {MATRIX[action][0].lower()}.")


def descendants(unit: Unit) -> list[Unit]:
    out = [unit]
    for c in unit.children:
        out += descendants(c)
    return out


def home_unit(user: User) -> Unit | None:
    """The highest unit any of the user's roles covers."""
    best = None
    for r in active_roles(user):
        u = _session(user).get(Unit, r.unit_id)
        if u and (best is None or len(lineage(u)) < len(lineage(best))):
            best = u
    return best


def visible_units(user: User, action: str = "scores.view") -> list[Unit]:
    units = _session(user).scalars(select(Unit).where(Unit.tenant_id == user.tenant_id).order_by(Unit.id)).all()
    return [u for u in units if can(user, action, u)]


def _session(user: User) -> Session:
    from sqlalchemy.orm import object_session
    s = object_session(user)
    assert s is not None
    return s


def sees_scores(user: User) -> bool:
    return can(user, "scores.view")


def grant(db: Session, actor: User, user: User, role: str, unit: Unit) -> RoleAssignment:
    """Article 23: the director grants inside the hospital, the chief executive across hospitals."""
    from . import audit
    from .errors import RuleError
    if user.tenant_id != actor.tenant_id or unit.tenant_id != actor.tenant_id:
        raise Forbidden("That person or unit is not in your organisation.")
    if user.id == actor.id:
        raise RuleError("Nobody can change their own access.")
    if role in INSIDE:
        if unit.level == "group":
            raise RuleError("This role is given inside one hospital.")
        require(actor, "access.hospital", unit)
    elif role in ("hospital_director", "group_quality", "council", "auditor"):
        if role == "hospital_director" and unit.level != "hospital":
            raise RuleError("A hospital director is appointed to a hospital.")
        require(actor, "access.group", unit)
    else:
        raise RuleError("This role is set up outside the product, with STRATX or the Standards Board.")
    if any(r.role == role and r.unit_id == unit.id for r in active_roles(user)):
        raise RuleError("That person already has this role here.")
    r = RoleAssignment(user_id=user.id, role=role, unit_id=unit.id, starts=clock.now(), granted_by_id=actor.id)
    db.add(r)
    audit.record(db, actor.tenant_id, actor.id, "access.granted", "user", user.id, unit.id, role=role, person=user.name)
    db.refresh(user, ["roles"])
    return r


def end_grant(db: Session, actor: User, assignment: RoleAssignment) -> None:
    from . import audit
    from .errors import RuleError
    unit = db.get(Unit, assignment.unit_id)
    assert unit is not None
    if assignment.user_id == actor.id:
        raise RuleError("Nobody can change their own access.")
    require(actor, "access.hospital" if assignment.role in INSIDE else "access.group", unit)
    if assignment.ends is not None:
        raise RuleError("This access has already ended.")
    assignment.ends = clock.now()
    audit.record(db, actor.tenant_id, actor.id, "access.ended", "user", assignment.user_id, unit.id, role=assignment.role)

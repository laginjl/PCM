"""The beginning of a real hospital group: the provisional rules, one chief executive, and nothing invented.

No indicator, floor or target is supplied. The group quality lead proposes them and the council ratifies
them inside the product. Critical Requirements start as candidates, because only the council can ratify one.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from .. import db as database
from ..domain.frame import (
    CLINICAL,
    CLINICAL_SUPPORT,
    CRITICAL_CARE,
    EXPERIENCE,
    FINANCE,
    NON_CLINICAL,
    OPERATIONS,
    SAFETY,
    WARD,
    Frame,
)
from ..models import (
    AttentionPolicy,
    CriticalRequirement,
    FrameVersion,
    RoleAssignment,
    Tenant,
    Unit,
    User,
    WeightSet,
)
from . import audit, intelligence, setup
from .errors import RuleError

# kind of department: (unit type, provisional weights C S O F E, pillars that cannot apply)
DEPARTMENTS: dict[str, tuple[str, tuple[float, ...], tuple[str, ...]]] = {
    "Emergency": (CRITICAL_CARE, (30, 35, 15, 10, 10), ()),
    "Intensive Care": (CRITICAL_CARE, (30, 35, 15, 10, 10), ()),
    "Operating Theatres": (CRITICAL_CARE, (25, 35, 20, 10, 10), ()),
    "Internal Medicine": (WARD, (30, 30, 20, 10, 10), ()),
    "Laboratory": (CLINICAL_SUPPORT, (25, 25, 30, 10, 10), ()),
    "Billing and Claims": (NON_CLINICAL, (0, 15, 35, 35, 15), (CLINICAL,)),
}
ABOVE: dict[str, tuple[float, ...]] = {"hospital_corporate": (30, 30, 15, 15, 10), "hospital_trust": (30, 30, 15, 10, 15), "hospital_government": (32, 32, 16, 8, 12),
                                       "group": (30, 30, 15, 12.5, 12.5)}
REQUIREMENTS = [("CR1", "containment", "Every critical event is contained within 24 hours."), ("CR2", "review", "Every critical event is reviewed within seven days."),
                ("CR3", "licence", "Every statutory licence is in date.")]
OUTSIDE = {"standards_board": "Standards Board", "it_admin": "System administrator"}  # appointed from the server, never by the group itself


def rules(db: Session, tenant_id: int, first: str, approver: User | None = None) -> None:
    """The provisional frame, attention policy and pillar weights of PCM Version 2."""
    f = Frame()
    db.add(FrameVersion(tenant_id=tenant_id, version=f.version, status="provisional", constants=f.to_dict(), fingerprint=f.fingerprint(), effective_cycle=first,
                        reason="First frame, from the provisional constants of PCM Version 2.", approved_by_id=approver.id if approver else None))
    db.add(AttentionPolicy(tenant_id=tenant_id, version="AP-1", status="provisional", rules=intelligence.DEFAULT_POLICY, effective_cycle=first))
    order = (CLINICAL, SAFETY, OPERATIONS, FINANCE, EXPERIENCE)
    kinds = [(n, "group" if n == "group" else "hospital", w, ()) for n, w in ABOVE.items()] + [(n, *v) for n, v in DEPARTMENTS.items()]
    for name, unit_type, w, na in kinds:
        db.add(WeightSet(tenant_id=tenant_id, template=name, unit_type=unit_type, weights={p: x / 100 for p, x in zip(order, w, strict=True)}, not_applicable=list(na),
                         effective_cycle=first))


def start(db: Session, group: str, login: str, name: str) -> str:
    """Returns the chief executive's first password, which must be changed at the first sign in."""
    if db.scalar(select(Tenant.id).where(Tenant.name == group)):
        raise RuleError("A group with this name exists already.")
    t = Tenant(name=group, synthetic=False)
    db.add(t)
    db.flush()
    database.scope(db, t.id)
    top = Unit(tenant_id=t.id, level="group", name=group, unit_type="group", template="group", activity=1, activity_basis="", effective_from=date.fromisoformat(clock.review_period() + "-01"))
    db.add(top)
    db.flush()
    rules(db, t.id, clock.review_period())
    for code, kind, text in REQUIREMENTS:
        db.add(CriticalRequirement(tenant_id=t.id, code=code, kind=kind, statement=text, status="candidate"))
    audit.record(db, t.id, None, "setup.group_started", "tenant", t.id, top.id, name=group)
    ceo, password = appoint(db, t.id, login, name, "Group chief executive", "group_ceo")
    top.owner_id = ceo.id
    return password


def appoint(db: Session, tenant_id: int, login: str, name: str, title: str, role: str) -> tuple[User, str]:
    if db.scalar(select(User.id).where(User.login == login)):
        raise RuleError("This sign in name is taken.")
    database.scope(db, tenant_id)
    top = db.scalars(select(Unit).where(Unit.tenant_id == tenant_id, Unit.level == "group")).one()
    u = User(tenant_id=tenant_id, login=login, name=name, title=title, must_change=True)
    db.add(u)
    db.flush()
    db.add(RoleAssignment(user_id=u.id, role=role, unit_id=top.id, starts=clock.now()))
    audit.record(db, tenant_id, None, "access.appointed_from_server", "user", u.id, top.id, person=name, role=role)
    return u, setup.first_password(u)

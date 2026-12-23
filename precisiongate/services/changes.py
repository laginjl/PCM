"""Change control (Articles 12, 19, 20, 23, 24 and 25).

A proposal never changes anything. An approval by the right person writes a new version that applies
from the next cycle, and the old version stays.
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..domain.frame import PILLARS, weight_errors
from ..models import (
    Adjustment,
    ChangeRequest,
    CriticalRequirement,
    Kpi,
    NotApplicable,
    Standard,
    Unit,
    User,
    WeightSet,
)
from . import access, audit, setup
from .compute import Cycle, frame_for
from .errors import Forbidden, RuleError

KINDS = {
    "weights": ("Pillar weights", "local"),
    "standard": ("Floor and target", "local"),
    "not_applicable": ("Not applicable status", "local"),
    "department_adjustment": ("Department adjustment", "department_adjustment"),
    "hospital_adjustment": ("Hospital adjustment", "hospital_adjustment"),
    "requirement": ("Critical Requirement", "requirement"),
    "indicator": ("New local indicator", "local"),
    "licence": ("Licence or renewal", "licence"),
    "unit_new": ("New department", "structure"),
    "unit_close": ("Close a department", "structure"),
    "unit_activity": ("Activity in the roll up", "structure"),
    "hospital_new": ("New hospital", "network"),
    "group_standard": ("Group floor and target", "template"),
    "group_weights": ("Group weights", "template"),
    "core_indicator": ("New core indicator", "requirement"),
}
AT_ONCE = {"licence"}  # a dated document is a fact, not a rule, so it counts from the day it is confirmed
ADJUSTMENT_REASONS = {"acuity": "Higher acuity", "complexity": "Case complexity", "teaching": "Teaching load"}


def _number(x, what: str) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise RuleError(f"{what} must be a number.") from None
    if v != v or v in (float("inf"), float("-inf")):
        raise RuleError(f"{what} must be a number.")
    return v


def _check(db: Session, kind: str, unit: Unit, kpi: Kpi | None, new: dict) -> tuple[dict, dict]:
    """(what is in force now, the cleaned proposal), or the reason it cannot stand."""
    cycle = clock.next_cycle()
    c = Cycle(db, unit.tenant_id, cycle)
    if kind in setup.CHECKS:
        return setup.CHECKS[kind](db, unit, new, c)
    if kind == "weights":
        w = {p: round(_number(new.get(p), "Each weight") / 100, 6) for p in PILLARS}
        ws = c.weight_set(unit, "management")
        errors = weight_errors(w, unit.unit_type, c.frame, frozenset(ws.not_applicable))
        if errors:
            raise RuleError(" ".join(errors))
        return dict(ws.weights), w
    if kind in ("standard", "not_applicable"):
        if kpi is None or kpi.unit_id != unit.id:
            raise RuleError("Choose an indicator of this unit.")
        if kind == "standard":
            s = c.standard(kpi, "management")
            f, t = _number(new.get("floor"), "The floor"), _number(new.get("target"), "The target")
            if f == t or (t > f) != kpi.indicator.spec.higher_is_better:
                raise RuleError("The target must be better than the floor.")
            return {"floor": s.floor, "target": s.target}, {"floor": f, "target": t}
        expires = str(new.get("expires", ""))
        if len(expires) != 7 or not cycle < expires <= clock.shift(cycle, 12):
            raise RuleError("Give an expiry within the next twelve months.")
        return {"status": "applicable"}, {"status": "not applicable", "expires": expires}
    if kind in ("department_adjustment", "hospital_adjustment"):
        level_ok = unit.level == "hospital" if kind == "hospital_adjustment" else unit.level not in ("hospital", "group")
        if not level_ok:
            raise RuleError("This adjustment is for another level.")
        f = _number(new.get("factor"), "The adjustment")
        if not c.frame.adjustment_minimum <= f <= c.frame.adjustment_maximum:
            raise RuleError("The adjustment must lie between 0.5 and 2.")
        if new.get("reason_code") not in ADJUSTMENT_REASONS:
            raise RuleError("Choose one of the listed reasons.")
        now = c.adjustments.get(unit.id)
        return {"factor": now.factor if now else 1.0}, {"factor": f, "reason_code": new["reason_code"]}
    req = db.get(CriticalRequirement, int(_number(new.get("requirement_id"), "The requirement")))
    if req is None or req.tenant_id != unit.tenant_id or req.status != "candidate":
        raise RuleError("Choose a candidate requirement.")
    if unit.level != "group":
        raise RuleError("Critical Requirements are set for the whole group.")
    return {"status": "candidate"}, {"status": "ratified", "requirement_id": req.id, "statement": req.statement}


def propose(db: Session, user: User, kind: str, unit: Unit, new: dict, reason: str, kpi: Kpi | None = None) -> ChangeRequest:
    if kind not in KINDS:
        raise RuleError("Unknown kind of change.")
    access.require(user, KINDS[kind][1] + ".propose", unit)
    if len(reason.strip()) < 15:
        raise RuleError("Give the reason and the evidence for it, in a sentence or more.")
    old, clean = _check(db, kind, unit, kpi, new)
    if json.dumps(old, sort_keys=True) == json.dumps(clean, sort_keys=True):
        raise RuleError("This is already in force.")
    dup = db.scalars(select(ChangeRequest).where(ChangeRequest.unit_id == unit.id, ChangeRequest.kind == kind,
                                                 ChangeRequest.status == "pending")).all()
    about = ("requirement_id", "name", "template", "indicator_id", "licence_id")
    if any(d.kpi_id == (kpi.id if kpi else None) and all(d.new.get(x) == clean.get(x) for x in about) for d in dup):
        raise RuleError("A proposal for this is already waiting for a decision.")
    r = ChangeRequest(tenant_id=unit.tenant_id, kind=kind, unit_id=unit.id, kpi_id=kpi.id if kpi else None, old=old, new=clean,
                      reason=reason.strip(), proposed_by_id=user.id, proposed_at=clock.now(), status="pending")
    db.add(r)
    db.flush()
    audit.record(db, unit.tenant_id, user.id, "change.proposed", "change", r.id, unit.id, kind=kind, old=old, new=clean, reason=r.reason)
    return r


def may_decide(user: User, r: ChangeRequest) -> bool:
    return bool(r.status == "pending" and r.proposed_by_id != user.id and access.can(user, KINDS[r.kind][1] + ".decide", r.unit)
                and not (r.kind == "not_applicable" and r.kpi and r.kpi.owner_id == user.id))


def decide(db: Session, user: User, r: ChangeRequest, approve: bool, note: str) -> None:
    access.require(user, KINDS[r.kind][1] + ".decide", r.unit)
    if r.status != "pending":
        raise RuleError("This proposal has already been decided.")
    if r.proposed_by_id == user.id:
        raise RuleError("Nobody can approve their own proposal.")
    if not may_decide(user, r):
        raise Forbidden("Not applicable status is approved by someone other than the indicator's owner.")
    if len(note.strip()) < 5:
        raise RuleError("Write a short note on the decision.")
    r.status, r.decided_by_id, r.decided_at = "approved" if approve else "refused", user.id, clock.now()
    r.decision_note = note.strip()
    if approve:
        cycle = r.effective_cycle = clock.review_period() if r.kind in AT_ONCE else clock.next_cycle()
        _apply(db, r, cycle, user)
    audit.record(db, r.tenant_id, user.id, f"change.{r.status}", "change", r.id, r.unit_id, kind=r.kind, note=r.decision_note,
                 effective=r.effective_cycle)


def _apply(db: Session, r: ChangeRequest, cycle: str, user: User) -> None:
    n = r.new
    if r.kind in setup.APPLY:
        setup.APPLY[r.kind](db, r, cycle)
    elif r.kind == "weights":
        # the rules may have moved since the proposal, so check again
        na = Cycle(db, r.tenant_id, cycle).weight_set(r.unit, "management").not_applicable
        errors = weight_errors(n, r.unit.unit_type, frame_for(db, r.tenant_id, cycle), frozenset(na))
        if errors:
            raise RuleError(" ".join(errors))
        v = len(db.scalars(select(WeightSet.id).where(WeightSet.unit_id == r.unit_id)).all())
        db.add(WeightSet(tenant_id=r.tenant_id, unit_id=r.unit_id, weights=n, not_applicable=na, version=v + 1,
                         effective_cycle=cycle, change_id=r.id))
    elif r.kind == "standard":
        assert r.kpi is not None
        v = len(db.scalars(select(Standard.id).where(Standard.unit_id == r.unit_id,
                                                     Standard.indicator_id == r.kpi.indicator_id)).all())
        db.add(Standard(tenant_id=r.tenant_id, indicator_id=r.kpi.indicator_id, unit_id=r.unit_id, floor=n["floor"],
                        target=n["target"], source=f"Hospital decision, change {r.id}", version=v + 1, effective_cycle=cycle,
                        change_id=r.id))
    elif r.kind == "not_applicable":
        assert r.kpi_id is not None
        db.add(NotApplicable(kpi_id=r.kpi_id, reason=r.reason, from_cycle=cycle, expires_cycle=n["expires"], change_id=r.id))
    elif r.kind in ("department_adjustment", "hospital_adjustment"):
        db.add(Adjustment(unit_id=r.unit_id, factor=n["factor"], reason_code=n["reason_code"], effective_cycle=cycle, change_id=r.id))
    else:
        q = db.get(CriticalRequirement, n["requirement_id"])
        assert q is not None
        q.status, q.ratified_by_id, q.effective_cycle = "ratified", user.id, cycle

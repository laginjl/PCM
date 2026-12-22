"""Signing and disagreement (Article 16)."""
from __future__ import annotations

from sqlalchemy.orm import Session

from .. import clock
from ..models import Judgement, User
from . import access, audit
from .errors import Forbidden, RuleError


def may_sign(user: User, j: Judgement) -> bool:
    return bool(j.current and not j.signed_by_id and j.unit.owner_id == user.id and access.can(user, "judgement.sign", j.unit))


def sign(db: Session, user: User, j: Judgement, explanation: str, disagrees: bool) -> None:
    access.require(user, "judgement.sign", j.unit)
    if j.unit.owner_id != user.id:
        raise Forbidden("Only the accountable owner signs this judgement.")
    if not j.current:
        raise RuleError("Newer evidence has replaced this judgement. Please sign the current one.")
    if j.signed_by_id:
        raise RuleError("This judgement is already signed.")
    if disagrees and len(explanation.strip()) < 10:
        raise RuleError("Say why you disagree. The result does not change, but the level above will decide.")
    j.signed_by_id, j.signed_at, j.explanation, j.disagrees = user.id, clock.now(), explanation.strip(), disagrees
    audit.record(db, j.tenant_id, user.id, "judgement.signed", "judgement", j.id, j.unit_id, period=j.period, revision=j.revision,
                 disagrees=disagrees, explanation=explanation.strip())


def may_decide(user: User, j: Judgement) -> bool:
    return bool(j.disagrees and not j.disagreement_decision and j.signed_by_id != user.id and j.unit.parent
                and j.unit.parent.owner_id == user.id and access.can(user, "judgement.decide", j.unit.parent))


def decide(db: Session, user: User, j: Judgement, decision: str) -> None:
    if not may_decide(user, j):
        raise Forbidden("The accountable owner one level above decides this.")
    if len(decision.strip()) < 10:
        raise RuleError("Write the decision and its reason.")
    j.disagreement_decision, j.disagreement_decided_by_id = decision.strip(), user.id
    audit.record(db, j.tenant_id, user.id, "judgement.disagreement_decided", "judgement", j.id, j.unit_id, decision=decision.strip())

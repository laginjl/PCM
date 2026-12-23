"""Critical events: report, contain, review (Articles 8 and 27)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from .. import clock
from ..models import CriticalEvent, Unit, User
from . import access, audit
from .errors import RuleError


def report(db: Session, user: User, unit: Unit, title: str, description: str, occurred_at: datetime, critical: bool,
           unnamed: bool = False) -> CriticalEvent:
    access.require(user, "event.report", unit)
    if len(title.strip()) < 5:
        raise RuleError("Give the event a short title.")
    if occurred_at > clock.now():
        raise RuleError("The event cannot be in the future.")
    e = CriticalEvent(tenant_id=unit.tenant_id, unit_id=unit.id, title=title.strip()[:200], description=description.strip(),
                      critical=critical, occurred_at=occurred_at, reported_at=clock.now(), reported_by_id=None if unnamed else user.id)
    db.add(e)
    db.flush()
    audit.record(db, unit.tenant_id, None if unnamed else user.id, "event.reported", "event", e.id, unit.id, title=e.title, critical=critical)
    return e


def contain(db: Session, user: User, e: CriticalEvent, note: str) -> None:
    access.require(user, "event.contain", e.unit)
    if e.contained_at:
        raise RuleError("Containment is already recorded.")
    if len(note.strip()) < 10:
        raise RuleError("Describe what was done to contain the event.")
    e.contained_at, e.contained_note, e.contained_by_id = clock.now(), note.strip(), user.id
    audit.record(db, e.tenant_id, user.id, "event.contained", "event", e.id, e.unit_id, note=note.strip())


def review(db: Session, user: User, e: CriticalEvent, note: str) -> None:
    access.require(user, "event.review", e.unit)
    if not e.contained_at:
        raise RuleError("Record containment first.")
    if e.reviewed_at:
        raise RuleError("The review is already recorded.")
    if e.contained_by_id == user.id:
        raise RuleError("The review must be done by someone other than the person who recorded containment.")
    if len(note.strip()) < 10:
        raise RuleError("Describe what the review found.")
    e.reviewed_at, e.review_note, e.reviewed_by_id = clock.now(), note.strip(), user.id
    audit.record(db, e.tenant_id, user.id, "event.reviewed", "event", e.id, e.unit_id, note=note.strip())

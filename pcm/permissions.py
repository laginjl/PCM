"""Who may do what: the single source of truth for permissions.

Every write route asks ``can()`` (through ``require()`` in the app), and the
templates call the same ``can()`` to decide which forms to show, so the UI and
the server cannot drift apart.

A permission has three parts, checked in order:

1. Role: the user's role must be listed for the action in ``ALLOWED``.
2. Scope: the target unit must be the user's own unit or sit below it.
3. Object rules: rules about the specific record (own KPI, not your own
   proposal, not your own entry, the action's owner). They apply only when the
   record is passed as ``obj``. Without it, ``can()`` answers "may this role do
   this here in general", which is what the templates need. Routes always pass
   the record.

The auditor is read-only: no write action lists it, and the action-owner rule
excludes it explicitly.

This module is pure (no database or web imports) so it can be unit-tested.
"""
from __future__ import annotations

from typing import Any

from .models import ROLES, Action, ChangeRequest, Entry, Kpi, Unit, User

ALLOWED: dict[str, frozenset[str]] = {
    # Enter or correct KPI values. Owners only for KPIs they own (object rule).
    "entry.write": frozenset({"owner", "reviewer", "hod"}),
    # Report an incident. Open to every role except the auditor (decided 12 Dec 2026).
    "incident.report": frozenset({"owner", "reviewer", "hod", "quality", "director", "ceo"}),
    # Record containment or review of a critical event. Not the group CEO (decided 12 Dec 2026).
    "incident.step": frozenset({"hod", "quality", "director"}),
    "flag.raise": frozenset({"director", "ceo", "quality"}),
    # Only the HOD of the flagged department itself, not one higher up (object rule on the unit).
    "flag.answer": frozenset({"hod"}),
    "action.create": frozenset({"hod", "quality", "director"}),
    # Plus the action's own owner, whatever their role (decided 12 Dec 2026).
    "action.advance": frozenset({"hod", "quality", "director"}),
    "change.propose": frozenset({"hod", "quality"}),
    # Never their own proposal (object rule).
    "change.decide": frozenset({"director", "ceo"}),
    # Never their own entry (object rule).
    "source_check": frozenset({"reviewer", "hod", "quality"}),
    "audit.view": frozenset({"director", "ceo", "quality", "auditor"}),
}

DENIED: dict[str, str] = {
    "entry.write": "You are not an owner of this KPI.",
    "incident.report": "Your role cannot report incidents.",
    "incident.step": "Only the HOD, quality head or director can record this step.",
    "flag.raise": "Flags are raised by the director, group CEO or quality head.",
    "flag.answer": "The department's HOD answers flags.",
    "action.create": "Corrective actions are created by the HOD, quality head or director.",
    "action.advance": "Only the action's owner, the HOD, quality head or director can advance it.",
    "change.propose": "Changes are proposed by the HOD or quality head.",
    "change.decide": "Only the director (or group CEO) approves configuration changes, and never their own.",
    "source_check": "Source checks are done by a reviewer, HOD or quality head, never on their own entry.",
    "audit.view": "Your role cannot see the audit log.",
}

assert set(ALLOWED) == set(DENIED)
assert all(roles <= set(ROLES) for roles in ALLOWED.values())
assert all("auditor" not in roles for action, roles in ALLOWED.items() if action != "audit.view")


def ancestors(unit: Unit) -> list[Unit]:
    """The unit itself, then its parent, up to the group."""
    out = []
    u: Unit | None = unit
    while u is not None:
        out.append(u)
        u = u.parent
    return out


def in_scope(user: User, unit: Unit) -> bool:
    """Whether ``unit`` is the user's own unit or sits below it."""
    return any(a.id == user.unit_id for a in ancestors(unit))


def can(user: User, action: str, unit: Unit, obj: Any = None) -> bool:
    if action not in ALLOWED:
        raise ValueError(f"Unknown action {action!r}")
    if not in_scope(user, unit):
        return False

    if action == "action.advance" and isinstance(obj, Action) and obj.owner_id == user.id:
        return user.role != "auditor"
    if user.role not in ALLOWED[action]:
        return False

    if action == "entry.write" and user.role == "owner" and isinstance(obj, Kpi):
        return obj.owner_id == user.id
    if action == "flag.answer":
        return user.unit_id == unit.id
    if action == "change.decide" and isinstance(obj, ChangeRequest):
        return obj.proposed_by_id != user.id
    if action == "source_check" and isinstance(obj, Entry):
        return obj.entered_by_id != user.id
    return True

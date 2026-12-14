"""Data model for PrecisionGate (pilot MVP).

Entries, audit events and configuration changes are append-only: a
correction creates a new Entry that supersedes the old one, and nothing
is deleted. No patient identifiers are stored; entries carry only the
hospital's own case reference.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


ROLES = {
    "owner": "Staff (KPI entry)",
    "manager": "Hospital manager",
    "leader": "Senior leadership",
    "reviewer": "Reviewer",
    "hod": "Head of department",
    "quality": "Quality head",
    "director": "Hospital director",
    "ceo": "Group CEO",
    "auditor": "Auditor (read-only)",
}


class Unit(Base):
    __tablename__ = "units"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    level: Mapped[str] = mapped_column(String(20))  # group | hospital | department
    template: Mapped[str | None] = mapped_column(String(30))  # department template
    profile: Mapped[str | None] = mapped_column(String(20))  # corporate | trust | government
    region: Mapped[str | None] = mapped_column(String(40))  # grouping for large chains (hospitals only)
    city: Mapped[str | None] = mapped_column(String(60))
    kind: Mapped[str | None] = mapped_column(String(20))  # hospital type: flagship | multi | secondary
    beds: Mapped[int | None] = mapped_column(Integer)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("units.id"))
    weights: Mapped[dict] = mapped_column(JSON, default=dict)  # pillar weights used for this unit's grade
    lambdas: Mapped[dict] = mapped_column(JSON, default=dict)  # this unit's weight per pillar inside its parent
    na_pillars: Mapped[list] = mapped_column(JSON, default=list)  # approved not-applicable pillars

    parent: Mapped["Unit | None"] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list["Unit"]] = relationship(back_populates="parent", order_by="Unit.id")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"))  # home unit: where the person works
    title: Mapped[str | None] = mapped_column(String(80))  # job title shown in access screens
    unit: Mapped[Unit] = relationship()


class AccessGrant(Base):
    """Extra access given to one person, on top of what their role gives by default.

    kind "view": see scores, graphs and incidents for the unit and everything under it.
    kind "kpi_weights": an HOD may change KPI weights in this department directly
    (otherwise each change is a request the hospital director approves).
    kind "restrict": blocks the person's dashboard access to the unit, whatever
    their role or other grants say.
    Grants are never deleted; revoking stamps revoked_at so the history stays auditable.
    """

    __tablename__ = "access_grants"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"))
    kind: Mapped[str] = mapped_column(String(20), default="view")  # view | kpi_weights | restrict
    granted_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = mapped_column(DateTime)
    note: Mapped[str | None] = mapped_column(Text)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    unit: Mapped[Unit] = relationship()
    granted_by: Mapped[User] = relationship(foreign_keys=[granted_by_id])

    @property
    def active(self) -> bool:
        return self.revoked_at is None


class Kpi(Base):
    __tablename__ = "kpis"
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"))
    code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    pillar: Mapped[str] = mapped_column(String(20))
    standard: Mapped[str] = mapped_column(String(80))
    definition: Mapped[str] = mapped_column(Text, default="")
    unit_label: Mapped[str] = mapped_column(String(20))
    target: Mapped[float] = mapped_column(Float)
    floor: Mapped[float] = mapped_column(Float)
    min_volume: Mapped[int] = mapped_column(Integer, default=1)
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    aggregation: Mapped[str] = mapped_column(String(10), default="mean")  # mean | median
    source: Mapped[str] = mapped_column(String(120), default="Manual entry")
    trust_tier: Mapped[int] = mapped_column(Integer, default=3)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    not_applicable: Mapped[bool] = mapped_column(Boolean, default=False)
    na_reason: Mapped[str | None] = mapped_column(Text)
    config_version: Mapped[int] = mapped_column(Integer, default=1)
    frequency: Mapped[str] = mapped_column(String(10), default="daily")  # daily | weekly | monthly reporting
    kpi_class: Mapped[str | None] = mapped_column(String(10))  # NABH | NABH-S | Core | Hosp (see catalogue.py)
    illustrative: Mapped[bool] = mapped_column(Boolean, default=True)  # targets not yet ratified by the hospital

    unit: Mapped[Unit] = relationship()
    owner: Mapped[User | None] = relationship(foreign_keys=[owner_id])
    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewer_id])
    approver: Mapped[User | None] = relationship(foreign_keys=[approver_id])

    @property
    def lower_is_better(self) -> bool:
        return self.target < self.floor


class Entry(Base):
    __tablename__ = "entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    kpi_id: Mapped[int] = mapped_column(ForeignKey("kpis.id"))
    period: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    entry_date: Mapped[date] = mapped_column(Date)
    case_ref: Mapped[str | None] = mapped_column(String(40))  # hospital's own reference, never a patient identifier
    value: Mapped[float] = mapped_column(Float)
    entered_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    entered_at: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(120), default="Manual entry")
    trust_tier: Mapped[int] = mapped_column(Integer, default=3)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    supersedes_id: Mapped[int | None] = mapped_column(ForeignKey("entries.id"))
    correction_reason: Mapped[str | None] = mapped_column(Text)

    kpi: Mapped[Kpi] = relationship()
    entered_by: Mapped[User] = relationship()
    supersedes: Mapped["Entry | None"] = relationship(remote_side=[id])


class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"))
    priority: Mapped[str] = mapped_column(String(2))  # P1..P4; P1 = critical event
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    reported_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reported_at: Mapped[datetime] = mapped_column(DateTime)
    occurred_at: Mapped[datetime] = mapped_column(DateTime)
    contained_at: Mapped[datetime | None] = mapped_column(DateTime)
    contained_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    linked_entry_ids: Mapped[list] = mapped_column(JSON, default=list)
    linked_kpi_ids: Mapped[list] = mapped_column(JSON, default=list)

    unit: Mapped[Unit] = relationship()
    reported_by: Mapped[User] = relationship(foreign_keys=[reported_by_id])

    @property
    def critical(self) -> bool:
        return self.priority == "P1"


class ChangeRequest(Base):
    __tablename__ = "change_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"))
    kind: Mapped[str] = mapped_column(String(30))  # kpi_target | kpi_floor | kpi_weight | kpi_na | pillar_weights | kpi_new
    kpi_id: Mapped[int | None] = mapped_column(ForeignKey("kpis.id"))
    old_value: Mapped[dict] = mapped_column(JSON)
    new_value: Mapped[dict] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text)
    proposed_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    proposed_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | approved | refused
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_note: Mapped[str | None] = mapped_column(Text)

    unit: Mapped[Unit] = relationship()
    kpi: Mapped[Kpi | None] = relationship()
    proposed_by: Mapped[User] = relationship(foreign_keys=[proposed_by_id])
    decided_by: Mapped[User | None] = relationship(foreign_keys=[decided_by_id])


class Flag(Base):
    __tablename__ = "flags"
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"))
    kpi_id: Mapped[int | None] = mapped_column(ForeignKey("kpis.id"))
    raised_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    raised_at: Mapped[datetime] = mapped_column(DateTime)
    question: Mapped[str] = mapped_column(Text)
    to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # who must answer (default: the HOD)
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"))
    seen_at: Mapped[datetime | None] = mapped_column(DateTime)  # when the pop-up was first shown
    answer: Mapped[str | None] = mapped_column(Text)
    answered_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime)

    unit: Mapped[Unit] = relationship()
    kpi: Mapped[Kpi | None] = relationship()
    raised_by: Mapped[User] = relationship(foreign_keys=[raised_by_id])
    to_user: Mapped[User | None] = relationship(foreign_keys=[to_user_id])
    answered_by: Mapped[User | None] = relationship(foreign_keys=[answered_by_id])


class Action(Base):
    """A CARE corrective action."""

    __tablename__ = "actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    unit_id: Mapped[int] = mapped_column(ForeignKey("units.id"))
    kpi_id: Mapped[int | None] = mapped_column(ForeignKey("kpis.id"))
    incident_id: Mapped[int | None] = mapped_column(ForeignKey("incidents.id"))
    title: Mapped[str] = mapped_column(String(200))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    due_date: Mapped[date] = mapped_column(Date)
    stage: Mapped[str] = mapped_column(String(12), default="calibrate")  # calibrate|analyse|refine|execute|closed
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)

    unit: Mapped[Unit] = relationship()
    owner: Mapped[User] = relationship()


class SourceCheck(Base):
    __tablename__ = "source_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("entries.id"))
    checked_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    checked_at: Mapped[datetime] = mapped_column(DateTime)
    matches: Mapped[bool] = mapped_column(Boolean)
    note: Mapped[str | None] = mapped_column(Text)

    entry: Mapped[Entry] = relationship()


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str | None] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(40))
    object_type: Mapped[str] = mapped_column(String(30))
    object_id: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)

    user: Mapped[User | None] = relationship()


class AiSuggestion(Base):
    """Every coordinator suggestion is stored with what it saw and what a person did with it."""

    __tablename__ = "ai_suggestions"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))  # the person it was shown to
    task: Mapped[str] = mapped_column(String(30))  # digest | explain_kpi | draft_question | review_change | triage
    provider: Mapped[str] = mapped_column(String(40))  # simulated | medgemma via OpenAI-compatible endpoint
    model: Mapped[str] = mapped_column(String(80))
    object_type: Mapped[str | None] = mapped_column(String(30))
    object_id: Mapped[int | None] = mapped_column(Integer)
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    outcome: Mapped[str | None] = mapped_column(String(12))  # used | edited | dismissed (set by a person)

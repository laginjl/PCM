"""Relational model of the PCM chain.

Each object of Article 9 is its own table with its own identity, so nothing is collapsed into "the
KPI record". Rows in the chain are never updated or deleted: a correction or a recalculation adds a
new row that points at the one it replaces.

Every tenant's rows carry `tenant_id`. The service layer reads through it on every query, and on
PostgreSQL row level security is the second barrier (migration 0005).
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(column_0_label)s", "uq": "uq_%(table_name)s_%(column_0_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s", "pk": "pk_%(table_name)s"})


def pk() -> Mapped[int]:
    return mapped_column(primary_key=True)


def ref(target: str, index: bool = True) -> Mapped[int]:
    return mapped_column(ForeignKey(target), index=index)


def opt_ref(target: str) -> Mapped[int | None]:
    return mapped_column(ForeignKey(target), nullable=True)


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[int] = pk()
    name: Mapped[str] = mapped_column(String(160))
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)  # demo data is labelled on every page


# ------------------------------------------------------- people and authority

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    login: Mapped[str] = mapped_column(String(120), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str | None] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)
    must_change: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # a first password, given by an administrator
    second_key: Mapped[str | None] = mapped_column(String(255))  # encrypted; set while it is being tried out
    second_step: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # a code from the phone is asked for
    second_last: Mapped[int | None] = mapped_column(Integer)  # the last code used, so that none works twice
    recovery: Mapped[list | None] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))  # comparable, so that DISTINCT works. Hashes of the spare codes that are left
    roles: Mapped[list[RoleAssignment]] = relationship(back_populates="user", foreign_keys="RoleAssignment.user_id")


class RoleAssignment(Base):
    __tablename__ = "role_assignments"
    id: Mapped[int] = pk()
    user_id: Mapped[int] = ref("users.id")
    role: Mapped[str] = mapped_column(String(30))
    unit_id: Mapped[int] = ref("units.id")  # the role covers this unit and everything beneath it
    starts: Mapped[datetime] = mapped_column(DateTime)
    ends: Mapped[datetime | None] = mapped_column(DateTime)
    granted_by_id: Mapped[int | None] = opt_ref("users.id")
    user: Mapped[User] = relationship(back_populates="roles", foreign_keys=[user_id])


class LoginSession(Base):
    __tablename__ = "login_sessions"
    id: Mapped[int] = pk()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = ref("users.id")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime)
    halfway: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # the password was right, the code is still to come


# ------------------------------------------------------------- organisation

class Unit(Base):
    """A place in the single tree of Article 6. The number of levels follows the organisation."""

    __tablename__ = "units"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    parent_id: Mapped[int | None] = opt_ref("units.id")
    level: Mapped[str] = mapped_column(String(20))  # group|hospital|division|department|sub_department|unit|process
    name: Mapped[str] = mapped_column(String(160))
    unit_type: Mapped[str] = mapped_column(String(30))  # critical_care|ward|clinical_support|non_clinical|hospital|group
    template: Mapped[str] = mapped_column(String(40))  # which League template applies
    owner_id: Mapped[int | None] = opt_ref("users.id")
    activity: Mapped[float] = mapped_column(Float, default=1.0)  # in the parent's common activity unit
    activity_basis: Mapped[str] = mapped_column(String(80), default="")
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    parent: Mapped[Unit | None] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list[Unit]] = relationship(back_populates="parent", order_by="Unit.id")
    owner: Mapped[User | None] = relationship(foreign_keys=[owner_id])


class UnitActivity(Base):
    """A later figure for `Unit.activity`. Each one applies from its cycle, so earlier roll ups stay as they were."""

    __tablename__ = "unit_activity"
    id: Mapped[int] = pk()
    unit_id: Mapped[int] = ref("units.id")
    activity: Mapped[float] = mapped_column(Float)
    effective_cycle: Mapped[str] = mapped_column(String(7))
    change_id: Mapped[int | None] = opt_ref("change_requests.id")


# ----------------------------------------------- frame, weights and approvals

class FrameVersion(Base):
    __tablename__ = "frames"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))
    constants: Mapped[dict] = mapped_column(JSON)
    fingerprint: Mapped[str] = mapped_column(String(64))
    effective_cycle: Mapped[str] = mapped_column(String(7))
    reason: Mapped[str] = mapped_column(Text)
    approved_by_id: Mapped[int | None] = opt_ref("users.id")


class WeightSet(Base):
    """Pillar weights: a League template, or a hospital's Management weights for one unit."""

    __tablename__ = "weight_sets"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    template: Mapped[str | None] = mapped_column(String(40))
    unit_type: Mapped[str | None] = mapped_column(String(30))  # for a template: the kind of unit it describes
    unit_id: Mapped[int | None] = opt_ref("units.id")
    weights: Mapped[dict] = mapped_column(JSON)
    not_applicable: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    effective_cycle: Mapped[str] = mapped_column(String(7))
    change_id: Mapped[int | None] = opt_ref("change_requests.id")


class Adjustment(Base):
    __tablename__ = "adjustments"
    id: Mapped[int] = pk()
    unit_id: Mapped[int] = ref("units.id")
    factor: Mapped[float] = mapped_column(Float)
    reason_code: Mapped[str] = mapped_column(String(40))
    effective_cycle: Mapped[str] = mapped_column(String(7))
    change_id: Mapped[int | None] = opt_ref("change_requests.id")


class ChangeRequest(Base):
    __tablename__ = "change_requests"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    kind: Mapped[str] = mapped_column(String(30))
    unit_id: Mapped[int] = ref("units.id")
    kpi_id: Mapped[int | None] = opt_ref("kpis.id")
    old: Mapped[dict] = mapped_column(JSON)
    new: Mapped[dict] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text)
    proposed_by_id: Mapped[int] = ref("users.id")
    proposed_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    decided_by_id: Mapped[int | None] = opt_ref("users.id")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_note: Mapped[str] = mapped_column(Text, default="")
    effective_cycle: Mapped[str | None] = mapped_column(String(7))
    unit: Mapped[Unit] = relationship()
    kpi: Mapped[Kpi | None] = relationship()
    proposed_by: Mapped[User] = relationship(foreign_keys=[proposed_by_id])
    decided_by: Mapped[User | None] = relationship(foreign_keys=[decided_by_id])


# ------------------------------------------------- the chain: describing what is

class Observation(Base):
    __tablename__ = "observations"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    unit_id: Mapped[int] = ref("units.id")
    period: Mapped[str] = mapped_column(String(7))
    observed_at: Mapped[datetime] = mapped_column(DateTime)
    what: Mapped[str] = mapped_column(Text)
    case_ref: Mapped[str | None] = mapped_column(String(40))  # hospital case reference only (Article 32)


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    observation_id: Mapped[int] = ref("observations.id")
    kpi_id: Mapped[int] = ref("kpis.id")
    period: Mapped[str] = mapped_column(String(7), index=True)
    content: Mapped[dict] = mapped_column(JSON)
    source_system: Mapped[str] = mapped_column(String(120))
    source_reference: Mapped[str] = mapped_column(String(160), default="")
    recorded_by_id: Mapped[int | None] = opt_ref("users.id")  # empty only for a system of record
    recorded_at: Mapped[datetime] = mapped_column(DateTime)
    content_hash: Mapped[str] = mapped_column(String(64))
    supersedes_id: Mapped[int | None] = opt_ref("evidence.id")
    correction_reason: Mapped[str | None] = mapped_column(Text)
    seconds: Mapped[int | None] = mapped_column(Integer)  # from opening the form to sending it (Article 5), never shown by person
    import_id: Mapped[int | None] = opt_ref("imports.id")
    recorded_by: Mapped[User | None] = relationship(foreign_keys=[recorded_by_id])
    observation: Mapped[Observation] = relationship()
    kpi: Mapped[Kpi] = relationship()
    validations: Mapped[list[Validation]] = relationship(back_populates="evidence", order_by="Validation.id")


class Import(Base):
    """A file of figures brought in by one person. The rows are kept as they were read, with what was wrong with each."""

    __tablename__ = "imports"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    user_id: Mapped[int] = ref("users.id")
    period: Mapped[str] = mapped_column(String(7))
    file_name: Mapped[str] = mapped_column(String(160))
    file_hash: Mapped[str] = mapped_column(String(64))
    read_at: Mapped[datetime] = mapped_column(DateTime)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)
    rows: Mapped[list] = mapped_column(JSON)
    user: Mapped[User] = relationship()


class Validation(Base):
    __tablename__ = "validations"
    id: Mapped[int] = pk()
    evidence_id: Mapped[int] = ref("evidence.id")
    complete: Mapped[bool] = mapped_column(Boolean)
    plausible: Mapped[bool] = mapped_column(Boolean)
    source_checked: Mapped[bool] = mapped_column(Boolean)
    accepted: Mapped[bool] = mapped_column(Boolean)
    trust_tier: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")
    validated_by_id: Mapped[int | None] = opt_ref("users.id")  # empty for the automatic entry checks
    validated_at: Mapped[datetime] = mapped_column(DateTime)
    evidence: Mapped[Evidence] = relationship(back_populates="validations")
    validated_by: Mapped[User | None] = relationship()


class DataElement(Base):
    __tablename__ = "data_elements"
    id: Mapped[int] = pk()
    evidence_id: Mapped[int] = ref("evidence.id")
    variable: Mapped[str] = mapped_column(String(40))
    position: Mapped[int] = mapped_column(Integer, default=0)
    value: Mapped[float] = mapped_column(Float)


class MetricSpec(Base):
    """The written rule of Article 11. A new version is a new row."""

    __tablename__ = "metric_specs"
    __table_args__ = (UniqueConstraint("tenant_id", "code", "version"),)
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    code: Mapped[str] = mapped_column(String(20))
    version: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(200))
    definition: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20))
    numerator: Mapped[str] = mapped_column(Text, default="")
    denominator: Mapped[str] = mapped_column(Text, default="")
    multiplier: Mapped[float] = mapped_column(Float, default=1.0)
    unit_label: Mapped[str] = mapped_column(String(40))
    higher_is_better: Mapped[bool] = mapped_column(Boolean)
    source_system: Mapped[str] = mapped_column(String(120))
    frequency: Mapped[str] = mapped_column(String(20), default="monthly")
    minimum_volume: Mapped[float] = mapped_column(Float, default=1)
    risk_adjustment: Mapped[str] = mapped_column(Text, default="None stated")
    spc_method: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(20), default="approved")  # only approved specifications are scored
    effective_cycle: Mapped[str] = mapped_column(String(7))


class Indicator(Base):
    """A construct chosen as a sign of performance in one pillar (Chapter 8)."""

    __tablename__ = "indicators"
    id: Mapped[int] = pk()
    spec_id: Mapped[int] = ref("metric_specs.id")
    pillar: Mapped[str] = mapped_column(String(20))
    template: Mapped[str] = mapped_column(String(40))  # the kind of department it belongs to
    relevance: Mapped[str] = mapped_column(Text)
    core: Mapped[bool] = mapped_column(Boolean, default=True)
    held_out: Mapped[bool] = mapped_column(Boolean, default=False)  # monitored, never scored (Article 14)
    spec: Mapped[MetricSpec] = relationship()


class Kpi(Base):
    """An indicator raised for attention in exactly one owning unit (Article 6)."""

    __tablename__ = "kpis"
    __table_args__ = (UniqueConstraint("indicator_id", "unit_id"),)
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    indicator_id: Mapped[int] = ref("indicators.id")
    unit_id: Mapped[int] = ref("units.id")
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    due_day: Mapped[int] = mapped_column(Integer, default=10)  # day of the next month
    automatic: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # fed by a system of record, not by a person
    enterer_id: Mapped[int | None] = opt_ref("users.id")
    owner_id: Mapped[int] = ref("users.id")
    reviewer_id: Mapped[int] = ref("users.id")
    approver_id: Mapped[int] = ref("users.id")
    indicator: Mapped[Indicator] = relationship()
    unit: Mapped[Unit] = relationship()
    enterer: Mapped[User | None] = relationship(foreign_keys=[enterer_id])
    owner: Mapped[User] = relationship(foreign_keys=[owner_id])
    reviewer: Mapped[User] = relationship(foreign_keys=[reviewer_id])
    approver: Mapped[User] = relationship(foreign_keys=[approver_id])


class NotApplicable(Base):
    __tablename__ = "not_applicable"
    id: Mapped[int] = pk()
    kpi_id: Mapped[int] = ref("kpis.id")
    reason: Mapped[str] = mapped_column(Text)
    from_cycle: Mapped[str] = mapped_column(String(7))
    expires_cycle: Mapped[str] = mapped_column(String(7))  # the first cycle in which it no longer holds
    change_id: Mapped[int] = ref("change_requests.id")


class Construct(Base):
    __tablename__ = "constructs"
    id: Mapped[int] = pk()
    spec_id: Mapped[int] = ref("metric_specs.id")
    kpi_id: Mapped[int] = ref("kpis.id")
    evidence_id: Mapped[int] = ref("evidence.id")
    period: Mapped[str] = mapped_column(String(7))
    value: Mapped[float] = mapped_column(Float)
    n: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    interval_method: Mapped[str] = mapped_column(String(40))
    evidence: Mapped[Evidence] = relationship()


# ------------------------------------------------------- the chain: judging it

class Standard(Base):
    __tablename__ = "standards"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    indicator_id: Mapped[int] = ref("indicators.id")
    unit_id: Mapped[int | None] = opt_ref("units.id")  # empty: the group standard used in the League view
    floor: Mapped[float] = mapped_column(Float)
    target: Mapped[float] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    effective_cycle: Mapped[str] = mapped_column(String(7))
    review_by: Mapped[date | None] = mapped_column(Date)
    change_id: Mapped[int | None] = opt_ref("change_requests.id")


class Evaluation(Base):
    __tablename__ = "evaluations"
    id: Mapped[int] = pk()
    kpi_id: Mapped[int] = ref("kpis.id")
    period: Mapped[str] = mapped_column(String(7))
    view: Mapped[str] = mapped_column(String(12))  # league | management
    standard_id: Mapped[int] = ref("standards.id")
    construct_id: Mapped[int | None] = opt_ref("constructs.id")
    applicability: Mapped[str] = mapped_column(String(20))
    trust_tier: Mapped[int | None] = mapped_column(Integer)
    attainment: Mapped[float | None] = mapped_column(Float)
    low: Mapped[float | None] = mapped_column(Float)
    high: Mapped[float | None] = mapped_column(Float)
    too_few: Mapped[bool] = mapped_column(Boolean, default=False)
    standard: Mapped[Standard] = relationship()
    construct: Mapped[Construct | None] = relationship()
    performance: Mapped[PerformanceState | None] = relationship(back_populates="evaluation")


class PerformanceState(Base):
    """The categorical verdict: the first object in the chain that judges (Chapter 9.6)."""

    __tablename__ = "performance_states"
    id: Mapped[int] = pk()
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("evaluations.id"), unique=True)
    state: Mapped[str] = mapped_column(String(20))
    evaluation: Mapped[Evaluation] = relationship(back_populates="performance")


class Judgement(Base):
    """The governance judgement of a unit in a cycle, signed by its accountable owner (Article 16).

    New evidence never edits a judgement. It creates the next revision, which needs its own signature.
    """

    __tablename__ = "judgements"
    __table_args__ = (UniqueConstraint("unit_id", "period", "revision"),)
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    unit_id: Mapped[int] = ref("units.id")
    period: Mapped[str] = mapped_column(String(7), index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    current: Mapped[bool] = mapped_column(Boolean, default=True)
    frame_id: Mapped[int] = ref("frames.id")
    computed_at: Mapped[datetime] = mapped_column(DateTime)
    inputs_hash: Mapped[str] = mapped_column(String(64))
    gate: Mapped[str] = mapped_column(String(10))
    breaches: Mapped[int] = mapped_column(Integer)
    open_events: Mapped[int] = mapped_column(Integer)
    signed_by_id: Mapped[int | None] = opt_ref("users.id")
    signed_at: Mapped[datetime | None] = mapped_column(DateTime)
    explanation: Mapped[str] = mapped_column(Text, default="")
    disagrees: Mapped[bool] = mapped_column(Boolean, default=False)
    disagreement_decision: Mapped[str] = mapped_column(Text, default="")
    disagreement_decided_by_id: Mapped[int | None] = opt_ref("users.id")
    unit: Mapped[Unit] = relationship()
    frame: Mapped[FrameVersion] = relationship()
    signed_by: Mapped[User | None] = relationship(foreign_keys=[signed_by_id])
    decided_by: Mapped[User | None] = relationship(foreign_keys=[disagreement_decided_by_id])
    scores: Mapped[list[Score]] = relationship(back_populates="judgement")


class Score(Base):
    """The numerical picture of a judgement in one view. It never replaces the judgement."""

    __tablename__ = "scores"
    __table_args__ = (UniqueConstraint("judgement_id", "view"),)
    id: Mapped[int] = pk()
    judgement_id: Mapped[int] = ref("judgements.id")
    view: Mapped[str] = mapped_column(String(12))
    grade: Mapped[float | None] = mapped_column(Float)
    uncapped: Mapped[float | None] = mapped_column(Float)
    capped_by: Mapped[list] = mapped_column(JSON, default=list)
    band_low: Mapped[float] = mapped_column(Float)
    band_high: Mapped[float] = mapped_column(Float)
    pillars: Mapped[dict] = mapped_column(JSON)
    pillars_low: Mapped[dict] = mapped_column(JSON)
    pillars_high: Mapped[dict] = mapped_column(JSON)
    not_applicable: Mapped[list] = mapped_column(JSON, default=list)
    weights: Mapped[dict] = mapped_column(JSON)
    due: Mapped[int] = mapped_column(Integer)
    received: Mapped[int] = mapped_column(Integer)
    capped_below: Mapped[int] = mapped_column(Integer, default=0)
    unadjusted_grade: Mapped[float | None] = mapped_column(Float)  # all adjustments set to 1 (Article 20)
    inputs: Mapped[dict] = mapped_column(JSON)  # exactly what the engine was given, for reconstruction
    judgement: Mapped[Judgement] = relationship(back_populates="scores")


# --------------------------------------------------------------------- the gate

class CriticalRequirement(Base):
    __tablename__ = "critical_requirements"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    code: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(20))  # containment | review | licence | indicator_limit
    statement: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12))  # candidate | ratified | retired
    ratified_by_id: Mapped[int | None] = opt_ref("users.id")
    effective_cycle: Mapped[str | None] = mapped_column(String(7))
    spec_code: Mapped[str | None] = mapped_column(String(20))  # indicator_limit only
    hard_limit: Mapped[float | None] = mapped_column(Float)


class CriticalEvent(Base):
    __tablename__ = "critical_events"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    unit_id: Mapped[int] = ref("units.id")
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    critical: Mapped[bool] = mapped_column(Boolean, default=True)  # false: reported, recorded, never part of the gate
    occurred_at: Mapped[datetime] = mapped_column(DateTime)
    reported_at: Mapped[datetime] = mapped_column(DateTime)
    reported_by_id: Mapped[int | None] = opt_ref("users.id")  # empty when the reporter asks to stay unnamed
    contained_at: Mapped[datetime | None] = mapped_column(DateTime)
    contained_note: Mapped[str] = mapped_column(Text, default="")
    contained_by_id: Mapped[int | None] = opt_ref("users.id")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    review_note: Mapped[str] = mapped_column(Text, default="")
    reviewed_by_id: Mapped[int | None] = opt_ref("users.id")
    unit: Mapped[Unit] = relationship()


class Licence(Base):
    __tablename__ = "licences"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    unit_id: Mapped[int] = ref("units.id")
    name: Mapped[str] = mapped_column(String(160))
    authority: Mapped[str] = mapped_column(String(160))
    valid_to: Mapped[date] = mapped_column(Date)
    reference: Mapped[str] = mapped_column(String(200), default="", server_default="")
    replaces_id: Mapped[int | None] = opt_ref("licences.id")  # a renewal is a new row; the old one keeps its dates
    recorded_at: Mapped[datetime | None] = mapped_column(DateTime)
    change_id: Mapped[int | None] = opt_ref("change_requests.id")
    unit: Mapped[Unit] = relationship()


# ------------------------------------------------ intelligence, CARE and audit

class AttentionPolicy(Base):
    __tablename__ = "attention_policies"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    rules: Mapped[dict] = mapped_column(JSON)
    effective_cycle: Mapped[str] = mapped_column(String(7))


class GiItem(Base):
    """An item of governance intelligence (Article 28). It directs attention and decides nothing."""

    __tablename__ = "gi_items"
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    key: Mapped[str] = mapped_column(String(80))
    period: Mapped[str] = mapped_column(String(7), index=True)
    unit_id: Mapped[int] = ref("units.id")
    kpi_id: Mapped[int | None] = opt_ref("kpis.id")
    event_id: Mapped[int | None] = opt_ref("critical_events.id")
    basis: Mapped[str] = mapped_column(String(10))  # gate | level | change | record | escalation
    pillar: Mapped[str | None] = mapped_column(String(20))
    headline: Mapped[str] = mapped_column(String(240))
    detail: Mapped[dict] = mapped_column(JSON)  # what changed, signal, reliability, why this priority
    decision_required: Mapped[str] = mapped_column(Text)
    priority: Mapped[int] = mapped_column(Integer)  # smaller is first; 0 is reserved for breaches
    owner_id: Mapped[int | None] = opt_ref("users.id")
    deadline: Mapped[date] = mapped_column(Date)
    policy_id: Mapped[int] = ref("attention_policies.id")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | in_care | resolved | set_aside
    status_note: Mapped[str] = mapped_column(Text, default="")
    unit: Mapped[Unit] = relationship()
    kpi: Mapped[Kpi | None] = relationship()
    owner: Mapped[User | None] = relationship()
    policy: Mapped[AttentionPolicy] = relationship()
    action: Mapped[CareAction | None] = relationship(back_populates="item")


class CareAction(Base):
    __tablename__ = "care_actions"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    item_id: Mapped[int] = mapped_column(ForeignKey("gi_items.id"), unique=True)
    unit_id: Mapped[int] = ref("units.id")
    kpi_id: Mapped[int] = ref("kpis.id")
    stage: Mapped[str] = mapped_column(String(12), default="calibrate")  # calibrate|analyze|refine|execute|measure|closed
    action: Mapped[str] = mapped_column(Text, default="")
    expected_effect: Mapped[str] = mapped_column(Text, default="")
    owner_id: Mapped[int | None] = opt_ref("users.id")
    deadline: Mapped[date | None] = mapped_column(Date)
    executed_period: Mapped[str | None] = mapped_column(String(7))
    loops: Mapped[int] = mapped_column(Integer, default=0)  # times it went back to Analyze
    escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    item: Mapped[GiItem] = relationship(back_populates="action")
    unit: Mapped[Unit] = relationship()
    kpi: Mapped[Kpi] = relationship()
    owner: Mapped[User | None] = relationship()
    history: Mapped[list[CareStep]] = relationship(back_populates="care", order_by="CareStep.id")


class CareStep(Base):
    __tablename__ = "care_steps"
    id: Mapped[int] = pk()
    care_id: Mapped[int] = ref("care_actions.id")
    at: Mapped[datetime] = mapped_column(DateTime)
    by_id: Mapped[int | None] = opt_ref("users.id")  # empty when the measurement rule itself moved the action
    stage: Mapped[str] = mapped_column(String(12))
    note: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    care: Mapped[CareAction] = relationship(back_populates="history")
    by: Mapped[User | None] = relationship()


class AuditEvent(Base):
    """A hash chain: each row seals the one before it, so an edit or a deletion shows."""

    __tablename__ = "audit_events"
    id: Mapped[int] = pk()
    tenant_id: Mapped[int] = ref("tenants.id")
    at: Mapped[datetime] = mapped_column(DateTime)
    user_id: Mapped[int | None] = opt_ref("users.id")
    action: Mapped[str] = mapped_column(String(60))
    subject: Mapped[str] = mapped_column(String(60))
    subject_id: Mapped[int | None] = mapped_column(Integer)
    unit_id: Mapped[int | None] = opt_ref("units.id")
    detail: Mapped[dict] = mapped_column(JSON)
    previous: Mapped[str] = mapped_column(String(64))
    seal: Mapped[str] = mapped_column(String(64))
    user: Mapped[User | None] = relationship()

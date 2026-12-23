"""Observation, evidence, validation, data and measured construct (Articles 9 to 12)."""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..domain import measure as m
from ..models import (
    Construct,
    DataElement,
    Evidence,
    Import,
    Kpi,
    MetricSpec,
    Observation,
    User,
    Validation,
)
from . import access, audit, setup
from .compute import frame_for
from .errors import Forbidden, RuleError


def content_hash(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def clean(spec: MetricSpec, raw: dict) -> dict:
    """The automatic half of validation: complete and plausible, or refused with the reason."""
    def number(name: str, what: str) -> float:
        try:
            x = float(str(raw.get(name, "")).strip())
        except ValueError:
            raise RuleError(f"{what} must be a number.") from None
        if not math.isfinite(x):
            raise RuleError(f"{what} must be a number.")
        return x

    if spec.kind in (m.PROPORTION, m.COUNT_RATE):
        num, den = number("numerator", "The first figure"), number("denominator", "The second figure")
        if num < 0 or den <= 0:
            raise RuleError("The first figure cannot be negative and the second must be above zero.")
        if num != int(num) or (spec.kind == m.PROPORTION and den != int(den)):
            raise RuleError("Counts must be whole numbers.")
        if spec.kind == m.PROPORTION and num > den:
            raise RuleError("The first figure cannot be larger than the second.")
        return {"numerator": num, "denominator": den}
    if spec.kind == m.TIME_MEDIAN:
        parts = str(raw.get("values", "")).replace(",", " ").split() if not isinstance(raw.get("values"), list) else raw["values"]
        try:
            values = [float(v) for v in parts]
        except ValueError:
            raise RuleError("Times must be numbers separated by spaces or commas.") from None
        if not values or any(not math.isfinite(v) or v < 0 for v in values):
            raise RuleError("Enter at least one time. Times cannot be negative.")
        if len(values) > 5000:
            raise RuleError("That is more than 5,000 values. Please import them instead.")
        return {"values": values}
    return {"value": number("value", "The figure")}


def _store(db: Session, kpi: Kpi, period: str, content: dict, *, source: str, reference: str, by: User | None, at: datetime,
           tier: int, note: str, supersedes: Evidence | None = None, why: str | None = None,
           batch: Import | None = None, seconds: int | None = None) -> Evidence:
    spec = kpi.indicator.spec
    obs = Observation(tenant_id=kpi.tenant_id, unit_id=kpi.unit_id, period=period, observed_at=clock.period_end(period),
                      what=f"{spec.name}, {clock.label(period)}")
    db.add(obs)
    db.flush()
    e = Evidence(tenant_id=kpi.tenant_id, observation_id=obs.id, kpi_id=kpi.id, period=period, content=content,
                 source_system=source, source_reference=reference, recorded_by_id=by.id if by else None, recorded_at=at,
                 content_hash=content_hash(content), supersedes_id=supersedes.id if supersedes else None, correction_reason=why,
                 import_id=batch.id if batch else None, seconds=seconds)
    db.add(e)
    db.flush()
    e.validations.append(Validation(complete=True, plausible=True, source_checked=tier == 1, accepted=True, trust_tier=tier,
                                    note=note, validated_at=at))
    for name, v in content.items():
        for i, x in enumerate(v if isinstance(v, list) else [v]):
            db.add(DataElement(evidence_id=e.id, variable=name, position=i, value=x))
    c = m.measure(spec.kind, content, spec.multiplier, frame_for(db, kpi.tenant_id, period))
    db.add(Construct(spec_id=spec.id, kpi_id=kpi.id, evidence_id=e.id, period=period, value=c.value, n=c.n, low=c.low,
                     high=c.high, interval_method=c.interval_method))
    db.flush()
    return e


def newest(db: Session, kpi: Kpi, period: str) -> Evidence | None:
    return db.scalar(select(Evidence).where(Evidence.kpi_id == kpi.id, Evidence.period == period).order_by(Evidence.id.desc()).limit(1))


def submit(db: Session, user: User, kpi: Kpi, period: str, raw: dict, reference: str, correction: str = "", *,
           batch: Import | None = None, seconds: int | None = None) -> Evidence:
    """Entry by a named person. It starts at tier 3, unverified, until the reviewer checks it."""
    access.require(user, "evidence.enter", kpi.unit)
    if kpi.enterer_id != user.id:
        raise Forbidden("This indicator is assigned to another person.")
    if period > clock.review_period():
        raise RuleError("That period has not finished yet.")
    if period < clock.shift(clock.review_period(), -1):
        raise RuleError("That period is closed. Ask the quality head to open a correction.")
    if kpi.indicator.spec.effective_cycle > period or not setup.active(kpi.unit, period):
        raise RuleError("This indicator was not in force in that month.")
    if not reference.strip():
        raise RuleError("Say where the figure can be found, for example the register or report name.")
    old = newest(db, kpi, period)
    if old and len(correction.strip()) < 5:
        raise RuleError("A figure is already recorded. Give the reason for the correction.")
    e = _store(db, kpi, period, clean(kpi.indicator.spec, raw), source=f"File, {batch.file_name}"[:120] if batch else "Manual entry", reference=reference.strip()[:160], by=user,
               at=clock.now(), tier=3, note="Entry checks passed. Not yet verified against the source.",
               supersedes=old, why=correction.strip() or None if old else None, batch=batch, seconds=seconds)
    audit.record(db, kpi.tenant_id, user.id, "evidence.corrected" if old else "evidence.recorded", "evidence", e.id, kpi.unit_id,
                 kpi=kpi.id, period=period, content=e.content, replaces=old.id if old else None)
    return e


def ingest(db: Session, kpi: Kpi, period: str, content: dict, source: str, reference: str, at: datetime | None = None) -> Evidence | None:
    """From a system of record (tier 1). Sending the same content twice changes nothing."""
    content = clean(kpi.indicator.spec, content)
    old = newest(db, kpi, period)
    if old and old.content_hash == content_hash(content):
        return None
    if old and old.recorded_by_id is not None:
        raise RuleError("A person has recorded this figure. An import never replaces it silently.")
    e = _store(db, kpi, period, content, source=source, reference=reference, by=None, at=at or clock.now(), tier=1,
               note="Taken directly from the system of record.", supersedes=old, why="Source system sent a new figure" if old else None)
    audit.record(db, kpi.tenant_id, None, "evidence.imported", "evidence", e.id, kpi.unit_id, kpi=kpi.id, period=period, source=source)
    return e


def verify(db: Session, user: User, e: Evidence, accepted: bool, note: str) -> Validation:
    """The named reviewer checks the figure against its source: tier 2 when it stands."""
    access.require(user, "evidence.verify", e.kpi.unit)
    if e.recorded_by_id == user.id:
        raise RuleError("Nobody can verify their own entry.")
    if e.kpi.reviewer_id != user.id:
        raise Forbidden("Another person is the reviewer of this indicator.")
    if e.recorded_by_id is None:
        raise RuleError("This came from a system of record and needs no manual check.")
    if newest(db, e.kpi, e.period).id != e.id:  # type: ignore[union-attr]
        raise RuleError("A newer figure has replaced this one.")
    if e.validations[-1].validated_by_id is not None:
        raise RuleError("This figure has already been checked.")
    if not accepted and len(note.strip()) < 5:
        raise RuleError("Say why the figure is being sent back.")
    v = Validation(complete=True, plausible=True, source_checked=True, accepted=accepted, trust_tier=2 if accepted else 3,
                   note=note.strip(), validated_by_id=user.id, validated_at=clock.now())
    e.validations.append(v)
    audit.record(db, e.tenant_id, user.id, "evidence.verified" if accepted else "evidence.returned", "evidence", e.id,
                 e.kpi.unit_id, note=note.strip())
    return v


def waiting(db: Session, user: User) -> list[Evidence]:
    """Unverified entries for which this person is the reviewer."""
    rows = db.scalars(select(Evidence).join(Kpi).where(Kpi.reviewer_id == user.id, Evidence.recorded_by_id.is_not(None))
                      .order_by(Evidence.id)).all()
    replaced = {e.supersedes_id for e in rows}
    return [e for e in rows if e.id not in replaced and e.validations[-1].validated_by_id is None]

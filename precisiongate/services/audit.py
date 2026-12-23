"""Tamper evident history (Articles 25 and 26).

Each event is sealed with a keyed hash over its content and the previous seal. Changing, removing or
reordering a row breaks every later seal. The key lives outside the database, so a database
administrator alone cannot reseal the chain. Losing the newest rows is only detectable against a copy
of the last seal held elsewhere: `head()` gives the value to anchor.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..models import AuditEvent, Tenant

GENESIS = "0" * 64


def _key() -> bytes:
    k = os.environ.get("PG_AUDIT_KEY")
    if k and len(k) >= 32:
        return k.encode()
    if os.environ.get("PG_ENV") in ("demo", "test", "dev"):
        return b"synthetic data only: not a secret"
    raise RuntimeError("PG_AUDIT_KEY (32 characters or more) must be set")


def check_key() -> None:
    _key()


def _seal(e: AuditEvent) -> str:
    body = json.dumps([e.tenant_id, e.at.isoformat(), e.user_id, e.action, e.subject, e.subject_id, e.unit_id,
                       e.detail, e.previous], sort_keys=True, separators=(",", ":"))
    return hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()


def record(db: Session, tenant_id: int, user_id: int | None, action: str, subject: str, subject_id: int | None = None,
           unit_id: int | None = None, **detail) -> AuditEvent:
    db.flush()
    db.scalars(select(Tenant).where(Tenant.id == tenant_id).with_for_update()).one()  # one writer at a time
    last = db.scalar(select(AuditEvent.seal).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.id.desc()).limit(1))
    e = AuditEvent(tenant_id=tenant_id, at=clock.now(), user_id=user_id, action=action, subject=subject,
                   subject_id=subject_id, unit_id=unit_id, detail=json.loads(json.dumps(detail, default=str)),
                   previous=last or GENESIS)
    e.seal = _seal(e)
    db.add(e)
    db.flush()
    return e


def head(db: Session, tenant_id: int) -> str:
    return db.scalar(select(AuditEvent.seal).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.id.desc()).limit(1)) or GENESIS


def verify(db: Session, tenant_id: int) -> tuple[int, int | None]:
    """(events checked, id of the first broken event or None)."""
    previous, count = GENESIS, 0
    for e in db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant_id).order_by(AuditEvent.id)):
        if e.previous != previous or not hmac.compare_digest(e.seal, _seal(e)):
            return count, e.id
        previous, count = e.seal, count + 1
    return count, None

"""Sign in, sessions and lockout."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..models import LoginSession, User
from . import audit

IDLE = timedelta(minutes=30)  # shared hospital workstations
TOUCH = timedelta(minutes=1)
ABSOLUTE = timedelta(hours=12)
MAX_FAILURES = 5
LOCK = timedelta(minutes=15)


def hash_password(p: str) -> str:
    salt = secrets.token_bytes(16)
    return salt.hex() + "$" + hashlib.scrypt(p.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26).hex()


def _matches(p: str, stored: str | None) -> bool:
    salt, digest = (stored or "00" * 16 + "$" + "00" * 64).split("$")
    got = hashlib.scrypt(p.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=2**26).hex()
    return hmac.compare_digest(got, digest) and stored is not None


def demo_mode() -> bool:
    return os.environ.get("PG_ENV") == "demo"


def open_session(db: Session, user: User, how: str) -> str:
    token = secrets.token_urlsafe(32)
    t = clock.now()
    db.add(LoginSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id, created_at=t, last_seen_at=t))
    audit.record(db, user.tenant_id, user.id, "session.opened", "user", user.id, None, how=how)
    return token


def sign_in(db: Session, login: str, password: str) -> str | None:
    user = db.scalar(select(User).where(User.login == login.strip().lower()))
    ok = _matches(password[:1000], user.password_hash if user else None)
    if user is None:
        return None
    t = clock.now()
    if user.locked_until and user.locked_until > t or not user.active:
        return None
    if not ok:
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILURES:
            user.failed_logins, user.locked_until = 0, t + LOCK
            audit.record(db, user.tenant_id, user.id, "session.locked", "user", user.id)
        return None
    user.failed_logins, user.locked_until = 0, None
    return open_session(db, user, "password")


def _find(db: Session, token: str) -> LoginSession | None:
    return db.scalar(select(LoginSession).where(LoginSession.token_hash == hashlib.sha256(token.encode()).hexdigest()))


def current_user(db: Session, token: str | None) -> User | None:
    s = _find(db, token) if token else None
    t = clock.now()
    if s is None or s.ended_at or t - s.last_seen_at > IDLE or t - s.created_at > ABSOLUTE:
        return None
    user = db.get(User, s.user_id)
    if user is None or not user.active:
        return None
    if t - s.last_seen_at > TOUCH:  # not on every page: a write for each view would make readers queue
        s.last_seen_at = t
    return user


def sign_out(db: Session, token: str | None) -> None:
    s = _find(db, token) if token else None
    if s and not s.ended_at:
        s.ended_at = clock.now()

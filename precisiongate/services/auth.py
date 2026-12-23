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
from .. import db as database
from ..models import LoginSession, User
from . import audit, second
from .errors import RuleError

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


def open_session(db: Session, user: User, how: str, halfway: bool = False) -> str:
    database.scope(db, user.tenant_id)
    token = secrets.token_urlsafe(32)
    t = clock.now()
    db.add(LoginSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id, created_at=t, last_seen_at=t, halfway=halfway))
    if halfway:
        return token
    audit.record(db, user.tenant_id, user.id, "session.opened", "user", user.id, None, how=how)
    return token


def sign_in(db: Session, login: str, password: str) -> str | None:
    user = db.scalar(select(User).where(User.login == login.strip().lower()))
    ok = _matches(password[:1000], user.password_hash if user else None)
    if user is None:
        return None
    database.scope(db, user.tenant_id)
    if _locked(user) or not user.active:
        return None
    if not ok:
        _failed(db, user)
        return None
    if user.second_step:  # wrong codes keep counting, so the password alone never resets the lock
        return open_session(db, user, "password", halfway=True)
    user.failed_logins, user.locked_until = 0, None
    return open_session(db, user, "password")


def _locked(user: User) -> bool:
    return bool(user.locked_until and user.locked_until > clock.now())


def _failed(db: Session, user: User) -> None:
    user.failed_logins += 1
    if user.failed_logins >= MAX_FAILURES:
        user.failed_logins, user.locked_until = 0, clock.now() + LOCK
        audit.record(db, user.tenant_id, user.id, "session.locked", "user", user.id)


HALFWAY = timedelta(minutes=5)


def halfway(db: Session, token: str | None) -> User | None:
    """The person whose password was right and whose code is still to come."""
    s = _find(db, token) if token else None
    if s is None or not s.halfway or s.ended_at or clock.now() - s.created_at > HALFWAY:
        return None
    user = db.get(User, s.user_id)
    if user is None or not user.active or _locked(user):
        return None
    database.scope(db, user.tenant_id)
    return user


def finish_sign_in(db: Session, token: str, code: str) -> str | None:
    """A right code ends the halfway session and opens a real one under a new token."""
    user = halfway(db, token)
    if user is None:
        return None
    if not second.check(db, user, code):
        _failed(db, user)
        return None
    sign_out(db, token)
    user.failed_logins, user.locked_until = 0, None
    return open_session(db, user, "password and code")


def _find(db: Session, token: str) -> LoginSession | None:
    return db.scalar(select(LoginSession).where(LoginSession.token_hash == hashlib.sha256(token.encode()).hexdigest()))


def current_user(db: Session, token: str | None) -> User | None:
    s = _find(db, token) if token else None
    t = clock.now()
    if s is None or s.halfway or s.ended_at or t - s.last_seen_at > IDLE or t - s.created_at > ABSOLUTE:
        return None
    user = db.get(User, s.user_id)
    if user is None or not user.active:
        return None
    database.scope(db, user.tenant_id)
    if t - s.last_seen_at > TOUCH:  # not on every page: a write for each view would make readers queue
        s.last_seen_at = t
    return user


def end_sessions(db: Session, user: User) -> None:
    for s in db.scalars(select(LoginSession).where(LoginSession.user_id == user.id, LoginSession.ended_at.is_(None))):
        s.ended_at = clock.now()


def change_password(db: Session, user: User, old: str, new: str, again: str) -> None:
    if not _matches(old[:1000], user.password_hash):
        raise RuleError("The current password is not right.")
    if len(new) < 12 or len(new) > 200:
        raise RuleError("Use at least twelve letters. A short sentence is easy to remember.")
    if new != again:
        raise RuleError("The two new passwords are not the same.")
    if new == old or user.login in new.lower():
        raise RuleError("Choose a password that is new and does not contain your sign in name.")
    user.password_hash, user.must_change = hash_password(new), False
    audit.record(db, user.tenant_id, user.id, "session.password_changed", "user", user.id)


def sign_out(db: Session, token: str | None) -> None:
    s = _find(db, token) if token else None
    if s and not s.ended_at:
        s.ended_at = clock.now()

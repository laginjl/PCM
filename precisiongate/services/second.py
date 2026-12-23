"""The second step at sign in: a six digit code from an authenticator app (RFC 6238), with spare codes for a lost phone."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
from urllib.parse import quote

from sqlalchemy.orm import Session

from .. import clock
from ..models import User
from . import access, audit
from .errors import RuleError

STEP = 30
SPARE = 8


def required(user: User) -> bool:
    """Everyone who sees results or runs the system. Staff who only send figures may choose it."""
    return any(r.role != "staff" for r in access.active_roles(user))


# ------------------------------------------------------------------ the codes

def code_at(key: str, counter: int) -> str:
    digest = hmac.new(base64.b32decode(key), struct.pack(">Q", counter), hashlib.sha1).digest()
    at = digest[-1] & 15
    return f"{(struct.unpack('>I', digest[at:at + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def _counter() -> int:
    return int((clock.now() - clock.EPOCH).total_seconds()) // STEP


def _match(key: str, code: str, last: int | None) -> int | None:
    """The counter the code belongs to: now, or half a minute either side for a slow clock. Never one used before."""
    now = _counter()
    return next((n for n in (now, now - 1, now + 1) if n > (last or 0) and hmac.compare_digest(code_at(key, n), code)), None)


# --------------------------------------------------- the key is kept encrypted

def _box():
    from cryptography.fernet import Fernet
    k = os.environ.get("PG_SECRET_KEY", "")
    if len(k) < 32:
        if os.environ.get("PG_ENV") not in ("demo", "test", "dev"):
            raise RuntimeError("PG_SECRET_KEY (32 characters or more) must be set")
        k = "synthetic data only: not a secret"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(k.encode()).digest()))


def check_key() -> None:
    """Fails at the start of the program and not at the first sign in."""
    _box()


def _open(user: User) -> str:
    assert user.second_key is not None
    return _box().decrypt(user.second_key.encode()).decode()


# ------------------------------------------------------------- turning it on

def begin(user: User) -> str:
    """A key to scan. The same one is shown again until it has been confirmed with a code."""
    if user.second_step:
        raise RuleError("Your second step is already on.")
    if not user.second_key:
        user.second_key = _box().encrypt(base64.b32encode(secrets.token_bytes(20))).decode()
    return _open(user)


def address(user: User, key: str) -> str:
    return f"otpauth://totp/PrecisionGate:{quote(user.login)}?secret={key}&issuer=PrecisionGate"


def confirm(db: Session, user: User, code: str) -> list[str]:
    """The first right code turns it on and gives the spare codes, which are shown once."""
    if user.second_step or not user.second_key:
        raise RuleError("Open this page again to start.")
    n = _match(_open(user), "".join(code.split()), None)
    if n is None:
        raise RuleError("That code is not right. Check that the phone shows the right time, and use the newest code.")
    spare = [f"{secrets.randbelow(10**10):010d}" for _ in range(SPARE)]
    user.second_step, user.second_last, user.recovery = True, n, [_hash(s) for s in spare]
    audit.record(db, user.tenant_id, user.id, "session.second_step_on", "user", user.id)
    return spare


def _hash(spare: str) -> str:
    return hashlib.sha256(spare.encode()).hexdigest()  # ten random digits, tried at most five times before the lock


def check(db: Session, user: User, code: str) -> bool:
    code = "".join(code.split())
    n = _match(_open(user), code, user.second_last)
    if n is not None:
        user.second_last = n
        return True
    if (h := _hash(code)) in (user.recovery or []):
        user.recovery = [x for x in user.recovery or [] if x != h]
        audit.record(db, user.tenant_id, user.id, "session.spare_code_used", "user", user.id, left=len(user.recovery))
        return True
    return False


def clear(user: User) -> None:
    user.second_step, user.second_key, user.second_last, user.recovery = False, None, None, None

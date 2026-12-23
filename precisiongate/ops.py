"""For the person who runs the server.

    python -m precisiongate.ops seal                 prints the newest audit seal of every group; keep it somewhere else
    python -m precisiongate.ops check FILE           checks the whole history against a copy kept earlier
    python -m precisiongate.ops start GROUP LOGIN NAME           begins an empty hospital group and prints its chief executive's first password
    python -m precisiongate.ops appoint GROUP ROLE LOGIN NAME    names a member of the standards board (standards_board) or a system administrator (it_admin)
    python -m precisiongate.ops ready                says whether this installation may start
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy import func, select

from . import clock, db
from .models import AuditEvent, Tenant
from .services import audit, second, starter
from .services.errors import RuleError


def seal() -> list[dict]:
    out = []
    with db.session() as s:
        ids = s.scalars(select(Tenant.id).order_by(Tenant.id)).all()
    for t in ids:
        with db.session() as s:
            db.scope(s, t)
            last = s.scalar(select(func.max(AuditEvent.id)).where(AuditEvent.tenant_id == t))
            out.append({"group": t, "record": last, "seal": audit.head(s, t), "taken": clock.now().isoformat(timespec="seconds")})
    return out


def check(kept: list[dict]) -> list[str]:
    """What is wrong, in words. An empty list means that nothing was changed or removed since the copy was taken."""
    wrong = []
    for k in kept:
        with db.session() as s:
            db.scope(s, k["group"])
            row = s.get(AuditEvent, k["record"]) if k["record"] else None
            if k["record"] and (row is None or row.seal != k["seal"]):
                wrong.append(f"Group {k['group']}: record {k['record']} is missing or different from the copy of {k['taken']}.")
            count, broken = audit.verify(s, k["group"])
            if broken:
                wrong.append(f"Group {k['group']}: the seal breaks at record {broken}, after {count} good records.")
    return wrong


def ready() -> list[str]:
    try:
        second.check_key()
        audit.check_key()
    except RuntimeError as e:
        return [str(e)]
    return db.bypassed()


def begin(group: str, login: str, name: str) -> str:
    with db.session() as s:
        password = starter.start(s, group.strip(), login.strip().lower(), name.strip())
        s.commit()
        return password


def appoint(group: str, role: str, login: str, name: str) -> str:
    if role not in starter.OUTSIDE:
        raise RuleError("Only standards_board and it_admin are named here. Every other role is given inside the product.")
    with db.session() as s:
        t = s.scalar(select(Tenant.id).where(Tenant.name == group.strip()))
        if t is None:
            raise RuleError("No group has this name.")
        _, password = starter.appoint(s, t, login.strip().lower(), name.strip(), starter.OUTSIDE[role], role)
        s.commit()
        return password


def main(args: list[str]) -> int:
    if args == ["seal"]:
        print(json.dumps(seal(), indent=1))
        return 0
    if (len(args) == 4 and args[0] == "start") or (len(args) == 5 and args[0] == "appoint"):
        try:
            print("First password, shown once:", (begin if args[0] == "start" else appoint)(*args[1:]))
        except RuleError as e:
            print(e)
            return 1
        return 0
    if len(args) == 2 and args[0] == "check":
        wrong = check(json.loads(Path(args[1]).read_text()))
    elif args == ["ready"]:
        wrong = ready()
    else:
        print(__doc__)
        return 2
    print("\n".join(wrong) or "All in order.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

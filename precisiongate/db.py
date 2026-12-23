"""Database connection. PostgreSQL in any real installation, SQLite for tests and the browser demo."""
from __future__ import annotations

import os
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session


def url() -> str:
    return os.environ.get("PG_DATABASE_URL", "sqlite:///./precisiongate.db")


@lru_cache(maxsize=4)
def engine_for(u: str) -> Engine:
    if not u.startswith("sqlite"):
        # Nothing may wait for ever: not for a connection, a lock or one statement.
        return create_engine(u, pool_pre_ping=True, pool_timeout=10, connect_args={
            "connect_timeout": 5, "options": "-c statement_timeout=30000 -c lock_timeout=10000"})
    e = create_engine(u, connect_args={"check_same_thread": False})

    @event.listens_for(e, "connect")
    def _pragmas(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")
    return e


def session() -> Session:
    return Session(engine_for(url()), expire_on_commit=False)


SCOPE = text("select set_config('pg.tenant', :t, true)")


def scope(s: Session, tenant_id: int) -> None:
    """From here on this session sees one organisation. PostgreSQL enforces it (migration 0005); without a scope it shows nothing."""
    s.info["tenant"] = tenant_id
    if s.get_bind().dialect.name == "postgresql":
        s.execute(SCOPE, {"t": str(tenant_id)})


@event.listens_for(Session, "after_begin")
def _scoped(s: Session, _, conn) -> None:
    """The setting lasts for one transaction, so that a pooled connection never carries it to the next visitor."""
    if conn.dialect.name == "postgresql" and s.info.get("tenant"):
        conn.execute(SCOPE, {"t": str(s.info["tenant"])})


def bypassed() -> list[str]:
    """Why row level security would not hold for this database user. Empty when it does."""
    with engine_for(url()).connect() as c:
        if c.dialect.name != "postgresql":
            return ["The database is not PostgreSQL."]
        return [] if c.scalar(text("select row_security_active('units')")) else ["The program is connected as an owner or administrator of the database. Give it a user of its own, see deploy/app_role.sql."]

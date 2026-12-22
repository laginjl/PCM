"""Database connection. PostgreSQL in any real installation, SQLite for tests and the browser demo."""
from __future__ import annotations

import os
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session


def url() -> str:
    return os.environ.get("PG_DATABASE_URL", "sqlite:///./precisiongate.db")


@lru_cache(maxsize=4)
def engine_for(u: str) -> Engine:
    e = create_engine(u, connect_args={"check_same_thread": False} if u.startswith("sqlite") else {},
                      pool_pre_ping=not u.startswith("sqlite"))
    if u.startswith("sqlite"):
        @event.listens_for(e, "connect")
        def _pragmas(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
    return e


def session() -> Session:
    return Session(engine_for(url()), expire_on_commit=False)

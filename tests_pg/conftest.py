import os
import shutil
from pathlib import Path

import pytest

os.environ["PG_ENV"] = "test"
NOW = "2026-12-22T10:00:00"


@pytest.fixture(scope="session")
def seeded(tmp_path_factory) -> Path:
    """The synthetic group, built once through the real services and copied for each test."""
    from sqlalchemy.orm import Session

    from precisiongate import seed
    from precisiongate.db import engine_for
    from precisiongate.models import Base
    path = tmp_path_factory.mktemp("seed") / "seed.db"
    e = engine_for(f"sqlite:///{path}")
    Base.metadata.create_all(e)
    with Session(e, expire_on_commit=False) as s:
        seed.seed(s, first="2025-10")  # fourteen cycles are enough for a baseline and a signal
    e.dispose()
    return path


@pytest.fixture
def db(seeded, tmp_path, monkeypatch):
    from precisiongate import db as database
    path = tmp_path / "t.db"
    shutil.copy(seeded, path)
    monkeypatch.setenv("PG_DATABASE_URL", f"sqlite:///{path}")
    monkeypatch.setenv("PG_FIXED_NOW", NOW)
    with database.session() as s:
        yield s


@pytest.fixture
def who(db):
    from sqlalchemy import select

    from precisiongate.models import User
    return {u.login: u for u in db.scalars(select(User))}


@pytest.fixture
def unit(db):
    from sqlalchemy import select

    from precisiongate.models import Unit

    def find(name, hospital=None):
        rows = [u for u in db.scalars(select(Unit).where(Unit.name == name)) if hospital is None or hospital in u.parent.name]
        assert rows, name
        return rows[0]
    return find


@pytest.fixture
def kpi(db, unit):
    from sqlalchemy import select

    from precisiongate.models import Kpi

    def find(code, dept, hospital):
        u = unit(dept, hospital)
        return next(k for k in db.scalars(select(Kpi).where(Kpi.unit_id == u.id)) if k.indicator.spec.code == code)
    return find

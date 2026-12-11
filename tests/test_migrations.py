"""Schema migrations: they build exactly the models' schema, run both ways, and the app checks them at startup.

Runs on in-memory SQLite. Set PCM_TEST_POSTGRES_URL (an empty, throwaway database) to run the same tests on
PostgreSQL too; every table in that database is dropped.
"""
import os

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from pcm import db as dbm
from pcm.models import Base

BACKENDS = ["sqlite"] + (["postgresql"] if os.environ.get("PCM_TEST_POSTGRES_URL") else [])


@pytest.fixture(params=BACKENDS)
def eng(request):
    if request.param == "sqlite":
        e = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    else:
        e = create_engine(os.environ["PCM_TEST_POSTGRES_URL"])
        dbm.drop_everything(e)
    yield e
    if request.param != "sqlite":
        dbm.drop_everything(e)
    e.dispose()


def differences(e):
    with e.connect() as conn:
        return compare_metadata(MigrationContext.configure(conn), Base.metadata)


def tables(e):
    return set(inspect(e).get_table_names())


def test_migrations_build_exactly_the_models_schema(eng):
    dbm.migrate(eng)
    assert differences(eng) == []  # a model changed without a migration fails here
    assert tables(eng) == set(Base.metadata.tables) | {"alembic_version"}
    assert dbm.schema_problem(eng) is None


def test_upgrade_downgrade_upgrade(eng):
    dbm.migrate(eng)
    with eng.begin() as conn:
        command.downgrade(dbm.alembic_config(conn), "base")
    assert tables(eng) <= {"alembic_version"}
    dbm.migrate(eng)
    assert differences(eng) == []


def test_upgrade_is_idempotent(eng):
    dbm.migrate(eng)
    dbm.migrate(eng)
    assert dbm.schema_problem(eng) is None


def test_single_head():
    heads = ScriptDirectory.from_config(dbm.alembic_config()).get_heads()
    assert len(heads) == 1, f"Migrations have diverged into several heads: {heads}. Merge them."


def test_drop_everything_includes_alembic_version(eng):
    dbm.migrate(eng)
    dbm.drop_everything(eng)
    assert tables(eng) == set()
    assert "empty" in dbm.schema_problem(eng)


# ---- the startup guard

def test_schema_problem_explains_each_state(eng, monkeypatch):
    assert "empty" in dbm.schema_problem(eng)

    Base.metadata.create_all(eng)  # how databases were built before migrations
    assert "before migrations" in dbm.schema_problem(eng)
    dbm.drop_everything(eng)

    dbm.migrate(eng)
    assert dbm.schema_problem(eng) is None
    monkeypatch.setattr(dbm, "head_revision", lambda: "9999")  # as if newer code added a migration
    assert "not the latest" in dbm.schema_problem(eng)
    monkeypatch.undo()

    with eng.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = 'unknown01'"))
    assert "does not know" in dbm.schema_problem(eng)


def test_app_refuses_to_start_on_an_unmigrated_database():
    from pcm.app import app
    dbm.configure("sqlite://")
    with pytest.raises(RuntimeError, match="empty"):
        with TestClient(app):
            pass
    Base.metadata.create_all(dbm.engine())
    with pytest.raises(RuntimeError, match="before migrations"):
        with TestClient(app):
            pass
    dbm.drop_everything()
    dbm.migrate()
    with TestClient(app) as c:
        assert c.get("/login").status_code == 200

"""Database engine, sessions and schema migrations.

The schema is built and changed only by Alembic migrations (pcm/migrations).
The app never creates or alters tables itself: at startup it checks that the
database is at the latest migration and refuses to start otherwise
(docs/MIGRATIONS.md).
"""
import os
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import MetaData, create_engine, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get("PCM_DATABASE_URL", "sqlite:///./pcm.db")
MIGRATIONS_DIR = Path(__file__).parent / "migrations"

_engine = None
_Session = None


def configure(url: str | None = None):
    """(Re)create the engine; tests call this with an in-memory URL."""
    global _engine, _Session
    if _engine is not None:
        _engine.dispose()  # close the old engine's pooled connections before replacing it
    url = url or DATABASE_URL
    kwargs: dict[str, Any] = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    if url == "sqlite://":
        from sqlalchemy.pool import StaticPool
        kwargs["poolclass"] = StaticPool
    _engine = create_engine(url, **kwargs)
    _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def engine():
    if _engine is None:
        configure()
    return _engine


def session():
    if _Session is None:
        configure()
    return _Session()


# ---------------------------------------------------------------- migrations

def alembic_config(connection=None) -> Config:
    """Alembic settings built in code, so migrations run without alembic.ini (e.g. from an installed package)."""
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def migrate(eng: Engine | None = None) -> None:
    """Bring the database up to the latest migration (alembic upgrade head)."""
    with (eng or engine()).begin() as conn:
        command.upgrade(alembic_config(conn), "head")


def drop_everything(eng: Engine | None = None) -> None:
    """Drop every table, including Alembic's version table. Destroys all data: demo seeding only."""
    eng = eng or engine()
    md = MetaData()
    md.reflect(eng)
    md.drop_all(eng)


def schema_problem(eng: Engine | None = None) -> str | None:
    """None if the database is at the latest migration, otherwise what is wrong and what to run."""
    with (eng or engine()).connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
        tables = inspect(conn).get_table_names()
    head = head_revision()
    if current == head:
        return None
    if current is None and not tables:
        return "The database is empty. Run `alembic upgrade head` (or `python -m pcm.seed` for demo data)."
    if current is None:
        return ("The database was created before migrations were introduced. Re-seed it with `python -m pcm.seed`, "
                "or, if its schema already matches the latest migration, run `alembic stamp head`.")
    known = {s.revision for s in ScriptDirectory.from_config(alembic_config()).walk_revisions()}
    if current in known:
        return f"The database is at migration {current}, not the latest ({head}). Back it up, then run `alembic upgrade head`."
    return f"The database is at migration {current}, which this version of the code does not know. Deploy the matching code."

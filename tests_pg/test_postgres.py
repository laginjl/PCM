"""Runs only where PG_TEST_POSTGRES names an empty PostgreSQL database that may be written to."""
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

URL = os.environ.get("PG_TEST_POSTGRES")
pytestmark = pytest.mark.skipif(not URL, reason="no PostgreSQL given")


@pytest.fixture(scope="module")
def pg():
    from alembic import command
    from alembic.config import Config

    from precisiongate import db, seed
    os.environ["PG_DATABASE_URL"] = URL
    cfg = Config("alembic_pg.ini")
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations agree
    with db.session() as s:
        seed.seed(s, first="2026-08")
    os.environ["PG_FIXED_NOW"] = "2026-12-22T10:00:00"
    yield db
    db.engine_for(URL).dispose()
    del os.environ["PG_DATABASE_URL"]


def test_scores_and_seals_hold(pg):
    from precisiongate.models import Score
    from precisiongate.services import audit, compute
    with pg.session() as s:
        assert audit.verify(s, 1)[1] is None
        rows = s.scalars(select(Score)).all()
        assert rows and all(compute.matches(x, compute.Frame.from_dict(x.judgement.frame.constants)) for x in rows)


@pytest.mark.parametrize("sql", ["update scores set grade = 99", "delete from evidence", "update audit_events set action = 'x'", "delete from validations"])
def test_the_database_refuses_to_rewrite_the_record(pg, sql):
    with pg.session() as s, pytest.raises(DBAPIError, match="never changed"):
        s.execute(text(sql))


def test_many_writers_keep_one_unbroken_chain(pg):
    from precisiongate.services import audit

    def write(i):
        with pg.session() as s:
            for n in range(5):
                audit.record(s, 1, None, "test.write", "test", n, None, writer=i)
                s.commit()
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(write, range(8)))
    with pg.session() as s:
        assert audit.verify(s, 1)[1] is None


def test_backup_and_restore(pg, tmp_path):
    """A dump restored elsewhere gives the same rows and an unbroken chain."""
    import shutil
    import subprocess
    from urllib.parse import urlsplit

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from precisiongate.services import audit
    tool = next((p for p in (shutil.which("pg_dump"), "/usr/lib/postgresql/16/bin/pg_dump") if p and os.path.exists(p)), None)
    if not tool:
        pytest.skip("pg_dump is not installed")
    u = urlsplit(URL.replace("+psycopg", ""))
    bin_, host = os.path.dirname(tool), ["-h", u.hostname, "-p", str(u.port or 5432), "-U", u.username]
    env = os.environ | {"PGPASSWORD": u.password or ""}
    dump = tmp_path / "d"
    subprocess.run([tool, *host, "-Fc", "-f", dump, u.path[1:]], check=True, env=env)
    subprocess.run([f"{bin_}/createdb", *host, "pg_restored"], check=True, env=env)
    try:
        subprocess.run([f"{bin_}/pg_restore", *host, "-d", "pg_restored", dump], check=True, env=env)
        e = create_engine(URL.rsplit("/", 1)[0] + "/pg_restored")
        with Session(e) as r, pg.session() as s:
            assert audit.verify(r, 1) == audit.verify(s, 1) and audit.head(r, 1) == audit.head(s, 1)
        e.dispose()
    finally:
        subprocess.run([f"{bin_}/dropdb", *host, "pg_restored"], check=True, env=env)


def test_nothing_can_wait_for_ever(pg):
    with pg.session() as s:
        assert s.scalar(text("show statement_timeout")) == "30s" and s.scalar(text("show lock_timeout")) == "10s"
        s.execute(text("set statement_timeout = 200"))
        with pytest.raises(DBAPIError):
            s.execute(text("select pg_sleep(5)"))

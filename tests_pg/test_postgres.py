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


@pytest.fixture(scope="module")
def app_url(pg):
    """The program's own user, made by the script that an installation runs."""
    from pathlib import Path
    from subprocess import run
    run(["psql", URL.replace("+psycopg", ""), "-qv", "ON_ERROR_STOP=1", "-v", "password='only-for-tests'", "-f", Path("deploy/app_role.sql")], check=True)
    return "postgresql+psycopg://precisiongate_app:only-for-tests@" + URL.split("@")[1]


@pytest.fixture
def as_app(app_url, monkeypatch):
    from precisiongate import db
    monkeypatch.setenv("PG_DATABASE_URL", app_url)
    yield db
    db.engine_for(app_url).dispose()


def test_one_group_never_sees_or_writes_the_rows_of_another(pg, as_app):
    from precisiongate.models import Tenant, Unit
    with as_app.session() as s:
        assert as_app.bypassed() == []
        assert s.scalar(text("select count(*) from units")) == 0  # nobody has signed in yet
        other = Tenant(name="Second group", synthetic=True)
        s.add(other)
        s.commit()
        as_app.scope(s, 1)
        n = s.scalar(text("select count(*) from units"))
        assert n and s.scalar(text("select count(*) from scores"))
        s.commit()
        assert s.scalar(text("select count(*) from units")) == n  # the next transaction keeps the scope
        as_app.scope(s, other.id)
        for table in ("units", "scores", "evidence", "data_elements", "audit_events", "role_assignments", "care_steps", "performance_states"):
            assert s.scalar(text(f"select count(*) from {table}")) == 0, table
        assert s.scalar(text("select count(*) from users")) == 0
        s.add(Unit(tenant_id=1, name="Intruder", level="department", unit_type="clinical", template="Emergency", effective_from=__import__("datetime").date(2026, 1, 1)))
        with pytest.raises(DBAPIError, match="row-level security"):
            s.flush()
    with as_app.session() as s:  # and the pooled connection carries nothing to the next visitor
        assert s.scalar(text("select count(*) from units")) == 0


def test_the_program_cannot_weaken_its_own_limits(as_app):
    for sql in ("alter table units disable row level security", "drop table scores", "delete from audit_events", "truncate evidence", "update alembic_version set version_num = 'x'"):
        with as_app.session() as s, pytest.raises(DBAPIError):
            s.execute(text(sql))


def test_the_whole_product_works_as_that_user(as_app, monkeypatch):
    from starlette.testclient import TestClient

    from precisiongate.web.app import create_app
    monkeypatch.setenv("PG_ENV", "demo")
    app = create_app()
    for login, pages in {"ceo": ["/", "/compare", "/attention", "/people", "/admin/units"], "auditor": ["/", "/audit?check=1", "/audit/sample"], "hod.emergency.city": ["/", "/care", "/changes", "/evidence"]}.items():
        c = TestClient(app, base_url="http://pg", headers={"origin": "http://pg"}, follow_redirects=False)
        assert c.post("/signin", data={"persona": login}).status_code == 303
        for p in pages:
            assert c.get(p, follow_redirects=True).status_code == 200, (login, p)
    c = TestClient(app, base_url="http://pg", headers={"origin": "http://pg"}, follow_redirects=False)
    c.post("/signin", data={"persona": "hod.emergency.city"})
    import re
    unit = re.search(r'<option value="(\d+)"', c.get("/event/new").text)[1]
    r = c.post("/event/new", data={"unit": unit, "title": "Fall in the corridor", "description": "", "occurred": "2026-12-22T09:00", "critical": "yes"})
    assert r.headers["location"] == "/gate?ok=reported"


def test_a_new_group_can_be_started_as_that_user(as_app):
    from precisiongate import ops
    from precisiongate.models import Tenant, User
    assert ops.begin("Third group", "third.chief", "Asha Pinto")
    assert ops.appoint("Third group", "standards_board", "third.board", "Ravi Rao")
    with as_app.session() as s:
        t = s.scalar(select(Tenant.id).where(Tenant.name == "Third group"))
        as_app.scope(s, t)
        assert s.scalar(text("select count(*) from units")) == 1 and set(s.scalars(select(User.login))) == {"third.chief", "third.board"}
    assert ops.check(ops.seal()) == []

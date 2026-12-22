"""The interface: what each role can open, and that every attack on a boundary fails."""
import re

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from precisiongate.models import (
    CriticalEvent,
    Judgement,
    Kpi,
    Score,
    Tenant,
    Unit,
    User,
)
from precisiongate.services import auth


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("PG_ENV", "demo")
    from precisiongate.web.app import create_app
    app = create_app()

    def sign_in(login=None):
        c = TestClient(app, base_url="http://pg", headers={"origin": "http://pg"}, follow_redirects=False)
        if login:
            assert c.post("/signin", data={"persona": login}).headers["location"] == "/"
        return c
    return sign_in


def ident(db, model, **kw):
    return db.scalar(select(model).filter_by(**kw).order_by(model.id.desc())).id


def test_nothing_opens_without_signing_in(client):
    from precisiongate.web.app import ROUTES
    c = client()
    for method, path, _ in ROUTES:
        r = c.request(method, path.replace("{id:int}", "1"))
        assert r.status_code == 303 and r.headers["location"] == "/signin", path


@pytest.mark.parametrize("login", ["ceo", "director.city", "hod.intensive.city", "quality.riverside", "staff.internal.riverside", "auditor", "board", "it"])
def test_no_broken_links(client, login):
    c, todo, seen = client(login), ["/"], {}
    while todo and len(seen) < 70:
        u = todo.pop(0)
        shape = re.sub(r"\d+", "N", u)
        if u in seen or list(seen.values()).count(shape) >= 2:
            continue
        seen[u] = shape
        r = c.get(u, follow_redirects=True)
        assert r.status_code == 200, (u, r.text[-300:])
        todo += [h.replace("&amp;", "&") for h in re.findall(r'href="(/[^"#]*)"', r.text)]


def test_staff_never_see_a_score(client, db):
    c = client("staff.emergency.city")
    u = ident(db, Unit, name="Emergency")
    for p in ("/command", "/organisation", f"/unit/{u}", f"/score/{ident(db, Score, view='league')}", "/attention", "/compare", "/care", "/changes", "/registry", "/audit", "/people"):
        assert c.get(p).status_code in (403, 404), p
    for p in ("/evidence", "/gate"):
        t = c.get(p).text
        assert not re.search(r"Act now|On track|Attainment|Band \d", t)
    assert c.get("/search?q=hand").text.count("/kpi/") == 0


def test_scope_stops_at_the_hospital(client, db):
    river = db.scalar(select(Unit).where(Unit.name.contains("Riverside")))
    c = client("director.city")
    ward = river.children[0]
    k = db.scalar(select(Kpi).where(Kpi.unit_id == ward.id))
    j = db.scalar(select(Judgement).where(Judgement.unit_id == ward.id, Judgement.current).order_by(Judgement.id.desc()))
    e = db.scalar(select(CriticalEvent).where(CriticalEvent.unit_id == ward.id))
    for p in (f"/unit/{river.id}", f"/unit/{ward.id}", f"/kpi/{k.id}", f"/score/{j.scores[0].id}", f"/event/{e.id}", "/compare"):
        assert c.get(p).status_code in (403, 404), p
    assert c.post(f"/judgement/{j.id}/sign", data={}).status_code == 403
    assert "Riverside" not in c.get("/evidence").text + c.get("/attention").text + c.get("/gate").text + c.get("/audit").text


def test_another_organisation_is_invisible(client, db):
    from datetime import date
    t = Tenant(name="Other group", synthetic=True)
    db.add(t)
    db.flush()
    u = Unit(tenant_id=t.id, level="group", name="Other group", unit_type="group", template="group", effective_from=date(2025, 1, 1))
    db.add(u)
    db.commit()
    c = client("ceo")
    assert c.get(f"/unit/{u.id}").status_code == 404 and "Other group" not in c.get("/organisation").text
    assert c.post("/event/new", data={"unit": u.id, "title": "A long enough title", "occurred": "2026-12-20T10:00"}).status_code == 404


def test_post_from_another_site_is_refused(client):
    c = client("ceo")
    for h in ({"origin": "http://evil"}, {"origin": "null"}, {"origin": ""}):
        assert c.post("/signout", headers=h).status_code == 403


def test_script_in_a_title_is_shown_as_text(client, db):
    c = client("staff.emergency.city")
    u = db.scalar(select(User).where(User.login == "staff.emergency.city")).roles[0].unit_id
    r = c.post("/event/new", data={"unit": u, "title": "<script>alert(1)</script>", "description": "' or 1=1 --", "occurred": "2026-12-20T10:00", "critical": "yes"})
    assert r.headers["location"].startswith("/gate")
    page = client("hod.emergency.city").get("/command").text
    assert "<script>alert" not in page and "&lt;script&gt;alert" in page


def test_headers(client):
    r = client().get("/signin")
    assert "script-src 'self'" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff"
    r = client().post("/signin", data={"persona": "ceo"})
    assert "HttpOnly" in r.headers["set-cookie"] and "SameSite=strict" in r.headers["set-cookie"]


def test_personas_only_exist_in_the_demo(client, monkeypatch):
    monkeypatch.setenv("PG_ENV", "test")
    assert client().post("/signin", data={"persona": "ceo"}).status_code == 401


def test_password_lockout_and_idle_session(client, db, monkeypatch):
    monkeypatch.setenv("PG_ENV", "test")
    u = db.scalar(select(User).where(User.login == "ceo"))
    u.password_hash = auth.hash_password("correct horse")
    db.commit()
    c = client()
    ok = {"login": "ceo", "password": "correct horse"}
    assert c.post("/signin", data=ok).status_code == 303 and c.get("/command").status_code == 200
    monkeypatch.setenv("PG_FIXED_NOW", "2026-12-22T10:31:00")
    assert c.get("/command").status_code == 303  # idle for more than thirty minutes
    for _ in range(5):
        assert c.post("/signin", data=ok | {"password": "wrong"}).status_code == 401
    assert c.post("/signin", data=ok).status_code == 401  # locked
    monkeypatch.setenv("PG_FIXED_NOW", "2026-12-22T10:47:00")
    assert c.post("/signin", data=ok).status_code == 303


def test_a_whole_day(client, db):
    """Entry, check, signature and the audit record, through the pages."""
    staff = client("staff.internal.riverside")
    path = re.search(r"/evidence/kpi/\d+", staff.get("/evidence").text)[0]
    assert staff.post(path, data={"numerator": "5", "denominator": "2", "reference": "Register"}).status_code == 400
    kid = int(path.split("/")[-1])
    assert staff.post(path, data={"numerator": "140", "denominator": "154", "reference": "Register"}).status_code == 303
    q = client("quality.riverside")
    eid = re.search(r"/evidence/(\d+)/verify", q.get("/evidence").text)[1]
    assert staff.post(f"/evidence/{eid}/verify", data={"accept": "yes"}).status_code == 403
    assert q.post(f"/evidence/{eid}/verify", data={"accept": "yes"}).status_code == 303
    assert "Tier 2" in client("ceo").get(f"/kpi/{kid}").text
    uid = db.get(Kpi, kid).unit_id
    hod = client("hod.internal.riverside")
    jid = re.search(r"/judgement/(\d+)/sign", hod.get(f"/unit/{uid}").text)[1]
    assert hod.post(f"/judgement/{jid}/sign", data={"explanation": "Seen"}).status_code == 303
    assert "Judgement signed" in client("auditor").get("/audit").text
    assert "Unbroken" in client("auditor").get("/audit?check=1").text

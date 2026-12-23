"""The interface: what each role can open, and that every attack on a boundary fails."""
import re

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from precisiongate.models import (
    CriticalEvent,
    Evidence,
    Judgement,
    Kpi,
    Score,
    Tenant,
    Unit,
    User,
)
from precisiongate.services import auth, second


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


@pytest.mark.parametrize("login", ["ceo", "director.city", "hod.intensive.city", "quality.riverside", "staff.internal.riverside", "auditor", "board", "council", "gquality", "it"])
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
    for p in ("/performance", "/admin", "/admin/units", "/admin/indicators", "/admin/licences", "/admin/system", "/rules", "/change/new?kind=unit_new", f"/unit/{u}", f"/score/{ident(db, Score, view='league')}", "/attention", "/compare", "/care", "/changes", "/registry", "/audit", "/people"):
        assert c.get(p).status_code in (403, 404), p
    for p in ("/", "/evidence", "/gate"):
        t = c.get(p).text
        assert not re.search(r"Act now|On track|Attainment|Grade|Band \d", t)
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
    assert c.get(f"/unit/{u.id}").status_code == 404 and "Other group" not in c.get("/admin/units").text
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
    page = client("hod.emergency.city").get("/").text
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
    assert c.post("/signin", data=ok).status_code == 303 and c.get("/").headers["location"] == "/second-step"
    monkeypatch.setenv("PG_FIXED_NOW", "2026-12-22T10:31:00")
    assert c.get("/").headers["location"] == "/signin"  # idle for more than thirty minutes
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
    eid = ident(db, Evidence, kpi_id=kid)
    assert f"/evidence/{eid}/verify" in q.get("/evidence").text
    assert staff.post(f"/evidence/{eid}/verify", data={"accept": "yes"}).status_code == 403
    assert q.post(f"/evidence/{eid}/verify", data={"accept": "yes"}).status_code == 303
    assert "Checked" in client("ceo").get(f"/kpi/{kid}").text
    uid = db.get(Kpi, kid).unit_id
    hod = client("hod.internal.riverside")
    jid = re.search(r"/judgement/(\d+)/sign", hod.get(f"/unit/{uid}").text)[1]
    assert hod.post(f"/judgement/{jid}/sign", data={"explanation": "Seen"}).status_code == 303
    assert "Judgement signed" in client("auditor").get("/audit").text
    assert "Unbroken" in client("auditor").get("/audit?check=1").text


def test_old_addresses_still_lead_somewhere(client):
    c = client("ceo")
    assert c.get("/command").headers["location"] == "/" and c.get("/organisation").headers["location"] == "/performance"


MENU = {
    "ceo": ["Overview", "Performance", "Attention", "Actions", "Evidence", "Admin"],
    "hod.emergency.city": ["Overview", "Performance", "Attention", "Actions", "Evidence"],
    "staff.emergency.city": ["Today", "Incidents", "Figures"],
    "it": ["Admin"],
}


@pytest.mark.parametrize("login", MENU)
def test_each_role_gets_its_own_menu(client, login):
    t = client(login).get("/", follow_redirects=True).text
    menu = t.split('<nav aria-label="Main">')[1].split("</nav>")[0]
    assert re.findall(r"</svg><span>(\w+)", menu) == MENU[login]


def test_the_home_page_never_hides_uncertainty_or_a_breach(client):
    t = client("ceo").get("/").text
    for words in ("Breach: 1", "Band ", "figures received", "provisional until a statistician", "critical requirement has failed"):
        assert words in t, words


def test_the_machinery_is_closed_to_everyday_users(client):
    for login in ("hod.emergency.city", "staff.emergency.city"):
        c = client(login)
        for p in ("/admin", "/admin/units", "/admin/indicators", "/admin/licences", "/admin/system", "/people"):
            assert c.get(p).status_code == 403, (login, p)
        assert c.post("/admin/units", data={"unit": "3", "owner": "1"}).status_code == 403
        assert c.post("/people", data={"do": "add", "name": "New Person", "title": "Nurse", "login": "new.person", "role": "staff", "unit": "3"}).status_code == 403


def test_a_department_can_be_added_from_the_screens(client, db):
    """Person, proposal, refusal of the proposer, approval by another, and what the next cycle shows."""
    d = client("director.city")
    city = db.scalar(select(Unit).where(Unit.name.contains("City")))
    for name, login in (("Asha Pinto", "asha"), ("Ravi Bose", "ravi")):
        r = d.post("/people", data={"do": "add", "name": name, "title": "Nurse", "login": login, "role": "staff", "unit": city.children[0].id})
        assert r.status_code == 200 and "can sign in now" in r.text
    a, b = (ident(db, User, login=x) for x in ("asha", "ravi"))
    form = d.get("/change/new?kind=unit_new").text
    assert "Asha Pinto" in form
    r = d.post("/change/new", data={"kind": "unit_new", "unit": city.id, "name": "Second Emergency", "template": "Emergency", "activity": "300", "owner": a, "enterer": b,
                                    "reason": "The new building opens in December."})
    page = r.headers["location"].split("?")[0]
    assert d.post(page, data={"approve": "yes", "note": "My own idea"}).status_code == 403
    assert client("quality.city").post(page, data={"approve": "yes", "note": "Not my role"}).status_code == 403
    q = client("gquality")
    assert "Second Emergency" in q.get(page).text and q.post(page, data={"approve": "yes", "note": "Building plan seen"}).status_code == 303
    assert "From 1 Dec 2026" in d.get("/admin/units").text
    assert "Second Emergency" not in d.get("/").text.split("Departments")[1].split("Five pillars")[0]  # November stays as it was
    assert client("asha").get("/").status_code == 200


def test_an_indicator_form_reaches_the_register(client, db):
    q = client("quality.city")
    u = db.scalar(select(Unit).where(Unit.name == "Emergency", Unit.parent.has(Unit.name.contains("City"))))
    staff = re.search(r'name="enterer".*?value="(\d+)"', q.get(f"/change/new?kind=indicator&unit={u.id}").text)[1]
    data = {"kind": "indicator", "unit": u.id, "name": "Pain score written down", "definition": "Patients whose pain score is written at triage.", "relevance": "Pain is often missed.",
            "pillar": "experience", "kind_of_figure": "proportion", "better": "higher", "numerator": "With a score", "denominator": "All patients", "floor": "60", "target": "90",
            "source_system": "Triage sheet", "enterer": staff, "minimum_volume": "20", "chart": "p", "risk_adjustment": "None needed, a process", "reason": "Asked for by the ward."}
    assert q.post("/change/new", data=data | {"chart": "u"}).status_code == 400
    assert q.post("/change/new", data=data | {"floor": "95"}).status_code == 400
    r = q.post("/change/new", data=data)
    assert r.status_code == 303, r.text[-600:]
    page = r.headers["location"].split("?")[0]
    assert client("director.city").post(page, data={"approve": "yes", "note": "Agreed with the ward"}).status_code == 303
    assert "Pain score written down" in q.get(f"/admin/indicators?unit={u.id}").text
    assert "Pain score written down" not in client("staff.emergency.city").get("/evidence").text  # not before December


def test_first_password_must_be_changed(client, db, monkeypatch):
    monkeypatch.setattr(second, "required", lambda _: False)  # the second step has its own tests
    monkeypatch.setenv("PG_ENV", "test")
    u = db.scalar(select(User).where(User.login == "director.city"))
    u.password_hash = auth.hash_password("a long enough secret")
    db.commit()
    d = client()
    d.post("/signin", data={"login": "director.city", "password": "a long enough secret"})
    r = d.post("/people", data={"do": "add", "name": "Asha Pinto", "title": "Nurse", "login": "asha", "role": "staff", "unit": u.roles[0].unit_id})
    first = re.search(r'class="mono"><b>([0-9a-f-]+)<', r.text)[1]
    c = client()
    assert c.post("/signin", data={"login": "asha", "password": first}).status_code == 303
    assert c.get("/evidence").headers["location"] == "/password"
    assert c.post("/password", data={"old": first, "new": "short", "again": "short"}).status_code == 400
    assert c.post("/password", data={"old": first, "new": "rain on the tin roof", "again": "rain on the tin roof"}).status_code == 303
    assert c.get("/evidence").status_code == 200
    assert first not in client().post("/signin", data={"login": "asha", "password": first}).text


def test_a_trend_never_joins_months_scored_under_different_rules():
    from precisiongate.web import figures
    rows = [("2026-06", 80.0, 70, 90), ("2026-07", 82.0, 70, 90), ("2026-08", 60.0, 50, 70), ("2026-09", 61.0, 50, 70), ("2026-10", None, 0, 100), ("2026-11", 64.0, 50, 70)]
    whole, cut = figures.trend(rows[:4]), figures.trend(rows, frozenset({"2026-08"}))
    assert whole.count("<polyline") == 1 and cut.count("<polyline") == 2 and 'class="break"' in cut
    assert "October 2026 withheld" in cut and figures.trend(rows[4:]) == ""


def test_typed_text_is_never_run_as_code(client, db):
    """Every free text a person can type is shown as text, on every page that repeats it."""
    bad = '"><img src=x onerror=alert(1)><script>alert(1)</script>'
    k = db.scalar(select(Kpi).join(User, Kpi.enterer_id == User.id).where(User.login == "staff.internal.riverside").order_by(Kpi.id))
    for table, column in ((Unit, "name"), (User, "name"), (User, "title"), (CriticalEvent, "title"), (CriticalEvent, "description"), (Evidence, "reference")):
        row = db.scalar(select(table).where(table.id == k.unit_id)) if table is Unit else db.scalar(select(table).order_by(table.id.desc()))
        if table is User:
            row = k.enterer
        setattr(row, column, bad)
    db.commit()
    shown = 0
    for login in ("ceo", "director.riverside", "quality.riverside", "staff.internal.riverside", "auditor"):
        c, todo, seen = client(login), ["/", "/search?q=%22%3E%3Cimg", f"/unit/{k.unit_id}", f"/kpi/{k.id}", "/gate", "/people", "/audit", "/evidence", "/admin/units"], set()
        while todo and len(seen) < 60:
            u = todo.pop(0)
            if u in seen:
                continue
            seen.add(u)
            r = c.get(u, follow_redirects=True)
            assert "<img src=x" not in r.text and "<script>alert" not in r.text, (login, u)
            shown += "&lt;img src=x" in r.text
            todo += [h.replace("&amp;", "&") for h in re.findall(r'href="(/[^"#]*)"', r.text)]
    assert shown > 10


def test_a_crash_shows_a_plain_page_and_saves_nothing(client, monkeypatch, caplog):
    from starlette.testclient import TestClient as T

    from precisiongate.web import app as web
    c = client("ceo")
    monkeypatch.setattr(web.compute, "frame_for", lambda *a: 1 / 0)
    r = T(c.app, base_url="http://pg", cookies=c.cookies, raise_server_exceptions=False).get("/")
    ref = re.search(r"reference: (\w{8})", r.text)
    assert r.status_code == 500 and ref and ref[1] in caplog.text and "ZeroDivision" not in r.text and "Content-Security-Policy" in r.headers
    r = c.get("/no/such/page")
    assert r.status_code == 404 and "nothing at this address" in r.text and "Content-Security-Policy" in r.headers


def test_a_watched_indicator_opens(client, db):
    k = next(k for k in db.scalars(select(Kpi)) if k.indicator.held_out)
    r = client("ceo").get(f"/kpi/{k.id}")
    assert r.status_code == 200 and "Watched, never scored" in r.text and "Not judged" in r.text

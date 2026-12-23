"""Files of figures, the second step at sign in, forms that come back filled in, the report and the audit draw."""
import html
import io
import json
import re
from datetime import timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select
from test_web import client, ident  # noqa: F401

from precisiongate import clock, ops
from precisiongate.models import (
    CareAction,
    CriticalEvent,
    Evidence,
    GiItem,
    Import,
    LoginSession,
    User,
)
from precisiongate.services import auth, importing, notes, sampling, second, setup
from precisiongate.services.errors import Forbidden, RuleError

STAFF, PERIOD = "staff.internal.riverside", "2026-11"


# ------------------------------------------------------------ files of figures

def filled(data: bytes, change=None) -> bytes:
    book = load_workbook(io.BytesIO(data))
    sheet = book.active
    for n, row in enumerate(sheet.iter_rows(min_row=2)):
        if "Every time" in str(row[4].value):
            row[5].value = "12 15 18 22"
        else:
            row[5].value, row[7].value = 3, 300 if row[6].value else None
        row[9].value = "Register was read again"
        if change:
            change(n, row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_a_file_is_only_another_way_of_typing(client, db, who):  # noqa: F811
    c, u = client(STAFF), who[STAFF]
    r = c.get("/evidence/import/sheet")
    assert r.headers["content-disposition"].endswith('.xlsx"') and load_workbook(io.BytesIO(r.content)).active.max_row == 1 + len(importing.mine(db, u, PERIOD))
    before = db.scalar(select(func.count(Evidence.id)))
    r = c.post("/evidence/import", files={"file": ("nov.xlsx", filled(r.content))})
    assert r.status_code == 303
    page = c.get(r.headers["location"]).text
    assert "Look before you save" in page and db.scalar(select(func.count(Evidence.id))) == before  # reading saves nothing
    i = db.scalar(select(Import))
    ready = [x for x in i.rows if x["state"] == "ready"]
    assert ready
    assert c.post(r.headers["location"]).headers["location"] == "/evidence?ok=imported"
    db.expire_all()
    got = db.scalars(select(Evidence).where(Evidence.import_id == i.id)).all()
    assert len(got) == len(ready) and {e.validations[-1].trust_tier for e in got} == {3} and {e.recorded_by_id for e in got} == {u.id}
    assert "already been saved" in c.post(f"/evidence/import/{i.id}").text  # twice changes nothing
    assert db.scalar(select(func.count(Evidence.id))) == before + len(ready)


def test_a_file_cannot_reach_beyond_its_owner(client, db, who):  # noqa: F811
    c = client(STAFF)
    data = importing.template(db, who[STAFF], PERIOD)
    other = next(k for k in importing.compute.Cycle(db, 1, PERIOD).kpis if k.enterer_id and k.enterer_id != who[STAFF].id)

    def foreign(n, row):
        if n == 0:
            row[0].value = f"K{other.id}"
        if n == 1:
            row[1].value = "October 2026"
    c.post("/evidence/import", files={"file": ("x.xlsx", filled(data, foreign))})
    i = db.scalar(select(Import))
    assert "not one of the figures assigned to you" in i.rows[0]["why"] and "month must be November 2026" in i.rows[1]["why"]
    for login in ("staff.emergency.city", "director.riverside"):
        x = client(login)
        assert x.get(f"/evidence/import/{i.id}").status_code == 404
        assert x.post(f"/evidence/import/{i.id}").status_code == 403
    assert client("director.riverside").get("/evidence/import").status_code == 403


@pytest.mark.parametrize("name,data", [("a.pdf", b"x"), ("a.xlsx", b"not a workbook"), ("a.csv", b""), ("a.csv", b"Name,Figure\nx,1\n"), ("a.csv", b"x" * 2_000_001)])
def test_a_wrong_file_is_refused_in_words(db, who, name, data):
    with pytest.raises(RuleError):
        importing.read(db, who[STAFF], PERIOD, name, data)


def test_a_workbook_that_unpacks_too_large_is_refused(db, who):
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"0" * (importing.MAX_UNPACKED + 1))
    with pytest.raises(RuleError, match="too large"):
        importing.read(db, who[STAFF], PERIOD, "bomb.xlsx", b.getvalue())


def test_too_much_at_once_is_refused(client):  # noqa: F811
    assert client(STAFF).post("/evidence/import", files={"file": ("a.csv", b"x" * 3_100_000)}).status_code == 413


@pytest.mark.parametrize("written,month", [("November 2026", "2026-11"), ("Nov-26", "2026-11"), ("2026-11", "2026-11"), ("2026-11-01 00:00:00", "2026-11"), ("13/2026", None), ("2026-13", None), (None, None)])
def test_months_as_excel_writes_them(written, month):
    assert importing.month(written) == month


def test_a_name_that_looks_like_a_formula_stays_a_name(db, who):
    k = importing.mine(db, who[STAFF], PERIOD)[0]
    k.unit.name = '=HYPERLINK("http://x")'
    assert load_workbook(io.BytesIO(importing.template(db, who[STAFF], PERIOD))).active["C2"].data_type == "s"


# ---------------------------------------------------------------- second step

def test_codes_match_the_published_standard():
    key = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # RFC 6238, appendix B
    assert [second.code_at(key, t // 30) for t in (59, 1111111109, 1234567890, 20000000000)] == ["287082", "081804", "005924", "353130"]


@pytest.fixture
def real(client, db, who, monkeypatch):  # noqa: F811
    """The product as a hospital runs it: passwords, and no persona list."""
    monkeypatch.setenv("PG_ENV", "test")
    for login in ("director.city", STAFF):
        who[login].password_hash = auth.hash_password("a long enough password")
    db.commit()
    return client


def enter(c, login):
    return c.post("/signin", data={"login": login, "password": "a long enough password"}).headers.get("location")


def code(db, user, step=0):
    return second.code_at(second._open(user), second._counter() + step)


def test_leaders_cannot_go_on_without_a_second_step(real, db, who):
    c, u = real(), who["director.city"]
    assert enter(c, u.login) == "/" and c.get("/").headers["location"] == "/second-step"
    assert "<svg" in c.get("/second-step").text
    db.refresh(u)
    assert second._open(u) not in u.second_key  # kept encrypted
    assert c.post("/second-step", data={"code": "000000"}).status_code == 400
    page = c.post("/second-step", data={"code": code(db, u)}).text
    spare = ["".join(x.split()) for x in re.findall(r'<li class="mono">([\d ]+)<', page)]
    assert len(spare) == second.SPARE and c.get("/").status_code == 200

    d = real()
    assert enter(d, u.login) == "/signin/code"
    assert d.get("/").headers["location"] == "/signin" and d.get("/people").headers["location"] == "/signin"  # half way opens nothing
    db.refresh(u)
    assert d.post("/signin/code", data={"code": code(db, u)}).status_code == 401  # a code works once
    old = d.cookies["pg_session"]
    assert d.post("/signin/code", data={"code": code(db, u, 1)}).headers["location"] == "/" and d.get("/").status_code == 200
    assert d.cookies["pg_session"] != old
    for want in (303, 401):  # a spare code works once too
        e = real()
        enter(e, u.login)
        assert e.post("/signin/code", data={"code": spare[0]}).status_code == want


def test_guessing_codes_locks_the_account(real, db, who):
    u = who["director.city"]
    second.begin(u)
    second.confirm(db, u, code(db, u))
    db.commit()
    c = real()
    enter(c, u.login)
    for _ in range(auth.MAX_FAILURES):
        enter(c, u.login)  # the right password between guesses must not reset the count
        c.post("/signin/code", data={"code": "123456"})
    db.refresh(u)
    assert u.locked_until and enter(real(), u.login) is None


def test_half_way_ends_after_five_minutes(real, db, who):
    u = who["director.city"]
    second.begin(u)
    second.confirm(db, u, code(db, u))
    db.commit()
    c = real()
    enter(c, u.login)
    for s in db.scalars(select(LoginSession).where(LoginSession.halfway)):
        s.created_at -= timedelta(minutes=6)
    db.commit()
    assert c.get("/signin/code").headers["location"] == "/signin"


def test_staff_may_go_on_and_may_choose_it(real):
    c = real()
    enter(c, STAFF)
    assert c.get("/").status_code == 200 and c.get("/second-step").status_code == 200


def test_only_the_person_who_gave_access_clears_a_lost_phone(db, who):
    u = who["hod.emergency.city"]
    second.begin(u)
    second.confirm(db, u, code(db, u))
    for actor in ("ceo", "director.riverside", "hod.emergency.city", "it"):
        with pytest.raises(Forbidden):
            setup.reset_second_step(db, who[actor], u)
    setup.reset_second_step(db, who["director.city"], u)
    assert not u.second_step and u.second_key is None


# ------------------------------------------------------------- refused forms

def refused(r):
    return json.loads(html.unescape(re.search(r'data-refused="([^"]*)"', r.text)[1]))


def test_a_refused_form_comes_back_with_what_was_typed(client, db):  # noqa: F811
    c = client(STAFF)
    k = next(int(x) for x in re.findall(r"/evidence/kpi/(\d+)", c.get("/evidence").text))
    r = c.post(f"/evidence/kpi/{k}", data={"numerator": "abc", "reference": '<b>"Register" 7'}, headers={"referer": f"http://pg/evidence/kpi/{k}"})
    assert r.status_code == 400 and "<form" in r.text
    got = refused(r)
    assert got["values"]["reference"] == '<b>"Register" 7' and got["from"] == f"/evidence/kpi/{k}" and "<b>&#34;" not in r.text.split("data-refused")[0]


@pytest.mark.parametrize("referer", ["http://evil/people", "http://pg/nowhere", "http://pg/admin/system", ""])
def test_a_refusal_never_opens_another_page(client, referer):  # noqa: F811
    r = client(STAFF).post("/event/new", data={"occurred": "x"}, headers={"referer": referer} if referer else {})
    assert r.status_code == 400 and "data-refused" not in r.text


def test_personal_data_is_questioned_once(client, db):  # noqa: F811
    c = client("hod.emergency.city")
    unit = re.search(r'<option value="(\d+)"', c.get("/event/new").text)[1]
    form = {"unit": unit, "title": "Fall in the corridor", "description": "Call the family on 98450 12345", "occurred": "2026-12-22T09:00", "critical": "yes"}
    before = db.scalar(select(func.count(CriticalEvent.id)))
    r = c.post("/event/new", data=form, headers={"referer": "http://pg/event/new"})
    assert "phone number" in refused(r)["why"] and db.scalar(select(func.count(CriticalEvent.id))) == before
    assert c.post("/event/new", data=form | {"read_warning": "yes"}).status_code == 303


@pytest.mark.parametrize("text,what", [("2345 6789 0123", "Aadhaar"), ("a.b@c.in", "email"), ("+91 9845012345", "phone"), ("ABCDE1234F", "PAN"), ("91-1234-5678-9012", "ABHA"),
                                       ("Case ER/2026/1187, seen 22 Dec 2026", None), ("12 of 340 at 14:35", None)])
def test_what_counts_as_personal(text, what):
    assert (what is None and notes.found(text) is None) or what in notes.found(text)


# ------------------------------------------------- report, audit draw, seals

def test_the_report_holds_what_a_meeting_needs(client, db):  # noqa: F811
    u = db.scalar(select(User).where(User.login == "director.city")).roles[0].unit_id
    c = client("director.city")
    page = c.get(f"/report/{u}").text
    for part in ("Safety gate", "Improvement actions", "Decisions", "Signatures", "provisional until", "How far these figures can be trusted"):
        assert part in page, part
    assert c.get(f"/report/{u}?cycle=2026-10").status_code == 200
    other = db.scalar(select(User).where(User.login == "director.riverside")).roles[0].unit_id
    assert c.get(f"/report/{other}").status_code == 403 and client(STAFF).get(f"/report/{other}").status_code == 403
    assert db.scalar(select(func.count(CareAction.id)).join(GiItem, GiItem.id == CareAction.item_id)) is not None


def test_the_audit_draw_is_repeatable_and_leans_to_weak_evidence(client, db):  # noqa: F811
    ids = list(db.scalars(select(importing.Kpi.unit_id).distinct()))
    a, total = sampling.draw(db, 1, PERIOD, ids)
    b, _ = sampling.draw(db, 1, PERIOD, ids)
    assert [p.evidence.id for p in a] == [p.evidence.id for p in b] and sampling.SMALLEST <= len(a) < total
    share = lambda es: sum(e.validations[-1].trust_tier > 1 for e in es) / len(es)
    drawn = [p.evidence for m in range(12) for p in sampling.draw(db, 1, clock.shift(PERIOD, -m), ids)[0]]
    everything = db.scalars(select(Evidence)).all()
    assert share(drawn) > share(everything)
    assert client("auditor").get("/audit/sample").status_code == 200 and client("hod.emergency.city").get("/audit/sample").status_code == 403


def test_a_seal_kept_outside_shows_a_missing_end(db):
    from sqlalchemy import text
    kept = ops.seal()
    assert ops.check(kept) == []
    db.execute(text("delete from audit_events where id = (select max(id) from audit_events)"))
    db.commit()
    assert "missing or different" in ops.check(kept)[0]


def test_the_program_will_not_start_on_an_open_database(db, monkeypatch):
    from starlette.testclient import TestClient

    from precisiongate.web.app import create_app
    monkeypatch.setenv("PG_ENV", "production")
    monkeypatch.setenv("PG_AUDIT_KEY", "k" * 40)
    monkeypatch.setenv("PG_SECRET_KEY", "s" * 40)
    with pytest.raises(RuntimeError, match="not PostgreSQL"), TestClient(create_app()):
        pass


def test_reporting_time_is_never_shown_for_a_small_team(client, db):  # noqa: F811
    assert "What reporting costs" not in client("hod.emergency.city").get("/evidence").text


# ------------------------------------------- a real group, from nothing

def test_a_group_starts_from_nothing_without_a_developer(tmp_path, monkeypatch):
    """Server command, then everything else through the pages, as a hospital group would do it."""
    from sqlalchemy.orm import Session
    from starlette.testclient import TestClient

    from precisiongate.db import engine_for
    from precisiongate.models import Base, CriticalRequirement, Unit
    from precisiongate.web.app import create_app
    url = f"sqlite:///{tmp_path}/new.db"
    monkeypatch.setenv("PG_DATABASE_URL", url)
    monkeypatch.setenv("PG_FIXED_NOW", "2026-12-22T10:00:00")
    monkeypatch.setattr(second, "required", lambda _: False)
    Base.metadata.create_all(engine_for(url))
    first = ops.begin("Example Group", "chief", "Asha Pinto")
    with pytest.raises(RuleError):
        ops.begin("Example Group", "x", "y")
    with pytest.raises(RuleError):
        ops.appoint("Example Group", "hospital_director", "x", "y")
    app = create_app()

    def arrive(login, password):
        c = TestClient(app, base_url="http://pg", headers={"origin": "http://pg"}, follow_redirects=False)
        assert c.post("/signin", data={"login": login, "password": password}).status_code == 303
        c.post("/password", data={"old": password, "new": "rain on the tin roof", "again": "rain on the tin roof"})
        for p in ("/", "/guide", "/attention", "/evidence", "/gate"):
            assert c.get(p).status_code == 200, (login, p)
        return c

    def add(c, login, role, unit):
        r = c.post("/people", data={"do": "add", "name": login.title() + " Person", "title": role, "login": login, "role": role, "unit": unit})
        return arrive(login, re.search(r'class="mono"><b>([0-9a-f-]+)<', r.text)[1])

    def decide(c, r):
        path = r.headers["location"].split("?")[0]
        got = c.post(path, data={"approve": "yes", "note": "Agreed in the meeting."})
        assert got.status_code == 303, got.text[-600:]
    with Session(engine_for(url)) as s:
        top = s.scalar(select(Unit.id))
        assert {r.status for r in s.scalars(select(CriticalRequirement))} == {"candidate"}
    chief = arrive("chief", first)
    quality, council = add(chief, "lead", "group_quality", top), add(chief, "chair", "council", top)
    req = re.search(r'<option value="(\d+)">[^<]*contained', quality.get(f"/change/new?kind=requirement&unit={top}").text)
    assert req, "the three candidates wait for the council"
    decide(quality, chief.post("/change/new", data={"kind": "hospital_new", "unit": top, "name": "First Hospital", "template": "hospital_trust", "activity": "900", "reason": "The first hospital of the group."}))
    with Session(engine_for(url)) as s:
        h = s.scalar(select(Unit.id).where(Unit.level == "hospital"))
    director = add(chief, "director", "hospital_director", h)
    add(director, "nurse", "quality_head", h)
    assert "First Hospital" in director.get("/admin").text and council.get("/changes").status_code == 200

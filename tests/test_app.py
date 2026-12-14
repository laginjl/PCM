"""End-to-end smoke tests against the seeded demo database (in memory)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pcm import db as dbm
from pcm import seed
from pcm.models import AuditEvent, ChangeRequest, Entry, Kpi, Unit, User


@pytest.fixture()
def client():
    dbm.configure("sqlite://")
    seed.seed()
    from pcm.app import app
    with TestClient(app) as c:
        yield c


def q(stmt):
    s = dbm.session()
    try:
        return s.scalars(stmt).all()
    finally:
        s.close()


def user(name_like):
    return q(select(User).where(User.name.like(name_like)))[0]


def login(c, u):
    r = c.post("/login", data={"user_id": u.id}, follow_redirects=False)
    assert r.status_code == 303


def test_login_required(client):
    r = client.get("/brief", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert "Demo Health Group" in client.get("/login").text or client.get("/login").status_code == 200


def test_ceo_brief_and_group_drilldown(client):
    ceo = user("%Group CEO%")
    login(client, ceo)
    r = client.get("/brief")
    assert r.status_code == 200
    assert "Lakeview" in r.text  # the hospital in breach must surface
    r = client.get(f"/unit/{ceo.unit_id}")
    assert r.status_code == 200
    # worst first: Lakeview (breach) is listed before Riverbend (clear)
    assert r.text.index("Lakeview") < r.text.index("Riverbend")
    assert "breach" in r.text


def test_scope_is_enforced(client):
    nurse = user("Sr. Priya (Northside Emergency)%")
    lake = q(select(Unit).where(Unit.name == "Lakeview Hospital"))[0]
    login(client, nurse)
    assert client.get(f"/unit/{lake.id}").status_code == 403


def test_entry_grid_save_and_correction_keeps_history(client):
    nurse = user("Sr. Priya (Northside Emergency)%")
    login(client, nurse)
    r = client.get(f"/grid/{nurse.unit_id}")
    assert r.status_code == 200 and "grid.js" in r.text
    kpi = q(select(Kpi).where(Kpi.unit_id == nurse.unit_id, Kpi.owner_id == nurse.id))[0]
    before = len(q(select(Entry)))
    r = client.post("/entries", data={"unit_id": nurse.unit_id, "kpi_id": [kpi.id, kpi.id],
                                      "entry_date": ["2026-12-08", "2026-12-08"], "case_ref": ["X-1", ""],
                                      "value": ["42", ""]}, follow_redirects=False)
    assert r.status_code == 303 and "saved=1" in r.headers["location"]
    new = q(select(Entry).order_by(Entry.id.desc()))[0]
    assert len(q(select(Entry))) == before + 1 and new.value == 42
    r = client.post(f"/entries/{new.id}/correct", data={"value": "43", "reason_code": "Typing error", "reason": ""},
                    follow_redirects=False)
    assert r.status_code == 303
    latest = q(select(Entry).order_by(Entry.id.desc()))[0]
    assert latest.supersedes_id == new.id and latest.value == 43
    assert q(select(Entry).where(Entry.id == new.id))[0].value == 42  # original never overwritten
    # correcting a superseded entry is refused
    assert client.post(f"/entries/{new.id}/correct", data={"value": "44", "reason_code": "Typing error"}).status_code == 409
    assert any(a.action == "entry.correct" for a in q(select(AuditEvent)))


def test_owner_cannot_enter_others_kpi(client):
    nurse = user("Sr. Priya (Northside Emergency)%")
    other = q(select(Kpi).where(Kpi.unit_id == nurse.unit_id, Kpi.owner_id != nurse.id))[0]
    login(client, nurse)
    r = client.post("/entries", data={"unit_id": nurse.unit_id, "kpi_id": other.id, "entry_date": "2026-12-08",
                                      "case_ref": "", "value": "5"})
    assert r.status_code == 403


def test_change_needs_someone_else_to_approve(client):
    hod = user("Dr. Emergency HOD (Northside)%")
    director = user("Dr. Northside Director%")
    kpi = q(select(Kpi).where(Kpi.unit_id == hod.unit_id, Kpi.code == "ER-05"))[0]
    login(client, hod)
    r = client.post("/changes", data={"unit_id": hod.unit_id, "kind": "kpi_target", "kpi_id": kpi.id,
                                      "new_value": "92", "reason": "Baseline month shows 95 unrealistic"},
                    follow_redirects=False)
    assert r.status_code == 303
    c = q(select(ChangeRequest).where(ChangeRequest.kpi_id == kpi.id, ChangeRequest.kind == "kpi_target"))[0]
    assert client.post(f"/changes/{c.id}/approve").status_code == 403  # HOD cannot approve
    # weights that break the safety floor are refused at proposal time
    r = client.post("/changes", data={"unit_id": hod.unit_id, "kind": "pillar_weights", "reason": "try",
                                      "new_value": "safety=0.1,clinical=0.4,operations=0.3,experience=0.1,finance=0.1"})
    assert r.status_code == 400
    login(client, director)
    assert client.post(f"/changes/{c.id}/approve", follow_redirects=False).status_code == 303
    assert q(select(Kpi).where(Kpi.id == kpi.id))[0].target == 92


def test_pages_render(client):
    director = user("Dr. Northside Director%")
    login(client, director)
    er = q(select(Unit).where(Unit.name == "Emergency", Unit.parent_id == director.unit_id))[0]
    d2b = q(select(Kpi).where(Kpi.unit_id == er.id, Kpi.code == "ER-01"))[0]
    for path in [f"/unit/{director.unit_id}", f"/unit/{er.id}", f"/kpi/{d2b.id}", "/changes", "/audit",
                 f"/source-check/{er.id}", f"/incidents/new?unit_id={er.id}"]:
        assert client.get(path).status_code == 200, path
    assert "MI-2301" in client.get(f"/kpi/{d2b.id}").text


def test_csv_exports(client):
    director = user("Dr. Northside Director%")
    login(client, director)
    r = client.get(f"/export/{director.unit_id}.csv")
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    r = client.get("/audit.csv")
    assert r.status_code == 200 and "entry" in r.text or "seed" in r.text


def test_bulk_scoring_matches_department_scoring(client):
    from pcm import services as sv
    from pcm import scoring as sc
    s = dbm.session()
    try:
        hosp = s.scalars(select(Unit).where(Unit.name == "Lakeview Hospital")).one()
        period = sv.period_of(sv.now())
        bulk = sv.score_unit(s, hosp, period)
        for child, d in zip(bulk.children, hosp.children):
            one = sv.score_unit(s, d, period)  # department path: per-KPI views
            assert child.grade == pytest.approx(one.grade)
            assert child.gate.status == one.gate.status
            assert sc.tier(child.grade) == sc.tier(one.grade)
    finally:
        s.close()


def test_command_feed(client):
    ceo = user("%Group CEO%")
    login(client, ceo)
    d = client.get("/api/tree").json()
    root = d["root"]
    assert root["level"] == "group" and len(root["children"]) == 3
    assert root["gate"]["breach"] >= 1 and d["attention"][0]["kind"] == "breach"
    er = root["children"][0]["children"][0]
    assert er["kpis"] and {"target", "floor", "value", "state"} <= set(er["kpis"][0])
    assert client.get("/command").status_code == 200

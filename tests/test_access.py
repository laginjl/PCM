"""Access rules, weights authority, questions and the coordinator's guardrails."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pcm import coordinator as ai
from pcm import db as dbm
from pcm import seed
from pcm.models import AccessGrant, AiSuggestion, ChangeRequest, Flag, Kpi, Unit, User


@pytest.fixture()
def client():
    dbm.configure("sqlite://")
    seed.seed()
    from pcm.app import app
    with TestClient(app) as c:
        yield c


def one(stmt):
    s = dbm.session()
    try:
        return s.scalars(stmt).first()
    finally:
        s.close()


def u(name_like):
    return one(select(User).where(User.name.like(name_like)))


def unit(name, parent=None):
    q = select(Unit).where(Unit.name == name)
    if parent:
        q = q.where(Unit.parent_id == unit(parent).id)
    return one(q)


def login(c, user):
    assert c.post("/login", data={"user_id": user.id}, follow_redirects=False).status_code == 303


def test_staff_see_entry_and_incidents_only(client):
    nurse = u("Sr. Priya (Northside Emergency)%")
    login(client, nurse)
    assert client.get("/", follow_redirects=False).headers["location"] == f"/grid/{nurse.unit_id}"
    for path in ["/command", "/api/tree", f"/unit/{nurse.unit_id}", "/brief", "/changes", f"/team/{nurse.unit_id}"]:
        assert client.get(path).status_code == 403, path
    page = client.get(f"/grid/{nurse.unit_id}").text
    assert "Report an incident" in page and "Target / floor" not in page
    assert client.get(f"/incidents/new?unit_id={nurse.unit_id}").status_code == 200
    r = client.post("/incidents", data={"unit_id": nurse.unit_id, "priority": "P3", "title": "Stretcher broken",
                                        "occurred_at": "2026-12-10T10:00"}, follow_redirects=False)
    assert r.status_code == 303 and client.get(r.headers["location"]).status_code == 200


def test_question_pops_up_and_only_the_addressee_answers(client):
    nurse = u("Sr. Priya (Northside Emergency)%")
    login(client, nurse)
    items = client.get("/api/inbox").json()["items"]
    assert items and items[0]["senior"] and "MI-2301" in items[0]["question"]
    fid = items[0]["id"]
    login(client, u("Dr. Emergency HOD (Northside)%"))
    assert client.post(f"/flags/{fid}/answer", data={"answer": "x"}).status_code == 403
    login(client, nurse)
    assert client.post(f"/flags/{fid}/answer", data={"answer": "Register says 280."},
                       headers={"accept": "application/json"}).json()["ok"]
    assert client.get("/api/inbox").json()["items"] == []


def test_ceo_cannot_grant_hospital_staff_but_can_grant_directors(client):
    ceo = u("%Group CEO%")
    login(client, ceo)
    hod = u("Dr. ICU HOD (Riverbend)%")
    r = client.post("/access/grant", data={"user_id": hod.id, "unit_id": unit("Northside Hospital").id})
    assert r.status_code == 403 and "director" in r.json()["detail"]
    river_dir = u("Dr. Riverbend Director%")
    r = client.post("/access/grant", data={"user_id": river_dir.id, "unit_id": unit("Lakeview Hospital").id},
                    follow_redirects=False)
    assert r.status_code == 303
    login(client, river_dir)
    root = client.get("/api/tree").json()["root"]
    names = {c["name"] for c in root["children"]}
    assert root["level"] == "group" and root.get("partial") and names == {"Riverbend Hospital", "Lakeview Hospital"}


def test_seeded_cross_hospital_and_leader_access(client):
    login(client, u("S. Kapoor (Group CFO)%"))
    root = client.get("/api/tree").json()["root"]
    assert root.get("partial") and len(root["children"]) == 2
    login(client, u("R. Menon (Group COO)%"))
    assert len(client.get("/api/tree").json()["root"]["children"]) == 3


def test_director_is_sole_authority_inside_hospital(client):
    d = u("Dr. Northside Director%")
    login(client, d)
    other = u("Dr. ICU HOD (Riverbend)%")
    assert client.post("/access/grant", data={"user_id": other.id, "unit_id": d.unit_id}).status_code == 403
    assert client.post("/access/grant", data={"user_id": u("K. Das%").id,
                                              "unit_id": unit("Lakeview Hospital").id}).status_code == 403
    fin = u("P. Shah%")
    login(client, fin)
    assert client.get(f"/unit/{d.unit_id}").status_code == 403  # granted one department only
    login(client, d)
    assert client.post("/access/grant", data={"user_id": fin.id, "unit_id": d.unit_id},
                       follow_redirects=False).status_code == 303
    login(client, fin)
    assert client.get(f"/unit/{d.unit_id}").status_code == 200
    # a block overrides the role's default scope
    hod = u("Dr. ICU HOD (Northside)%")
    login(client, d)
    client.post("/access/grant", data={"user_id": hod.id, "unit_id": hod.unit_id, "kind": "restrict"})
    login(client, hod)
    assert client.get(f"/unit/{hod.unit_id}").status_code == 403


def test_weight_authority(client):
    north, lake = unit("Northside Hospital"), unit("Lakeview Hospital")
    er = unit("Emergency", "Northside Hospital")
    login(client, u("Dr. Northside Director%"))
    assert client.post(f"/weights/{north.id}/importance", data={"weight": 90}).status_code == 403  # CEO's call
    assert client.post(f"/weights/{er.id}/importance", data={"weight": 140}, follow_redirects=False).status_code == 303
    login(client, u("%Group CEO%"))
    assert client.post(f"/weights/{er.id}/importance", data={"weight": 50}).status_code == 403  # director's call
    assert client.post(f"/weights/{lake.id}/importance", data={"weight": 80}, follow_redirects=False).status_code == 303
    assert one(select(Unit).where(Unit.id == lake.id)).lambdas["safety"] == 0.8
    assert client.get(f"/weights/{north.id}").status_code == 200


def test_hod_requests_weight_and_only_own_director_approves(client):
    er = unit("Emergency", "Northside Hospital")
    kpi = one(select(Kpi).where(Kpi.unit_id == er.id).order_by(Kpi.id.desc()))
    login(client, u("Dr. Emergency HOD (Northside)%"))
    assert client.post(f"/weights/kpi/{kpi.id}", data={"weight": 2}).status_code == 403
    client.post("/changes", data={"unit_id": er.id, "kind": "kpi_weight", "kpi_id": kpi.id, "new_value": "2",
                                  "reason": "Matters more"})
    c = one(select(ChangeRequest).where(ChangeRequest.kpi_id == kpi.id))
    login(client, u("%Group CEO%"))
    assert client.post(f"/changes/{c.id}/approve").status_code == 403
    login(client, u("Dr. Lakeview Director%"))
    assert client.post(f"/changes/{c.id}/approve").status_code == 403
    login(client, u("Dr. Northside Director%"))
    assert client.post(f"/changes/{c.id}/approve", follow_redirects=False).status_code == 303
    assert one(select(Kpi).where(Kpi.id == kpi.id)).weight == 2


def test_hod_with_permission_edits_weights_directly(client):
    icu = unit("ICU", "Northside Hospital")
    kpi = one(select(Kpi).where(Kpi.unit_id == icu.id))
    login(client, u("Dr. ICU HOD (Northside)%"))
    assert client.post(f"/weights/kpi/{kpi.id}", data={"weight": 1.5}, follow_redirects=False).status_code == 303
    assert one(select(Kpi).where(Kpi.id == kpi.id)).weight == 1.5
    assert client.get(f"/team/{icu.id}").status_code == 200


def test_pages_render_for_each_role(client):
    for name, paths in [("%Group CEO%", ["/access", "/inbox", "/coordinator"]),
                        ("Dr. Northside Director%", ["/access", "/changes", "/inbox"]),
                        ("Dr. Emergency HOD (Northside)%", ["/inbox"]),
                        ("K. Das%", ["/command", "/inbox"])]:
        login(client, u(name))
        for p in paths:
            assert client.get(p).status_code == 200, (name, p)
    hod = u("Dr. Emergency HOD (Northside)%")
    login(client, hod)
    assert client.get("/", follow_redirects=False).headers["location"] == f"/team/{hod.unit_id}"
    page = client.get(f"/team/{hod.unit_id}").text
    assert "importance" in page.lower() and "Team" in page
    assert client.get(f"/weights/{hod.unit_id}").status_code == 200


# ---------------------------------------------------------------- coordinator

def test_coordinator_digest_and_change_review(client):
    login(client, u("Dr. Northside Director%"))
    d = client.get("/api/coordinator/digest").json()
    assert d["provider"] == "simulated" and any(c["kind"] == "decision" for c in d["cards"])
    for c in d["cards"]:
        assert all(a["type"] in ai.ALLOWED_ACTIONS for a in c["actions"])
    cr = one(select(ChangeRequest).where(ChangeRequest.reason.like("Cath lab%")))
    r = client.get(f"/api/coordinator/change/{cr.id}").json()
    text = r["cards"][0]["text"]
    assert "would" in text and "inflation" in text
    assert one(select(ChangeRequest).where(ChangeRequest.id == cr.id)).status == "pending"  # it never decides
    assert one(select(AiSuggestion).where(AiSuggestion.task == "review_change")) is not None


def test_coordinator_respects_scope_and_staff_get_tasks(client):
    login(client, u("Sr. Priya (Northside Emergency)%"))
    d = client.get("/api/coordinator/digest").json()
    assert any("question" in c["title"].lower() for c in d["cards"])
    kpi = one(select(Kpi))
    assert client.get(f"/api/coordinator/kpi/{kpi.id}").status_code == 403
    login(client, u("Dr. Riverbend Director%"))
    lake_er = unit("Emergency", "Lakeview Hospital")
    k = one(select(Kpi).where(Kpi.unit_id == lake_er.id))
    assert client.get(f"/api/coordinator/kpi/{k.id}").status_code == 403


def test_coordinator_explain_and_triage(client):
    login(client, u("Dr. Northside Director%"))
    er = unit("Emergency", "Northside Hospital")
    d2b = one(select(Kpi).where(Kpi.unit_id == er.id, Kpi.code == "ER-01"))
    r = client.get(f"/api/coordinator/kpi/{d2b.id}").json()
    assert "not proven causes" in r["cards"][0]["text"] and any(a["type"] == "ask" for a in r["cards"][0]["actions"])
    t = client.post("/api/coordinator/triage", json={"text": "Patient had cardiac arrest in waiting area"}).json()
    assert t["headline"] == "P1"


def test_model_output_guardrails():
    class Fake(ai.OpenAICompatibleProvider):
        def __init__(self, reply):
            super().__init__("http://x", "fake")
            self.reply = reply

    reader = User(name="Dr. X", role="director")
    facts, draft = {"grade": 71.0}, "Grade is 71."
    import json as _json
    import urllib.request

    def run(reply):
        p = Fake(reply)
        orig = urllib.request.urlopen

        class R:
            def __enter__(self):
                import io
                return io.StringIO(_json.dumps({"choices": [{"message": {"content": reply}}]}))

            def __exit__(self, *a):
                return False
        urllib.request.urlopen = lambda *a, **k: R()
        try:
            return p.word(reader, "digest", facts, draft)
        finally:
            urllib.request.urlopen = orig

    assert run("The grade is 71 this month.") == "The grade is 71 this month."
    assert run("I have approved the request; grade is 71.") == draft  # claims a forbidden action
    assert run("The grade is 64.") == draft  # invents a number

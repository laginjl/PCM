"""Every write route, tried by every role, against the seeded demo group.

The expected answers are written out by hand from the agreed permission table
(README, "Permissions"). The target is Northside Emergency throughout.
"""
from datetime import date, datetime, timedelta

import pytest
from helpers import add, login, q, user
from sqlalchemy import select

from pcm.models import Action, ChangeRequest, Entry, Flag, Incident, Kpi, Unit

PEOPLE = {
    "ceo": "A. Rao (Group CEO)",
    "auditor": "K. Das (Group Auditor)",
    "director": "Dr. Northside Director",
    "quality": "Northside Quality Head",
    "hod": "Dr. Emergency HOD (Northside)",
    "reviewer": "Emergency Reviewer (Northside)",
    "owner": "Sr. Priya (Northside Emergency)",
}

ALLOWED = {
    "entry.write": {"owner", "reviewer", "hod"},
    "incident.report": {"owner", "reviewer", "hod", "quality", "director", "ceo"},
    "incident.step": {"hod", "quality", "director"},
    "flag.raise": {"director", "ceo", "quality"},
    "flag.answer": {"hod"},
    "action.create": {"hod", "quality", "director"},
    "action.advance": {"hod", "quality", "director"},
    "change.propose": {"hod", "quality"},
    "change.decide": {"director", "ceo"},
    "source_check": {"reviewer", "hod", "quality"},
    "audit.view": {"director", "ceo", "quality", "auditor"},
}


def northside_er():
    north = q(select(Unit).where(Unit.name == "Northside Hospital"))[0]
    return q(select(Unit).where(Unit.name == "Emergency", Unit.parent_id == north.id))[0]


def lakeview_er():
    lake = q(select(Unit).where(Unit.name == "Lakeview Hospital"))[0]
    return q(select(Unit).where(Unit.name == "Emergency", Unit.parent_id == lake.id))[0]


def er_kpi(unit, code="ER-05"):
    return q(select(Kpi).where(Kpi.unit_id == unit.id, Kpi.code == code))[0]


def anita():
    return user("Sr. Anita (Northside Emergency)")


def attempt(c, action):
    """Perform ``action`` on Northside Emergency as whoever is signed in."""
    er = northside_er()
    now = datetime.now().replace(microsecond=0)
    if action == "entry.write":
        kpi = q(select(Kpi).where(Kpi.unit_id == er.id, Kpi.owner_id == user(PEOPLE["owner"]).id))[0]
        return c.post("/entries", data={"unit_id": er.id, "kpi_id": kpi.id, "entry_date": date.today().isoformat(),
                                        "case_ref": "T-1", "value": "5"}, follow_redirects=False)
    if action == "incident.report":
        return c.post("/incidents", data={"unit_id": er.id, "priority": "P3", "title": "Test",
                                          "occurred_at": now.isoformat()}, follow_redirects=False)
    if action == "incident.step":
        [iid] = add(Incident(unit_id=er.id, priority="P1", title="Test", reported_by_id=anita().id,
                             reported_at=now, occurred_at=now - timedelta(hours=1)))
        return c.post(f"/incidents/{iid}/contain", follow_redirects=False)
    if action == "flag.raise":
        return c.post("/flags", data={"unit_id": er.id, "question": "Why?"}, follow_redirects=False)
    if action == "flag.answer":
        [fid] = add(Flag(unit_id=er.id, raised_by_id=user(PEOPLE["ceo"]).id, raised_at=now, question="Why?"))
        return c.post(f"/flags/{fid}/answer", data={"answer": "Because."}, follow_redirects=False)
    if action == "action.create":
        return c.post("/actions", data={"unit_id": er.id, "title": "Fix", "owner_id": anita().id,
                                        "due_date": date.today().isoformat()}, follow_redirects=False)
    if action == "action.advance":
        [aid] = add(Action(unit_id=er.id, title="Fix", owner_id=anita().id, due_date=date.today()))
        return c.post(f"/actions/{aid}/advance", follow_redirects=False)
    if action == "change.propose":
        return c.post("/changes", data={"unit_id": er.id, "kind": "kpi_target", "kpi_id": er_kpi(er).id,
                                        "new_value": "92", "reason": "Test"}, follow_redirects=False)
    if action == "change.decide":
        kpi = er_kpi(er)
        [cid] = add(ChangeRequest(unit_id=er.id, kind="kpi_target", kpi_id=kpi.id, old_value={"target": kpi.target},
                                  new_value={"target": 92.0}, reason="Test",
                                  proposed_by_id=user("M. Iyer (Group Quality)").id, proposed_at=now))
        return c.post(f"/changes/{cid}/approve", follow_redirects=False)
    if action == "source_check":
        [eid] = add(Entry(kpi_id=er_kpi(er).id, period=now.strftime("%Y-%m"), entry_date=now.date(), value=5.0,
                          entered_by_id=anita().id, entered_at=now))
        return c.post(f"/source-check/{eid}", data={"matches": "yes"}, follow_redirects=False)
    if action == "audit.view":
        return c.get("/audit")
    raise AssertionError(action)


def test_table_covers_every_action():
    from pcm import permissions
    assert set(ALLOWED) == set(permissions.ALLOWED)


@pytest.mark.parametrize("action", sorted(ALLOWED))
@pytest.mark.parametrize("role", sorted(PEOPLE))
def test_every_role_on_every_route(client, role, action):
    login(client, user(PEOPLE[role]))
    r = attempt(client, action)
    expected = (200 if action == "audit.view" else 303) if role in ALLOWED[action] else 403
    assert r.status_code == expected, (role, action, r.text[:200])


def test_action_owner_can_advance_own_action(client):
    owner = user(PEOPLE["owner"])
    [aid] = add(Action(unit_id=northside_er().id, title="Fix", owner_id=owner.id, due_date=date.today()))
    login(client, owner)
    assert client.post(f"/actions/{aid}/advance", follow_redirects=False).status_code == 303
    assert q(select(Action).where(Action.id == aid))[0].stage == "analyse"


# ---- one regression test per gap found in the review (G1-G5)

def test_g1_incident_cannot_link_another_units_entry_or_kpi(client):
    login(client, user(PEOPLE["hod"]))
    er, lake = northside_er(), lakeview_er()
    foreign_entry = q(select(Entry).where(Entry.kpi_id == er_kpi(lake).id))[0]
    base = {"unit_id": er.id, "priority": "P3", "title": "Test", "occurred_at": "2026-12-01T10:00"}
    assert client.post("/incidents", data={**base, "entry_id": foreign_entry.id}).status_code == 400
    assert client.post("/incidents", data={**base, "kpi_id": er_kpi(lake).id}).status_code == 400
    assert client.post("/incidents", data={**base, "kpi_id": "abc"}).status_code == 400
    assert client.post("/incidents", data={**base, "occurred_at": "yesterday"}).status_code == 400
    own = q(select(Entry).where(Entry.kpi_id == er_kpi(er).id))[0]
    r = client.post("/incidents", data={**base, "entry_id": own.id, "kpi_id": er_kpi(er).id}, follow_redirects=False)
    assert r.status_code == 303


def test_g2_flag_cannot_name_another_units_kpi(client):
    login(client, user(PEOPLE["director"]))
    r = client.post("/flags", data={"unit_id": northside_er().id, "question": "Why?", "kpi_id": er_kpi(lakeview_er()).id})
    assert r.status_code == 400


def test_g3_action_owner_must_be_in_scope(client):
    login(client, user(PEOPLE["hod"]))
    er = northside_er()
    lake_nurse = user("Sr. Priya (Lakeview Emergency)")
    base = {"unit_id": er.id, "title": "Fix", "due_date": "2026-12-31"}
    assert client.post("/actions", data={**base, "owner_id": lake_nurse.id}).status_code == 400
    assert client.post("/actions", data={**base, "owner_id": user(PEOPLE["auditor"]).id}).status_code == 400
    assert client.post("/actions", data={**base, "owner_id": 999999}).status_code == 400
    assert client.post("/actions", data={**base, "owner_id": anita().id, "kpi_id": er_kpi(lakeview_er()).id}).status_code == 400
    assert client.post("/actions", data={**base, "owner_id": anita().id, "due_date": "soon"}).status_code == 400
    # a manager above the department may own it
    r = client.post("/actions", data={**base, "owner_id": user(PEOPLE["director"]).id}, follow_redirects=False)
    assert r.status_code == 303


def test_g4_auditor_cannot_advance_actions(client):
    [aid] = add(Action(unit_id=northside_er().id, title="Fix", owner_id=anita().id, due_date=date.today()))
    login(client, user(PEOPLE["auditor"]))
    assert client.post(f"/actions/{aid}/advance").status_code == 403
    assert q(select(Action).where(Action.id == aid))[0].stage == "calibrate"


def test_g5_change_cannot_target_another_hospitals_kpi(client):
    login(client, user(PEOPLE["hod"]))
    lake_kpi = er_kpi(lakeview_er())
    before = lake_kpi.target
    r = client.post("/changes", data={"unit_id": northside_er().id, "kind": "kpi_target", "kpi_id": lake_kpi.id,
                                      "new_value": "1", "reason": "Test"})
    assert r.status_code == 400
    assert q(select(ChangeRequest)) == []
    assert q(select(Kpi).where(Kpi.id == lake_kpi.id))[0].target == before


def test_g5_change_input_errors_are_400_not_500(client):
    login(client, user(PEOPLE["hod"]))
    er = northside_er()
    base = {"unit_id": er.id, "reason": "Test"}
    assert client.post("/changes", data={**base, "kind": "kpi_target", "new_value": "92"}).status_code == 400
    assert client.post("/changes", data={**base, "kind": "kpi_target", "kpi_id": er_kpi(er).id,
                                         "new_value": "lots"}).status_code == 400
    assert client.post("/changes", data={**base, "kind": "pillar_weights", "new_value": "safety"}).status_code == 400
    assert client.post("/changes", data={**base, "kind": "pillar_weights", "new_value": "safety=x"}).status_code == 400


# ---- the UI shows a form only to roles the server would accept it from

UI_MARKERS = {  # action -> text that only appears with the form or button for it
    "incident.report": ">Report incident</a>",
    "flag.raise": ">Raise flag</button>",
    "action.create": ">Add action</button>",
    "action.advance": ">Next stage</button>",
    "change.propose": "Propose a change to department weights",
    "entry.write": ">Entry grid</a>",
    "audit.view": ">Audit log</a>",
}


@pytest.mark.parametrize("role", sorted(PEOPLE))
def test_ui_matches_server(client, role):
    er = northside_er()
    add(Action(unit_id=er.id, title="Fix", owner_id=anita().id, due_date=date.today()))
    login(client, user(PEOPLE[role]))
    page = client.get(f"/unit/{er.id}").text
    for action, marker in UI_MARKERS.items():
        assert (marker in page) == (role in ALLOWED[action]), (role, action)


# ---- G6: the audit log is limited to the viewer's scope

def test_g6_audit_log_is_scoped(client):
    north_hod, lake_hod = user("Dr. Emergency HOD (Northside)"), user("Dr. Emergency HOD (Lakeview)")
    for u in (north_hod, lake_hod):
        login(client, u)
    login(client, user(PEOPLE["director"]))
    for path in ("/audit", "/audit.csv"):
        text = client.get(path).text
        assert north_hod.name in text and lake_hod.name not in text, path
        assert "seed" not in text  # group-wide events are for group-level users
    login(client, user(PEOPLE["ceo"]))
    for path in ("/audit", "/audit.csv"):
        text = client.get(path).text
        assert north_hod.name in text and lake_hod.name in text and "seed" in text, path


def test_every_audit_event_from_a_route_names_its_unit(client):
    from pcm.models import AuditEvent
    for role in ("owner", "hod", "director"):
        login(client, user(PEOPLE[role]))
        for action in ("entry.write", "incident.report", "action.create", "change.propose"):
            attempt(client, action)
    rows = q(select(AuditEvent).where(AuditEvent.action != "seed"))
    assert rows and all(r.unit_id is not None for r in rows)


# ---- G7: cross-site requests are refused; G8: no silent default secret

def test_g7_cross_site_posts_are_refused(client):
    hod = user(PEOPLE["hod"])
    for headers in ({"Origin": "https://evil.example"}, {"Origin": "null"},
                    {"Referer": "https://evil.example/page"}):
        assert client.post("/login", data={"user_id": hod.id}, headers=headers).status_code == 403, headers
    for headers in ({"Origin": "http://testserver"}, {"Referer": "http://testserver/login"}, {}):
        r = client.post("/login", data={"user_id": hod.id}, headers=headers, follow_redirects=False)
        assert r.status_code == 303, headers
    assert client.get("/brief", headers={"Origin": "https://evil.example"}).status_code == 200  # reads are not blocked


def test_g7_session_cookie_is_same_site_strict(client):
    r = client.post("/login", data={"user_id": user(PEOPLE["hod"]).id}, follow_redirects=False)
    assert "samesite=strict" in r.headers["set-cookie"].lower()


def test_g7_trusted_hosts_from_environment():
    from pcm.app import trusted_hosts
    assert trusted_hosts({"PCM_TRUSTED_HOSTS": "Gate.Example.org, 10.0.0.5:8443"}) == {"gate.example.org", "10.0.0.5:8443"}
    assert trusted_hosts({}) == set()


def test_g8_secret_fails_closed_outside_dev():
    from pcm.app import DEV_SECRET, session_secret
    with pytest.raises(RuntimeError):
        session_secret({})
    with pytest.raises(RuntimeError):
        session_secret({"PCM_SECRET": "short"})
    with pytest.raises(RuntimeError):
        session_secret({"PCM_SECRET": DEV_SECRET})
    key = "k" * 40
    assert session_secret({"PCM_SECRET": key}) == key
    assert session_secret({"PCM_ENV": "dev"}) == DEV_SECRET
    assert session_secret({"PCM_ENV": "dev", "PCM_SECRET": key}) == key


def test_entry_rows_must_be_complete(client):
    """Uneven form lists used to be paired up by zip(), silently dropping the extra values."""
    owner = user(PEOPLE["owner"])
    er = northside_er()
    kpi = q(select(Kpi).where(Kpi.unit_id == er.id, Kpi.owner_id == owner.id))[0]
    login(client, owner)
    before = len(q(select(Entry)))
    r = client.post("/entries", data={"unit_id": er.id, "kpi_id": [kpi.id, kpi.id], "entry_date": ["2026-12-08"],
                                      "case_ref": ["A", "B"], "value": ["5", "6"]})
    assert r.status_code == 400
    assert len(q(select(Entry))) == before

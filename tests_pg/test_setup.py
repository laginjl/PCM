"""Setting up a hospital: who may, what it changes, and that the past stays as it was."""
import pytest
from sqlalchemy import select

from precisiongate import clock
from precisiongate.models import (
    Indicator,
    Judgement,
    Kpi,
    Licence,
    Unit,
    UnitActivity,
    User,
    WeightSet,
)
from precisiongate.services import (
    access,
    changes,
    compute,
    cycle,
    evidence,
    gate,
    setup,
)
from precisiongate.services.errors import Forbidden, RuleError

NOW, NEXT = "2026-11", "2026-12"
WHY = "The board asked for this in its last meeting."
SPEC = {"name": "Pain score written down", "definition": "Patients whose pain score is written at triage.", "relevance": "Pain is often missed.", "pillar": "experience",
        "kind": "proportion", "better": "higher", "numerator": "With a score", "denominator": "All patients", "floor": "60", "target": "90", "source_system": "Triage sheet",
        "minimum_volume": "20", "chart": "p", "risk_adjustment": "None needed, a process"}


def past(db):
    return {(j.unit_id, j.period): j.inputs_hash for j in db.scalars(select(Judgement).where(Judgement.current))}


def ask(db, user, kind, unit, new):
    r = changes.propose(db, user, kind, unit, new, WHY)
    db.flush()
    return r


def approve(db, user, r):
    changes.decide(db, user, r, True, "Seen and agreed")
    db.flush()


@pytest.fixture
def city(db):
    return db.scalar(select(Unit).where(Unit.level == "hospital", Unit.name.contains("City")))


@pytest.fixture
def group(db):
    return db.scalar(select(Unit).where(Unit.level == "group"))


@pytest.fixture
def two(db, who, city):
    d = who["director.city"]
    return [setup.add_person(db, d, n, "Nurse", x, "staff", city.children[0])[0] for n, x in (("Asha Pinto", "asha"), ("Ravi Bose", "ravi"))]


CASES = [("hospital_new", "ceo", "gquality"), ("unit_new", "director.city", "gquality"), ("unit_close", "director.city", "gquality"), ("unit_activity", "director.city", "gquality"),
         ("indicator", "quality.city", "director.city"), ("core_indicator", "gquality", "council"), ("group_standard", "gquality", "ceo"), ("group_weights", "ceo", "gquality"),
         ("licence", "quality.city", "director.city")]


def example(db, kind, who, city, group, two):
    lab = next(u for u in city.children if u.name == "Laboratory")
    core = db.scalar(select(Indicator).where(Indicator.core, Indicator.template == "Emergency"))
    s = compute.Cycle(db, 1, NEXT).standards[core.id, None]
    return {
        "hospital_new": (group, {"name": "Lakeside Hospital", "template": "hospital_trust", "activity": "900"}),
        "unit_new": (city, {"name": "Second Emergency", "template": "Emergency", "activity": "300", "owner": two[0].id, "enterer": two[1].id}),
        "unit_close": (lab, {}), "unit_activity": (lab, {"activity": "500"}),
        "indicator": (lab, SPEC | {"enterer": who["staff.laboratory.city"].id}), "core_indicator": (group, SPEC | {"template": "Emergency"}),
        "group_standard": (group, {"indicator_id": core.id, "floor": s.floor, "target": (s.floor + s.target) / 2}),
        "group_weights": (group, {"template": "Emergency", "clinical": "32", "safety": "35", "operations": "13", "finance": "10", "experience": "10"}),
        "licence": (city, {"name": "Fire safety certificate", "authority": "Fire department", "valid_to": "2028-01-31", "reference": "FS 2210"}),
    }[kind]


@pytest.mark.parametrize("kind,proposer,decider", CASES)
def test_only_the_named_roles_and_never_the_same_person(db, who, city, group, two, kind, proposer, decider):
    unit, new = example(db, kind, who, city, group, two)
    before = past(db)
    group_name = changes.KINDS[kind][1]
    for login, u in who.items():
        if not access.can(u, group_name + ".propose", unit):
            with pytest.raises(Forbidden):
                changes.propose(db, u, kind, unit, new, WHY)
        assert login != "it" or not access.can(u, group_name + ".propose", unit)
    r = ask(db, who[proposer], kind, unit, new)
    with pytest.raises(RuleError, match="already waiting"):
        changes.propose(db, who[proposer], kind, unit, new, WHY)
    for u in who.values():
        if u is who[proposer] or not access.can(u, group_name + ".decide", unit):
            with pytest.raises((Forbidden, RuleError)):
                changes.decide(db, u, r, True, "Trying anyway")
    assert r.status == "pending"
    approve(db, who[decider], r)
    assert r.effective_cycle == (NOW if kind == "licence" else NEXT)
    cycle.refresh(db, 1, NOW)
    assert past(db) == before  # nothing that was already worked out has moved


def test_a_refused_proposal_writes_nothing(db, who, group):
    n = len(db.scalars(select(Unit)).all())
    r = ask(db, who["ceo"], "hospital_new", group, {"name": "Lakeside Hospital", "template": "hospital_trust", "activity": "900"})
    changes.decide(db, who["gquality"], r, False, "Not this year")
    assert len(db.scalars(select(Unit)).all()) == n


def test_a_new_department_starts_complete_and_only_next_cycle(db, who, city, group, two):
    r = ask(db, who["director.city"], "unit_new", *example(db, "unit_new", who, city, group, two))
    approve(db, who["gquality"], r)
    u = db.scalar(select(Unit).where(Unit.name == "Second Emergency"))
    old = next(x for x in city.children if x.name == "Emergency")
    now, coming = compute.Cycle(db, 1, NOW), compute.Cycle(db, 1, NEXT)
    assert not [k for k in now.kpis if k.unit_id == u.id]
    mine = [k for k in coming.kpis if k.unit_id == u.id]
    assert {k.indicator_id for k in mine} == {k.indicator_id for k in coming.kpis if k.unit_id == old.id and k.indicator.core}
    for k in mine:
        assert len({k.enterer_id, k.owner_id, k.reviewer_id, k.approver_id}) == 4
    assert coming.activity(city) == now.activity(city) + 300
    assert access.can(two[0], "judgement.sign", u) and access.can(two[1], "evidence.enter", u)


def test_the_same_person_cannot_own_and_enter(db, who, city, group, two):
    unit, new = example(db, "unit_new", who, city, group, two)
    with pytest.raises(RuleError, match="different"):
        changes.propose(db, who["director.city"], "unit_new", unit, new | {"enterer": new["owner"]}, WHY)


def test_a_closed_department_leaves_and_its_history_stays(db, who, city, group, two, monkeypatch):
    lab, new = example(db, "unit_close", who, city, group, two)
    history = [k for k in past(db) if k[0] == lab.id]
    approve(db, who["gquality"], ask(db, who["director.city"], "unit_close", lab, new))
    assert lab.id not in {k.unit_id for k in compute.Cycle(db, 1, NEXT).kpis} and lab.id in {k.unit_id for k in compute.Cycle(db, 1, NOW).kpis}
    monkeypatch.setenv("PG_FIXED_NOW", "2027-01-20T10:00:00")
    cycle.refresh(db, 1, NEXT)
    assert compute.judgement(db, lab, NEXT) is None and [k for k in past(db) if k[0] == lab.id] == history


def test_a_unit_cannot_take_an_open_event_with_it(db, who, unit):
    with pytest.raises(RuleError, match="open event or a breach"):
        changes.propose(db, who["director.riverside"], "unit_close", unit("Emergency", "Riverside"), {}, WHY)


def test_new_activity_does_not_rewrite_an_old_month(db, who, city, group, two):
    lab, new = example(db, "unit_activity", who, city, group, two)
    was = compute.Cycle(db, 1, NOW).activity(lab)
    approve(db, who["gquality"], ask(db, who["director.city"], "unit_activity", lab, new))
    assert compute.Cycle(db, 1, NOW).activity(lab) == was and compute.Cycle(db, 1, NEXT).activity(lab) == 500
    assert db.scalar(select(UnitActivity).where(UnitActivity.unit_id == city.id)).activity == compute.Cycle(db, 1, NOW).activity(city) + 500 - was


def test_a_local_indicator_counts_at_home_and_never_between_hospitals(db, who, city, group, two, monkeypatch):
    lab, new = example(db, "indicator", who, city, group, two)
    approve(db, who["director.city"], ask(db, who["quality.city"], "indicator", lab, new))
    k = db.scalar(select(Kpi).where(Kpi.unit_id == lab.id).order_by(Kpi.id.desc()))
    fig = {"numerator": "80", "denominator": "100"}
    with pytest.raises(RuleError):
        evidence.submit(db, who["staff.laboratory.city"], k, NOW, fig, "Sheet")
    monkeypatch.setenv("PG_FIXED_NOW", "2027-01-20T10:00:00")
    evidence.submit(db, who["staff.laboratory.city"], k, NEXT, fig, "Sheet")
    cycle.refresh(db, 1, NEXT)
    keys = {s.view: {i["key"] for i in s.inputs["items"]} for s in compute.judgement(db, lab, NEXT).scores}
    extra = keys["management"] - keys["league"]
    assert len(extra) == 1 and keys["league"] < keys["management"]


def test_a_core_indicator_reaches_every_department_of_its_kind(db, who, group):
    approve(db, who["council"], ask(db, who["gquality"], "core_indicator", group, SPEC | {"template": "Emergency"}))
    rows = [k for k in compute.Cycle(db, 1, NEXT).kpis if k.indicator.spec.name == SPEC["name"]]
    assert {k.unit_id for k in rows} == {u.id for u in db.scalars(select(Unit).where(Unit.template == "Emergency"))} and all(k.enterer_id is None for k in rows)


@pytest.mark.parametrize("change,words", [({"safety": "20", "clinical": "47"}, "Safety"), ({"finance": "0", "clinical": "42"}, "above zero"), ({"finance": "11"}, "100%")])
def test_group_weights_keep_the_charter_limits(db, who, group, change, words):
    base = {"template": "Emergency", "clinical": "32", "safety": "35", "operations": "13", "finance": "10", "experience": "10"}
    with pytest.raises(RuleError, match=words):
        changes.propose(db, who["ceo"], "group_weights", group, base | change, WHY)
    assert not db.scalar(select(WeightSet).where(WeightSet.version > 1, WeightSet.template == "Emergency"))


def test_a_confirmed_renewal_clears_a_lapsed_licence_but_not_the_past(db, who, city):
    old = db.scalar(select(Licence).where(Licence.unit_id == city.id))
    from datetime import date
    old.valid_to = date(2026, 12, 1)
    db.flush()
    f = compute.frame_for(db, 1, NOW)
    lapsed = lambda: [x for x in gate.facts(db, 1, NOW, clock.now(), f).get(city.id, []) if x.status == "breach"]
    assert lapsed()
    r = ask(db, who["quality.city"], "licence", city, {"licence_id": str(old.id), "valid_to": "2028-12-01", "reference": "Renewal 88"})
    assert lapsed()  # a proposal clears nothing
    approve(db, who["director.city"], r)
    assert not lapsed()
    with pytest.raises(RuleError, match="not been renewed"):
        changes.propose(db, who["quality.city"], "licence", city, {"licence_id": str(old.id), "valid_to": "2029-12-01", "reference": "Again"}, WHY)


def test_access_is_given_only_by_the_right_person(db, who, city, group):
    ward = city.children[0]
    for login in ("ceo", "director.riverside", "hod.emergency.city", "it", "gquality"):
        with pytest.raises(Forbidden):
            setup.add_person(db, who[login], "Asha Pinto", "Nurse", f"asha.{login}", "staff", ward)
    with pytest.raises(Forbidden):
        setup.add_person(db, who["director.city"], "Asha Pinto", "Director", "asha", "hospital_director", city)
    with pytest.raises(RuleError, match="taken"):
        setup.add_person(db, who["director.city"], "Asha Pinto", "Nurse", "ceo", "staff", ward)


def test_naming_an_owner_moves_the_indicators_and_needs_the_role(db, who, city, unit, two):
    u = unit("Emergency", "City")
    with pytest.raises(RuleError, match="already has that role"):
        setup.set_owner(db, who["director.city"], u, two[0].id)
    access.grant(db, who["director.city"], two[0], "hod", u)
    for login in ("ceo", "director.riverside", "quality.city"):
        with pytest.raises(Forbidden):
            setup.set_owner(db, who[login], u, two[0].id)
    setup.set_owner(db, who["director.city"], u, two[0].id)
    assert {k.owner_id for k in db.scalars(select(Kpi).where(Kpi.unit_id == u.id))} == {two[0].id}


def test_the_people_of_an_indicator_stay_four(db, who, kpi):
    k = next(k for k in db.scalars(select(Kpi)) if k.enterer is who["staff.emergency.city"])
    access.grant(db, who["director.city"], who["quality.city"], "staff", k.unit)
    with pytest.raises(RuleError, match="different"):
        setup.set_people(db, who["director.city"], k, str(who["quality.city"].id), str(who["quality.city"].id))
    with pytest.raises(Forbidden):
        setup.set_people(db, who["ceo"], k, str(who["staff.emergency.city"].id), str(who["quality.city"].id))


def test_a_password_reset_needs_authority_over_every_role(db, who):
    first = setup.reset_password(db, who["director.city"], who["staff.emergency.city"])
    assert len(first) > 15 and who["staff.emergency.city"].must_change
    for actor, target in (("director.city", "ceo"), ("ceo", "staff.emergency.city"), ("it", "ceo"), ("director.city", "director.city"), ("director.city", "staff.emergency.riverside")):
        with pytest.raises(Forbidden):
            setup.reset_password(db, who[actor], who[target])


def test_setup_progress_counts_what_is_stored(db, who, group, city):
    assert all(s["done"] >= s["of"] for s in setup.progress(db, city, NOW))
    approve(db, who["gquality"], ask(db, who["ceo"], "hospital_new", group, {"name": "Lakeside Hospital", "template": "hospital_trust", "activity": "900"}))
    h = db.scalar(select(Unit).where(Unit.name == "Lakeside Hospital"))
    assert not any(s["done"] >= s["of"] for s in setup.progress(db, h, NOW))
    p, _ = setup.add_person(db, who["ceo"], "Meera Shah", "Hospital director", "meera", "hospital_director", h)
    setup.set_owner(db, who["ceo"], h, p.id)
    assert setup.progress(db, h, NOW)[0]["done"] == 1
    assert isinstance(p, User)

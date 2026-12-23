"""Rules of authority, evidence, change, improvement and history, on the synthetic group."""
import pytest
from sqlalchemy import select, text

from precisiongate.models import (
    CareAction,
    ChangeRequest,
    CriticalEvent,
    CriticalRequirement,
    Evidence,
    GiItem,
    Judgement,
    Licence,
    Score,
    Validation,
    WeightSet,
)
from precisiongate.services import (
    access,
    audit,
    changes,
    compute,
    cycle,
    events,
    evidence,
    intelligence,
    judging,
)
from precisiongate.services.errors import Forbidden, RuleError

P = "2026-11"
FIG = {"numerator": "190", "denominator": "220"}


def at(monkeypatch, when):
    monkeypatch.setenv("PG_FIXED_NOW", when)


def score(db, u, view="league"):
    db.expire_all()
    return next(s for s in compute.judgement(db, u, P).scores if s.view == view)


def test_every_stored_score_can_be_rebuilt_and_a_change_shows(db):
    rows = db.scalars(select(Score)).all()
    assert len(rows) > 500
    assert all(compute.matches(s, compute.Frame.from_dict(s.judgement.frame.constants)) for s in rows)
    s = next(s for s in rows if s.grade)
    s.grade += 1
    assert not compute.matches(s, compute.frame_for(db, 1, P))


def test_a_second_run_changes_nothing(db):
    assert cycle.refresh(db, 1) == 0


def test_tampering_with_the_frame_stops_scoring(db):
    f = compute.frame_row(db, 1, P)
    f.constants = f.constants | {"on_track": .5}
    with pytest.raises(RuleError, match="fingerprint"):
        compute.run(db, 1, P)


def test_audit_chain_shows_edits_and_removals(db):
    assert audit.verify(db, 1)[1] is None
    db.execute(text("update audit_events set detail = '{}' where id = 40"))
    db.expire_all()
    assert audit.verify(db, 1) == (39, 40)
    db.rollback()
    db.execute(text("delete from audit_events where id = 50"))
    db.expire_all()
    assert audit.verify(db, 1)[1] == 51


# ------------------------------------------------------------------ evidence

def test_entry_then_check_by_another_person(db, who, kpi, unit):
    k, staff, quality = kpi("HH", "Internal Medicine", "Riverside"), who["staff.internal.riverside"], who["quality.riverside"]
    before = score(db, unit("Internal Medicine", "Riverside")).received
    e = evidence.submit(db, staff, k, P, FIG, "Audit register page 4")
    cycle.refresh(db, 1)
    j = compute.judgement(db, k.unit, P)
    assert e.validations[-1].trust_tier == 3 and j.revision == 2 and score(db, k.unit).received == before + 1
    with pytest.raises(Forbidden):
        evidence.verify(db, staff, e, True, "")
    with pytest.raises(Forbidden):
        evidence.verify(db, who["quality.city"], e, True, "")
    evidence.verify(db, quality, e, True, "Matches")
    cycle.refresh(db, 1)
    assert compute.judgement(db, k.unit, P).revision == 3
    with pytest.raises(RuleError, match="already"):
        evidence.verify(db, quality, e, True, "")


def test_a_correction_adds_and_needs_a_reason(db, who, kpi):
    k, staff = kpi("HH", "Emergency", "City"), who["staff.emergency.city"]
    n = len(db.scalars(select(Evidence).where(Evidence.kpi_id == k.id)).all())
    with pytest.raises(RuleError, match="reason"):
        evidence.submit(db, staff, k, P, FIG, "Register")
    old = evidence.newest(db, k, P)
    e = evidence.submit(db, staff, k, P, FIG, "Register", "Two audit sheets were missed")
    assert e.supersedes_id == old.id and len(db.scalars(select(Evidence).where(Evidence.kpi_id == k.id)).all()) == n + 1


def test_a_figure_sent_back_does_not_count(db, who, kpi):
    k = kpi("HH", "Internal Medicine", "Riverside")
    e = evidence.submit(db, who["staff.internal.riverside"], k, P, FIG, "Register")
    with pytest.raises(RuleError, match="why"):
        evidence.verify(db, who["quality.riverside"], e, False, "")
    evidence.verify(db, who["quality.riverside"], e, False, "Register shows 180")
    assert k.id not in compute.latest_evidence(db, [k.id], P)


@pytest.mark.parametrize("raw", [{"numerator": "230", "denominator": "220"}, {"numerator": "-1", "denominator": "9"}, {"numerator": "x", "denominator": "9"},
                                 {"numerator": "1.5", "denominator": "9"}, {"numerator": "nan", "denominator": "9"}, {}, {"numerator": "1", "denominator": "0"}])
def test_implausible_figures_are_refused(db, who, kpi, raw):
    with pytest.raises(RuleError):
        evidence.submit(db, who["staff.internal.riverside"], kpi("HH", "Internal Medicine", "Riverside"), P, raw, "Register")


def test_only_the_assigned_person_and_open_periods(db, who, kpi):
    k = kpi("HH", "Internal Medicine", "Riverside")
    for login in ("staff.emergency.riverside", "hod.internal.riverside", "ceo", "it", "auditor"):
        with pytest.raises(Forbidden):
            evidence.submit(db, who[login], k, P, FIG, "Register")
    for period in ("2026-12", "2026-08"):
        with pytest.raises(RuleError):
            evidence.submit(db, who["staff.internal.riverside"], k, period, FIG, "Register")


def test_import_is_idempotent_and_never_replaces_a_person(db, kpi):
    k = kpi("CLAIM", "Billing and Claims", "City")
    old = evidence.newest(db, k, P)
    assert evidence.ingest(db, k, P, old.content, "Billing system", "again") is None
    assert evidence.ingest(db, k, P, {"numerator": 400, "denominator": 480}, "Billing system", "fix").supersedes_id == old.id
    with pytest.raises(RuleError, match="never replaces"):
        evidence.ingest(db, kpi("HH", "Emergency", "City"), P, {"numerator": 1, "denominator": 480}, "Feed", "x")


# ---------------------------------------------------------------------- gate

def test_gate_follows_the_clock(db, who, unit, monkeypatch):
    u, hod, q = unit("Laboratory", "City"), who["hod.laboratory.city"], who["quality.city"]
    from precisiongate import clock
    e = events.report(db, who["staff.laboratory.city"], u, "Critical result not told", "", clock.now(), True)
    cycle.refresh(db, 1)
    before = score(db, u)
    assert before.judgement.gate == "open" and before.grade
    at(monkeypatch, "2026-12-23T11:00:00")
    cycle.refresh(db, 1)
    assert score(db, u).judgement.gate == "breach"
    assert compute.judgement(db, unit("Nirvaha Health Network"), P).breaches == 2
    events.contain(db, hod, e, "Clinician told, patient reviewed")
    cycle.refresh(db, 1)
    assert score(db, u).judgement.gate == "open"
    with pytest.raises(Forbidden):
        events.review(db, hod, e, "I reviewed my own work")
    events.review(db, q, e, "Phone list was out of date, now fixed")
    cycle.refresh(db, 1)
    assert score(db, u).judgement.gate == "clear" and score(db, u).grade == before.grade


def test_reporting_a_minor_event_never_touches_the_gate(db, who, unit):
    from precisiongate import clock
    u = unit("Laboratory", "City")
    events.report(db, who["staff.laboratory.city"], u, "Tube dropped, no harm", "", clock.now(), False, unnamed=True)
    assert cycle.refresh(db, 1) == 0
    e = db.scalars(select(CriticalEvent).order_by(CriticalEvent.id.desc())).first()
    assert e.reported_by_id is None


def test_a_lapsed_licence_is_a_breach(db, unit):
    u = unit("Laboratory", "City")
    lic = db.scalar(select(Licence).where(Licence.unit_id == u.id))
    from datetime import date
    lic.valid_to = date(2026, 12, 1)
    cycle.refresh(db, 1)
    assert score(db, u).judgement.breaches == 1


# --------------------------------------------------------------- change control

def test_nobody_approves_their_own_and_only_the_named_role_decides(db, who):
    r = db.scalar(select(ChangeRequest).where(ChangeRequest.kind == "weights"))
    for login in ("hod.emergency.city", "quality.city", "ceo", "director.riverside", "it", "staff.emergency.city", "gquality"):
        assert not changes.may_decide(who[login], r)
        with pytest.raises(RuleError):
            changes.decide(db, who[login], r, True, "Agreed")
    want = {"department_adjustment": "gquality", "hospital_adjustment": "board", "requirement": "council", "standard": "director.riverside", "weights": "director.city"}
    for r in db.scalars(select(ChangeRequest)):
        assert {n for n, u in who.items() if changes.may_decide(u, r)} == {want[r.kind]}


def test_approved_weights_apply_from_the_next_cycle_to_the_management_view_only(db, who, monkeypatch):
    r = db.scalar(select(ChangeRequest).where(ChangeRequest.kind == "weights"))
    changes.decide(db, who["director.city"], r, True, "Agreed for the winter")
    assert r.effective_cycle == "2026-12" and cycle.refresh(db, 1) == 0
    c = compute.Cycle(db, 1, "2026-12")
    assert c.weight_set(r.unit, "management").weights["operations"] == .18
    assert c.weight_set(r.unit, "league").weights["operations"] == .15
    assert db.scalars(select(WeightSet).where(WeightSet.template == "Emergency")).one().weights["operations"] == .15


def test_safety_minimum_and_limits(db, who, unit, kpi):
    er, hod = unit("Emergency", "Teaching"), who["hod.emergency.teaching"]
    with pytest.raises(RuleError, match="Safety must carry"):
        changes.propose(db, hod, "weights", er, {"clinical": 40, "safety": 25, "operations": 15, "finance": 10, "experience": 10}, "Clinical work matters most here")
    with pytest.raises(RuleError, match="between 0.5 and 2"):
        changes.propose(db, who["director.teaching"], "department_adjustment", er, {"factor": 3, "reason_code": "acuity"}, "Very sick patients arrive here")
    with pytest.raises(RuleError, match="listed reasons"):
        changes.propose(db, who["director.teaching"], "department_adjustment", er, {"factor": 1.5, "reason_code": "because"}, "Very sick patients arrive here")
    with pytest.raises(RuleError, match="twelve months"):
        changes.propose(db, hod, "not_applicable", er, {"expires": "2030-01"}, "No angioplasty service for now", kpi("D2B", "Emergency", "Teaching"))
    with pytest.raises(Forbidden):
        changes.propose(db, hod, "weights", unit("Emergency", "City"), {}, "Another hospital's department")


def test_not_applicable_leaves_the_sum_and_expires(db, who, unit, kpi):
    k = kpi("D2B", "Emergency", "Teaching")
    r = changes.propose(db, who["hod.emergency.teaching"], "not_applicable", k.unit, {"expires": "2027-02"}, "The cath lab is closed for repair", k)
    changes.decide(db, who["director.teaching"], r, True, "Closed until February")
    assert [k.id in compute.Cycle(db, 1, p).na for p in ("2026-11", "2026-12", "2027-01", "2027-02")] == [False, True, True, False]


def test_candidate_requirement_has_no_effect_until_ratified(db, who):
    from precisiongate.services import gate
    assert "CR4" not in gate.ratified(db, 1, "2027-06")
    r = db.scalar(select(ChangeRequest).where(ChangeRequest.kind == "requirement"))
    changes.decide(db, who["council"], r, True, "Agreed by the council")
    assert "CR4" not in gate.ratified(db, 1, P) and "CR4" in gate.ratified(db, 1, "2026-12")
    assert db.scalar(select(CriticalRequirement).where(CriticalRequirement.code == "CR4")).ratified_by_id == who["council"].id


# ----------------------------------------------------------------- judgement

def test_signing_and_disagreement(db, who, unit):
    j = compute.judgement(db, unit("Intensive Care", "City"), P)
    grade = score(db, j.unit).grade
    for login in ("director.city", "quality.city", "ceo", "staff.intensive.city", "hod.emergency.city"):
        with pytest.raises(Forbidden):
            judging.sign(db, who[login], j, "", False)
    with pytest.raises(RuleError, match="why"):
        judging.sign(db, who["hod.intensive.city"], j, "", True)
    judging.sign(db, who["hod.intensive.city"], j, "The audit covered one weekend only", True)
    assert score(db, j.unit).grade == grade and not judging.may_decide(who["ceo"], j)
    judging.decide(db, who["director.city"], j, "A second audit will run in January. The result stands.")
    with pytest.raises(RuleError):
        judging.sign(db, who["hod.intensive.city"], j, "", False)


def test_new_evidence_needs_a_new_signature(db, who, kpi):
    k = kpi("HH", "Emergency", "City")
    j = compute.judgement(db, k.unit, P)
    judging.sign(db, who["hod.emergency.city"], j, "", False)
    evidence.submit(db, who["staff.emergency.city"], k, P, FIG, "Register", "Two sheets were missed")
    cycle.refresh(db, 1)
    new = compute.judgement(db, k.unit, P)
    assert new.id != j.id and new.signed_by_id is None and db.get(Judgement, j.id).signed_by_id


# --------------------------------------------------------- attention and CARE

def test_attention_puts_breaches_first_and_changes_no_score(db, who):
    items = intelligence.visible_items(db, who["ceo"], P)
    ranks = [i.priority for i in items]
    assert ranks == sorted(ranks) and items[0].detail["rule"] == "breach"
    assert all(i.owner_id and i.deadline and i.decision_required and i.policy_id for i in items)
    with pytest.raises(RuleError):
        intelligence.set_aside(db, who["hod.emergency.riverside"], items[0], "We are very busy at the moment")
    own = intelligence.visible_items(db, who["hod.laboratory.teaching"], P)
    assert own and {i.unit.name for i in own} == {"Laboratory"}


def test_ordinary_variation_raises_no_change_item(db, who):
    for i in intelligence.visible_items(db, who["ceo"], P):
        if i.basis == "change":
            pts, ch = compute.chart(db, i.kpi, P)
            assert any(not s.favourable for s in ch.at(len(pts) - 1))


def test_care_closes_only_on_measurement(db, who, monkeypatch, kpi):
    from datetime import date
    k, hod = kpi("TAT", "Laboratory", "Teaching"), who["hod.laboratory.teaching"]
    item = db.scalar(select(GiItem).where(GiItem.kpi_id == k.id, GiItem.period == P, GiItem.status == "open"))
    a = intelligence.start(db, hod, item)
    note = "Written down in the meeting"
    for _ in range(2):
        intelligence.advance(db, hod, a, note)
    with pytest.raises(RuleError, match="named owner"):
        intelligence.advance(db, hod, a, note)
    with pytest.raises(Forbidden):
        intelligence.advance(db, hod, a, note, action="Second analyser runs at night", expected="Under 50 minutes", owner=who["ceo"], deadline=date(2026, 12, 30))
    intelligence.advance(db, hod, a, note, action="Second analyser runs at night", expected="Under 50 minutes", owner=hod, deadline=date(2026, 12, 30))
    at(monkeypatch, "2027-01-04T10:00:00")
    cycle.refresh(db, 1)
    assert a.escalated and db.scalar(select(GiItem).where(GiItem.basis == "escalation")).unit.name == "Nirvaha Teaching Hospital"
    intelligence.advance(db, hod, a, note)
    assert a.stage == "measure"
    with pytest.raises(RuleError, match="waiting for its next measurement"):
        intelligence.advance(db, hod, a, "Please close this action now")
    for m, month in enumerate(("2026-12", "2027-01", "2027-02", "2027-03", "2027-04"), 1):
        at(monkeypatch, f"2027-{m:02d}-15T10:00:00")
        evidence.ingest(db, k, month, {"values": [76.0 + i % 9 for i in range(60)]}, "Laboratory system", month)
        intelligence.measure_again(db, 1, month)
    assert a.stage == "analyze" and a.loops == 1


def test_seeded_actions_one_closed_one_returned(db):
    assert {(a.stage, a.loops) for a in db.scalars(select(CareAction))} <= {("closed", 0), ("analyze", 1), ("measure", 0)}


# ------------------------------------------------------------------- access

def test_access_grants(db, who, unit):
    city, staff = unit("Nirvaha City Hospital"), who["staff.laboratory.city"]
    lab = unit("Laboratory", "City")
    with pytest.raises(Forbidden):
        access.grant(db, who["ceo"], staff, "hod", lab)  # the chief executive has no say inside a hospital
    with pytest.raises(Forbidden):
        access.grant(db, who["director.riverside"], staff, "hod", lab)
    with pytest.raises(RuleError, match="own access"):
        access.grant(db, who["director.city"], who["director.city"], "hod", lab)
    with pytest.raises(Forbidden):
        access.grant(db, who["director.city"], staff, "hospital_director", city)
    with pytest.raises(RuleError):
        access.grant(db, who["it"], staff, "standards_board", city)
    r = access.grant(db, who["director.city"], staff, "hod", lab)
    assert access.sees_scores(staff)
    access.end_grant(db, who["director.city"], r)
    assert not access.sees_scores(staff)


def test_staff_and_administrators_hold_no_governance_power(who):
    for login in ("it", "staff.emergency.city"):
        held = {a for a in access.MATRIX if access.can(who[login], a)}
        assert held <= {"evidence.enter", "event.report", "system.view"}
    assert {a for a in access.MATRIX if access.can(who["auditor"], a)} == {"scores.view", "league.view", "audit.view", "system.view"}


def test_no_unverified_entry_claims_a_higher_tier(db):
    for v in db.scalars(select(Validation).where(Validation.validated_by_id.is_(None))):
        assert v.trust_tier in (1, 3)

from datetime import datetime, timedelta

import pytest

from pcm import scoring as s

CRIT = {"safety": .35, "clinical": .30, "operations": .15, "experience": .10, "finance": .10}


def dept(uid, pillars, weights, gate=None):
    kpis = [s.KpiResult(i, p, 1.0, "submitted", value=v, x=v, trust_tier=1, volume=30)
            for i, (p, v) in enumerate(pillars.items())]
    return s.score_department(uid, f"u{uid}", kpis, weights, gate or s.Gate())


def test_normalise_both_directions():
    assert s.normalise(90, target=90, floor=150) == 1.0
    assert s.normalise(150, target=90, floor=150) == 0.0
    assert s.normalise(120, target=90, floor=150) == pytest.approx(0.5)
    assert s.normalise(280, target=90, floor=150) == 0.0
    assert s.normalise(95, target=90, floor=60) == 1.0
    assert s.normalise(75, target=90, floor=60) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        s.normalise(1, 1, 1)


def test_worked_example_from_v2_document():
    er = dept(1, {"safety": .70, "clinical": .55, "operations": .80, "experience": .75, "finance": .90}, CRIT)
    icu = dept(2, {"safety": .85, "clinical": .80, "operations": .70, "experience": .80, "finance": .85}, CRIT)
    mkt = dept(3, {"safety": .95, "operations": .90, "experience": .85, "finance": .95},
               {"safety": .05, "operations": .35, "experience": .25, "finance": .35})
    assert round(er.grade) == 69
    assert round(icu.grade) == 81
    assert round(mkt.grade) == 91
    lambdas = {
        1: {"safety": .45, "clinical": .5, "operations": .4, "experience": .4, "finance": .3},
        2: {"safety": .45, "clinical": .5, "operations": .3, "experience": .3, "finance": .3},
        3: {"safety": .10, "operations": .3, "experience": .3, "finance": .4},
    }
    hosp = s.roll_up(10, "H", [er, icu, mkt],
                     {"safety": .30, "clinical": .30, "operations": .15, "experience": .10, "finance": .15}, lambdas)
    assert round(hosp.grade) == 77
    # A plain average of department grades would flatter the hospital.
    assert round((er.grade + icu.grade + mkt.grade) / 3) == 80


def test_geometric_mean_punishes_a_weak_pillar_more_than_arithmetic():
    good = {"safety": .6, "clinical": .8, "operations": .9, "experience": .85, "finance": .95}
    bad = dict(good, safety=.2)
    g_drop = s.geometric_grade(good, CRIT) - s.geometric_grade(bad, CRIT)

    def a(v):  # the v1 additive mean, for comparison
        return 100 * sum(CRIT[p] * v[p] for p in v)

    assert g_drop > a(good) - a(bad)


def test_not_applicable_pillar_drops_out_and_weights_renormalise():
    v = {"operations": .5, "finance": .5}
    assert s.geometric_grade(v, {"clinical": .5, "operations": .25, "finance": .25}) == pytest.approx(50)


def test_safety_floor_validation():
    assert s.check_weights(CRIT, "critical_care") == []
    low = dict(CRIT, safety=.10)
    assert any("Safety weight" in e for e in s.check_weights(low, "critical_care"))
    assert s.check_weights({"finance": 1.0}, "non_clinical") == []


def test_missing_data_is_not_scored_as_zero():
    kpis = [s.KpiResult(1, "clinical", 1, "submitted", value=1, x=1.0, volume=20),
            s.KpiResult(2, "clinical", 1, "overdue")]
    u = s.score_department(1, "x", kpis, CRIT, s.Gate())
    assert u.grade == pytest.approx(100)
    assert u.completeness == 0.5
    assert not u.reliable


def test_gate_only_breaches_after_deadlines():
    t0 = datetime(2026, 7, 9, 14, 0)
    e = s.CriticalEvent(occurred_at=t0)
    assert e.status(t0 + timedelta(hours=23)) == "open"
    assert e.status(t0 + timedelta(hours=25)) == "breach"
    e.contained_at = t0 + timedelta(hours=2)
    assert e.status(t0 + timedelta(days=6)) == "open"
    assert e.status(t0 + timedelta(days=8)) == "breach"
    e.reviewed_at = t0 + timedelta(days=5)
    assert e.status(t0 + timedelta(days=30)) == "closed"


def test_breach_is_visible_at_every_level_without_zeroing_the_grade():
    now = datetime(2026, 7, 20)
    breach = s.gate_for([s.CriticalEvent(occurred_at=now - timedelta(days=2))], now)
    er = dept(1, {"safety": .9, "clinical": .9}, CRIT, gate=breach)
    icu = dept(2, {"safety": .9, "clinical": .9}, CRIT)
    hosp = s.roll_up(10, "H", [er, icu], CRIT, {})
    chain = s.roll_up(100, "G", [hosp], CRIT, {})
    assert chain.gate.status == "breach" and chain.gate.breach == 1
    assert chain.grade == pytest.approx(90)


def test_rank_worst_first_puts_breaches_on_top():
    now = datetime(2026, 7, 20)
    breach = s.gate_for([s.CriticalEvent(occurred_at=now - timedelta(days=2))], now)
    a = dept(1, {"clinical": .95}, CRIT, gate=breach)
    b = dept(2, {"clinical": .40}, CRIT)
    ranked = s.rank_worst_first([b, a], {1: s.shortfall(a), 2: s.shortfall(b)})
    assert [u.unit_id for u in ranked] == [1, 2]


def test_lambda_must_be_positive():
    a = dept(1, {"clinical": .5}, CRIT)
    with pytest.raises(ValueError):
        s.roll_up(10, "H", [a], CRIT, {1: {"clinical": 0}})

"""Mathematical properties of the Gate Grade Band method (Chapter 13, Articles 17 to 22)."""
import math

import pytest
from hypothesis import given
from hypothesis import settings as hsettings
from hypothesis import strategies as st

from precisiongate.domain import ggb, spc
from precisiongate.domain.frame import (
    CRITICAL_CARE,
    NON_CLINICAL,
    PILLARS,
    SAFETY,
    WARD,
    Frame,
    weight_errors,
)
from precisiongate.domain.intervals import median_order, poisson_exact, wilson
from precisiongate.domain.measure import (
    NOT_APPLICABLE,
    NOT_SUBMITTED,
    SUBMITTED,
    Construct,
    Evaluated,
    attainment,
    evaluate,
    measure,
    performance_state,
)

F = Frame()
unit01 = st.floats(0, 1, allow_nan=False)
raw_w = st.lists(st.floats(0.05, 1), min_size=5, max_size=5)
W = {"clinical": .30, "safety": .30, "operations": .15, "finance": .10, "experience": .15}


def weights(xs):
    return {p: x / sum(xs) for p, x in zip(PILLARS, xs, strict=True)}


@st.composite
def items(draw, missing=True):
    out = []
    for p in PILLARS:
        for i in range(draw(st.integers(1, 3))):
            lo, mid, hi = sorted((draw(unit01), draw(unit01), draw(unit01)))
            state = draw(st.sampled_from([SUBMITTED, SUBMITTED, SUBMITTED, NOT_SUBMITTED])) if missing else SUBMITTED
            out.append(Evaluated(f"{p}{i}", p, draw(st.floats(.1, 3)), state, *((mid, lo, hi) if state == SUBMITTED else ())))
    return out


results = st.builds(lambda i, b, o: ggb.score_unit(i, W, ggb.GateCount(b, o), F), items(missing=False), st.integers(0, 2), st.integers(0, 2))


@given(st.lists(unit01, min_size=5, max_size=5), raw_w, st.integers(0, 4), unit01)
def test_monotone_a_better_pillar_never_lowers_the_grade(xs, w, i, better):
    a = dict(zip(PILLARS, xs, strict=True))
    b = a | {PILLARS[i]: max(a[PILLARS[i]], better)}
    assert ggb.grade(b, weights(w), F).value >= ggb.grade(a, weights(w), F).value - 1e-12


@given(st.lists(unit01, min_size=5, max_size=5), st.lists(unit01, min_size=5, max_size=5), raw_w)
def test_dominance(xs, ys, w):
    hi = {p: max(x, y) for p, x, y in zip(PILLARS, xs, ys, strict=True)}
    assert ggb.grade(hi, weights(w), F).value >= ggb.grade(dict(zip(PILLARS, xs, strict=True)), weights(w), F).value - 1e-12


@given(st.lists(unit01, min_size=5, max_size=5), raw_w)
def test_floor_rule_always_holds_the_grade(xs, w):
    p = dict(zip(PILLARS, xs, strict=True))
    g = ggb.grade(p, weights(w), F)
    for q in PILLARS:
        if p[q] < F.pillar_floor[q]:
            assert g.value <= F.pillar_cap[q]
    assert 0 < g.value <= g.uncapped <= 1


def test_worked_example_by_hand():
    p = {"clinical": .9, "safety": .59, "operations": 1, "finance": 1, "experience": 1}
    g = ggb.grade(p, W, F)
    assert g.uncapped == pytest.approx(.9**.3 * .59**.3) and g.points == 69 and g.capped_by == ("safety",)
    assert ggb.verdict(g, F) == ggb.ACT_NOW
    g = ggb.grade(p | {"safety": 1, "finance": .39}, W, F)
    assert g.points == 84 and ggb.verdict(g, F) == ggb.WATCH  # cannot be On track


@given(results, results)
def test_no_grade_buys_back_a_breach(a, b):
    if a.gate.breaches and not b.gate.breaches:
        assert ggb.standing_key(a) < ggb.standing_key(b)


@given(items(missing=False), st.integers(1, 5))
def test_reporting_an_open_event_never_changes_standing(i, n):
    a, b = (ggb.score_unit(i, W, ggb.GateCount(0, k), F) for k in (0, n))
    assert ggb.standing_key(a) == ggb.standing_key(b) and ggb.attention_key(b) < ggb.attention_key(a)


@given(items(), raw_w)
def test_grade_lies_inside_its_band_and_missing_widens(i, w):
    r = ggb.score_unit(i, weights(w), ggb.GateCount(), F)
    if r.grade:
        assert r.band[0] - 1e-9 <= r.grade.points <= r.band[1] + 1e-9
    lost = [Evaluated(k.key, k.pillar, k.weight, NOT_SUBMITTED) if n == 0 else k for n, k in enumerate(i)]
    r2 = ggb.score_unit(lost, weights(w), ggb.GateCount(), F)
    assert r2.band[0] <= r.band[0] + 1e-9 and r2.band[1] >= r.band[1] - 1e-9


def test_a_pillar_with_no_figures_withholds_the_grade():
    i = [Evaluated(p, p, 1, NOT_SUBMITTED if p == "finance" else SUBMITTED, *(() if p == "finance" else (.9, .8, 1))) for p in PILLARS]
    r = ggb.score_unit(i, W, ggb.GateCount(), F)
    assert r.grade is None and r.missing_pillars == ("finance",) and not r.reliable(F)


def test_completeness_and_not_applicable():
    base = [Evaluated(f"{p}{n}", p, 1, SUBMITTED, .9, .9, .9) for p in PILLARS for n in range(2)]
    assert ggb.score_unit(base, W, ggb.GateCount(), F).reliable(F)
    gone = [Evaluated(k.key, k.pillar, 1, NOT_SUBMITTED) if n in (0, 2, 4) else k for n, k in enumerate(base)]
    r = ggb.score_unit(gone, W, ggb.GateCount(), F)
    assert r.grade and r.completeness == .7 and not r.reliable(F)
    na = [Evaluated(k.key, k.pillar, 1, NOT_APPLICABLE) if n in (0, 2, 4) else k for n, k in enumerate(base)]
    assert ggb.score_unit(na, W, ggb.GateCount(), F).completeness == 1


kids = st.lists(st.builds(ggb.Child, results, st.floats(1, 1e4), st.floats(.5, 2)), min_size=1, max_size=5)


@given(kids)
@hsettings(max_examples=60)
def test_roll_up(children):
    r = ggb.roll_up(children, W, F)
    assert r.gate.breaches == sum(c.result.gate.breaches for c in children)
    for p in PILLARS:
        xs = [c.result.pillars[p] for c in children]
        assert min(xs) - 1e-9 <= r.pillars[p] <= max(xs) + 1e-9
        w = [c.activity * c.adjustment for c in children]
        assert r.pillars[p] == pytest.approx(math.fsum(a * b for a, b in zip(w, xs, strict=True)) / math.fsum(w))
    assert r.grade.value == ggb.grade(r.pillars, W, F).value
    assert r.band[0] - 1e-9 <= r.grade.points <= r.band[1] + 1e-9
    assert ggb.roll_up(children, W, F) == r  # same input, same result


def test_roll_up_is_not_an_average_of_grades_and_shows_capped_units():
    def child(s):
        return ggb.score_unit([Evaluated(p, p, 1, SUBMITTED, s if p == SAFETY else .95, .5, 1) for p in PILLARS], W, ggb.GateCount(), F)
    a, b = child(.4), child(1)
    r = ggb.roll_up([ggb.Child(a, 1), ggb.Child(b, 3)], W, F)
    assert r.capped_below == 1 and not r.grade.capped_by
    assert r.grade.points != pytest.approx((a.grade.points + 3 * b.grade.points) / 4, abs=.5)


@pytest.mark.parametrize("bad", [.49, 2.01])
def test_adjustment_limits(bad):
    r = ggb.score_unit([Evaluated(p, p, 1, SUBMITTED, 1, 1, 1) for p in PILLARS], W, ggb.GateCount(), F)
    with pytest.raises(ValueError):
        ggb.roll_up([ggb.Child(r, 1, bad)], W, F)


def test_verdict_edges():
    for v, want in ((.85, ggb.ON_TRACK), (.8499, ggb.WATCH), (.70, ggb.WATCH), (.6999, ggb.ACT_NOW)):
        assert ggb.verdict(ggb.Grade(v, v, ()), F) == want


def test_weights():
    assert weight_errors(W, CRITICAL_CARE, F) == []
    low = W | {"safety": .25, "clinical": .35}
    assert weight_errors(low, CRITICAL_CARE, F) and not weight_errors(low, WARD, F) and not weight_errors(low, NON_CLINICAL, F)
    assert weight_errors(W | {"finance": 0, "clinical": .4}, WARD, F)  # no empty pillar
    assert weight_errors(W | {"equity": .1}, WARD, F)  # no sixth pillar
    assert weight_errors({p: .25 for p in PILLARS if p != SAFETY} | {SAFETY: 0}, WARD, F, frozenset({SAFETY}))


def test_frame_round_trip():
    assert Frame.from_dict(F.to_dict()).fingerprint() == F.fingerprint() != Frame(epsilon=.01).fingerprint()


def test_intervals_against_published_values():
    lo, hi = wilson(8, 10, .95)  # Wilson 1927 score interval
    assert (lo, hi) == (pytest.approx(.4902, abs=1e-3), pytest.approx(.9433, abs=1e-3))
    lo, hi = poisson_exact(5, .95)  # Garwood 1936
    assert (lo, hi) == (pytest.approx(1.623, abs=1e-2), pytest.approx(11.668, abs=1e-2))
    assert poisson_exact(0, .90)[0] == 0
    lo, hi = median_order(list(range(1, 21)), .95)
    assert (lo, hi) == (6, 15)


@given(st.floats(0, 200), st.booleans())
def test_attainment_and_state_agree(v, higher):
    f, t = (60, 90) if higher else (90, 60)
    a, s = attainment(v, f, t), performance_state(v, f, t)
    assert (a == 1) == (s == "at_target") or a == pytest.approx(1)
    if s == "below_floor":
        assert a == 0


def test_lower_trust_widens():
    c = Construct(75, 100, 70, 80, "x")
    e = {t: evaluate("k", SAFETY, 1, c, 60, 90, t, 1, F) for t in (1, 2, 3, 4)}
    assert e[1].low == e[2].low and e[3].low == pytest.approx(e[1].low - .1) and e[4].high == pytest.approx(e[1].high + .2)


def test_measure_kinds():
    assert measure("proportion", {"numerator": 9, "denominator": 10}, 100, F).value == 90
    assert measure("time_median", {"values": [1, 9, 5]}, 1, F).value == 5


def pts(vals, n=1):
    return [spc.Point(f"p{i}", v, n) for i, v in enumerate(vals)]


STEADY = [50, 52, 49, 51, 50, 48, 51, 50, 49, 52, 50, 51]


def test_spc_ordinary_variation_is_silent_and_a_jump_is_not():
    assert spc.analyse(pts([*STEADY, 52, 49]), "xmr", True).signals == []
    s = spc.analyse(pts([*STEADY, 70]), "xmr", False).signals
    assert [(x.index, x.rule, x.favourable) for x in s] == [(12, "limit", False)]
    assert spc.analyse(pts(STEADY[:11]), "xmr", True).centre is None


def test_spc_limits_follow_volume():
    p = [spc.Point(str(i), 80, 100) for i in range(12)] + [spc.Point("few", 70, 20), spc.Point("many", 70, 2000)]
    c = spc.analyse(p, "p", True, 100)
    assert not c.at(12) and c.at(13)
    assert c.upper[0] == pytest.approx(80 + 3 * math.sqrt(.8 * .2 / 100) * 100)


def test_effect_needs_history_and_comes_after_the_action():
    assert spc.effect_confirmed(pts([*STEADY, 80]), "xmr", True, 11).index == 12
    assert spc.effect_confirmed(pts([*STEADY[:-1], 80, 50]), "xmr", True, 11) is None
    assert spc.effect_confirmed(pts([*STEADY, 20]), "xmr", True, 11) is None
    assert spc.effect_confirmed(pts([50, 51, 80]), "xmr", True, 1) is None


def test_ranking_sensitivity():
    def r(**k):
        return ggb.score_unit([Evaluated(p, p, 1, SUBMITTED, k.get(p, .9), 0, 1) for p in PILLARS], W, ggb.GateCount(), F)
    s = ggb.ranking_sensitivity({"a": r(), "b": r(clinical=.7, finance=.8)}, W, F, .3)
    assert s.holds
    close = ggb.ranking_sensitivity({"a": r(finance=.70), "b": r(clinical=.83)}, W, F, .2)
    assert not close.holds and close.rank_range["a"] == (1, 2)

"""Runs the chain for one cycle: evidence to construct, evaluation, state, judgement and score.

This is the only place that calls the scoring engine with stored data. Screens and reports read what
it stored. A run that finds nothing new writes nothing.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .. import clock
from ..domain import ggb, spc
from ..domain.frame import Frame
from ..domain.measure import NOT_APPLICABLE, NOT_SUBMITTED, PENDING, Evaluated, evaluate
from ..models import (
    Adjustment,
    Construct,
    Evaluation,
    Evidence,
    FrameVersion,
    Indicator,
    Judgement,
    Kpi,
    MetricSpec,
    NotApplicable,
    PerformanceState,
    Score,
    Standard,
    Unit,
    UnitActivity,
    Validation,
    WeightSet,
)
from . import audit, gate
from .errors import RuleError

VIEWS = ("league", "management")


def frame_row(db: Session, tenant_id: int, period: str) -> FrameVersion:
    f = db.scalar(select(FrameVersion).where(FrameVersion.tenant_id == tenant_id, FrameVersion.effective_cycle <= period)
                  .order_by(FrameVersion.effective_cycle.desc(), FrameVersion.id.desc()).limit(1))
    if f is None:
        raise RuleError("No scoring frame is in force for this cycle.")
    return f


def frame_for(db: Session, tenant_id: int, period: str) -> Frame:
    row = frame_row(db, tenant_id, period)
    frame = Frame.from_dict(row.constants)
    if frame.fingerprint() != row.fingerprint:
        raise RuleError("The stored scoring frame does not match its fingerprint. Scoring has stopped.")
    return frame


def latest_evidence(db: Session, kpi_ids: Sequence[int], period: str) -> dict[int, tuple[Evidence, Validation]]:
    """The newest evidence for each KPI, if its latest validation accepted it."""
    out = {}
    rows = db.scalars(select(Evidence).where(Evidence.kpi_id.in_(kpi_ids), Evidence.period == period)
                      .options(selectinload(Evidence.validations)).order_by(Evidence.id)).all()
    superseded = {e.supersedes_id for e in rows}
    for e in rows:
        if e.id in superseded or not e.validations:
            continue
        v = e.validations[-1]
        if v.accepted:
            out[e.kpi_id] = (e, v)
        else:
            out.pop(e.kpi_id, None)
    return out


def series(db: Session, kpi: Kpi, upto: str) -> list[tuple[str, Construct]]:
    """One construct for each period, the newest that still stands."""
    rows = db.scalars(select(Construct).where(Construct.kpi_id == kpi.id, Construct.period <= upto)
                      .order_by(Construct.period, Construct.id).options(selectinload(Construct.evidence)
                                                                        .selectinload(Evidence.validations))).all()
    superseded = {c.evidence.supersedes_id for c in rows}
    out = {c.period: c for c in rows if c.evidence_id not in superseded and c.evidence.validations[-1].accepted}
    return sorted(out.items())


def chart(db: Session, kpi: Kpi, upto: str) -> tuple[list[spc.Point], spc.Chart]:
    s = kpi.indicator.spec
    pts = [spc.Point(clock.label(p), c.value, c.n) for p, c in series(db, kpi, upto)]
    return pts, spc.analyse(pts, s.spc_method, s.higher_is_better, s.multiplier)


def is_due(kpi: Kpi, period: str, at: datetime) -> bool:
    if kpi.indicator.spec.frequency == "quarterly" and int(period[-2:]) % 3:
        return False
    return at.date() > clock.due_date(period, kpi.due_day)


def _latest(rows, key):
    """Rows are sorted oldest first, so the last one for each key is in force."""
    return {key(r): r for r in rows}


def _hash(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()


class Cycle:
    """Everything in force for one tenant and one period, loaded once."""

    def __init__(self, db: Session, tenant_id: int, period: str, at: datetime | None = None):
        self.db, self.tenant_id, self.period = db, tenant_id, period
        # A cycle is read until the end of the month that follows it. After that its gate stands still.
        self.at = at or min(clock.now(), clock.period_end(clock.shift(period, 1)))
        self.frame_row = frame_row(db, tenant_id, period)
        self.frame = frame_for(db, tenant_id, period)
        self.units = db.scalars(select(Unit).where(
            Unit.tenant_id == tenant_id, Unit.effective_from <= clock.period_end(period).date()).order_by(Unit.id)).all()
        self.units = [u for u in self.units if u.effective_to is None or u.effective_to > clock.period_end(period).date()]
        self.kids: dict[int | None, list[Unit]] = {}
        for u in self.units:
            self.kids.setdefault(u.parent_id, []).append(u)
        self.kpis = [k for k in db.scalars(select(Kpi).join(Indicator).join(MetricSpec).where(
            Kpi.tenant_id == tenant_id, MetricSpec.status == "approved", MetricSpec.effective_cycle <= period)
            .options(selectinload(Kpi.indicator).selectinload(Indicator.spec)).order_by(Kpi.id))]
        here = {u.id for u in self.units}
        self.kpis = [k for k in self.kpis if k.unit_id in here]
        self.evidence = latest_evidence(db, [k.id for k in self.kpis], period)
        cs = db.scalars(select(Construct).where(Construct.evidence_id.in_([e.id for e, _ in self.evidence.values()]))
                        .order_by(Construct.id)).all()
        self.constructs = {c.kpi_id: c for c in cs}
        stds = db.scalars(select(Standard).where(Standard.tenant_id == tenant_id, Standard.effective_cycle <= period)
                          .order_by(Standard.effective_cycle, Standard.version, Standard.id)).all()
        self.standards = _latest(stds, lambda s: (s.indicator_id, s.unit_id))
        ws = db.scalars(select(WeightSet).where(WeightSet.tenant_id == tenant_id, WeightSet.effective_cycle <= period)
                        .order_by(WeightSet.effective_cycle, WeightSet.version, WeightSet.id)).all()
        self.weights = _latest(ws, lambda w: (w.template, w.unit_id))
        adj = db.scalars(select(Adjustment).where(Adjustment.effective_cycle <= period)
                         .order_by(Adjustment.effective_cycle, Adjustment.id)).all()
        self.adjustments = _latest(adj, lambda a: a.unit_id)
        act = db.scalars(select(UnitActivity).where(UnitActivity.unit_id.in_(here), UnitActivity.effective_cycle <= period)
                         .order_by(UnitActivity.effective_cycle, UnitActivity.id)).all()
        self.activities = _latest(act, lambda a: a.unit_id)
        self.na = {n.kpi_id for n in db.scalars(select(NotApplicable).where(
            NotApplicable.from_cycle <= period, NotApplicable.expires_cycle > period))}

    def activity(self, unit: Unit) -> float:
        got = self.activities.get(unit.id)
        return got.activity if got else unit.activity

    def weight_set(self, unit: Unit, view: str) -> WeightSet:
        local = self.weights.get((None, unit.id)) if view == "management" else None
        w = local or self.weights.get((unit.template, None))
        if w is None:
            raise RuleError(f"No approved weight template for {unit.name}.")
        return w

    def standard(self, kpi: Kpi, view: str) -> Standard:
        local = self.standards.get((kpi.indicator_id, kpi.unit_id)) if view == "management" else None
        s = local or self.standards.get((kpi.indicator_id, None))
        if s is None:
            raise RuleError(f"{kpi.indicator.spec.name} has no approved standard.")
        return s

    def evaluate(self, kpi: Kpi, view: str) -> Evaluated:
        key, ind = str(kpi.id), kpi.indicator
        if kpi.id in self.na:
            return Evaluated(key, ind.pillar, kpi.weight, NOT_APPLICABLE)
        got = self.evidence.get(kpi.id)
        if got is None:
            return Evaluated(key, ind.pillar, kpi.weight, NOT_SUBMITTED if is_due(kpi, self.period, self.at) else PENDING)
        c, s = self.constructs[kpi.id], self.standard(kpi, view)
        return evaluate(key, ind.pillar, kpi.weight, c, s.floor, s.target, got[1].trust_tier,  # type: ignore[arg-type]
                        ind.spec.minimum_volume, self.frame)

    def limit_breaches(self) -> list[tuple[int, str, str]]:
        """Designated indicators past their hard limit AND shown as a special cause signal."""
        out = []
        for r in gate.ratified(self.db, self.tenant_id, self.period).values():
            if r.kind != "indicator_limit" or r.hard_limit is None:
                continue
            for k in self.kpis:
                sp = k.indicator.spec
                if sp.code != r.spec_code or k.id not in self.constructs:
                    continue
                v = self.constructs[k.id].value
                past = v < r.hard_limit if sp.higher_is_better else v > r.hard_limit
                if past:
                    pts, ch = chart(self.db, k, self.period)
                    if any(not s.favourable for s in ch.at(len(pts) - 1)):
                        out.append((k.unit_id, r.code, f"{sp.name} at {v:.3g} {sp.unit_label} is a confirmed signal past {r.hard_limit:g}"))
        return out


def run(db: Session, tenant_id: int, period: str, by: int | None = None, at: datetime | None = None) -> int:
    """Compute every unit bottom up. Returns how many judgements were created or revised."""
    c = Cycle(db, tenant_id, period, at)
    gates = gate.facts(db, tenant_id, period, c.at, c.frame, c.limit_breaches())
    current = {j.unit_id: j for j in db.scalars(select(Judgement).where(
        Judgement.tenant_id == tenant_id, Judgement.period == period, Judgement.current).options(selectinload(Judgement.scores)))}
    results: dict[tuple[int, str], ggb.Result] = {}
    saved: dict[int, Judgement] = {}
    changed = 0

    def visit(u: Unit) -> bool:
        nonlocal changed
        kids = [k for k in c.kids.get(u.id, []) if visit(k)]
        own = [k for k in c.kpis if k.unit_id == u.id and not k.indicator.held_out]
        if kids and own:
            raise RuleError(f"{u.name} has both indicators of its own and units beneath it. Give the indicators a unit.")
        if not kids and not own:
            return False
        my_gate = gate.count(gates.get(u.id, []))
        payload: dict[str, dict] = {}
        rows: dict[str, list[Evaluated]] = {}
        scored: dict[str, list[Kpi]] = {}
        for view in VIEWS:
            ws = c.weight_set(u, view)
            na = frozenset(ws.not_applicable)
            if own:
                # the League view keeps to the group's own set, so a hospital's extra indicators cannot move its place
                scored[view] = [k for k in own if k.indicator.core or view == "management"]
                rows[view] = [c.evaluate(k, view) for k in scored[view]]
                r = ggb.score_unit(rows[view], ws.weights, my_gate, c.frame, na)
                inputs: dict = {"items": [asdict(e) | {"standard_id": c.standard(k, view).id, "evidence_id":
                                c.evidence[k.id][0].id if k.id in c.evidence and e.applicability == "submitted" else None}
                                for k, e in zip(scored[view], rows[view], strict=True)]}
            else:
                adj = {k.id: c.adjustments[k.id].factor if k.id in c.adjustments else 1.0 for k in kids}
                children = [ggb.Child(results[k.id, view], c.activity(k), adj[k.id]) for k in kids]
                r = ggb.roll_up(children, ws.weights, c.frame, my_gate)
                plain = ggb.roll_up(children, ws.weights, c.frame, my_gate, adjusted=False)
                inputs = {"children": [{"unit_id": k.id, "judgement_id": saved[k.id].id, "activity": c.activity(k),
                                        "adjustment": adj[k.id], "result": dump(results[k.id, view])} for k in kids],
                          "unadjusted": plain.grade.points if plain.grade else None}
            inputs |= {"weights": ws.weights, "own_gate": asdict(my_gate)}
            results[u.id, view] = r
            payload[view] = inputs
        g = results[u.id, "league"].gate
        digest = _hash([c.frame_row.fingerprint, c.frame_row.version, payload])
        old = current.get(u.id)
        if old and old.inputs_hash == digest:
            saved[u.id] = old
            return True
        if old:
            old.current = False
        j = Judgement(tenant_id=tenant_id, unit_id=u.id, period=period, revision=old.revision + 1 if old else 1,
                      frame_id=c.frame_row.id, computed_at=clock.now(), inputs_hash=digest, gate=g.status, breaches=g.breaches,
                      open_events=g.open_events)
        db.add(j)
        for view in VIEWS:
            r = results[u.id, view]
            j.scores.append(Score(
                view=view, grade=r.grade.points if r.grade else None, uncapped=100 * r.grade.uncapped if r.grade else None,
                capped_by=list(r.grade.capped_by) if r.grade else [], band_low=r.band[0], band_high=r.band[1],
                pillars=dict(r.pillars), pillars_low=dict(r.pillars_low), pillars_high=dict(r.pillars_high),
                not_applicable=sorted(r.not_applicable), weights=payload[view]["weights"], due=r.due, received=r.received,
                capped_below=r.capped_below, unadjusted_grade=payload[view].get("unadjusted"), inputs=payload[view]))
            for k, e in zip(scored.get(view, []), rows.get(view, []), strict=True):
                con = c.constructs.get(k.id) if e.applicability == "submitted" else None
                ev = Evaluation(kpi_id=k.id, period=period, view=view, standard_id=c.standard(k, view).id,
                                construct_id=con.id if con else None, applicability=e.applicability,
                                trust_tier=e.trust_tier if con else None, attainment=e.attainment, low=e.low, high=e.high,
                                too_few=e.too_few)
                if e.state:
                    ev.performance = PerformanceState(state=e.state)
                db.add(ev)
        db.flush()
        saved[u.id] = j
        changed += 1
        return True

    for root in c.kids.get(None, []):
        visit(root)
    if changed:
        audit.record(db, tenant_id, by, "cycle.computed", "cycle", None, None, period=period, judgements=changed,
                     frame=c.frame_row.version)
    return changed


def dump(r: ggb.Result) -> dict:
    return {"gate": asdict(r.gate), "pillars": dict(r.pillars), "low": dict(r.pillars_low), "high": dict(r.pillars_high),
            "due": r.due, "received": r.received, "na": sorted(r.not_applicable), "capped_below": r.capped_below,
            "capped": bool(r.grade and r.grade.capped_by)}


def load(d: dict, weights: dict, frame: Frame) -> ggb.Result:
    na = frozenset(d["na"])
    complete = all(p in d["pillars"] for p in d["low"])
    # Only the pillar profile travels upward; the child's own grade is needed solely for the "held down" count.
    g = ggb.Grade(0.0, 0.0, ("held",) if d["capped"] else ()) if complete else None
    return ggb.Result(ggb.GateCount(**d["gate"]), g, (0.0, 100.0), d["pillars"], d["low"], d["high"], d["due"],
                      d["received"], na, d["capped_below"])


def rebuild(score: Score, frame: Frame) -> ggb.Result:
    """Recompute a stored score from its stored inputs alone (Chapter 14, Article 21)."""
    i = score.inputs
    own = ggb.GateCount(**i["own_gate"])
    if "items" in i:
        fields = Evaluated.__dataclass_fields__
        items = [Evaluated(**{k: v for k, v in d.items() if k in fields}) for d in i["items"]]
        return ggb.score_unit(items, i["weights"], own, frame, frozenset(score.not_applicable))
    kids = [ggb.Child(load(c["result"], i["weights"], frame), c["activity"], c["adjustment"]) for c in i["children"]]
    return ggb.roll_up(kids, i["weights"], frame, own)


def matches(score: Score, frame: Frame) -> bool:
    r = rebuild(score, frame)

    def same(a, b):
        return (a is None and b is None) or (a is not None and b is not None and abs(a - b) < 1e-9)
    return (same(score.grade, r.grade.points if r.grade else None) and same(score.band_low, r.band[0])
            and same(score.band_high, r.band[1]) and score.judgement.breaches == r.gate.breaches
            and score.judgement.open_events == r.gate.open_events)


def result_of(score: Score) -> ggb.Result:
    """A stored score as an engine result, for ordering and sensitivity."""
    j = score.judgement
    g = None if score.grade is None else ggb.Grade(score.grade / 100, (score.uncapped or 0) / 100, tuple(score.capped_by))
    return ggb.Result(ggb.GateCount(j.breaches, j.open_events), g, (score.band_low, score.band_high), score.pillars,
                      score.pillars_low, score.pillars_high, score.due, score.received, frozenset(score.not_applicable),
                      score.capped_below)


def judgement(db: Session, unit: Unit, period: str) -> Judgement | None:
    return db.scalar(select(Judgement).where(Judgement.unit_id == unit.id, Judgement.period == period, Judgement.current)
                     .options(selectinload(Judgement.scores)))


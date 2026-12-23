"""Governance intelligence (Article 28) and the CARE cycle (Article 29).

Items are produced by an explicit, versioned attention policy. They point at judgements and never
change one. An action closes only when a later measurement shows the expected effect as a signal.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..domain import spc
from ..domain.frame import PILLAR_LABELS
from ..domain.ggb import ACT_NOW, VERDICT_LABELS, verdict
from ..models import AttentionPolicy, CareAction, CareStep, GiItem, Judgement, Kpi, User
from . import access, audit, compute, gate
from .errors import Forbidden, RuleError

OWNER_ROLES = ("hod", "quality_head", "hospital_director", "staff")
STAGES = ("calibrate", "analyze", "refine", "execute", "measure", "closed")
BASIS_LABELS = {"gate": "Gate", "level": "Level", "change": "Change", "record": "Record", "escalation": "Escalation"}
DEFAULT_POLICY = {
    "order": ["breach", "open", "escalation", "level_floor", "change", "incomplete", "level_grade", "record"],
    "days": {"breach": 1, "open": 2, "escalation": 7, "level_floor": 14, "change": 14, "incomplete": 7, "level_grade": 21, "record": 21},
    "why": {
        "breach": "A breach always comes first (Article 28).",
        "open": "Open events come before graded concerns (Article 17).",
        "escalation": "An action passed its deadline and moved up a level (Article 29).",
        "level_floor": "A pillar is under its floor, so the grade is capped (Article 17).",
        "change": "A special cause signal in the unfavourable direction (Article 13).",
        "incomplete": "Too little evidence arrived for the grade to be relied on (Article 12).",
        "level_grade": "The grade is in Act now.",
        "record": "The grade looks acceptable but an indicator beneath it is below its floor (Chapter 17).",
    },
}


def policy(db: Session, tenant_id: int, period: str) -> AttentionPolicy:
    p = db.scalar(select(AttentionPolicy).where(AttentionPolicy.tenant_id == tenant_id, AttentionPolicy.effective_cycle <= period)
                  .order_by(AttentionPolicy.effective_cycle.desc(), AttentionPolicy.id.desc()).limit(1))
    if p is None:
        raise RuleError("No attention policy is in force.")
    return p


def refresh(db: Session, tenant_id: int, period: str) -> int:
    """Create the items the policy calls for. The same finding is never raised twice in a cycle."""
    pol = policy(db, tenant_id, period)
    c = compute.Cycle(db, tenant_id, period)
    known = {k: s for k, s in db.execute(select(GiItem.key, GiItem.status).where(GiItem.tenant_id == tenant_id))}
    busy = {a.kpi_id for a in db.scalars(select(CareAction).where(CareAction.tenant_id == tenant_id, CareAction.stage != "closed"))}
    today, made = clock.now().date(), 0
    live: set[str] = set()

    def add(key: str, rule: str, basis: str, unit, headline: str, detail: dict, decision: str, *, kpi: Kpi | None = None,
            event_id: int | None = None, pillar: str | None = None, deadline: date | None = None, owner_id: int | None = None):
        nonlocal made
        key = f"{period}:{key}"
        live.add(key)
        if key in known:
            return
        db.add(GiItem(tenant_id=tenant_id, key=key, period=period, unit_id=unit.id, kpi_id=kpi.id if kpi else None, event_id=event_id,
                      basis=basis, pillar=pillar, headline=headline[:240], detail=detail | {"why": pol.rules["why"][rule], "rule": rule},
                      decision_required=decision, priority=pol.rules["order"].index(rule), owner_id=owner_id or unit.owner_id,
                      deadline=deadline or today + timedelta(days=pol.rules["days"][rule]), policy_id=pol.id, created_at=clock.now()))
        known[key] = "open"
        made += 1

    units = {u.id: u for u in c.units}
    for uid, facts in gate.facts(db, tenant_id, period, c.at, c.frame, c.limit_breaches()).items():
        if uid not in units:
            continue
        for f in facts:
            key = f"{f.status}:{uid}:{f.event_id or f.statement[:40]}"
            add(key, f.status, "gate", units[uid], f.statement, {"requirement": f.requirement},
                "Confirm who closes this and by when." if f.status == "breach" else "Confirm the handling stays inside its deadline.",
                event_id=f.event_id, pillar="safety", deadline=max(f.due.date(), today) if f.due and f.status == "open" else None)

    js = {j.unit_id: j for j in db.scalars(select(Judgement).where(Judgement.tenant_id == tenant_id, Judgement.period == period,
                                                                    Judgement.current))}
    for k in c.kpis:
        if k.id not in c.constructs or k.id in c.na:
            continue
        sp, e = k.indicator.spec, c.evaluate(k, "league")
        pts, ch = compute.chart(db, k, period)
        bad = [s for s in ch.at(len(pts) - 1) if not s.favourable] if pts and pts[-1].label == clock.label(period) else []
        con = c.constructs[k.id]
        base = {"value": con.value, "unit": sp.unit_label, "n": con.n, "tier": e.trust_tier}
        if bad and k.id not in busy:
            note = " It is monitored and never scored." if k.indicator.held_out else ""
            add(f"change:{k.id}", "change", "change", k.unit, f"Moved the wrong way: {sp.name}",
                base | {"signal": " ".join(s.reason for s in bad) + note, "method": ch.method, "rules": spc.RULE_SET},
                "Decide whether to open an improvement action.", kpi=k, pillar=k.indicator.pillar, owner_id=k.owner_id)
        elif e.state == "below_floor" and not e.too_few and k.id not in busy and not k.indicator.held_out:
            j = js.get(k.unit_id)
            s = next((s for s in j.scores if s.view == "league"), None) if j else None
            r = compute.result_of(s) if s else None
            if r and r.grade and verdict(r.grade, c.frame) != ACT_NOW:
                add(f"record:{k.id}", "record", "record", k.unit, f"Below its floor, but the grade does not show it: {sp.name}",
                    base | {"grade": r.grade.points}, "Decide whether this needs an action.", kpi=k, pillar=k.indicator.pillar, owner_id=k.owner_id)
    for uid, j in js.items():
        if c.kids.get(uid):
            continue
        r = compute.result_of(next(s for s in j.scores if s.view == "league"))
        u = units[uid]
        if not r.reliable(c.frame) and r.due:
            add(f"incomplete:{uid}", "incomplete", "record", u, f"{u.name} sent {r.received} of {r.due} figures",
                {"received": r.received, "due": r.due}, "Find out why the figures are missing. Missing is not the same as poor.")
        if r.grade is None:
            continue
        info = {"grade": r.grade.points, "band": list(r.band), "reliable": r.reliable(c.frame)}
        for p in r.grade.capped_by:
            worst = min((k for k in c.kpis if k.unit_id == uid and k.indicator.pillar == p and k.id in c.constructs and k.id not in c.na
                         and not k.indicator.held_out), key=lambda k: c.evaluate(k, "league").attainment or 0, default=None)
            add(f"floor:{uid}:{p}", "level_floor", "level", u, f"{PILLAR_LABELS[p]} is under its floor in {u.name}",
                info | {"attainment": 100 * r.pillars[p], "floor": 100 * c.frame.pillar_floor[p]},
                "Decide which indicator to act on first.", kpi=worst, pillar=p)
        if verdict(r.grade, c.frame) == ACT_NOW and not r.grade.capped_by:
            add(f"grade:{uid}", "level_grade", "level", u, f"{u.name} is at {VERDICT_LABELS[ACT_NOW]}", info, "Decide where to start.")
    for item in db.scalars(select(GiItem).where(GiItem.tenant_id == tenant_id, GiItem.period == period, GiItem.basis == "gate",
                                                GiItem.status == "open")):
        if item.key not in live:
            item.status, item.status_note = "resolved", "The gate condition no longer stands."
    made += _escalate(db, tenant_id, period, add)
    db.flush()
    return made


def _escalate(db: Session, tenant_id: int, period: str, add) -> int:
    for a in db.scalars(select(CareAction).where(CareAction.tenant_id == tenant_id, CareAction.stage.in_(("refine", "execute")))):
        if a.deadline and a.deadline < clock.now().date() and a.unit.parent:
            if not a.escalated:
                a.escalated = True
                _step(db, a, None, a.stage, f"Past its deadline of {a.deadline:%d %b %Y}. Raised to {a.unit.parent.name}.")
                audit.record(db, tenant_id, None, "care.escalated", "care", a.id, a.unit_id)
            add(f"late:{a.id}", "escalation", "escalation", a.unit.parent, f"Overdue action in {a.unit.name}: {a.action}"[:240],
                {"care_id": a.id}, "Decide what is blocking the action.", owner_id=a.unit.parent.owner_id)
    return 0


def visible_items(db: Session, user: User, period: str) -> list[GiItem]:
    ids = {u.id for u in access.visible_units(user)}
    return [i for i in db.scalars(select(GiItem).where(GiItem.tenant_id == user.tenant_id, GiItem.period == period)
                                  .order_by(GiItem.priority, GiItem.deadline, GiItem.id)) if i.unit_id in ids]


def set_aside(db: Session, user: User, item: GiItem, reason: str) -> None:
    access.require(user, "item.set_aside", item.unit)
    if item.basis == "gate":
        raise RuleError("A gate item cannot be set aside. It clears when the requirement is met.")
    if item.status != "open":
        raise RuleError("This item is no longer open.")
    if len(reason.strip()) < 15:
        raise RuleError("Give the reason in a sentence. It stays in the record.")
    item.status, item.status_note = "set_aside", reason.strip()
    audit.record(db, item.tenant_id, user.id, "item.set_aside", "item", item.id, item.unit_id, reason=reason.strip())


# ------------------------------------------------------------------- CARE

def _step(db: Session, a: CareAction, user: User | None, stage: str, note: str, **detail) -> None:
    a.history.append(CareStep(at=clock.now(), by_id=user.id if user else None, stage=stage, note=note, detail=detail))
    db.flush()


def start(db: Session, user: User, item: GiItem) -> CareAction:
    access.require(user, "care.manage", item.unit)
    if item.kpi is None:
        raise RuleError("This item has no single indicator to measure. Open the action from one of its indicators.")
    if item.status != "open":
        raise RuleError("This item is no longer open.")
    if db.scalar(select(CareAction.id).where(CareAction.kpi_id == item.kpi_id, CareAction.stage != "closed")):
        raise RuleError("An action on this indicator is already running.")
    a = CareAction(tenant_id=item.tenant_id, item_id=item.id, unit_id=item.unit_id, kpi_id=item.kpi_id, stage="calibrate")
    db.add(a)
    db.flush()
    item.status = "in_care"
    _step(db, a, user, "calibrate", "Action opened.")
    audit.record(db, a.tenant_id, user.id, "care.opened", "care", a.id, a.unit_id, item=item.id)
    return a


def advance(db: Session, user: User, a: CareAction, note: str, *, action: str = "", expected: str = "", owner: User | None = None,
            deadline: date | None = None) -> None:
    """Calibrate, Analyze, Refine, Execute, in that order. Closing is not here: only measurement closes."""
    access.require(user, "care.manage", a.unit)
    if a.stage not in STAGES[:4]:
        raise RuleError("This action is waiting for its next measurement." if a.stage == "measure" else "This action is closed.")
    if len(note.strip()) < 10:
        raise RuleError("Write what was found or done, in a sentence.")
    done, detail = a.stage, {}
    if done == "refine":
        if len(action.strip()) < 10 or len(expected.strip()) < 5 or owner is None or deadline is None:
            raise RuleError("An action needs what will be done, the expected effect, a named owner and a deadline.")
        if deadline < clock.now().date():
            raise RuleError("The deadline cannot be in the past.")
        if owner.tenant_id != a.tenant_id or not owner.active or not any(
                r.role in OWNER_ROLES and r.unit_id in {u.id for u in access.lineage(a.unit)} for r in access.active_roles(owner)):
            raise Forbidden("The owner must be a person who works in this unit.")
        a.action, a.expected_effect, a.owner_id, a.deadline, a.escalated = action.strip(), expected.strip(), owner.id, deadline, False
        detail = {"action": a.action, "expected": a.expected_effect, "owner": owner.name, "deadline": str(deadline)}
    if done == "execute":
        # The month still running is the last one the action could not have shaped fully.
        a.executed_period = clock.now().strftime("%Y-%m")
    a.stage = STAGES[STAGES.index(done) + 1]
    _step(db, a, user, done, note.strip(), **detail)
    audit.record(db, a.tenant_id, user.id, "care.advanced", "care", a.id, a.unit_id, done=done, now=a.stage, note=note.strip())


PATIENCE = 3  # periods measured after the action before it goes back to Analyze (assumption AS-08)


def measure_again(db: Session, tenant_id: int, period: str) -> None:
    """Article 29: close on a confirmed signal, otherwise back to Analyze."""
    for a in db.scalars(select(CareAction).where(CareAction.tenant_id == tenant_id, CareAction.stage == "measure")):
        assert a.executed_period is not None
        sp = a.kpi.indicator.spec
        s = compute.series(db, a.kpi, period)
        before = sum(1 for p, _ in s if p <= a.executed_period)
        after = len(s) - before
        if not after:
            continue
        pts = [spc.Point(clock.label(p), c.value, c.n) for p, c in s]
        found = spc.effect_confirmed(pts, sp.spc_method, sp.higher_is_better, before - 1, sp.multiplier)
        if found:
            a.stage, a.closed_at, a.item.status = "closed", clock.now(), "resolved"
            _step(db, a, None, "measure", "The effect is confirmed as a signal. The signal follows the action; it does not prove "
                  "the action caused it. " + found.reason, periods=after)
            audit.record(db, tenant_id, None, "care.closed", "care", a.id, a.unit_id, signal=found.reason)
        elif after >= PATIENCE:
            a.stage, a.loops, a.executed_period = "analyze", a.loops + 1, None
            _step(db, a, None, "measure", f"{after} periods measured after the action without a confirmed signal. Back to Analyze.", periods=after)
            audit.record(db, tenant_id, None, "care.returned", "care", a.id, a.unit_id, periods=after)

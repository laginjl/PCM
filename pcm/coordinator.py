"""The AI coordinator: suggests, drafts, explains and routes. People decide.

Design (see docs/AI_COORDINATOR.md):

1. **Facts come from the engine, not the model.** Every number the coordinator
   mentions is computed here from the database, inside the asking person's
   access scope. The language model only turns those facts into plain words.
2. **It can only suggest.** A suggestion carries text, the evidence it rests on,
   and buttons that open a page or pre-fill a form. It never sets a score,
   changes a weight or target, approves or refuses a change, approves N/A,
   closes a safety gate, gives or removes access, or certifies anything.
   Those buttons do not exist in this module, and model output that claims
   to have done such things is thrown away.
3. **Everything is on record.** Each suggestion is stored (AiSuggestion) with
   the provider and model that wrote it; the person marks it used or dismissed.
4. **Model choice is a setting.** With no model configured the coordinator
   runs in *simulated* mode: the same facts, worded by templates. To use
   MedGemma (or any model) run it on the hospital's own server behind an
   OpenAI-compatible endpoint (vLLM or Ollama) and set PCM_AI_URL and
   PCM_AI_MODEL. Patient data never leaves the building, and PrecisionGate
   stores no patient identifiers in the first place.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import scoring as sc
from . import services as sv
from .models import AiSuggestion, ChangeRequest, Entry, Flag, Incident, Kpi, Unit, User

# What the coordinator may never do. Shown in the UI and sent to the model.
NEVER = [
    "set or change a score, grade, weight, target or floor",
    "approve or refuse a change request",
    "approve a KPI as not applicable",
    "waive, close or downgrade a safety gate or critical event",
    "give, remove or restrict anyone's access",
    "certify a hospital or department",
    "advise on an individual patient's diagnosis or treatment",
]
# The only button types a suggestion may carry.
ALLOWED_ACTIONS = {"open", "ask", "remind", "report"}

SYSTEM_PROMPT = (
    "You are the coordinator inside PrecisionGate, a hospital governance tool. "
    "Rewrite the FACTS for the named reader in short, plain sentences (no jargon, no markdown headings). "
    "Use only numbers that appear in the FACTS. Do not guess causes: say 'may be linked' at most. "
    "You only suggest; people decide. You must never claim to " + "; never claim to ".join(NEVER) + "."
)
# Model output that claims an action it is not allowed to take is discarded.
_FORBIDDEN_CLAIMS = re.compile(
    r"\b(i|we) (have |'ve )?(approved|refused|rejected|changed|updated|set|granted|revoked|waived|closed|certified)\b"
    r"|\b(approved|granted|waived) (it|this|the)\b", re.I)


@dataclass
class Card:
    title: str
    text: str
    kind: str = "info"  # urgent | decision | info | nudge
    evidence: list[dict] = field(default_factory=list)  # {"label", "link"}
    actions: list[dict] = field(default_factory=list)  # {"type", "label", ...}


@dataclass
class Suggestion:
    task: str
    headline: str
    cards: list[Card]
    provider: str
    model: str
    id: int | None = None
    note: str = "Suggestion only. People decide."

    def to_dict(self) -> dict:
        d = asdict(self)
        d["never"] = NEVER
        return d


# ------------------------------------------------------------------ providers

class SimulatedProvider:
    name, model = "simulated", "templates (no AI model connected)"

    def word(self, reader: User, task: str, facts: dict, draft: str) -> str:
        return draft


class OpenAICompatibleProvider:
    """MedGemma (or another model) served on-premises by vLLM or Ollama."""

    name = "medgemma"

    def __init__(self, url: str, model: str, key: str | None = None, timeout: float = 20):
        self.url, self.model, self.key, self.timeout = url.rstrip("/"), model, key, timeout

    def word(self, reader: User, task: str, facts: dict, draft: str) -> str:
        body = {"model": self.model, "temperature": 0.2, "max_tokens": 300, "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({"reader": f"{reader.name} ({reader.role})", "task": task,
                                                    "facts": facts, "plain_draft": draft}, default=str)}]}
        req = urllib.request.Request(self.url + "/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json",
                                      **({"Authorization": f"Bearer {self.key}"} if self.key else {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            text = json.load(r)["choices"][0]["message"]["content"].strip()
        if not text or _FORBIDDEN_CLAIMS.search(text) or _new_numbers(text, facts, draft):
            return draft  # fall back to the engine's own wording
        return text


def _numbers(s: str) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", s))


def _new_numbers(text: str, facts: dict, draft: str) -> bool:
    """True if the model introduced a number that is not in the facts (a likely hallucination)."""
    known = _numbers(json.dumps(facts, default=str)) | _numbers(draft)
    return bool(_numbers(text) - known)


def provider():
    url = os.environ.get("PCM_AI_URL")
    if url:
        return OpenAICompatibleProvider(url, os.environ.get("PCM_AI_MODEL", "google/medgemma-2-e4b-it"),
                                        os.environ.get("PCM_AI_KEY"))
    return SimulatedProvider()


def status() -> dict:
    p = provider()
    return {"provider": p.name, "model": p.model, "simulated": p.name == "simulated", "never": NEVER}


def _word(p, reader, task, facts, draft) -> str:
    try:
        return p.word(reader, task, facts, draft)
    except Exception:  # model down or slow: the engine's wording still works
        return draft


def _save(db: Session, user: User, s: Suggestion, object_type=None, object_id=None) -> Suggestion:
    for c in s.cards:
        assert all(a["type"] in ALLOWED_ACTIONS for a in c.actions), "coordinator may only suggest"
    row = AiSuggestion(at=sv.now(), user_id=user.id, task=s.task, provider=s.provider, model=s.model,
                       object_type=object_type, object_id=object_id, output=s.to_dict())
    db.add(row)
    db.flush()
    s.id = row.id
    return s


def _label(u: Unit, root_ids: set[int]) -> str:
    if u.level == "department" and u.parent and u.parent_id not in root_ids:
        return f"{u.parent.name} · {u.name}"
    return u.name


def _visible_depts(user: User) -> list[Unit]:
    out, seen = [], set()
    blocked = sv.restricted_ids(user)
    for r in sv.view_roots(user):
        for d in sv.departments_under(r):
            if d.id not in seen and not ({a.id for a in sv.ancestors(d)} & blocked):
                seen.add(d.id)
                out.append(d)
    return out


# --------------------------------------------------------------------- tasks

def digest(db: Session, user: User, at: datetime | None = None) -> Suggestion:
    """What needs this person today, worst first, inside their own access."""
    at = at or sv.now()
    period = sv.period_of(at)
    p = provider()
    cards: list[Card] = []
    # 1. Questions waiting for this person's answer (everyone, staff included)
    mine = db.scalars(select(Flag).where(Flag.answer.is_(None))).all()
    to_me = [f for f in mine if f.to_user_id == user.id or (f.to_user_id is None and user.role == "hod"
                                                           and f.unit_id == user.unit_id)]
    for f in to_me[:3]:
        age = int((at - f.raised_at).total_seconds() // 3600)
        cards.append(Card(f"{f.raised_by.name} asked you a question",
                          f"“{f.question}” Asked {age} h ago. Questions from leadership are expected within 24 h.",
                          "urgent", actions=[{"type": "open", "label": "Answer now", "link": "/inbox"}]))
    if user.role == "owner":
        kpis = db.scalars(select(Kpi).where(Kpi.owner_id == user.id)).all()
        today = at.date()
        done = {e.kpi_id for e in db.scalars(select(Entry).where(Entry.kpi_id.in_([k.id for k in kpis]),
                                                                   Entry.entry_date == today)).all()} if kpis else set()
        todo = [k for k in kpis if k.frequency == "daily" and k.id not in done]
        if todo:
            cards.append(Card("Entries due today", "Not yet entered today: " + ", ".join(k.name for k in todo[:5]) + ".",
                              "nudge", actions=[{"type": "open", "label": "Open my entry sheet",
                                                 "link": f"/grid/{user.unit_id}"}]))
        if not cards:
            cards.append(Card("You are up to date", "Nothing is waiting for you. Thank you.", "info"))
        facts = {"cards": [asdict(c) for c in cards]}
        return _save(db, user, Suggestion("digest", _word(p, user, "digest", facts, "Your tasks for today."),
                                          cards, p.name, p.model))

    depts = _visible_depts(user)
    root_ids = {r.id for r in sv.view_roots(user)}
    dept_ids = [d.id for d in depts]
    # 2. Safety gate first
    for inc in db.scalars(select(Incident).where(Incident.priority == "P1", Incident.unit_id.in_(dept_ids))).all():
        st = sc.CriticalEvent(inc.occurred_at, inc.contained_at, inc.reviewed_at).status(at)
        if st == "breach":
            step = "containment" if inc.contained_at is None else "review"
            owner = _hod(db, inc.unit)
            cards.append(Card(f"Safety breach: {_label(inc.unit, root_ids)}",
                              f"The {step} of “{inc.title}” is past its deadline. "
                              + (f"The department head is {owner.name}." if owner else ""),
                              "urgent", evidence=[{"label": f"Incident #{inc.id}", "link": f"/incidents/{inc.id}"}],
                              actions=[{"type": "open", "label": "Open incident", "link": f"/incidents/{inc.id}"}]
                              + ([{"type": "ask", "label": f"Ask {owner.name.split(' (')[0]}", "unit_id": inc.unit_id,
                                   "to_user_id": owner.id, "incident_id": inc.id,
                                   "draft": f"The {step} of “{inc.title}” is overdue. What is blocking it, and when will it be done?"}]
                                 if owner and owner.id != user.id else [])))
    # 3. Decisions only this person can take
    if user.role == "director":
        pend = [c for c in db.scalars(select(ChangeRequest).where(ChangeRequest.status == "pending")).all()
                if sv.directs(user, c.unit) and c.proposed_by_id != user.id]
        for c in pend[:3]:
            r = review_change(db, user, c, save=False)
            cards.append(Card(f"Decision for you: {c.proposed_by.name.split(' (')[0]} asks to change "
                              f"{(c.kpi.name if c.kpi else 'pillar weights')}", r.cards[0].text, "decision",
                              evidence=r.cards[0].evidence,
                              actions=[{"type": "open", "label": "Review request", "link": f"/changes#c{c.id}"}]))
    # 4. KPIs at the floor with no incident report, biggest falls, missing entries (by person)
    late_people: dict[int, list[str]] = {}
    floor_cards = []
    for d in depts:
        incidents = db.scalars(select(Incident).where(Incident.unit_id == d.id)).all()
        for k in db.scalars(select(Kpi).where(Kpi.unit_id == d.id)).all():
            v = sv.kpi_view(db, k, period, incidents=incidents)
            if v.below_floor and not v.has_incident and len(floor_cards) < 3:
                floor_cards.append(Card(f"{_label(d, root_ids)}: {k.name} hit its floor",
                                        "A value reached the safety floor and no incident report is linked to it. "
                                        "This may need a report, or the entry may be wrong.", "nudge",
                                        evidence=[{"label": k.code, "link": f"/kpi/{k.id}"}],
                                        actions=[{"type": "open", "label": "See the KPI", "link": f"/kpi/{k.id}"}]))
            if v.result.state == "overdue" and k.owner_id:
                late_people.setdefault(k.owner_id, []).append(k.name)
    cards += floor_cards
    if late_people and user.role in ("hod", "director", "manager"):
        names = []
        for uid, ks in list(late_people.items())[:4]:
            u = db.get(User, uid)
            names.append((u, ks))
        txt = "; ".join(f"{u.name.split(' (')[0]}: {', '.join(ks[:2])}" for u, ks in names)
        cards.append(Card("People behind on entries", f"No entries yet this month. {txt}.", "nudge",
                          actions=[{"type": "remind", "label": f"Remind {u.name.split(' (')[0]}", "unit_id": u.unit_id,
                                    "to_user_id": u.id,
                                    "draft": f"Reminder: please enter this month's figures for {', '.join(ks[:3])}."}
                                   for u, ks in names if u.id != user.id][:3]))
    # 5. Unanswered questions this person raised
    raised = [f for f in mine if f.raised_by_id == user.id]
    if raised:
        oldest = min(raised, key=lambda f: f.raised_at)
        hrs = int((at - oldest.raised_at).total_seconds() // 3600)
        cards.append(Card("Waiting for answers", (f"{len(raised)} questions you asked are unanswered. " if len(raised) > 1 else "1 question you asked is unanswered. ")
                          + f"The oldest, to {(oldest.to_user or oldest.unit).name.split(' (')[0]}, is {hrs} h old.", "info",
                          actions=[{"type": "open", "label": "See questions", "link": "/inbox"}]))
    if not cards:
        cards.append(Card("All clear", "No breaches, decisions or missing data need you right now.", "info"))
    kinds = {"urgent": 0, "decision": 1, "nudge": 2, "info": 3}
    cards.sort(key=lambda c: kinds[c.kind])
    n_urgent = sum(c.kind == "urgent" for c in cards)
    other = len(cards) - n_urgent
    draft = (f"{n_urgent} urgent and {other} other item{'s' if other != 1 else ''} for you today."
             if n_urgent else f"{len(cards)} item{'s' if len(cards) != 1 else ''} for you today. Nothing urgent.")
    facts = {"cards": [{"title": c.title, "text": c.text} for c in cards[:6]]}
    return _save(db, user, Suggestion("digest", _word(p, user, "digest", facts, draft), cards[:7], p.name, p.model))


def _hod(db: Session, unit: Unit) -> User | None:
    return db.scalars(select(User).where(User.unit_id == unit.id, User.role == "hod")).first()


def explain_kpi(db: Session, user: User, kpi: Kpi, at: datetime | None = None) -> Suggestion:
    """'What changed and why might it have' for one KPI, from its own evidence."""
    at = at or sv.now()
    p = provider()
    period = sv.period_of(at)
    prev = sv.previous_periods(period, 2)[1]
    now_v, prev_v = sv.kpi_view(db, kpi, period), sv.kpi_view(db, kpi, prev)
    unit = kpi.unit_label or ""
    better = "lower" if kpi.lower_is_better else "higher"
    lines, evidence = [], []
    if now_v.result.value is None:
        lines.append(f"No usable value this month yet ({now_v.result.state.replace('_', ' ')}).")
    else:
        lines.append(f"This month: {now_v.result.value:.1f}{unit} from {now_v.result.volume} entries "
                     f"(target {kpi.target:g}, floor {kpi.floor:g}; {better} is better).")
        if prev_v.result.value is not None:
            delta = now_v.result.value - prev_v.result.value
            worse = (delta > 0) == kpi.lower_is_better and abs(delta) > 1e-9
            lines.append(f"Last month: {prev_v.result.value:.1f}{unit}, so it is "
                         f"{'worse' if worse else 'better or the same'} by {abs(delta):.1f}.")
    late = [e for e in now_v.entries if e.late]
    corr = [e for e in now_v.entries if e.supersedes_id]
    floor_hits = [e for e in now_v.entries if sc.normalise(e.value, kpi.target, kpi.floor) == 0.0]
    if floor_hits:
        lines.append(f"{len(floor_hits)} entr{'y' if len(floor_hits) == 1 else 'ies'} reached the floor"
                     + ("; an incident report covers them." if now_v.has_incident else "; no incident report is linked."))
        evidence += [{"label": f"{e.case_ref or 'entry'} = {e.value:g}", "link": f"/entry/{e.id}"} for e in floor_hits[:3]]
    if corr:
        lines.append(f"{len(corr)} value(s) were corrected after entry. Corrections are allowed but worth a look.")
        evidence += [{"label": f"correction: {e.case_ref or e.id}", "link": f"/entry/{e.id}"} for e in corr[:2]]
    if late:
        lines.append(f"{len(late)} entr{'y was' if len(late) == 1 else 'ies were'} made late.")
    by_person: dict[str, int] = {}
    for e in now_v.entries:
        by_person[e.entered_by.name.split(" (")[0]] = by_person.get(e.entered_by.name.split(" (")[0], 0) + 1
    if by_person:
        lines.append("Entered by: " + ", ".join(f"{n} ({c})" for n, c in by_person.items()) + ".")
    lines.append("These are patterns in the data, not proven causes.")
    draft = " ".join(lines)
    asks = []
    hod = _hod(db, kpi.unit)
    if kpi.owner and kpi.owner_id != user.id and user.role != "owner":
        asks.append({"type": "ask", "label": f"Ask {kpi.owner.name.split(' (')[0]} (enters it)", "unit_id": kpi.unit_id,
                     "kpi_id": kpi.id, "to_user_id": kpi.owner_id,
                     "draft": f"Please check this month's {kpi.name} entries"
                              + (" that reached the floor" if floor_hits else "") + ". Are the values correct?"})
    if hod and hod.id != user.id and user.role in ("ceo", "director", "leader", "manager", "quality"):
        asks.append({"type": "ask", "label": f"Ask {hod.name.split(' (')[0]} (HOD)", "unit_id": kpi.unit_id,
                     "kpi_id": kpi.id, "to_user_id": hod.id,
                     "draft": f"{kpi.name} is {('below target' if (now_v.result.x or 0) < 1 else 'on target')} this month. "
                              "What is driving it, and what is the plan?"})
    if floor_hits and not now_v.has_incident:
        asks.append({"type": "report", "label": "Start an incident report", "link":
                     f"/incidents/new?unit_id={kpi.unit_id}&kpi_id={kpi.id}"})
    facts = {"kpi": kpi.name, "lines": lines}
    card = Card(f"What changed: {kpi.name}", _word(p, user, "explain_kpi", facts, draft), "info", evidence, asks)
    return _save(db, user, Suggestion("explain_kpi", kpi.name, [card], p.name, p.model), "kpi", kpi.id)


def review_change(db: Session, user: User, c: ChangeRequest, save: bool = True) -> Suggestion:
    """Points for the director to weigh before deciding a request. Never a decision."""
    p = provider()
    period = sv.period_of(sv.now())
    unit = c.unit
    before = sv.score_unit(db, unit, period)
    points, evidence = [], []
    after_grade = None
    if c.kind == "kpi_weight" and c.kpi:
        new_w = c.new_value["weight"]
        res = [sc.KpiResult(k.kpi_id, k.pillar, new_w if k.kpi_id == c.kpi_id else k.weight, k.state, k.value, k.x,
                            k.trust_tier, k.volume) for k in before.kpis]
        after_grade = sc.score_department(unit.id, unit.name, res, unit.weights or {}, before.gate).grade
        mine = next((k for k in before.kpis if k.kpi_id == c.kpi_id), None)
        x = mine.x if mine else None
        if mine and x is None and mine.value is not None:
            x = sc.normalise(mine.value, c.kpi.target, c.kpi.floor)
            points.append(f"{c.kpi.name} has too few cases to be scored this month ({mine.volume} so far), "
                          f"but its value is {mine.value:.0f} against a target of {c.kpi.target:g}.")
        if x is not None:
            doing = "meeting its target" if x >= 1 else ("at its floor" if x <= 0 else "below target")
            points.append(f"{c.kpi.name} is currently {doing}.")
            if new_w < c.old_value["weight"] and x < 1:
                points.append("Lowering the weight of a KPI that is below target raises the department's grade "
                              "without any change in care. Check this is not score inflation, and consider fixing "
                              "the cause (for example night cover) instead.")
            if new_w > c.old_value["weight"] and x < 1:
                points.append("Raising its weight puts more focus on fixing it; the grade cannot rise from this change alone.")
        same_pillar = [k for k in before.kpis if k.pillar == c.kpi.pillar and k.state != "not_applicable"]
        if len(same_pillar) == 1:
            points.append("It is the only KPI in its pillar, so its weight cannot change the grade.")
        evidence.append({"label": c.kpi.code, "link": f"/kpi/{c.kpi_id}"})
    elif c.kind == "pillar_weights":
        after_grade = sc.geometric_grade(before.pillars, c.new_value["weights"])
        errs = sc.check_weights(c.new_value["weights"], unit.template or "")
        points += errs or ["The safety weight stays at or above its minimum."]
    if after_grade is not None and before.grade is not None:
        if abs(after_grade - before.grade) < 0.05:
            points.insert(0, f"If approved, {unit.name}'s grade would barely move this month (stays at "
                             f"{before.grade:.1f}). The change is mainly about priorities, and future months.")
        else:
            points.insert(0, f"If approved, {unit.name}'s grade would move from {before.grade:.1f} to {after_grade:.1f} "
                             f"this month, with the same data.")
    recent = db.scalars(select(ChangeRequest).where(ChangeRequest.proposed_by_id == c.proposed_by_id,
                                                   ChangeRequest.proposed_at >= sv.now() - timedelta(days=90))).all()
    if len(recent) >= 3:
        points.append(f"{c.proposed_by.name.split(' (')[0]} has made {len(recent)} requests in 90 days.")
    points.append(f"Reason given: “{c.reason}”.")
    draft = " ".join(points)
    card = Card("Points to weigh", _word(p, user, "review_change", {"points": points}, draft), "decision", evidence)
    s = Suggestion("review_change", "Before you decide", [card], p.name, p.model,
                   note="The coordinator does not approve or refuse. You decide.")
    return _save(db, user, s, "change_request", c.id) if save else s


def draft_question(db: Session, user: User, unit: Unit, kpi: Kpi | None = None,
                   incident: Incident | None = None) -> Suggestion:
    """Suggest who should answer, and a clear question to send them."""
    p = provider()
    hod = _hod(db, unit)
    if incident:
        to = hod
        q = (f"About incident “{incident.title}”: what has been done so far, what is still open, "
             f"and when will the review be complete?")
    elif kpi:
        v = sv.kpi_view(db, kpi, sv.period_of(sv.now()))
        data_issue = v.below_floor and not v.has_incident or any(e.supersedes_id for e in v.entries)
        to = kpi.owner if data_issue and kpi.owner else hod
        q = (f"{kpi.name}: some entries this month need checking (floor values or corrections). Please confirm "
             f"the values against the source register." if data_issue else
             f"{kpi.name} is {'below' if (v.result.x or 0) < 1 else 'at'} target this month. What is driving it, "
             f"and what is the plan with dates?")
    else:
        to, q = hod, f"How is {unit.name} doing this month, and where do you need support?"
    to = to or hod
    if to is None or to.id == user.id:
        to = None
    why = ("The person who enters this data can confirm the values." if to and kpi and to.id == kpi.owner_id
           else "The department head owns performance and actions.")
    card = Card("Suggested question", _word(p, user, "draft_question", {"question": q}, q), "info",
                actions=[{"type": "ask", "label": f"Send to {to.name.split(' (')[0]}" if to else "Send",
                          "unit_id": unit.id, "kpi_id": kpi.id if kpi else None,
                          "incident_id": incident.id if incident else None,
                          "to_user_id": to.id if to else None, "draft": q}])
    card.evidence = [{"label": why, "link": None}]
    return _save(db, user, Suggestion("draft_question", "Draft", [card], p.name, p.model))


_TRIAGE = [
    ("P1", r"death|died|cardiac arrest|wrong (patient|site|side)|retained|fall with (fracture|head)|"
           r"transfusion reaction|suicide|abduct|sentinel|anaphyla", "possible sentinel or critical event"),
    ("P2", r"fall|medication error|wrong (drug|dose)|pressure (ulcer|injury)|delay(ed)? (in )?(treatment|thromboly)|"
           r"needle ?stick|restrain|self.?discharge|lama|violence", "harm or near-harm to a patient or staff member"),
    ("P3", r"near miss|equipment|stock|shortage|delay|complaint|lab|report", "near miss or process problem"),
]


def triage_incident(db: Session, user: User, text: str) -> Suggestion:
    """Suggest a priority for a new incident report. The reporter chooses."""
    p = provider()
    pri, why = "P4", "no harm described"
    for level, pat, reason in _TRIAGE:
        if re.search(pat, text, re.I):
            pri, why = level, reason
            break
    draft = (f"Suggested priority {pri}: the description mentions a {why}. "
             + ("P1 starts the 24-hour containment and 7-day review clock. " if pri == "P1" else "")
             + "You choose the final priority; if unsure, choose the higher one.")
    card = Card("Suggested priority", _word(p, user, "triage", {"priority": pri, "why": why}, draft), "info")
    card.actions = []
    s = Suggestion("triage", pri, [card], p.name, p.model)
    s.headline = pri
    return _save(db, user, s)

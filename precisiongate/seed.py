"""Synthetic demonstration group. Everything here is invented: no real hospital, person or patient.

The seed plays seventeen months through the real services, moving a test clock, so the demo database
has gone through the same entry, verification, scoring, signing and approval steps as a live one.

    PG_ENV=demo PG_DATABASE_URL=sqlite:////tmp/pg.db python -m precisiongate.seed
"""
from __future__ import annotations

import math
import os
import random
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import clock
from . import db as database
from .domain.frame import (
    CLINICAL,
    CLINICAL_SUPPORT,
    CRITICAL_CARE,
    EXPERIENCE,
    FINANCE,
    NON_CLINICAL,
    OPERATIONS,
    SAFETY,
    WARD,
    Frame,
)
from .models import (
    AttentionPolicy,
    CareAction,
    CriticalRequirement,
    Evidence,
    FrameVersion,
    GiItem,
    Indicator,
    Judgement,
    Kpi,
    Licence,
    MetricSpec,
    RoleAssignment,
    Standard,
    Tenant,
    Unit,
    User,
    WeightSet,
)
from .services import changes, cycle, events, evidence, intelligence, judging

FIRST, LAST = "2025-07", "2026-11"
DEMO_NOW = "2026-12-22T10:00:00"

# code: (name, definition, kind, numerator, denominator, multiplier, unit, higher is better, source, minimum volume,
#        chart, floor, target, usual level, usual volume)
SPECS = {
    "HH": ("Hand hygiene compliance", "Observed opportunities where hand hygiene was done, out of all observed opportunities.",
           "proportion", "Opportunities with hand hygiene done", "Opportunities observed", 100, "%", True, "Infection control audit", 30, "p", 60, 90, 87, 220),
    "FALL": ("Patient falls", "Falls for each 1,000 patient days.", "count_rate", "Falls", "Patient days", 1000, "per 1,000 days", False,
             "Incident register", 300, "u", 4, 1, 1.3, 1500),
    "MED": ("Medication errors reaching the patient", "Errors that reached the patient, for each 1,000 patient days.", "count_rate",
            "Errors that reached the patient", "Patient days", 1000, "per 1,000 days", False, "Incident register", 300, "u", 5, 1, 1.2, 1400),
    "CLABSI": ("Central line infections", "Confirmed central line bloodstream infections for each 1,000 line days.", "count_rate",
               "Confirmed infections", "Central line days", 1000, "per 1,000 line days", False, "Infection control register", 100, "u", 6, 1, 1.3, 620),
    "RET72": ("Return to emergency within 72 hours", "Patients returning with a similar complaint within 72 hours.", "proportion",
              "Patients who returned", "Emergency visits", 100, "%", False, "Hospital information system", 100, "p", 4, 1, 1.3, 2100),
    "ABX": ("Sepsis antibiotics within one hour", "Patients with suspected sepsis given antibiotics within one hour.", "proportion",
            "Given within one hour", "Patients with suspected sepsis", 100, "%", True, "Emergency chart review", 10, "p", 50, 90, 86, 64),
    "D2B": ("Door to balloon time", "Median time from arrival to balloon for primary angioplasty.", "time_median", "", "", 1, "minutes",
            False, "Cath lab log", 5, "xmr", 150, 90, 93, 18),
    "SMR": ("Unplanned return to intensive care within 48 hours", "Patients readmitted within 48 hours of leaving.", "proportion",
            "Patients who returned", "Patients discharged from intensive care", 100, "%", False, "Hospital information system", 20, "p", 8, 2, 2.4, 130),
    "VTE": ("Clot prevention given when indicated", "Eligible patients who received clot prevention.", "proportion",
            "Patients who received it", "Eligible patients", 100, "%", True, "Chart review", 20, "p", 65, 95, 92, 110),
    "REOP": ("Unplanned return to theatre", "Operations followed by an unplanned return in the same stay.", "proportion",
             "Unplanned returns", "Operations", 100, "%", False, "Theatre register", 50, "p", 4, 1, 1.2, 420),
    "CHECK": ("Surgical safety checklist complete", "Operations with all three parts of the checklist complete.", "proportion",
              "Operations with a complete checklist", "Operations audited", 100, "%", True, "Theatre audit", 30, "p", 80, 100, 98.5, 140),
    "CRIT": ("Critical results told within 30 minutes", "Critical results communicated to the clinician within 30 minutes.", "proportion",
             "Told within 30 minutes", "Critical results", 100, "%", True, "Laboratory system", 20, "p", 70, 95, 93.5, 160),
    "SAMPLE": ("Samples mislabelled", "Mislabelled samples out of all samples received.", "proportion", "Mislabelled samples",
               "Samples received", 1000, "per 1,000", False, "Laboratory system", 500, "p", 3, 0.5, 0.6, 9000),
    "D2D": ("Door to doctor time", "Median time from arrival to first contact with a doctor.", "time_median", "", "", 1, "minutes", False,
            "Hospital information system", 20, "xmr", 45, 15, 17, 60),
    "BED": ("Beds ready within 60 minutes of discharge", "Discharged beds cleaned and ready within 60 minutes.", "proportion",
            "Beds ready in time", "Discharges", 100, "%", True, "Bed management log", 30, "p", 55, 90, 85, 210),
    "OTST": ("First operation starts on time", "First listed operations starting within 15 minutes of plan.", "proportion",
             "Started on time", "First listed operations", 100, "%", True, "Theatre register", 20, "p", 50, 90, 85, 88),
    "TAT": ("Urgent test turnaround", "Median time from sample receipt to result for urgent tests.", "time_median", "", "", 1, "minutes",
            False, "Laboratory system", 20, "xmr", 90, 45, 47, 60),
    "CLAIM": ("Claims sent within three days", "Insurance claims sent within three days of discharge.", "proportion", "Claims sent in time",
              "Claims due", 100, "%", True, "Billing system", 30, "p", 60, 95, 92, 480),
    "COST": ("Cost against budget", "Actual running cost as a share of the approved budget.", "value", "", "", 1, "% of budget", False,
             "Finance system", 1, "xmr", 115, 100, 101, 1),
    "BILL": ("Bills ready within 24 hours of discharge", "Final bills ready within 24 hours.", "proportion", "Bills ready in time",
             "Discharges", 100, "%", True, "Billing system", 30, "p", 70, 98, 96, 300),
    "PSAT": ("Patients who would recommend us", "Survey answers of 9 or 10 out of 10.", "proportion", "Answers of 9 or 10", "Survey answers",
             100, "%", True, "Patient survey", 20, "p", 55, 85, 81, 95),
    "STAFF": ("Shifts with planned staffing", "Shifts where actual staffing met the plan.", "proportion", "Shifts that met the plan", "Shifts",
              100, "%", True, "Duty roster", 20, "p", 70, 95, 92.5, 90),
    "DRILL": ("Staff with current fire and safety training", "Staff in post with training in date.", "proportion", "Staff with training in date",
              "Staff in post", 100, "%", True, "Training register", 10, "p", 60, 95, 92, 60),
    "QUERY": ("Billing questions answered in two days", "Patient billing questions answered within two working days.", "proportion",
              "Answered in time", "Questions received", 100, "%", True, "Help desk log", 20, "p", 60, 95, 91, 120),
    "WAIT": ("Night calls answered within five minutes", "Call bells at night answered within five minutes.", "proportion",
             "Answered in time", "Night calls sampled", 100, "%", True, "Ward sample", 20, "p", 50, 90, 86, 120),
}
FROM_SYSTEM = {"RET72", "SMR", "CRIT", "SAMPLE", "D2D", "TAT", "CLAIM", "COST", "BILL"}

# template: (unit type, weights C S O F E, not applicable, indicators, held out indicators)
TEMPLATES = {
    "Emergency": (CRITICAL_CARE, (30, 35, 15, 10, 10), (), [("ABX", CLINICAL), ("D2B", CLINICAL), ("HH", SAFETY), ("MED", SAFETY),
                  ("D2D", OPERATIONS), ("COST", FINANCE), ("PSAT", EXPERIENCE), ("STAFF", EXPERIENCE)], [("RET72", CLINICAL)]),
    "Intensive Care": (CRITICAL_CARE, (30, 35, 15, 10, 10), (), [("SMR", CLINICAL), ("VTE", CLINICAL), ("HH", SAFETY), ("CLABSI", SAFETY),
                       ("BED", OPERATIONS), ("COST", FINANCE), ("STAFF", EXPERIENCE)], [("WAIT", EXPERIENCE)]),
    "Operating Theatres": (CRITICAL_CARE, (25, 35, 20, 10, 10), (), [("REOP", CLINICAL), ("CHECK", SAFETY), ("HH", SAFETY), ("OTST", OPERATIONS),
                           ("COST", FINANCE), ("STAFF", EXPERIENCE)], []),
    "Internal Medicine": (WARD, (30, 30, 20, 10, 10), (), [("VTE", CLINICAL), ("FALL", SAFETY), ("MED", SAFETY), ("HH", SAFETY), ("BED", OPERATIONS),
                          ("BILL", FINANCE), ("PSAT", EXPERIENCE)], [("WAIT", EXPERIENCE)]),
    "Laboratory": (CLINICAL_SUPPORT, (25, 25, 30, 10, 10), (), [("CRIT", CLINICAL), ("SAMPLE", SAFETY), ("TAT", OPERATIONS), ("COST", FINANCE),
                   ("STAFF", EXPERIENCE)], []),
    "Billing and Claims": (NON_CLINICAL, (0, 15, 35, 35, 15), (CLINICAL,), [("DRILL", SAFETY), ("BILL", OPERATIONS), ("CLAIM", FINANCE),
                           ("QUERY", EXPERIENCE)], []),
}
PARENTS = {"hospital_corporate": (30, 30, 15, 15, 10), "hospital_trust": (30, 30, 15, 10, 15), "hospital_government": (32, 32, 16, 8, 12),
           "group": (30, 30, 15, 12.5, 12.5)}
HOSPITALS = [("Nirvaha City Hospital", "hospital_corporate", "city", 1.0), ("Nirvaha Riverside Hospital", "hospital_trust", "riverside", 0.7),
             ("Nirvaha Teaching Hospital", "hospital_government", "teaching", 1.4)]
ACTIVITY = {"Emergency": 700, "Intensive Care": 620, "Operating Theatres": 500, "Internal Medicine": 1500, "Laboratory": 400, "Billing and Claims": 200}

PEOPLE = ["Aarav Menon", "Bhavna Rao", "Chetan Iyer", "Divya Nair", "Eshan Kulkarni", "Farida Sheikh", "Gautam Pillai", "Harini Reddy", "Imran Qureshi", "Jaya Shetty", "Kiran Desai", "Leela Varma", "Manoj Bhat", "Nisha George", "Omkar Patil", "Pooja Hegde", "Qadir Khan", "Ritu Sharma", "Sanjay Kamath", "Tara Joseph", "Uday Prabhu", "Vidya Krishnan", "Waseem Ahmed", "Yamini Das", "Zoya Fernandes", "Arjun Shenoy", "Bina Thomas", "Charu Mehta", "Dev Nambiar", "Ela Dsouza", "Faisal Ansari", "Gita Mohan", "Hari Naik", "Indu Balan", "Jatin Vora", "Kavya Pai", "Lokesh Gowda", "Meera Sen", "Naveen Alva", "Oviya Raj", "Prakash Rai", "Reema Kapoor", "Suresh Bangera", "Tanvi Joshi", "Usha Pinto", "Vikram Rane", "Yash Malhotra", "Zubin Irani"]

# (hospital key, department, code): how the usual level moves. Each is a story the demo shows.
LEVEL = {("city", "Intensive Care", "HH"): 64, ("teaching", "Internal Medicine", "BED"): 60,
         ("teaching", "Emergency", "D2D"): 31, ("riverside", "Internal Medicine", "PSAT"): 68, ("city", "Emergency", "ABX"): 62,
         ("teaching", "Internal Medicine", "VTE"): 77, ("riverside", "Billing and Claims", "CLAIM"): 82}
SHIFT = {("teaching", "Laboratory", "TAT"): ("2026-10", 76), ("city", "Emergency", "ABX"): ("2026-08", 90),
         ("city", "Internal Medicine", "FALL"): ("2026-11", 9), ("riverside", "Emergency", "RET72"): ("2026-11", 3.6)}
MISSING = {("riverside", "Internal Medicine", "HH"), ("riverside", "Internal Medicine", "VTE"), ("riverside", "Internal Medicine", "BED"),
           ("teaching", "Operating Theatres", "STAFF")}
UNVERIFIED = {("teaching", "Emergency", "HH"), ("teaching", "Emergency", "MED"), ("city", "Intensive Care", "VTE"), ("riverside", "Operating Theatres", "CHECK")}


def at(period: str, day: int, hour: int = 10) -> None:
    y, m = map(int, period.split("-"))
    os.environ["PG_FIXED_NOW"] = datetime(y, m, day, hour).isoformat()


def content(spec: tuple, level: float, volume: float, r: random.Random) -> dict:
    kind, mult = spec[2], spec[5]
    if kind == "time_median":
        return {"values": [round(max(1, r.lognormvariate(math.log(level), 0.28)), 1) for _ in range(max(5, int(volume)))]}
    if kind == "value":
        return {"value": round(r.gauss(level, 1.4), 1)}
    n = max(5, int(volume * r.uniform(0.9, 1.1)))
    q = level / mult
    if kind == "proportion":
        num = sum(r.random() < q for _ in range(n)) if n < 3000 else min(n, max(0, round(r.gauss(n * q, math.sqrt(n * q)))))
        return {"numerator": num, "denominator": n}
    lam, k, p = math.exp(-n * q), 0, r.random()
    while p > lam:
        p *= r.random()
        k += 1
    return {"numerator": k, "denominator": n}


def seed(s: Session, first: str = FIRST, last: str = LAST) -> Tenant:
    if s.scalar(select(Tenant.id).limit(1)):
        raise SystemExit("This database already holds data. The demo is only written to an empty one.")
    r = random.Random(20261222)
    names = iter(PEOPLE)
    at(first, 1)
    t = Tenant(name="Nirvaha Health Network", synthetic=True)
    s.add(t)
    s.flush()
    start = date(2025, 4, 1)
    who: dict[str, User] = {}

    def unit(level: str, name: str, kind: str, template: str, parent: Unit | None, activity: float = 1) -> Unit:
        u = Unit(tenant_id=t.id, parent_id=parent.id if parent else None, level=level, name=name, unit_type=kind, template=template,
                 activity=activity, activity_basis="Weighted patient days a month (provisional conversion)", effective_from=start)
        s.add(u)
        s.flush()
        return u

    def person(login: str, title: str, role: str, u: Unit) -> User:
        p = User(tenant_id=t.id, login=login, name=next(names), title=title)
        s.add(p)
        s.flush()
        s.add(RoleAssignment(user_id=p.id, role=role, unit_id=u.id, starts=clock.now()))
        who[login] = p
        return p

    group = unit("group", t.name, "group", "group", None)
    ceo = person("ceo", "Group chief executive", "group_ceo", group)
    group.owner_id = ceo.id
    person("gquality", "Group quality lead", "group_quality", group)
    person("council", "Chair, clinical and quality council", "council", group)
    person("board", "Chair, interim standards board", "standards_board", group)
    person("auditor", "Internal auditor", "auditor", group)
    person("it", "System administrator", "it_admin", group)

    frame = Frame()
    s.add(FrameVersion(tenant_id=t.id, version=frame.version, status="provisional", constants=frame.to_dict(), fingerprint=frame.fingerprint(),
                       effective_cycle=first, reason="First frame, from the provisional constants of PCM Version 2.", approved_by_id=who["board"].id))
    s.add(AttentionPolicy(tenant_id=t.id, version="AP-1", status="provisional", rules=intelligence.DEFAULT_POLICY, effective_cycle=first))
    order = (CLINICAL, SAFETY, OPERATIONS, FINANCE, EXPERIENCE)
    for name, w in [*PARENTS.items(), *((n, v[1]) for n, v in TEMPLATES.items())]:
        s.add(WeightSet(tenant_id=t.id, template=name, unit_type=TEMPLATES[name][0] if name in TEMPLATES else "group" if name == "group" else "hospital", weights={p: x / 100 for p, x in zip(order, w, strict=True)},
                        not_applicable=list(TEMPLATES[name][2]) if name in TEMPLATES else [], effective_cycle=first))
    specs = {}
    for code, x in SPECS.items():
        specs[code] = MetricSpec(tenant_id=t.id, code=code, name=x[0], definition=x[1], kind=x[2], numerator=x[3], denominator=x[4], multiplier=x[5],
                                 unit_label=x[6], higher_is_better=x[7], source_system=x[8], minimum_volume=x[9], spc_method=x[10],
                                 reference="Illustrative for the demo. Each group ratifies its own.", effective_cycle=first)
        s.add(specs[code])
    s.flush()
    inds: dict[tuple[str, str], Indicator] = {}
    for tpl, (_, _, _, scored, held) in TEMPLATES.items():
        for code, pillar in [*scored, *held]:
            i = Indicator(spec_id=specs[code].id, pillar=pillar, template=tpl, held_out=(code, pillar) in held,
                          relevance=f"Core indicator for {tpl}." if (code, pillar) in scored else "Watched for neglect. Never scored.")
            s.add(i)
            s.flush()
            inds[tpl, code] = i
            s.add(Standard(tenant_id=t.id, indicator_id=i.id, floor=SPECS[code][11], target=SPECS[code][12],
                           source="Illustrative group standard for the demo", effective_cycle=first, review_by=date(2027, 6, 30)))
    for code, kind, text, status in [
            ("CR1", "containment", "Every critical event is contained within 24 hours.", "ratified"),
            ("CR2", "review", "Every critical event is reviewed within seven days.", "ratified"),
            ("CR3", "licence", "Every statutory licence is in date.", "ratified"),
            ("CR4", "indicator_limit", "Central line infections stay under 9 per 1,000 line days, judged on a confirmed signal.", "candidate")]:
        s.add(CriticalRequirement(tenant_id=t.id, code=code, kind=kind, statement=text, status=status,
                                  ratified_by_id=who["council"].id if status == "ratified" else None,
                                  effective_cycle=first if status == "ratified" else None,
                                  spec_code="CLABSI" if kind == "indicator_limit" else None, hard_limit=9 if kind == "indicator_limit" else None))

    units: dict[tuple[str, str], Unit] = {}
    kpis: dict[tuple[str, str, str], Kpi] = {}
    for hname, tpl, key, size in HOSPITALS:
        h = unit("hospital", hname, "hospital", tpl, group, sum(ACTIVITY.values()) * size)
        units[key, ""] = h
        short_name = hname.removeprefix("Nirvaha ")
        director = person(f"director.{key}", f"Hospital director, {short_name}", "hospital_director", h)
        quality = person(f"quality.{key}", f"Quality head, {short_name}", "quality_head", h)
        h.owner_id = director.id
        for dept, (utype, _, _, scored, held) in TEMPLATES.items():
            d = unit("department", dept, utype, dept, h, ACTIVITY[dept] * size)
            units[key, dept] = d
            short = dept.split()[0].lower()
            hod = person(f"hod.{short}.{key}", f"Head of {dept}, {short_name}", "hod", d)
            clerk = person(f"staff.{short}.{key}", f"Data entry, {dept}, {short_name}", "staff", d)
            d.owner_id = hod.id
            for code, _p in [*scored, *held]:
                k = Kpi(tenant_id=t.id, indicator_id=inds[dept, code].id, unit_id=d.id, enterer_id=None if code in FROM_SYSTEM else clerk.id, automatic=code in FROM_SYSTEM,
                        owner_id=hod.id, reviewer_id=quality.id, approver_id=director.id)
                s.add(k)
                s.flush()
                kpis[key, dept, code] = k
        for name, body, until in [("Clinical establishment registration", "District health authority", date(2027, 9, 30)),
                                  ("Fire safety certificate", "Fire and emergency services", date(2027, 3, 31))]:
            s.add(Licence(tenant_id=t.id, unit_id=h.id, name=name, authority=body, valid_to=until))
        s.add(Licence(tenant_id=t.id, unit_id=units[key, "Laboratory"].id, name="Biomedical waste authorisation", authority="Pollution control board",
                      valid_to=date(2027, 1, 14) if key == "city" else date(2027, 11, 30)))
    s.flush()

    size_of = {h[2]: h[3] for h in HOSPITALS}
    period = first
    while period <= last:
        nxt = clock.shift(period, 1)
        for (key, dept, code), k in kpis.items():
            x = SPECS[code]
            level = LEVEL.get((key, dept, code), x[13])
            if (key, dept, code) in SHIFT and period >= SHIFT[key, dept, code][0]:
                level = SHIFT[key, dept, code][1]
            late = period == last and (key, dept, code) in MISSING
            c = content(x, level, x[14] * (size_of[key] if x[14] > 20 else 1), r)
            if late:
                continue
            at(nxt, 5)
            if k.enterer_id is None:
                evidence.ingest(s, k, period, c, x[8], f"Monthly extract, {clock.label(period)}")
                continue
            e = evidence.submit(s, s.get_one(User, k.enterer_id), k, period, c, f"{x[8]}, {clock.label(period)}")
            if not (period == last and (key, dept, code) in UNVERIFIED):
                at(nxt, 8)
                evidence.verify(s, s.get_one(User, k.reviewer_id), e, True, "Checked against the source register.")
        at(nxt, 12)
        cycle.refresh(s, t.id, period)
        _story(s, t, units, kpis, who, period, nxt)
        if period < last:
            at(nxt, 20)
            for j in s.scalars(select(Judgement).where(Judgement.tenant_id == t.id, Judgement.period == period, Judgement.current)):
                judging.sign(s, s.get_one(User, j.unit.owner_id), j, "Reviewed in the monthly meeting.", False)
        s.commit()
        period = nxt
    _today(s, t, units, kpis, who, last)
    os.environ["PG_FIXED_NOW"] = DEMO_NOW
    cycle.refresh(s, t.id, last)
    s.commit()
    return t


def _care(s: Session, t: Tenant, k: Kpi, period: str, day0: int, hod: User, action: str, expected: str, finding: str) -> None:
    item = GiItem(tenant_id=t.id, key=f"{period}:seed:{k.id}", period=period, unit_id=k.unit_id, kpi_id=k.id, basis="level", pillar=k.indicator.pillar,
                  headline=f"{k.indicator.spec.name} is far from its target", detail={"why": "Chosen in the monthly review.", "rule": "level_grade"},
                  decision_required="Decide whether to open an improvement action.", priority=5, owner_id=hod.id,
                  deadline=clock.now().date() + timedelta(days=21), policy_id=intelligence.policy(s, t.id, period).id, created_at=clock.now())
    s.add(item)
    s.flush()
    a = intelligence.start(s, hod, item)
    intelligence.advance(s, hod, a, "Figures checked against the source register. Nothing missing.")
    intelligence.advance(s, hod, a, finding)
    intelligence.advance(s, hod, a, "Agreed in the department meeting.", action=action, expected=expected, owner=hod,
                         deadline=clock.now().date() + timedelta(days=14))
    intelligence.advance(s, hod, a, "The change is in place on every shift.")


def _story(s: Session, t: Tenant, units: dict, kpis: dict, who: dict, period: str, nxt: str) -> None:
    if period == "2026-06":  # two actions, done in July 2026
        at(nxt, 14)
        _care(s, t, kpis["city", "Emergency", "ABX"], period, 14, who["hod.emergency.city"],
              "Keep the first antibiotic dose in the resuscitation room", "At least 85% within one hour",
              "Most delays came from fetching the first dose from the main pharmacy.")
        _care(s, t, kpis["teaching", "Internal Medicine", "BED"], period, 14, who["hod.internal.teaching"],
              "Add one housekeeping shift from noon to six", "At least 80% of beds ready within an hour",
              "Most delays fall between noon and six, when discharges peak.")


def _today(s: Session, t: Tenant, units: dict, kpis: dict, who: dict, last: str) -> None:
    def now(day: int, hour: int) -> None:
        at(clock.shift(last, 1), day, hour)

    staff, quality = who["staff.emergency.riverside"], who["quality.riverside"]
    now(11, 9)
    e = events.report(s, staff, units["riverside", "Emergency"], "Wrong blood unit started, stopped at once",
                      "The bedside check was missed during a busy hour. The patient was not harmed.", clock.now() - timedelta(hours=2), True)
    now(11, 13)
    events.contain(s, who["hod.emergency.riverside"], e, "Transfusion stopped, patient observed, remaining units checked.")
    now(20, 9)
    e = events.report(s, who["staff.operating.city"], units["city", "Operating Theatres"], "Swab count did not match at first count",
                      "Found on the second count before closure.", clock.now() - timedelta(hours=1), True)
    now(20, 12)
    events.contain(s, who["hod.operating.city"], e, "Second count matched. The case was paused until it did.")
    now(18, 9)
    events.report(s, who["staff.internal.teaching"], units["teaching", "Internal Medicine"], "Patient slipped near the washroom, no injury", "",
                  clock.now() - timedelta(hours=3), False)
    now(21, 10)
    changes.propose(s, who["hod.emergency.city"], "weights", units["city", "Emergency"],
                    {CLINICAL: 32, SAFETY: 35, OPERATIONS: 18, FINANCE: 7, EXPERIENCE: 8},
                    "Emergency crowding is our main risk this winter, so waiting time needs more weight.")
    changes.propose(s, quality, "standard", units["riverside", "Internal Medicine"], {"floor": 55, "target": 82},
                    "The ward is moving buildings until March. The quality head proposes a nearer target for that time.",
                    kpis["riverside", "Internal Medicine", "PSAT"])
    changes.propose(s, who["director.teaching"], "department_adjustment", units["teaching", "Intensive Care"],
                    {"factor": 1.3, "reason_code": "acuity"}, "Mean severity score is a third above the group average for the last two quarters.")
    changes.propose(s, who["ceo"], "hospital_adjustment", units["teaching", ""], {"factor": 1.2, "reason_code": "teaching"},
                    "The teaching hospital trains 240 residents and receives most transferred patients.")
    cr = s.scalar(select(CriticalRequirement).where(CriticalRequirement.code == "CR4"))
    changes.propose(s, who["gquality"], "requirement", units["city", ""].parent, {"requirement_id": cr.id},  # type: ignore[union-attr]
                    "Two sister groups gate on this. The limit needs the council's clinical judgement.")


def main() -> None:
    if os.environ.get("PG_ENV") != "demo":
        raise SystemExit("The synthetic demo is only written when PG_ENV=demo.")
    from .models import Base
    e = database.engine_for(database.url())
    Base.metadata.create_all(e)
    with database.session() as s:
        seed(s)
        print("evidence", len(s.scalars(select(Evidence.id)).all()), "items", len(s.scalars(select(GiItem.id)).all()),
              "actions", [(a.stage, a.loops) for a in s.scalars(select(CareAction))])


if __name__ == "__main__":
    main()

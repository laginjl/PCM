"""Synthetic demo data: a fictional three-hospital group.

Every name, number and event here is invented for demonstration. Targets
and floors follow the illustrative ER starter set in the PCM v2.0
document and must be ratified by a real hospital before use.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from . import db as dbm
from .models import Base, Entry, Flag, Incident, Kpi, Unit, User
from .services import audit, now, period_of, previous_periods

CRIT_W = {"safety": .35, "clinical": .30, "operations": .15, "experience": .10, "finance": .10}
MKT_W = {"safety": .05, "operations": .35, "experience": .25, "finance": .35}
HOSP_W = {"safety": .30, "clinical": .30, "operations": .15, "experience": .10, "finance": .15}

# code, name, pillar, standard, unit, target, floor, min volume, aggregation, per-day samples
ER_KPIS = [
    ("ER-01", "Door-to-balloon time, primary PCI", "clinical", "Clinical timeliness", "min", 90, 150, 3, "median", 0.15),
    ("ER-02", "Door-to-ECG for chest pain", "clinical", "Clinical timeliness", "min", 10, 30, 5, "median", 1),
    ("ER-03", "Sepsis antibiotics within 1 hour", "clinical", "Clinical timeliness", "%", 90, 50, 5, "mean", 1),
    ("ER-04", "Return within 72 h needing admission", "clinical", "Outcomes", "%", 1, 3, 5, "mean", 1),
    ("ER-05", "Triaged within 10 minutes", "safety", "Triage", "%", 95, 70, 5, "mean", 1),
    ("ER-06", "Critical lab values acted on within 30 min", "safety", "Communication", "%", 100, 80, 5, "mean", 1),
    ("ER-07", "Hand hygiene compliance (audit)", "safety", "Infection control", "%", 90, 60, 2, "mean", 0.25),
    ("ER-08", "Door-to-doctor time", "operations", "Throughput", "min", 15, 45, 5, "median", 1),
    ("ER-09", "Admitted to ward within 2 hours", "operations", "Boarding", "%", 90, 60, 5, "mean", 1),
    ("ER-10", "Left against medical advice", "experience", "Patient experience", "%", 1, 3, 5, "mean", 1),
    ("ER-11", "Shifts meeting planned nurse staffing", "experience", "Staff experience", "%", 95, 75, 5, "mean", 1),
    ("ER-12", "ER bills finalised within 24 hours", "finance", "Revenue cycle", "%", 98, 85, 5, "mean", 1),
]
ICU_KPIS = [
    ("ICU-01", "Ventilator bundle compliance", "safety", "Infection control", "%", 95, 70, 5, "mean", 1),
    ("ICU-02", "CLABSI per 1,000 line days", "safety", "Infection control", "rate", 1, 4, 1, "mean", 0.1),
    ("ICU-03", "Unplanned readmission to ICU within 48 h", "clinical", "Outcomes", "%", 2, 6, 2, "mean", 0.25),
    ("ICU-04", "Bed turnaround time", "operations", "Throughput", "min", 60, 180, 5, "median", 1),
    ("ICU-05", "Family communication within 24 h of admission", "experience", "Patient experience", "%", 95, 70, 5, "mean", 1),
    ("ICU-06", "ICU bills finalised within 24 hours", "finance", "Revenue cycle", "%", 98, 85, 5, "mean", 1),
]
MKT_KPIS = [
    ("MK-01", "New patient enquiries converted", "finance", "Revenue growth", "%", 30, 10, 1, "mean", 0.25),
    ("MK-02", "Campaign approvals with compliance sign-off", "safety", "Advertising compliance", "%", 100, 80, 1, "mean", 0.25),
    ("MK-03", "Enquiry response within 1 hour", "operations", "Responsiveness", "%", 90, 60, 5, "mean", 1),
    ("MK-04", "Patient feedback score (out of 5)", "experience", "Patient experience", "score", 4.6, 3.5, 2, "mean", 0.25),
]


def _good(rng, target, floor, quality):
    """Draw a value; quality 1 = near target, 0 = near floor."""
    centre = floor + (target - floor) * quality
    spread = abs(target - floor) * 0.18
    v = max(0.0, rng.gauss(centre, spread))
    if max(target, floor) <= 100 and min(target, floor) >= 10:  # percentages stay within 0..100
        v = min(v, 100.0)
    return round(v, 1)


def seed(reset: bool = True) -> None:
    eng = dbm.engine()
    if reset:
        Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    rng = random.Random(42)
    s = dbm.session()
    t_now = now()

    group = Unit(name="Demo Health Group", level="group", weights=HOSP_W)
    s.add(group)
    s.flush()
    ceo = User(name="A. Rao (Group CEO)", role="ceo", unit_id=group.id)
    gq = User(name="M. Iyer (Group Quality)", role="quality", unit_id=group.id)
    s.add_all([ceo, gq])

    hospitals = [("Northside Hospital", 1.0, 0.85), ("Lakeview Hospital", 0.7, 0.65), ("Riverbend Hospital", 0.5, 0.8)]
    for hname, lam, quality in hospitals:
        h = Unit(name=hname, level="hospital", parent_id=group.id, profile="corporate", weights=HOSP_W,
                 lambdas={p: lam for p in HOSP_W})
        s.add(h)
        s.flush()
        short = hname.split()[0]
        director = User(name=f"Dr. {short} Director", role="director", unit_id=h.id)
        qh = User(name=f"{short} Quality Head", role="quality", unit_id=h.id)
        s.add_all([director, qh])
        depts = [
            ("Emergency", "critical_care", CRIT_W, ER_KPIS, {"safety": .45, "clinical": .5, "operations": .4, "experience": .4, "finance": .3}, []),
            ("ICU", "critical_care", CRIT_W, ICU_KPIS, {"safety": .45, "clinical": .5, "operations": .3, "experience": .3, "finance": .3}, []),
            ("Marketing", "non_clinical", MKT_W, MKT_KPIS, {"safety": .10, "operations": .3, "experience": .3, "finance": .4}, ["clinical"]),
        ]
        for dname, template, w, kpis, lambdas, na in depts:
            d = Unit(name=dname, level="department", parent_id=h.id, template=template, weights=w,
                     lambdas=lambdas, na_pillars=na)
            s.add(d)
            s.flush()
            hod = User(name=f"Dr. {dname} HOD ({short})", role="hod", unit_id=d.id)
            rev = User(name=f"{dname} Reviewer ({short})", role="reviewer", unit_id=d.id)
            n1 = User(name=f"Sr. Priya ({short} {dname})", role="owner", unit_id=d.id)
            n2 = User(name=f"Sr. Anita ({short} {dname})", role="owner", unit_id=d.id)
            s.add_all([hod, rev, n1, n2])
            s.flush()
            for i, (code, name, pillar, std, ul, target, floor, minv, agg, rate) in enumerate(kpis):
                k = Kpi(unit_id=d.id, code=code, name=name, pillar=pillar, standard=std, unit_label=ul,
                        target=target, floor=floor, min_volume=minv, aggregation=agg, weight=1.0,
                        owner_id=(n1 if i % 2 == 0 else n2).id, reviewer_id=rev.id, approver_id=qh.id,
                        definition=f"{name}. Illustrative definition; to be ratified by the HOD and quality head.")
                s.add(k)
                s.flush()
                dq = quality if dname != "Marketing" else 0.85
                for per in reversed(previous_periods(period_of(t_now), 3)):
                    y, m = map(int, per.split("-"))
                    start = date(y, m, 1)
                    last_day = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).day
                    days = range(1, (t_now.day if per == period_of(t_now) else last_day) + 1)
                    for day in days:
                        n = int(rate) + (1 if rng.random() < rate % 1 else 0)
                        for c in range(n):
                            v = _good(rng, target, floor, min(1.0, dq + rng.uniform(-0.2, 0.25)))
                            ed = start.replace(day=day)
                            owner = n1 if (day + c) % 2 else n2
                            s.add(Entry(kpi_id=k.id, period=per, entry_date=ed, case_ref=f"{code}-{per}-{day:02d}{c}",
                                        value=v, entered_by_id=owner.id,
                                        entered_at=datetime.combine(ed, datetime.min.time()) + timedelta(hours=9 + c),
                                        trust_tier=2 if code.startswith("ER") else 3))
    s.flush()

    # A door-to-balloon case entered, then edited, with no incident report (Overview p.05).
    er = s.query(Unit).filter_by(name="Emergency", parent_id=s.query(Unit).filter_by(name="Northside Hospital").one().id).one()
    d2b = s.query(Kpi).filter_by(unit_id=er.id, code="ER-01").one()
    priya = s.query(User).filter(User.unit_id == er.id, User.name.like("Sr. Priya%")).one()
    day = t_now.date() - timedelta(days=min(3, t_now.day - 1))
    first = Entry(kpi_id=d2b.id, period=period_of(day), entry_date=day, case_ref="MI-2301", value=180,
                  entered_by_id=priya.id, entered_at=datetime.combine(day, datetime.min.time()) + timedelta(hours=14, minutes=32))
    s.add(first)
    s.flush()
    s.add(Entry(kpi_id=d2b.id, period=period_of(day), entry_date=day, case_ref="MI-2301", value=280,
                entered_by_id=priya.id, entered_at=first.entered_at + timedelta(hours=1, minutes=33),
                supersedes_id=first.id, correction_reason="Typing error: cath lab register shows 280 minutes."))

    # A critical event in Lakeview ER whose 7-day review is overdue.
    lake_er = s.query(Unit).filter_by(name="Emergency", parent_id=s.query(Unit).filter_by(name="Lakeview Hospital").one().id).one()
    lake_hod = s.query(User).filter(User.unit_id == lake_er.id, User.role == "hod").one()
    occurred = t_now - timedelta(days=9)
    s.add(Incident(unit_id=lake_er.id, priority="P1", title="STEMI missed at triage, found on repeat ECG",
                   description="Synthetic example.", reported_by_id=lake_hod.id, reported_at=occurred + timedelta(hours=1),
                   occurred_at=occurred, contained_at=occurred + timedelta(hours=3), contained_by_id=lake_hod.id))
    # An open critical event in Northside ICU, within deadlines.
    north_icu = s.query(Unit).filter_by(name="ICU", parent_id=er.parent_id).one()
    icu_hod = s.query(User).filter(User.unit_id == north_icu.id, User.role == "hod").one()
    s.add(Incident(unit_id=north_icu.id, priority="P1", title="Ventilator alarm unattended for 6 minutes",
                   description="Synthetic example.", reported_by_id=icu_hod.id, reported_at=t_now - timedelta(hours=5),
                   occurred_at=t_now - timedelta(hours=6)))
    s.add(Flag(unit_id=lake_er.id, raised_by_id=ceo.id, raised_at=t_now - timedelta(days=4),
               question="Why is the triage KPI below floor three days running?"))
    audit(s, None, "seed", "database", None, note="Synthetic demo data loaded")
    s.commit()
    s.close()


if __name__ == "__main__":
    seed()
    print("Seeded demo data.")

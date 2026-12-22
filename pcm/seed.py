"""Synthetic demo data: a fictional three-hospital group.

Every name, number and event here is invented for demonstration. Targets
and floors follow the illustrative ER starter set in the PCM v2.0
document and must be ratified by a real hospital before use.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from sqlalchemy import insert

from . import db as dbm
from .models import Entry, Flag, Incident, Kpi, Unit, User
from .services import audit, now, period_of, previous_periods

CRIT_W = {"safety": .35, "clinical": .30, "operations": .15, "experience": .10, "finance": .10}
MKT_W = {"safety": .05, "operations": .35, "experience": .25, "finance": .35}
HOSP_W = {"safety": .30, "clinical": .30, "operations": .15, "experience": .10, "finance": .15}

# code, name, pillar, standard, unit, target, floor, min volume, aggregation, per-day samples
KpiRow = tuple[str, str, str, str, str, float, float, int, str, float]
ER_KPIS: list[KpiRow] = [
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
ICU_KPIS: list[KpiRow] = [
    ("ICU-01", "Ventilator bundle compliance", "safety", "Infection control", "%", 95, 70, 5, "mean", 1),
    ("ICU-02", "CLABSI per 1,000 line days", "safety", "Infection control", "rate", 1, 4, 1, "mean", 0.1),
    ("ICU-03", "Unplanned readmission to ICU within 48 h", "clinical", "Outcomes", "%", 2, 6, 2, "mean", 0.25),
    ("ICU-04", "Bed turnaround time", "operations", "Throughput", "min", 60, 180, 5, "median", 1),
    ("ICU-05", "Family communication within 24 h of admission", "experience", "Patient experience", "%", 95, 70, 5, "mean", 1),
    ("ICU-06", "ICU bills finalised within 24 hours", "finance", "Revenue cycle", "%", 98, 85, 5, "mean", 1),
]
MKT_KPIS: list[KpiRow] = [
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


REGIONS = {
    "North": ["Delhi", "Gurugram", "Noida", "Jaipur", "Chandigarh", "Lucknow", "Dehradun", "Ludhiana", "Amritsar", "Agra"],
    "South": ["Bengaluru", "Chennai", "Hyderabad", "Kochi", "Mysuru", "Coimbatore", "Mangaluru", "Visakhapatnam", "Madurai", "Thiruvananthapuram"],
    "West": ["Mumbai", "Pune", "Ahmedabad", "Surat", "Nagpur", "Goa", "Nashik", "Vadodara", "Rajkot", "Kolhapur"],
    "East": ["Kolkata", "Bhubaneswar", "Patna", "Ranchi", "Guwahati", "Siliguri", "Cuttack", "Durgapur", "Jamshedpur", "Shillong"],
    "Central": ["Bhopal", "Indore", "Raipur", "Jabalpur", "Gwalior", "Ujjain", "Bilaspur", "Sagar", "Satna", "Rewa"],
}
SITES = ["Central", "North", "South", "East", "West", "City", "Old Town", "Ring Road", "Lake Road", "Station Road"]


def _generated_hospitals(n: int, rng: random.Random):
    """Names for a large synthetic chain: city + site, spread across regions."""
    out: list[tuple[str, float, float, str, str, float]] = []
    cities = [(r, c) for r, cs in REGIONS.items() for c in cs]
    i = 0
    while len(out) < n:
        region, city = cities[i % len(cities)]
        site = SITES[(i // len(cities)) % len(SITES)]
        # most hospitals are decent; a tail is weak, a few are excellent
        q = min(0.97, max(0.35, rng.betavariate(6, 2.2)))
        drift = rng.choice([0.0, 0.0, 0.04, -0.05, 0.08, -0.1])  # per-month change in quality, for visible trends
        out.append((f"{city} {site}", rng.choice([0.6, 0.8, 1.0, 1.0, 1.2]), q, region, city, drift))
        i += 1
    return out


def seed(reset: bool = True, hospitals: int = 3) -> None:
    """Load the synthetic group. hospitals > 3 adds generated sites for a large-chain demo."""
    if reset:
        dbm.drop_everything()
    dbm.migrate()
    rng = random.Random(42)
    s = dbm.session()
    t_now = now()

    group = Unit(name="Demo Health Group", level="group", weights=HOSP_W)
    s.add(group)
    s.flush()
    ceo = User(name="A. Rao (Group CEO)", role="ceo", unit_id=group.id)
    gq = User(name="M. Iyer (Group Quality)", role="quality", unit_id=group.id)
    auditor = User(name="K. Das (Group Auditor)", role="auditor", unit_id=group.id)
    s.add_all([ceo, gq, auditor])

    sites = [("Northside Hospital", 1.0, 0.85, "South", "Bengaluru", 0.0),
             ("Lakeview Hospital", 0.7, 0.65, "West", "Pune", -0.04),
             ("Riverbend Hospital", 0.5, 0.8, "East", "Kolkata", 0.03)]
    sites += _generated_hospitals(max(0, hospitals - 3), random.Random(7))
    entry_rows: list[dict] = []
    for hname, lam, quality, region, city, drift in sites:
        h = Unit(name=hname, level="hospital", parent_id=group.id, profile="corporate", weights=HOSP_W,
                 lambdas={p: lam for p in HOSP_W}, region=region, city=city)
        s.add(h)
        s.flush()
        short = hname.split()[0] if hname.endswith("Hospital") else hname
        director = User(name=f"Dr. {short} Director", role="director", unit_id=h.id)
        qh = User(name=f"{short} Quality Head", role="quality", unit_id=h.id)
        s.add_all([director, qh])
        depts: list[tuple[str, str, dict[str, float], list[KpiRow], dict[str, float], list[str]]] = [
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
                for age, per in reversed(list(enumerate(previous_periods(period_of(t_now), 3)))):
                    y, m = map(int, per.split("-"))
                    start = date(y, m, 1)
                    last_day = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).day
                    days = range(1, (t_now.day if per == period_of(t_now) else last_day) + 1)
                    for day in days:
                        n = int(rate) + (1 if rng.random() < rate % 1 else 0)
                        for c in range(n):
                            q_month = dq - drift * age if dname != "Marketing" else dq
                            v = _good(rng, target, floor, min(1.0, max(0.0, q_month + rng.uniform(-0.2, 0.25))))
                            ed = start.replace(day=day)
                            owner = n1 if (day + c) % 2 else n2
                            entry_rows.append(dict(kpi_id=k.id, period=per, entry_date=ed,
                                                   case_ref=f"{code}-{per}-{day:02d}{c}", value=v, entered_by_id=owner.id,
                                                   entered_at=datetime.combine(ed, datetime.min.time()) + timedelta(hours=9 + c),
                                                   trust_tier=2 if code.startswith("ER") else 3, late=False))
        if len(entry_rows) > 20000:
            s.execute(insert(Entry), entry_rows)
            entry_rows.clear()
    if entry_rows:
        s.execute(insert(Entry), entry_rows)
    s.flush()

    # A door-to-balloon case entered, then edited, with no incident report (Overview p.05).
    er = s.query(Unit).filter_by(name="Emergency", parent_id=s.query(Unit).filter_by(name="Northside Hospital").one().id).one()
    d2b = s.query(Kpi).filter_by(unit_id=er.id, code="ER-01").one()
    priya = s.query(User).filter(User.unit_id == er.id, User.name.like("Sr. Priya%")).one()
    case_day = t_now.date() - timedelta(days=min(3, t_now.day - 1))
    first = Entry(kpi_id=d2b.id, period=period_of(case_day), entry_date=case_day, case_ref="MI-2301", value=180,
                  entered_by_id=priya.id,
                  entered_at=datetime.combine(case_day, datetime.min.time()) + timedelta(hours=14, minutes=32))
    s.add(first)
    s.flush()
    s.add(Entry(kpi_id=d2b.id, period=period_of(case_day), entry_date=case_day, case_ref="MI-2301", value=280,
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
    # In a large chain, scatter further critical events: mostly closed, some open, a few overdue.
    if hospitals > 3:
        erng = random.Random(11)
        titles = ["Wrong-site procedure averted at time-out", "Delayed response to deteriorating patient",
                  "Medication given to wrong patient", "Fall with injury in observation bay",
                  "Blood transfusion reaction missed for 40 minutes", "Oxygen supply interruption"]
        for h in s.query(Unit).filter(Unit.level == "hospital", Unit.parent_id == group.id).offset(3).all():
            r = erng.random()
            if r > 0.35:
                continue
            dept = erng.choice([d for d in h.children if d.template == "critical_care"])
            hod = s.query(User).filter(User.unit_id == dept.id, User.role == "hod").first()
            kind = "closed" if r > 0.10 else ("open" if r > 0.04 else "breach")
            occurred = t_now - timedelta(days=erng.randint(10, 25) if kind != "open" else 0, hours=erng.randint(2, 20))
            inc = Incident(unit_id=dept.id, priority="P1", title=erng.choice(titles), description="Synthetic example.",
                           reported_by_id=hod.id, reported_at=occurred + timedelta(hours=1), occurred_at=occurred)
            if kind in ("closed", "breach"):
                inc.contained_at, inc.contained_by_id = occurred + timedelta(hours=erng.randint(2, 20)), hod.id
            if kind == "closed":
                inc.reviewed_at, inc.reviewed_by_id = occurred + timedelta(days=erng.randint(3, 6)), hod.id
            s.add(inc)
    audit(s, None, "seed", "database", None, unit_id=None, note="Synthetic demo data loaded")
    s.commit()
    s.close()


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Load synthetic demo data.")
    ap.add_argument("--hospitals", type=int, default=3, help="number of hospitals (e.g. 120 for a large-chain demo)")
    n = ap.parse_args().hospitals
    seed(hospitals=n)
    print(f"Seeded demo data with {n} hospitals.")

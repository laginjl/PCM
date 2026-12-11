"""A realistic demo network: 49 hospitals, every department, NABH KPIs.

    python -m pcm.seed_network

The network is FICTIONAL ("Nirvaha Health Network"). Its scale and spread
(about 49 hospitals, 13,000+ beds, weighted to South India with clusters in
the East, West and North) mirror India's largest private chains, so the demo
feels real, but no site, name or number belongs to any actual hospital.
Every score and event is synthetic.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from sqlalchemy import insert

from . import db as dbm
from .catalogue import DEPARTMENTS, HOSPITAL_TYPES, TEMPLATE_WEIGHTS, departments_for
from .models import Base, Entry, Flag, Incident, Kpi, Unit, User
from .services import audit, now, period_of, previous_periods

NETWORK = "Nirvaha Health Network"
GROUP_W = {"safety": .30, "clinical": .30, "operations": .15, "experience": .10, "finance": .15}

# (site, city, region, kind)
SITES = [
    ("Bengaluru Central", "Bengaluru", "Karnataka", "flagship"), ("Bengaluru North", "Bengaluru", "Karnataka", "flagship"),
    ("Bengaluru East", "Bengaluru", "Karnataka", "multi"), ("Bengaluru South", "Bengaluru", "Karnataka", "multi"),
    ("Bengaluru West", "Bengaluru", "Karnataka", "multi"), ("Bengaluru Ring Road", "Bengaluru", "Karnataka", "multi"),
    ("Bengaluru Lakeside", "Bengaluru", "Karnataka", "secondary"), ("Bengaluru Airport Road", "Bengaluru", "Karnataka", "secondary"),
    ("Mysuru", "Mysuru", "Karnataka", "multi"), ("Mangaluru", "Mangaluru", "Karnataka", "multi"),
    ("Coastal Karnataka", "Udupi", "Karnataka", "flagship"), ("Hubballi", "Hubballi", "Karnataka", "secondary"),
    ("Belagavi", "Belagavi", "Karnataka", "secondary"), ("Shivamogga", "Shivamogga", "Karnataka", "secondary"),
    ("Chennai Central", "Chennai", "South", "multi"), ("Chennai South", "Chennai", "South", "secondary"),
    ("Salem", "Salem", "South", "multi"), ("Coimbatore", "Coimbatore", "South", "multi"),
    ("Vijayawada", "Vijayawada", "South", "flagship"), ("Visakhapatnam", "Visakhapatnam", "South", "multi"),
    ("Hyderabad", "Hyderabad", "South", "multi"), ("Kochi", "Kochi", "South", "secondary"),
    ("Pune Central", "Pune", "West", "flagship"), ("Pune East", "Pune", "West", "multi"),
    ("Pune West", "Pune", "West", "multi"), ("Pune North", "Pune", "West", "secondary"),
    ("Goa", "Goa", "West", "multi"), ("Nashik", "Nashik", "West", "secondary"),
    ("Kolkata Central", "Kolkata", "East", "flagship"), ("Kolkata South", "Kolkata", "East", "multi"),
    ("Kolkata North", "Kolkata", "East", "multi"), ("Kolkata East", "Kolkata", "East", "multi"),
    ("Kolkata Salt Lake", "Kolkata", "East", "multi"), ("Kolkata Riverside", "Kolkata", "East", "secondary"),
    ("Bhubaneswar", "Bhubaneswar", "East", "multi"), ("Siliguri", "Siliguri", "East", "multi"),
    ("Durgapur", "Durgapur", "East", "secondary"), ("Ranchi", "Ranchi", "East", "multi"),
    ("Patna", "Patna", "East", "secondary"), ("Guwahati", "Guwahati", "East", "secondary"),
    ("Delhi West", "Delhi", "North", "flagship"), ("Delhi South", "Delhi", "North", "multi"),
    ("Gurugram", "Gurugram", "North", "multi"), ("Ghaziabad", "Ghaziabad", "North", "multi"),
    ("Jaipur", "Jaipur", "North", "flagship"), ("Jaipur South", "Jaipur", "North", "secondary"),
    ("Lucknow", "Lucknow", "North", "multi"), ("Chandigarh", "Chandigarh", "North", "secondary"),
    ("Dehradun", "Dehradun", "North", "secondary"),
]
FIRST = ["Priya", "Anita", "Lakshmi", "Meera", "Divya", "Kavya", "Rekha", "Sunita", "Asha", "Neha", "Ritu", "Swati"]
DOCS = ["Rao", "Iyer", "Shetty", "Nair", "Menon", "Reddy", "Kulkarni", "Banerjee", "Das", "Sharma", "Verma", "Gupta",
        "Hegde", "Pai", "Joshi", "Mukherjee", "Sen", "Patil", "Kapoor", "Singh"]
TITLES = {
    "critical_care": ["Delayed response to deteriorating patient", "Unplanned extubation with desaturation",
                      "Wrong drug infusion rate", "Missed sepsis escalation"],
    "clinical_ward": ["Fall with fracture on ward", "Wrong-patient medication", "Retained swab found on X-ray",
                      "Missed critical lab value"],
    "clinical_support": ["Wrong-site procedure averted at time-out", "Blood transfusion reaction missed for 40 minutes",
                         "Mislabelled specimen led to wrong report"],
    "non_clinical": ["Oxygen supply interruption", "Fire alarm failure during drill"],
}


def _value(rng, target, floor, quality, spread=0.18):
    centre = floor + (target - floor) * quality
    v = rng.gauss(centre, abs(target - floor) * spread)
    lo, hi = min(target, floor), max(target, floor)
    if hi <= 100 and lo >= 0 and (target >= 10 or floor >= 10):
        v = min(v, 100.0)
    return round(max(0.0, v), 2)


def seed_network(reset: bool = True, months: int = 6) -> dict:
    eng = dbm.engine()
    if reset:
        Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    rng = random.Random(2026)
    s = dbm.session()
    t_now = now()
    periods = list(reversed(previous_periods(period_of(t_now), months)))  # oldest first

    group = Unit(name=NETWORK, level="group", weights=GROUP_W)
    s.add(group)
    s.flush()
    s.add_all([User(name="A. Rao (Group CEO)", role="ceo", unit_id=group.id),
               User(name="M. Iyer (Group Quality)", role="quality", unit_id=group.id),
               User(name="K. Das (Group Auditor)", role="auditor", unit_id=group.id)])
    entry_rows: list[dict] = []
    stats = {"hospitals": 0, "departments": 0, "kpis": 0, "beds": 0}

    for site, city, region, kind in SITES:
        lo, hi = HOSPITAL_TYPES[kind]["beds"]
        beds = rng.randrange(lo, hi, 10)
        q_h = min(0.95, max(0.4, rng.betavariate(7, 2.2) + (0.06 if kind == "flagship" else 0)))
        drift = rng.choice([0.0, 0.0, 0.03, -0.04, 0.06, -0.07])
        h = Unit(name=site, level="hospital", parent_id=group.id, profile="corporate", weights=GROUP_W, region=region,
                 city=city, kind=kind, beds=beds, lambdas={p: round(beds / 300, 2) for p in GROUP_W})
        s.add(h)
        s.flush()
        stats["hospitals"] += 1
        stats["beds"] += beds
        s.add_all([User(name=f"Dr. {rng.choice(DOCS)} (Director, {site})", role="director", unit_id=h.id),
                   User(name=f"{rng.choice(FIRST)} {rng.choice(DOCS)} (Quality Head, {site})", role="quality", unit_id=h.id)])
        for dname in departments_for(kind):
            spec = DEPARTMENTS[dname]
            tmpl = spec["t"]
            w = dict(TEMPLATE_WEIGHTS[tmpl])
            d = Unit(name=dname, level="department", parent_id=h.id, template=tmpl, weights=w,
                     na_pillars=["clinical"] if tmpl == "non_clinical" else [],
                     lambdas={p: (1.6 if tmpl == "critical_care" else 1.0) for p in w})
            s.add(d)
            s.flush()
            stats["departments"] += 1
            hod = User(name=f"Dr. {rng.choice(DOCS)} (HOD {dname}, {site})", role="hod", unit_id=d.id)
            own = User(name=f"Sr. {rng.choice(FIRST)} ({spec['code']}, {site})", role="owner", unit_id=d.id)
            s.add_all([hod, own])
            s.flush()
            q_d = min(0.98, max(0.2, q_h + rng.gauss(0.04, 0.08)))
            for i, (name, pillar, ul, target, floor, minv, agg, rate, cls, ref) in enumerate(spec["kpis"], 1):
                freq = "daily" if rate >= 1 else "weekly" if rate >= 0.2 else "monthly"
                if freq != "daily":
                    minv = 1  # each weekly/monthly entry is already the period's computed rate
                k = Kpi(unit_id=d.id, code=f"{spec['code']}-{i:02d}", name=name, pillar=pillar, standard=ref,
                        kpi_class=cls, unit_label=ul, target=target, floor=floor, min_volume=minv, aggregation=agg,
                        weight=1.5 if cls in ("NABH", "NABH-S") else 1.0,
                        frequency=freq, owner_id=own.id, reviewer_id=hod.id,
                        approver_id=hod.id, trust_tier=3,
                        definition=f"{name}. Source: {ref}. Illustrative target; to be ratified by the HOD and quality head.")
                s.add(k)
                s.flush()
                stats["kpis"] += 1
                # A few KPIs get a real step change, so trend charts show genuine signals, not just noise
                roll = rng.random()
                step = 0.0 if roll > 0.12 else (0.22 if roll < 0.06 else -0.22)
                step_on = t_now.date() - timedelta(days=rng.randint(21, 70))
                for age, per in enumerate(reversed(periods)):
                    y, m = map(int, per.split("-"))
                    start = date(y, m, 1)
                    last = (date(y + m // 12, m % 12 + 1, 1) - timedelta(days=1)).day
                    for day in range(1, (t_now.day if per == period_of(t_now) else last) + 1):
                        if freq == "daily":
                            n = 1
                        elif freq == "weekly":
                            n = 1 if day % 7 == 0 else 0
                        else:
                            n = 1 if day == last and per != period_of(t_now) else 0
                        for c in range(n):
                            ed = start.replace(day=day)
                            noise = 0.2 if rate >= 1 else 0.1  # weekly/monthly values are already-computed rates
                            q = q_d - drift * age * 0.5 + (step if ed >= step_on else 0.0) + rng.uniform(-noise, noise * 1.1)
                            entry_rows.append(dict(kpi_id=k.id, period=per, entry_date=ed, case_ref=f"{k.code}-{per}-{day:02d}{c}",
                                                   value=_value(rng, target, floor, min(1.0, max(0.0, q)), 0.18 if rate >= 1 else 0.08),
                                                   entered_by_id=own.id, trust_tier=3, late=False,
                                                   entered_at=datetime.combine(ed, datetime.min.time()) + timedelta(hours=9 + c)))
            if len(entry_rows) > 30000:
                s.execute(insert(Entry), entry_rows)
                entry_rows.clear()
        # critical events: most hospitals have had one; a few are open or overdue
        r = rng.random()
        if r < 0.55:
            cands = s.query(Unit).filter(Unit.parent_id == h.id, Unit.template != "non_clinical").all()
            d = rng.choice(cands)
            hod = s.query(User).filter(User.unit_id == d.id, User.role == "hod").first()
            state = "breach" if r < 0.07 else "open" if r < 0.15 else "closed"
            occ = t_now - (timedelta(hours=rng.randint(2, 16)) if state == "open" else timedelta(days=rng.randint(9, 24)))
            inc = Incident(unit_id=d.id, priority="P1", title=rng.choice(TITLES[d.template]), description="Synthetic example.",
                           reported_by_id=hod.id, reported_at=occ + timedelta(hours=1), occurred_at=occ)
            if state != "open":
                inc.contained_at, inc.contained_by_id = occ + timedelta(hours=rng.randint(2, 20)), hod.id
            if state == "closed":
                inc.reviewed_at, inc.reviewed_by_id = occ + timedelta(days=rng.randint(2, 6)), hod.id
            s.add(inc)
    if entry_rows:
        s.execute(insert(Entry), entry_rows)
    ceo = s.query(User).filter_by(role="ceo").one()
    worst_er = s.query(Unit).filter(Unit.name == "Emergency and Trauma").first()
    s.add(Flag(unit_id=worst_er.id, raised_by_id=ceo.id, raised_at=t_now - timedelta(days=4),
               question="Triage times have been above the limit three days running. What is the plan?"))
    audit(s, None, "seed", "database", None, unit_id=None, note=f"Synthetic {NETWORK} loaded")
    s.commit()
    s.close()
    return stats


if __name__ == "__main__":
    st = seed_network()
    print(f"Seeded {NETWORK}: {st['hospitals']} hospitals, {st['beds']:,} beds, "
          f"{st['departments']:,} departments, {st['kpis']:,} KPIs.")

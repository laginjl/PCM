"""Demo people and situations for access control, requests, questions and the coordinator.

Works on either demo database (pcm.seed or pcm.seed_network). Everything is invented.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from .models import AccessGrant, ChangeRequest, Entry, Flag, Kpi, Unit, User
from .services import now

TITLES = {"ceo": "Group CEO", "director": "Hospital Director", "quality": "Quality Head", "hod": "Head of Department",
          "owner": "Staff nurse", "reviewer": "Reviewer"}


def _dept(s: Session, h: Unit, *words: str) -> Unit | None:
    depts = s.query(Unit).filter(Unit.parent_id == h.id).order_by(Unit.id).all()
    for w in words:
        for d in depts:
            if w.lower() in d.name.lower():
                return d
    return next((d for d in depts if d.template == "critical_care"), depts[0] if depts else None)


def add_demo(s: Session) -> None:
    t = now()
    for u in s.query(User).all():
        if not u.title:
            u.title = TITLES.get(u.role)
    group = s.query(Unit).filter_by(level="group").first()
    ceo = s.query(User).filter_by(role="ceo").first()
    h1, h2 = s.query(Unit).filter(Unit.level == "hospital").order_by(Unit.id).limit(2).all()
    short = h1.name.replace(" Hospital", "")
    d1 = s.query(User).filter_by(role="director", unit_id=h1.id).first()
    d2 = s.query(User).filter_by(role="director", unit_id=h2.id).first()
    er = _dept(s, h1, "Emergency")
    icu = _dept(s, h1, "ICU", "Intensive", "Critical")
    if icu is not None and icu.id == er.id:
        icu = next((d for d in h1.children if d.template == "critical_care" and d.id != er.id), None)
    other = next((d for d in h1.children if d.template in ("non_clinical", "clinical_support")), None)

    coo = User(name="R. Menon (Group COO)", role="leader", title="Chief Operating Officer", unit_id=group.id)
    cfo = User(name="S. Kapoor (Group CFO)", role="leader", title="Chief Financial Officer", unit_id=group.id)
    ops = User(name=f"K. Das (Operations Manager, {short})", role="manager", title="Operations Manager", unit_id=h1.id)
    fin = User(name=f"P. Shah (Finance Manager, {short})", role="manager", title="Finance Manager", unit_id=h1.id)
    s.add_all([coo, cfo, ops, fin])
    s.flush()

    def grant(u, unit, by, kind="view", note=None, days=5):
        s.add(AccessGrant(user_id=u.id, unit_id=unit.id, kind=kind, granted_by_id=by.id,
                          granted_at=t - timedelta(days=days), note=note))

    grant(coo, group, ceo, note="Runs operations across the group")
    grant(cfo, h1, ceo, note="Budget review, two hospitals first")
    grant(cfo, h2, ceo, note="Budget review, two hospitals first")
    grant(d2, h1, ceo, note=f"Learning from {short}'s emergency set-up", days=2)
    grant(ops, h1, d1, note="Runs day-to-day operations")
    if other is not None:
        grant(fin, other, d1, note="Cost review of this department")
    icu_hod = s.query(User).filter_by(role="hod", unit_id=icu.id).first() if icu else None
    if icu_hod:
        grant(icu_hod, icu, d1, kind="kpi_weights", note="Trusted to tune ICU KPI weights", days=10)

    # Two weight requests from the ER head, waiting for the director.
    er_hod = s.query(User).filter_by(role="hod", unit_id=er.id).first()
    kpis = s.query(Kpi).filter_by(unit_id=er.id).order_by(Kpi.id).all()
    if er_hod and len(kpis) >= 2:
        d2b = next((k for k in kpis if "balloon" in k.name.lower()), kpis[0])
        s.add(ChangeRequest(unit_id=er.id, kind="kpi_weight", kpi_id=d2b.id, old_value={"weight": d2b.weight},
                            new_value={"weight": round(d2b.weight * 0.5, 2)},
                            reason="Cath lab is not staffed at night yet, so door-to-balloon is outside our control after 10 pm.",
                            proposed_by_id=er_hod.id, proposed_at=t - timedelta(hours=20)))
        tri = next((k for k in kpis if k.id != d2b.id and "triage" in k.name.lower()), kpis[1])
        s.add(ChangeRequest(unit_id=er.id, kind="kpi_weight", kpi_id=tri.id, old_value={"weight": tri.weight},
                            new_value={"weight": round(tri.weight * 1.5, 2)},
                            reason="Triage delays are our biggest safety risk this quarter; we want the score to reflect that.",
                            proposed_by_id=er_hod.id, proposed_at=t - timedelta(hours=6)))
        # The director asks the nurse who entered the corrected case (if present) or the KPI owner.
        corr = s.query(Entry).filter(Entry.kpi_id == d2b.id, Entry.supersedes_id.isnot(None)).first()
        nurse = s.get(User, corr.entered_by_id) if corr else (s.get(User, d2b.owner_id) if d2b.owner_id else None)
        if nurse and d1:
            what = (f"Case {corr.case_ref} was changed from {corr.supersedes.value:g} to {corr.value:g} minutes. "
                    "Please confirm the time from the cath lab register." if corr else
                    f"Please confirm this week's {d2b.name} entries against the source register.")
            s.add(Flag(unit_id=er.id, kpi_id=d2b.id, raised_by_id=d1.id, raised_at=t - timedelta(minutes=40),
                       question=what, to_user_id=nurse.id))
    # Make the CEO's existing question go to a named HOD.
    for f in s.query(Flag).filter(Flag.raised_by_id == ceo.id, Flag.to_user_id.is_(None)).all():
        hod = s.query(User).filter_by(role="hod", unit_id=f.unit_id).first()
        f.to_user_id = hod.id if hod else None

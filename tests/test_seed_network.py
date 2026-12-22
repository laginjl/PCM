"""Smoke test for the realistic 49-hospital demo network (one month of data, about 5 seconds)."""
from helpers import q
from sqlalchemy import func, select

from pcm import api
from pcm import db as dbm
from pcm.models import AuditEvent, Kpi, Unit, User
from pcm.seed_network import seed_network


def test_network_seed_loads_and_scores():
    dbm.configure("sqlite://")
    api.bump()  # the command-view cache is per process; never serve another test's tree
    stats = seed_network(months=1)
    assert dbm.schema_problem() is None
    assert stats["hospitals"] == 49
    assert stats["departments"] > stats["hospitals"] and stats["kpis"] > stats["departments"]
    assert q(select(func.count()).select_from(Unit).where(Unit.level == "hospital")) == [49]
    assert q(select(func.count()).select_from(Kpi)) == [stats["kpis"]]
    assert {u.role for u in q(select(User))} == {"ceo", "quality", "auditor", "director", "hod", "owner"}
    assert [e.action for e in q(select(AuditEvent))] == ["seed"]

    s = dbm.session()
    try:
        ceo = s.scalars(select(User).where(User.role == "ceo")).one()
        root = api.tree(s, ceo)["root"]
    finally:
        s.close()
        api.bump()
    assert root["level"] == "group" and len(root["children"]) == 49
    assert root["grade"] is not None and 0 <= root["grade"] <= 100

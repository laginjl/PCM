"""Unit tests for pcm.permissions.can(), with in-memory objects (no database).

The expected answers are written out by hand from the agreed permission table
(README, "Permissions"), not derived from permissions.ALLOWED, so a change to
the table must be made deliberately in both places.
"""
import pytest

from pcm import permissions as perm
from pcm.models import Action, ChangeRequest, Entry, Kpi, Unit, User

GROUP = Unit(id=1, name="Group", level="group")
HOSP = Unit(id=2, name="Hospital A", level="hospital", parent=GROUP)
DEPT = Unit(id=3, name="ER", level="department", parent=HOSP)
OTHER_HOSP = Unit(id=4, name="Hospital B", level="hospital", parent=GROUP)
OTHER_DEPT = Unit(id=5, name="ER B", level="department", parent=OTHER_HOSP)

# Each role sits where the seed puts it: CEO at group, director and quality at the hospital, the rest in the department.
HOME = {"ceo": GROUP, "director": HOSP, "quality": HOSP, "auditor": GROUP,
        "hod": DEPT, "reviewer": DEPT, "owner": DEPT}
ROLES = list(HOME)


def make(role: str, uid: int = 100) -> User:
    return User(id=uid, name=role, role=role, unit_id=HOME[role].id)


# action -> roles that may do it on DEPT (in scope, object rules satisfied)
EXPECTED = {
    "entry.write": {"owner", "reviewer", "hod"},
    "incident.report": {"owner", "reviewer", "hod", "quality", "director", "ceo"},
    "incident.step": {"hod", "quality", "director"},
    "flag.raise": {"director", "ceo", "quality"},
    "flag.answer": {"hod"},
    "action.create": {"hod", "quality", "director"},
    "action.advance": {"hod", "quality", "director"},
    "change.propose": {"hod", "quality"},
    "change.decide": {"director", "ceo"},
    "source_check": {"reviewer", "hod", "quality"},
    "audit.view": {"director", "ceo", "quality", "auditor"},
}


def test_expected_table_covers_every_action():
    assert set(EXPECTED) == set(perm.ALLOWED)


@pytest.mark.parametrize("action", sorted(EXPECTED))
@pytest.mark.parametrize("role", ROLES)
def test_role_matrix(role, action):
    assert perm.can(make(role), action, DEPT) == (role in EXPECTED[action])


@pytest.mark.parametrize("action", sorted(EXPECTED))
@pytest.mark.parametrize("role", ["director", "quality", "hod", "reviewer", "owner"])
def test_nothing_outside_scope(role, action):
    assert perm.can(make(role), action, OTHER_DEPT) is False


@pytest.mark.parametrize("action", sorted(a for a in EXPECTED if a != "audit.view"))
def test_auditor_never_writes(action):
    auditor = make("auditor")
    assert perm.can(auditor, action, DEPT) is False
    # not even as the owner of a corrective action
    assert perm.can(auditor, "action.advance", DEPT, Action(owner_id=auditor.id)) is False


def test_owner_writes_only_own_kpi():
    owner = make("owner")
    assert perm.can(owner, "entry.write", DEPT, Kpi(owner_id=owner.id)) is True
    assert perm.can(owner, "entry.write", DEPT, Kpi(owner_id=999)) is False
    # the KPI-ownership rule is for owners only; the HOD may enter any KPI in scope
    assert perm.can(make("hod"), "entry.write", DEPT, Kpi(owner_id=999)) is True


def test_flag_answered_only_by_the_departments_own_hod():
    hod = make("hod")
    assert perm.can(hod, "flag.answer", DEPT) is True
    hosp_hod = User(id=101, name="x", role="hod", unit_id=HOSP.id)  # in scope, but not this department
    assert perm.can(hosp_hod, "flag.answer", DEPT) is False


def test_action_owner_may_advance_own_action_whatever_their_role():
    owner = make("owner")
    assert perm.can(owner, "action.advance", DEPT, Action(owner_id=owner.id)) is True
    assert perm.can(owner, "action.advance", DEPT, Action(owner_id=999)) is False
    # but still only within scope
    assert perm.can(owner, "action.advance", OTHER_DEPT, Action(owner_id=owner.id)) is False


def test_nobody_decides_their_own_change():
    director = make("director")
    assert perm.can(director, "change.decide", DEPT, ChangeRequest(proposed_by_id=999)) is True
    assert perm.can(director, "change.decide", DEPT, ChangeRequest(proposed_by_id=director.id)) is False


def test_nobody_source_checks_their_own_entry():
    reviewer = make("reviewer")
    assert perm.can(reviewer, "source_check", DEPT, Entry(entered_by_id=999)) is True
    assert perm.can(reviewer, "source_check", DEPT, Entry(entered_by_id=reviewer.id)) is False


def test_unknown_action_is_a_programming_error():
    with pytest.raises(ValueError):
        perm.can(make("ceo"), "kpi.delete", DEPT)

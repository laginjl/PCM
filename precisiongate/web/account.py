"""The second step at sign in, and the guide."""
from __future__ import annotations

from ..services import access, auth, second
from ..services.errors import RuleError
from .core import COOKIE, Ctx, Response, go, set_cookie


def code_page(c: Ctx) -> Response:
    return c.render("code.html", failed=False) if auth.halfway(c.db, c.token) else go("/signin")


def code_check(c: Ctx) -> Response:
    if not auth.halfway(c.db, c.token):
        return go("/signin")
    assert c.token is not None
    token = auth.finish_sign_in(c.db, c.token, c.form.get("code", ""))
    if token is None:
        c.db.commit()  # a wrong code counts
        return c.render("code.html", 401, failed=True) if auth.halfway(c.db, c.token) else c.render("signin.html", 401, groups=[], failed=True)
    return set_cookie(c, go("/"), token)


def code_leave(c: Ctx) -> Response:
    auth.sign_out(c.db, c.token)
    r = go("/signin")
    r.delete_cookie(COOKIE, path="/")
    return r


def setup_page(c: Ctx) -> Response:
    return go("/") if auth.demo_mode() or c.user.second_step else ask(c, "")


def ask(c: Ctx, failed: str) -> Response:
    import segno
    key = second.begin(c.user)
    picture = segno.make(second.address(c.user, key), error="m").svg_inline(scale=5, border=2, dark="#142238", light="#fff", omitsize=True, svgclass="qr", lineclass=None)
    return c.render("second.html", 400 if failed else 200, picture=picture, key=" ".join(key[i:i + 4] for i in range(0, len(key), 4)), failed=failed, must=second.required(c.user))


def setup_confirm(c: Ctx) -> Response:
    if auth.demo_mode():
        return go("/")
    try:
        spare = second.confirm(c.db, c.user, c.form.get("code", ""))
    except RuleError as e:
        return ask(c, str(e))
    return c.render("spare.html", spare=spare)


# ------------------------------------------------------------------- the guide

STEPS = {
    "staff": ("Entering figures", ["Open Today. Your figures for the month are listed, the nearest deadline first.",
                                   "Copy each figure from its register, and say where it can be found.",
                                   "Many figures at once? Open Figures, then Bring in a file.",
                                   "If a figure comes back, read the note, correct it and send it again.",
                                   "Report an incident as soon as you see one. Reporting never lowers a unit's standing."]),
    "quality_head": ("Checking evidence", ["Open Overview. Figures waiting for your check are in your list.",
                                           "Compare each figure with its source. Accept it, or send it back with a note.",
                                           "Record the review of a critical event within seven days.",
                                           "Record licences before they run out. The director confirms each one."]),
    "hod": ("Leading a department", ["Open Overview. What needs you is listed first.",
                                     "Read the result, write what stands behind it, and sign it.",
                                     "For a problem, open the item and start an improvement action.",
                                     "An action closes only when later figures prove that it worked."]),
    "hospital_director": ("Running a hospital", ["Open Overview. Breaches come first, then what waits for your decision.",
                                                 "Approve or refuse proposals under Attention, Decisions. A change counts from the next month.",
                                                 "Give and end access under Administration, People.",
                                                 "Print the monthly report for your governance meeting from Performance."]),
    "group_quality": ("Keeping the group consistent", ["Open Attention, Decisions, to answer proposals from hospitals.",
                                                       "Propose Critical Requirements and core indicators. The council ratifies them.",
                                                       "Compare hospitals under Performance, Compare."]),
    "group_ceo": ("Leading the group", ["Open Overview. The weakest hospital comes first.", "Compare hospitals under Performance, Compare. Read the bands, not only the grades.",
                                        "Decide where a director disagrees with a result.", "Print the monthly report for the board from Performance."]),
    "council": ("Ratifying requirements", ["Open Attention, Decisions. Read the evidence behind each proposed requirement.", "Ratify or refuse it, with your reason."]),
    "standards_board": ("Keeping the standard", ["Open Attention, Decisions, to answer adjustments to a hospital's share."]),
    "auditor": ("Auditing", ["Open Evidence, Figures to audit, for this month's random draw.", "Follow a result down to its figure: open the score, then the indicator, then its evidence.",
                             "Open Audit history and check every seal."]),
    "it_admin": ("Looking after the system", ["Open Administration, System. You see how the program runs, and never a result.",
                                              "Keep a copy of the newest seal outside the system every day. The guide for operators says how."]),
}
WORDS = [
    ("Gate", "Whether a critical safety requirement has failed. No grade can make up for a breach."),
    ("Grade", "One number from 0 to 100 for the five pillars together. A very weak pillar holds the whole grade down."),
    ("Band", "The range in which the true grade probably lies. Missing or unchecked figures make it wider."),
    ("Pillar", "One of the five fixed fields: clinical quality, safety, operations, finance, and patient and staff experience."),
    ("Floor and target", "The worst that is acceptable, and what good looks like."),
    ("Signal", "A change that is too large or too steady to be ordinary variation."),
    ("Not reliable", "Too few figures have arrived to judge. It does not mean poor."),
    ("Group standards and our own targets", "Group standards are the same everywhere, for comparison. Our own targets are for managing one hospital."),
]


def guide(c: Ctx) -> Response:
    held = {r.role for r in access.active_roles(c.user)}
    see = access.sees_scores(c.user)
    return c.render("guide.html", steps=[STEPS[r] for r in access.ROLES if r in held and r in STEPS], words=WORDS if see else [])


PUBLIC = [("GET", "/signin/code", code_page), ("POST", "/signin/code", code_check), ("POST", "/signin/leave", code_leave)]
ROUTES = [("GET", "/second-step", setup_page), ("POST", "/second-step", setup_confirm), ("GET", "/guide", guide)]

"""What every page shares: the request, the menu, the headers and one transaction for each request."""
from __future__ import annotations

import logging
import math
import secrets
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from starlette import concurrency
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from .. import clock
from .. import db as database
from ..domain import ggb, spc
from ..domain.frame import PILLAR_LABELS, PILLARS
from ..domain.measure import APPLICABILITY_LABELS, MEASURE_KINDS, STATE_LABELS
from ..models import (
    Judgement,
    Tenant,
    Unit,
    User,
)
from ..services import (
    access,
    auth,
    changes,
    compute,
    intelligence,
    setup,
)
from ..services.errors import Forbidden, RuleError
from . import figures

HERE = Path(__file__).parent
log = logging.getLogger("precisiongate")
COOKIE = "pg_session"
OK = {
    "signed": "Signed. Your name and the time are in the record.",
    "decided": "Decision recorded.",
    "proposed": "Proposal sent for a decision. Nothing changes until it is approved, and then only from the next cycle.",
    "entered": "Figure recorded. The quality head will check it against the source.",
    "checked": "Check recorded. Results have been worked out again.",
    "reported": "Thank you. The event is reported. Reporting never lowers a unit's standing.",
    "updated": "Recorded.",
    "care": "Recorded. The action has moved on.",
    "access": "Access updated.",
    "named": "Saved. The change is in the record.",
    "password": "Your new password is saved.",
}
TRUST = {1: "From the system", 2: "Checked", 3: "Not checked yet", 4: "Statement only"}
env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(), undefined=StrictUndefined,
                  trim_blocks=True, lstrip_blocks=True)
env.globals.update(PILLARS=PILLARS, PILLAR_LABELS=PILLAR_LABELS, STATE_LABELS=STATE_LABELS, APPLICABILITY_LABELS=APPLICABILITY_LABELS,
                   VERDICT_LABELS=ggb.VERDICT_LABELS, BASIS_LABELS=intelligence.BASIS_LABELS, ROLES=access.ROLES, KINDS=changes.KINDS,
                   ADJUSTMENT_REASONS=changes.ADJUSTMENT_REASONS, STAGES=intelligence.STAGES, MEASURE_KINDS=MEASURE_KINDS,
                   SPC_METHODS=spc.METHODS, HOSPITAL_KINDS=setup.HOSPITAL_KINDS, TRUST=TRUST, fig=figures, clock=clock, ggb=ggb)
env.filters["num"] = figures.fmt
env.filters["period"] = clock.label
env.filters["pillar_names"] = lambda ps: " and ".join(PILLAR_LABELS[p] for p in ps)
env.filters["template_name"] = lambda t: f"Hospital, {setup.HOSPITAL_KINDS[t].lower()}" if t in setup.HOSPITAL_KINDS else t[:1].upper() + t[1:]
env.filters["day"] = lambda d: f"{d.day} {d:%b %Y}" if d else ""
env.filters["when"] = lambda d: f"{(d + clock.LOCAL_OFFSET).day} {d + clock.LOCAL_OFFSET:%b %Y, %H:%M}" if d else ""
env.filters["points"] = lambda g: math.floor(g + 1e-6)


class Ctx:
    def __init__(self, db: Session, request: Request, user: User | None, form: dict[str, str]):
        self.db, self.request, self.user_or_none, self.form = db, request, user, form
        self.period = clock.review_period()
        self.token: str | None = None

    @property
    def user(self) -> User:
        assert self.user_or_none is not None
        return self.user_or_none

    @property
    def query(self):
        return self.request.query_params

    def get(self, model, name: str = "id"):
        """A record by the number in the address, only inside the person's own organisation."""
        try:
            row = self.db.get(model, int(self.request.path_params[name]))
        except (OverflowError, ValueError):
            row = None
        if row is None or getattr(row, "tenant_id", self.user.tenant_id) != self.user.tenant_id:
            raise Missing
        return row

    def can(self, action: str, unit: Unit | None = None) -> bool:
        return access.can(self.user, action, unit)

    def unit(self, uid: str | None) -> Unit:
        try:
            u = self.db.get(Unit, int(uid or 0))
        except (ValueError, OverflowError):
            u = None
        if u is None or u.tenant_id != self.user.tenant_id:
            raise Missing
        return u

    def render(self, template: str, code: int = 200, /, **kw) -> Response:
        u = self.user_or_none
        path = self.request.url.path
        here = section_of(path)
        menu = nav(u) if u and not u.must_change else []
        tabs: list = next((s["tabs"] for s in menu if s["key"] == here), [])
        inside = [p for p, _ in tabs if path == p or path.startswith(p + "/")]
        if u and access.sees_scores(u):
            for s in menu:
                if s["key"] == "attention":
                    s["count"] = sum(i.status == "open" for i in intelligence.visible_items(self.db, u, self.period))
        base = {"nav": menu, "section": here, "section_name": next((s["name"] for s in menu if s["key"] == here), ""), "tabs": tabs,
                "tab": max(inside, key=len) if inside else UNDER.get("/" + path.split("/")[1], ""), "today": clock.now().date(),
                "ctx": self, "user": u, "period": self.period, "path": path, "ok": OK.get(self.query.get("ok", "")),
                "tenant": self.db.get(Tenant, u.tenant_id) if u else None, "demo": auth.demo_mode(),
                "frame": compute.frame_for(self.db, u.tenant_id, self.period) if u else None}
        return HTMLResponse(env.get_template(template).render(base | kw), code)


class Missing(Exception):
    pass


RESULTS = "scores.view"
# One place for each question a person comes with. (key, name, first page, other addresses it covers, tabs)
SECTIONS: list[tuple[str, str, tuple[str, ...], list[tuple[str, str, str | None]]]] = [
    ("overview", "Overview", ("/", "/command"), []),
    ("performance", "Performance", ("/performance", "/organisation", "/unit", "/score", "/kpi", "/compare"),
     [("/performance", "Results", RESULTS), ("/compare", "Compare", "league.view")]),
    ("attention", "Attention", ("/attention", "/item", "/gate", "/event", "/changes", "/change"),
     [("/attention", "To act on", RESULTS), ("/gate", "Critical events", None), ("/changes", "Decisions", RESULTS)]),
    ("actions", "Actions", ("/care",), [("/care", "Actions", RESULTS)]),
    ("evidence", "Evidence", ("/evidence", "/registry", "/audit"),
     [("/evidence", "Figures", None), ("/registry", "Indicators", RESULTS), ("/audit", "Audit history", "audit.view")]),
    ("admin", "Administration", ("/admin", "/people", "/rules"),
     [("/admin", "Setup", "setup"), ("/admin/units", "Organisation", "setup"), ("/people", "People", "people"), ("/admin/indicators", "Indicators", "admin"),
      ("/admin/licences", "Licences", "admin"), ("/rules", "Rules", "admin"), ("/admin/system", "System", "system.view")]),
]
# Pages that belong under a tab with another address.
UNDER = {"/unit": "/performance", "/kpi": "/performance", "/score": "/performance", "/item": "/attention", "/event": "/gate", "/change": "/changes"}
SETUP = {"group_ceo", "group_quality", "hospital_director", "auditor"}
STAFF_NAMES = {"overview": "Today", "evidence": "Figures", "attention": "Incidents"}


def opens(user: User, need: str | None) -> bool:
    held = {r.role for r in access.active_roles(user)}
    if need is None:
        return bool(held - {"it_admin"})
    if need == "people":
        return any(access.can(user, a) for a in ("access.hospital", "access.group", "audit.view"))
    if need == "setup":
        return bool(held & SETUP)
    if need == "admin":  # heads of department and staff are not shown the machinery
        return bool(held & (access.LEADERS - {"hod"}))
    return access.can(user, need)


def section_of(path: str) -> str:
    for key, _, prefixes, _ in SECTIONS[1:]:
        if any(path == p or path.startswith(p + "/") for p in prefixes):
            return key
    return "overview" if path in ("/", "/command") else ""


def nav(user: User) -> list[dict]:
    """What this person can open, in the order of the menu. The pages check again."""
    out = []
    staff = not access.sees_scores(user)
    for key, name, _, tabs in SECTIONS:
        mine = [(p, n) for p, n, need in tabs if opens(user, need)]
        if key == "overview" and opens(user, None):
            mine = [("/", name)]
        if mine:
            out.append({"key": key, "name": STAFF_NAMES.get(key, name) if staff else name, "path": mine[0][0], "tabs": mine, "count": 0})
    return out


def headers(r: Response) -> Response:
    r.headers["Content-Security-Policy"] = ("default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; font-src 'self'; form-action 'self'; "
                                            "base-uri 'none'; frame-ancestors 'none'")
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Cache-Control"] = "no-store"
    return r


def same_origin(request: Request) -> bool:
    src = request.headers.get("origin") or request.headers.get("referer") or ""
    return urlsplit(src).netloc == request.headers.get("host", "")


def view(fn: Callable[[Ctx], Response], public: bool = False):
    """One transaction for each request: it commits only when the view succeeds."""
    async def endpoint(request: Request) -> Response:
        form: dict[str, str] = {}
        if request.method == "POST":
            if not same_origin(request):
                return headers(HTMLResponse("This request did not come from PrecisionGate.", 403))
            form = {k: v for k, v in (await request.form(max_files=0, max_fields=200)).items() if isinstance(v, str)}
        return headers(await concurrency.run_in_threadpool(handle, request, form))

    def handle(request: Request, form: dict[str, str]) -> Response:
        with database.session() as db:
            token = request.cookies.get(COOKIE)
            user = auth.current_user(db, token)
            ctx = Ctx(db, request, user, form)
            ctx.token = token
            if user is None and not public:
                return RedirectResponse("/signin", 303)
            if user is not None and user.must_change and not auth.demo_mode() and request.url.path not in ("/password", "/signout"):
                return RedirectResponse("/password", 303)
            try:
                if user is not None:
                    db.commit()  # keeps the session alive even when the action itself is refused
                r = fn(ctx)
                db.commit()
                return r
            except Missing:
                db.rollback()
                return ctx.render("message.html", 404, title="Not found", text="There is nothing at this address that you can open.")
            except Forbidden as e:
                db.rollback()
                return ctx.render("message.html", 403, title="Not allowed", text=str(e))
            except RuleError as e:
                db.rollback()
                return ctx.render("message.html", 400, title="Not recorded", text=str(e))
    return endpoint


def fault(code: int, title: str, text: str) -> Response:
    """A page that needs no database and no user, for when either may be the trouble."""
    return headers(HTMLResponse(env.get_template("fault.html").render(title=title, text=text), code))


async def crashed(request: Request, exc: Exception) -> Response:
    """The visitor gets a reference and no detail. The detail is in the server log under the same reference."""
    ref = secrets.token_hex(4).upper()
    log.error("reference %s, %s %s", ref, request.method, request.url.path, exc_info=exc)
    again = "" if request.method == "GET" else " Before you send it again, check whether your last step was recorded."
    return fault(500, "Something went wrong", f"PrecisionGate could not finish this.{again} If it happens again, tell your administrator this reference: {ref}.")


async def refused(_: Request, exc: Exception) -> Response:
    code = getattr(exc, "status_code", 400)
    return fault(code, "Not found" if code == 404 else "Not possible", "There is nothing at this address." if code == 404 else "PrecisionGate could not read this request.")


def go(path: str, ok: str = "") -> Response:
    return RedirectResponse(path + (("&" if "?" in path else "?") + "ok=" + ok if ok else ""), 303)


def cards(c: Ctx, units: list[Unit], period: str, view_name: str) -> list[dict]:
    """Everything a GGB panel needs, for many units at once."""
    js = {j.unit_id: j for j in c.db.scalars(select(Judgement).where(
        Judgement.unit_id.in_([u.id for u in units]), Judgement.period == period, Judgement.current)
        .options(selectinload(Judgement.scores), selectinload(Judgement.frame)))}
    return [card(c, u, js[u.id], view_name) for u in units if u.id in js]


def card(c: Ctx, u: Unit, j: Judgement, view_name: str) -> dict:
    s = next(x for x in j.scores if x.view == view_name)
    f = compute.Frame.from_dict(j.frame.constants)
    r = compute.result_of(s)
    return {"unit": u, "j": j, "s": s, "r": r, "frame": f, "verdict": ggb.verdict(r.grade, f), "reliable": r.reliable(f)}


def place(u: Unit) -> str:
    return u.name if u.parent is None or u.level == "hospital" else f"{u.name}, {u.parent.name}"

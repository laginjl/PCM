"""Figures from an Excel or CSV file.

A file is another way of typing, not a new authority: the person may bring in only the figures that are
assigned to them, every row passes the same checks as the entry form, and it stays unverified (tier 3)
until the quality head has checked it. Reading a file saves no figure. The person sees each row first.
"""
from __future__ import annotations

import calendar
import csv
import hashlib
import io
import re
import zipfile
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import clock
from ..domain import measure as m
from ..models import Evidence, Import, Kpi, User
from . import access, audit, compute, evidence, notes
from .errors import Forbidden, RuleError

MAX_BYTES, MAX_UNPACKED, MAX_ROWS = 2_000_000, 40_000_000, 2000
COLUMNS = ["Code", "Month", "Department", "Indicator", "What A is", "A", "What B is", "B", "Where it can be found", "Reason, if this corrects a figure"]
CODE, MONTH, DEPARTMENT, NAME, _, A, _, B, WHERE, REASON = COLUMNS


def mine(db: Session, user: User, period: str) -> list[Kpi]:
    return [k for k in compute.Cycle(db, user.tenant_id, period).kpis if k.enterer_id == user.id]


def _row(k: Kpi, period: str, old: Evidence | None) -> list:
    """What is already recorded stands in the sheet, so that only the gaps are left to fill."""
    s = k.indicator.spec
    a, b = {m.PROPORTION: (s.numerator, s.denominator), m.COUNT_RATE: (s.numerator, s.denominator),
            m.TIME_MEDIAN: (f"Every time, in {s.unit_label}, with spaces between", "")}.get(s.kind, (f"Figure, in {s.unit_label}", ""))
    was = old.content if old else {}
    first = was.get("numerator", was.get("value"))
    if "values" in was:
        first = " ".join(f"{v:g}" for v in was["values"])
    return [f"K{k.id}", clock.label(period), k.unit.name, s.name, a, first, b, was.get("denominator"), f"{s.source_system}, {clock.label(period)}", None]


def template(db: Session, user: User, period: str) -> bytes:
    """A workbook with one row for each figure this person enters."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    access.require(user, "evidence.enter")
    book = Workbook()
    sheet = book.active
    sheet.title = "Figures"
    for r, row in enumerate([COLUMNS, *(_row(k, period, evidence.newest(db, k, period)) for k in mine(db, user, period))], 1):
        for col, v in enumerate(row, 1):
            cell = sheet.cell(r, col)
            if v is not None:
                cell.value = v
                if isinstance(v, str):
                    cell.data_type = "s"  # a name that begins with = stays a name
            if r == 1:
                cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="142238")
            elif COLUMNS[col - 1] == A or (COLUMNS[col - 1] == B and row[6]):
                cell.fill = PatternFill("solid", fgColor="E8F1FD")
    for col, width in enumerate((8, 18, 22, 38, 40, 14, 40, 14, 38, 38), 1):
        sheet.column_dimensions[get_column_letter(col)].width = width
    sheet.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# --------------------------------------------------------------- reading a file

def _cells(name: str, data: bytes) -> list[list]:
    if len(data) > MAX_BYTES:
        raise RuleError("This file is larger than 2 MB. Use the sheet from this page.")
    if name.lower().endswith(".csv"):
        for code in ("utf-8-sig", "cp1252"):
            try:
                text = data.decode(code)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise RuleError("This file could not be read. Save it again as CSV.")
        first = text.split("\n", 1)[0]
        rows: list[list] = list(csv.reader(io.StringIO(text, newline=""), delimiter=";" if first.count(";") > first.count(",") else ","))
    elif name.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
                    raise RuleError("This workbook is too large. Use the sheet from this page.")
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            rows = [list(r[:40]) for _, r in zip(range(MAX_ROWS + 2), book.worksheets[0].iter_rows(values_only=True), strict=False)]
        except RuleError:
            raise
        except Exception as e:  # a damaged workbook fails in many ways, and each means the same to the person
            raise RuleError("This workbook could not be opened. Save it again in Excel and try once more.") from e
    else:
        raise RuleError("Choose an Excel workbook (.xlsx) or a CSV file.")
    rows = [r for r in rows if any(c not in (None, "") for c in r)]
    if len(rows) > MAX_ROWS + 1:
        raise RuleError("This file has more than 2,000 rows.")
    return rows


MONTHS = {name.lower()[:3]: i for i, name in enumerate(calendar.month_name) if name}


def month(v) -> str | None:
    """'November 2026', 'Nov-26', '2026-11' or a date, because Excel likes to change one into another."""
    if isinstance(v, (date, datetime)):
        return f"{v:%Y-%m}"
    s = str(v or "").strip().lower()
    if x := re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{1,2}.*)?", s):
        y, mo = int(x[1]), int(x[2])
    elif (x := re.fullmatch(r"([a-z]{3,9})[ -](\d{4}|\d{2})", s)) and x[1][:3] in MONTHS:
        y, mo = int(x[2]) + (2000 if len(x[2]) == 2 else 0), MONTHS[x[1][:3]]
    else:
        return None
    return f"{y:04d}-{mo:02d}" if 1 <= mo <= 12 else None


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def read(db: Session, user: User, period: str, name: str, data: bytes) -> Import:
    """Reads and checks every row, and keeps the outcome for the person to look at. No figure is saved yet."""
    access.require(user, "evidence.enter")
    table = _cells(name, data)
    head = [_text(c) for c in table[0]] if table else []
    if not {CODE, MONTH, A} <= set(head):
        raise RuleError(f"The first row must hold the headings of the sheet from this page. “{CODE}”, “{MONTH}” and “{A}” were not all found.")
    known = {f"K{k.id}": k for k in mine(db, user, period)}
    rows, seen = [], set()
    for n, cells in enumerate(table[1:], 2):
        got = {h: cells[i] if i < len(cells) else None for i, h in enumerate(head)}
        code = _text(got.get(CODE)).upper()
        out = {"line": n, "code": code, "name": _text(got.get(NAME))[:200], "unit": _text(got.get(DEPARTMENT))[:160], "state": "wrong", "why": "",
               "a": _text(got.get(A))[:200], "b": _text(got.get(B))[:60]}
        try:
            k = known.get(code)
            if k is None:
                raise RuleError("This code is not one of the figures assigned to you.")
            out |= {"name": k.indicator.spec.name, "unit": k.unit.name}
            if not out["a"] and not out["b"]:
                out |= {"state": "empty", "why": "No figure in this row."}
            elif code in seen:
                raise RuleError("This figure appears twice in the file.")
            elif month(got.get(MONTH)) != period:
                raise RuleError(f"The month must be {clock.label(period)}.")
            else:
                seen.add(code)
                out |= _judge(db, k, period, _text(got.get(A)), _text(got.get(B)), _text(got.get(WHERE)), _text(got.get(REASON)))
        except RuleError as e:
            out["why"] = str(e)
        rows.append(out)
    if not rows:
        raise RuleError("The file holds no figures.")
    i = Import(tenant_id=user.tenant_id, user_id=user.id, period=period, file_name=name[-160:], file_hash=hashlib.sha256(data).hexdigest(), read_at=clock.now(), rows=rows)
    db.add(i)
    db.flush()
    return i


def _judge(db: Session, k: Kpi, period: str, a: str, b: str, where: str, reason: str) -> dict:
    kind = k.indicator.spec.kind
    if kind != m.TIME_MEDIAN and "," in a + b:
        a, b = a.replace(",", ""), b.replace(",", "")  # 1,234 as Excel shows it
    raw = {"numerator": a, "denominator": b} if kind in (m.PROPORTION, m.COUNT_RATE) else {"values": a} if kind == m.TIME_MEDIAN else {"value": a}
    content = evidence.clean(k.indicator.spec, raw)
    old = evidence.newest(db, k, period)
    if old and old.content_hash == evidence.content_hash(content):
        return {"state": "same", "why": "This figure is already recorded."}
    if not where:
        raise RuleError("Say where the figure can be found.")
    for text in (where, reason):
        if what := notes.found(text):
            raise RuleError(f"The text seems to hold {what}. Take it out.")
    if old and len(reason) < 5:
        raise RuleError("A different figure is already recorded. Give the reason for the correction in the last column.")
    return {"state": "ready", "why": "Replaces the figure recorded before." if old else "", "content": content, "where": where[:160], "reason": reason[:500]}


def confirm(db: Session, user: User, i: Import) -> int:
    """Saves the rows that were ready, through the same door as a figure typed by hand. All of them or none."""
    if i.user_id != user.id:
        raise Forbidden("Another person brought in this file.")
    if i.confirmed_at:
        raise RuleError("This file has already been saved.")
    ready = [r for r in i.rows if r["state"] == "ready"]
    if not ready:
        raise RuleError("No row of this file can be saved.")
    kpis = {f"K{k.id}": k for k in mine(db, user, i.period)}
    for r in ready:
        if r["code"] not in kpis:
            raise RuleError(f"{r['name']} is no longer assigned to you. Read the file again.")
        evidence.submit(db, user, kpis[r["code"]], i.period, r["content"], r["where"], r["reason"], batch=i)
    i.confirmed_at = clock.now()
    audit.record(db, user.tenant_id, user.id, "evidence.file_imported", "import", i.id, None, file=i.file_name, sha256=i.file_hash, saved=len(ready), rows=len(i.rows))
    return len(ready)


def recent(db: Session, user: User) -> list[Import]:
    """Files this person has saved, newest first."""
    return list(db.scalars(select(Import).where(Import.user_id == user.id, Import.confirmed_at.is_not(None)).order_by(Import.id.desc()).limit(10)))

"""One place that knows the time. Times are stored as UTC without an offset.

PG_FIXED_NOW freezes the clock for the synthetic demo and for tests. It is refused outside them.
"""
from __future__ import annotations

import calendar
import os
from datetime import UTC, date, datetime, timedelta

EPOCH = datetime(1970, 1, 1)
LOCAL_OFFSET = timedelta(hours=5, minutes=30)  # India; display only


def now() -> datetime:
    fixed = os.environ.get("PG_FIXED_NOW")
    if fixed:
        if os.environ.get("PG_ENV") not in ("demo", "test"):
            raise RuntimeError("PG_FIXED_NOW is only allowed when PG_ENV is demo or test")
        return datetime.fromisoformat(fixed)
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


def shift(period: str, months: int) -> str:
    y, m = map(int, period.split("-"))
    i = y * 12 + m - 1 + months
    return f"{i // 12:04d}-{i % 12 + 1:02d}"


def review_period(at: datetime | None = None) -> str:
    """The cycle under review: the last complete month."""
    return shift((at or now()).strftime("%Y-%m"), -1)


def next_cycle(at: datetime | None = None) -> str:
    """Approved changes apply from here (Articles 19, 20 and 25)."""
    return shift(review_period(at), 1)


def period_end(period: str) -> datetime:
    y, m = map(int, period.split("-"))
    return datetime(y, m, calendar.monthrange(y, m)[1], 23, 59, 59)


def due_date(period: str, day: int) -> date:
    y, m = map(int, shift(period, 1).split("-"))
    return date(y, m, day)


def label(period: str) -> str:
    y, m = map(int, period.split("-"))
    return f"{calendar.month_name[m]} {y}"

"""Shared helpers for the end-to-end tests (the seeded demo group, in memory)."""
from sqlalchemy import select

from pcm import db as dbm
from pcm.models import User


def q(stmt):
    s = dbm.session()
    try:
        return s.scalars(stmt).all()
    finally:
        s.close()


def user(name_like):
    return q(select(User).where(User.name.like(name_like)))[0]


def login(c, u):
    r = c.post("/login", data={"user_id": u.id}, follow_redirects=False)
    assert r.status_code == 303


def add(*objs):
    """Insert rows directly (test set-up) and return their ids."""
    s = dbm.session()
    try:
        s.add_all(objs)
        s.commit()
        return [o.id for o in objs]
    finally:
        s.close()

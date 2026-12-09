import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.environ.get("PCM_DATABASE_URL", "sqlite:///./pcm.db")

_engine = None
_Session = None


def configure(url: str | None = None):
    """(Re)create the engine; tests call this with an in-memory URL."""
    global _engine, _Session
    url = url or DATABASE_URL
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    if url == "sqlite://":
        from sqlalchemy.pool import StaticPool
        kwargs["poolclass"] = StaticPool
    _engine = create_engine(url, **kwargs)
    _Session = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def engine():
    if _engine is None:
        configure()
    return _engine


def session():
    if _Session is None:
        configure()
    return _Session()

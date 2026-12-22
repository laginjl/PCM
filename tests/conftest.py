import os

# The app refuses to start without PCM_SECRET outside development; tests run as development.
os.environ.setdefault("PCM_ENV", "dev")

import pytest
from fastapi.testclient import TestClient

from pcm import api, seed
from pcm import db as dbm


@pytest.fixture()
def client():
    dbm.configure("sqlite://")
    api.bump()  # the command-view cache is per process; a fresh database must not see an old tree
    seed.seed()
    from pcm.app import app
    with TestClient(app) as c:
        yield c

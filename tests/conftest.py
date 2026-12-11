import os

# The app refuses to start without PCM_SECRET outside development; tests run as development.
os.environ.setdefault("PCM_ENV", "dev")

import pytest
from fastapi.testclient import TestClient

from pcm import db as dbm
from pcm import seed


@pytest.fixture()
def client():
    dbm.configure("sqlite://")
    seed.seed()
    from pcm.app import app
    with TestClient(app) as c:
        yield c

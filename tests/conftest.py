import os
import sys
import tempfile

import pytest

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")  # до импорта приложения
sys.path.insert(0, os.path.dirname(__file__))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

TASK = {"date_from": "2026-12-01", "date_to": "2026-12-07"}   # период задания
DEC = {"date_from": "2026-12-01", "date_to": "2026-12-31"}


@pytest.fixture()
def client():
    with TestClient(app) as c:
        c.post("/api/reset?dataset=task")
        yield c


def kpi(client, params=TASK):
    return client.get("/api/dashboard", params=params).json()["kpi"]

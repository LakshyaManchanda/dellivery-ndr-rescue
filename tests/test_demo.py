"""The public demo: its login is shown on the front page, and the desk opens with sample cases."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import config, demo
from app.db import DB
from app.llm import Reader
from app.main import create_app
from app.service import IST, Service


class NoModel(Reader):
    def read(self, *a, **k):
        raise AssertionError("sample cases must not call a model")


def service(now):
    return Service(DB(":memory:"), reader=NoModel(services=[{"name": "x", "model": "y"}], always=True), now=lambda: now[0])


# Weekday, Sunday, early morning, night, Saturday evening.
@pytest.mark.parametrize("when", [(22, 15), (27, 12), (21, 6), (23, 23), (26, 20)])
def test_sample_cases_are_complete_at_any_hour(when):
    now = [datetime(2026, 12, *when, tzinfo=IST)]
    svc = service(now)
    demo.load(svc)
    demo.load(svc)  # a restart replaces them
    m = svc.metrics()
    assert m["contacted"] == m["sample_chats"] == len(demo.CASES) and m["test_chats"] == 0
    assert m["rescued"] >= 15 and m["rto"] == 3 and m["disputed"] == 6 and m["needs_human"] == 5
    assert not svc.db.all("SELECT 1 FROM outbox WHERE status<>'ok'")
    for table in ("messages", "events"):
        assert datetime.fromisoformat(svc.db.one(f"SELECT MAX(at) t FROM {table}")["t"]) <= now[0]
    for r in svc.db.all("SELECT at FROM events WHERE kind='contacted'"):
        assert 9 <= datetime.fromisoformat(r["at"]).astimezone(IST).hour < 21
    booked = [c["state"]["done"]["reattempt"]["date"] for c in map(svc.conv, [r["id"] for r in svc.db.all("SELECT id FROM conversations")])
              if "reattempt" in c["state"]["done"]]
    assert min(booked) > now[0].date().isoformat()


def test_sample_cases_stay_put_and_can_still_be_used_days_later():
    now = [datetime(2026, 12, 22, 15, tzinfo=IST)]
    svc = service(now)
    demo.load(svc)
    before = svc.metrics()["by_status"]
    now[0] += timedelta(days=6)
    svc.run_reminders()
    assert svc.metrics()["by_status"] == before
    cid = svc.db.one("SELECT id FROM conversations WHERE status='needs_human'")["id"]
    svc.takeover(cid, True)
    assert svc.desk_write(cid, "reattempt", {"date": "2026-12-29", "slot": "evening"}) == "ok"


def test_login_is_shown_only_on_the_demo(monkeypatch):
    now = [datetime(2026, 12, 22, 15, tzinfo=IST)]
    monkeypatch.setattr(config, "OPS_PASSWORD", "real-secret")
    monkeypatch.setattr(config, "DEMO_PASSWORD", "")
    svc = service(now)
    with TestClient(create_app(svc, background=False)) as web:
        assert web.get("/api/desk-login").json() == {}
        assert web.get("/api/ops/metrics", auth=("ops", "real-secret")).json()["contacted"] == 0
    monkeypatch.setattr(config, "DEMO_PASSWORD", "demo-pw")
    with TestClient(create_app(svc, background=False)) as web:
        assert web.get("/api/desk-login").json() == {"user": "ops", "password": "demo-pw"}
        assert web.get("/ops").status_code == 401 and web.get("/ops", auth=("ops", "real-secret")).status_code == 401
        rows = web.get("/api/ops/conversations", auth=("ops", "demo-pw")).json()
        assert len(rows) == len(demo.CASES)
        assert web.get(f"/api/ops/conversations/{rows[0]['id']}/tms", auth=("ops", "demo-pw")).json()["status"]


def test_a_failure_in_the_samples_does_not_stop_the_service(monkeypatch):
    monkeypatch.setattr(demo, "load", lambda svc: 1 / 0)
    demo.load_safely(None)

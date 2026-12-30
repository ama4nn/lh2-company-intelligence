"""The whole run on a real Postgres, with made-up signals and a made-up model reply."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_sheet import MemoryGrid

from app import api, db, pipeline
from app.llm import LLM, LLMUnavailable, Reply
from app.rubric import WEIGHTS
from app.sheet import DONE, PENDING, Sheet
from app.signals import SignalResult, Snippet

SETTINGS = SimpleNamespace(claim_minutes=10, max_per_run=15)
TEXT = "Our hospitals store 40 million patient records"


def reply():
    item = {"citations": [{"id": "E1", "quote": TEXT}], "reason": "r", "score": 2}
    answer = {side: {name: item for name in names} for side, names in WEIGHTS.items()}
    answer |= {"reasoning": "why", "follow_up_question": "what next?"}
    return Reply(answer, "groq", "m", {"total": 1}, [])


@pytest.fixture
def world(monkeypatch):
    """Counts how often the expensive steps happen."""
    calls = SimpleNamespace(signals=0, llm=0, llm_down=False)

    def signals(settings, name, domain):
        calls.signals += 1
        if domain == "broken.com":
            raise RuntimeError("boom")
        return [SignalResult("website", "ok", [Snippet(TEXT, f"https://{domain}/", "website")]),
                SignalResult("news", "error", error="down")]

    def ask(self, *args):
        calls.llm += 1
        if calls.llm_down:
            raise LLMUnavailable("limit")
        return reply()

    monkeypatch.setattr(pipeline, "collect_signals", signals)
    monkeypatch.setattr(LLM, "ask", ask)
    return calls


def go(conn, grid):
    return pipeline.run(conn, SETTINGS, Sheet(grid), "test", lambda _: None)


def count(conn, table):
    return conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]  # noqa: S608


def test_one_broken_company_does_not_stop_the_others(conn, world):
    grid = MemoryGrid(["Broken", "broken.com"], ["Good", "good.com"])
    result = go(conn, grid)
    assert (result["failed"], result["done"]) == (1, 1)
    assert [r[2] for r in grid.rows[1:]] == [PENDING, DONE]


def test_reruns_add_no_rows_and_no_llm_calls(conn, world):
    for _ in range(2):
        go(conn, MemoryGrid(["Good", "good.com"], ["Same", "https://www.good.com/about"]))
    assert world.llm == 1
    assert [count(conn, t) for t in ("companies", "signals", "verdicts")] == [1, 2, 1]


def test_without_an_llm_the_row_waits_and_then_resumes_from_saved_signals(conn, world):
    grid = MemoryGrid(["Good", "good.com"])
    world.llm_down = True
    assert go(conn, grid)["pending"] == 1 and grid.rows[1][2] == PENDING
    world.llm_down = False
    assert go(conn, grid)["done"] == 1 and grid.rows[1][2] == DONE
    assert world.signals == 1


def test_only_one_of_two_runs_can_claim_a_company(conn):
    company, now = db.upsert_company(conn, "good.com", "Good"), db.now(conn)
    first, second = db.start_run(conn, "a"), db.start_run(conn, "b")
    assert db.claim(conn, company, first, now, 10)
    assert db.claim(conn, company, second, now, 10) is None
    # A crashed run never releases its claim, so the claim has to expire by itself.
    conn.execute("UPDATE companies SET claimed_until = now() - interval '1 second'")
    assert db.claim(conn, company, second, now, 10)
    db.release(conn, company, second, resume_from=None, failed=False)
    # A run that read the Sheet before that finish must not repeat the work.
    assert db.claim(conn, company, first, now, 10) is None
    assert db.claim(conn, company, first, db.now(conn) + timedelta(seconds=1), 10)


def test_api_starts_one_run_at_a_time_and_protects_the_schedule(conn, world, monkeypatch):
    started = []
    settings = SimpleNamespace(trigger_token="secret-token", database_url="")  # noqa: S106
    monkeypatch.setattr(api.config, "load", lambda: settings)
    monkeypatch.setattr(api.runner, "start", lambda s: started.append(1))
    api.app.dependency_overrides[api.connection] = lambda: conn
    client = TestClient(api.app)  # not used as a context manager, so startup does not run
    try:
        first = client.post("/runs").json()
        assert client.post("/runs").json() == {**first, "already_running": True}
        go(conn, MemoryGrid(["Good", "good.com"]))  # the worker takes over the queued run
        assert client.get(f"/runs/{first['run_id']}").json()["status"] == "completed"
        assert client.post("/runs").status_code == 429
        bearer = {"Authorization": "Bearer secret-token"}
        assert client.post("/runs", headers={"Authorization": "Bearer x"}).status_code == 401
        assert client.post("/runs", headers=bearer).status_code == 202
        assert len(started) == 2
        assert client.get("/companies").json()[0]["domain"] == "good.com"
        assert client.get("/companies/www.good.com").json()["route"] == "both"
        assert client.get("/companies/unknown.com").status_code == 404
    finally:
        api.app.dependency_overrides.clear()

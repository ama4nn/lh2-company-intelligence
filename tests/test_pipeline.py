"""The whole run on a real Postgres, with made-up signals and a made-up model reply."""

import os
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_sheet import MemoryGrid

from app import api, db, pipeline
from app.llm import LLM, LLMUnavailable, Reply
from app.rubric import WEIGHTS
from app.sheet import DONE, PENDING, PROCESSING, QUEUED, Sheet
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
    calls = SimpleNamespace(signals=0, llm=0, llm_down=False, during=lambda: None)

    def signals(settings, name, domain, step):
        calls.signals += 1
        step("checking_sources")
        calls.during()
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


def test_progress_is_visible_from_another_connection_and_new_rows_join_the_run(conn, world):
    grid, seen = MemoryGrid(["Good", "good.com"], ["Later", "later.com"], ["Bad", "nonsense"]), []

    def during():
        with db.connect(os.environ["TEST_DATABASE_URL"]) as other:
            seen.append([(c["key"], c["state"], c["step"]) for c in db.overview(other)])
        if len(seen) == 1:
            grid.rows.append(["Added", "added.com"] + [""] * 10)

    world.during = during
    assert go(conn, grid)["done"] == 3
    assert seen[0] == [("good.com", "in_progress", "checking_sources"),
                       ("later.com", "queued", None), ("name:bad", "needs_website", None)]
    # The first result shows while the run is still going, and the new row is already queued.
    assert seen[1] == [("later.com", "in_progress", "checking_sources"),
                       ("added.com", "queued", None), ("name:bad", "needs_website", None),
                       ("good.com", "done", None)]


def test_a_crashed_run_is_noticed_and_its_companies_are_picked_up_again(conn, world):
    grid = MemoryGrid(["Good", "good.com"], ["Later", "later.com"])

    def crash():
        raise KeyboardInterrupt  # like a killed worker: nothing gets to clean up

    world.during = crash
    with pytest.raises(KeyboardInterrupt):
        go(conn, grid)
    assert [r[2] for r in grid.rows[1:]] == [PROCESSING, QUEUED]
    conn.execute("UPDATE runs SET started_at = now() - interval '6 min', heartbeat_at = NULL")
    db.expire_runs(conn)
    assert [api._progress(c)["state"] for c in db.overview(conn)] == ["waiting", "waiting"]
    world.during = lambda: None
    assert go(conn, grid)["done"] == 2
    assert db.overview(conn)[0]["state"] == "done"


def test_api_starts_one_run_at_a_time_and_protects_the_schedule(conn, world, monkeypatch):
    started = []
    settings = SimpleNamespace(trigger_token="secret-token", database_url="")  # noqa: S106
    monkeypatch.setattr(api.config, "load", lambda: settings)
    monkeypatch.setattr(api.runner, "start", lambda s: started.append(1))
    monkeypatch.setattr(api.runner, "open_sheet",
                        lambda s: Sheet(MemoryGrid(["Good", "good.com"])))
    api.app.dependency_overrides[api.connection] = lambda: conn
    client = TestClient(api.app)  # not used as a context manager, so startup does not run
    try:
        first = client.post("/runs").json()
        assert client.post("/runs").json() == {**first, "already_running": True}
        status = client.get("/status").json()  # visible before any worker has started
        assert [(c["key"], c["state"]) for c in status["companies"]] == [("good.com", "queued")]
        go(conn, MemoryGrid(["Good", "good.com"]))  # the worker takes over the queued run
        assert client.get(f"/runs/{first['run_id']}").json()["status"] == "completed"
        done = client.get("/status").json()["companies"][0]
        assert (done["state"], done["verdict"]) == ("done", "partial_fit")
        too_soon = client.post("/runs")
        assert too_soon.status_code == 429 and 0 < int(too_soon.headers["Retry-After"]) <= 60
        bearer = {"Authorization": "Bearer secret-token"}
        assert client.post("/runs", headers={"Authorization": "Bearer x"}).status_code == 401
        assert client.post("/runs", headers=bearer).status_code == 202
        assert len(started) == 2
        assert client.get("/companies").json()[0]["domain"] == "good.com"
        assert client.get("/companies/www.good.com").json()["route"] == "both"
        assert client.get("/companies/unknown.com").status_code == 404
    finally:
        api.app.dependency_overrides.clear()

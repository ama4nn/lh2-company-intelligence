"""The whole run on a real Postgres, with made-up signals and a made-up model reply."""

import os
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_sheet import MemoryGrid

from app import api, db, find_website, live, pipeline, runner, watch
from app.llm import LLM, LLMUnavailable, Reply
from app.progress import Progress
from app.rubric import WEIGHTS
from app.sheet import DONE, NEEDS_WEBSITE, PENDING, PROCESSING, QUEUED, Sheet, SheetError
from app.signals import SignalResult, Snippet

SETTINGS = SimpleNamespace(
    claim_minutes=10, max_per_run=15, daily_additions=2, daily_runs=9, public_sheet_url="",
    repo_url="",
    trigger_token="secret-token", database_url="",  # noqa: S106
)
TEXT = "Our hospitals store 40 million patient records"


def reply(number):
    item = {"citations": [{"id": "E1", "quote": TEXT}], "reason": "r", "score": 2}
    answer = {side: {name: item for name in names} for side, names in WEIGHTS.items()}
    answer |= {"reasoning": f"why {number}", "follow_up_question": "what next?"}
    return Reply(answer, "groq", "m", {"total": 1}, [])


@pytest.fixture
def world(monkeypatch):
    """Counts how often the expensive steps happen."""
    calls = SimpleNamespace(signals=0, llm=0, llm_down=False, during=lambda: None)

    def signals(settings, name, domain, progress):
        calls.signals += 1
        progress.step("checking_sources")
        progress.say("page0", f"Read {domain}")
        progress.page(f"https://{domain}/", b"jpeg")
        calls.during()
        if domain == "broken.com":
            raise RuntimeError("boom")
        return [SignalResult("website", "ok", [Snippet(TEXT, f"https://{domain}/", "website")]),
                SignalResult("news", "error", error="down")]

    def ask(self, *args):
        calls.llm += 1
        if calls.llm_down:
            raise LLMUnavailable("limit")
        return reply(calls.llm)

    monkeypatch.setattr(pipeline, "collect_signals", signals)
    monkeypatch.setattr(LLM, "ask", ask)
    return calls


def go(conn, grid):
    return pipeline.run(conn, SETTINGS, lambda: Sheet(grid), "test", lambda _: None)


def dashboard(conn, grid):
    live.view = live.SheetView()
    live.view.sheet = Sheet(grid)
    return live.companies(conn, SETTINGS)


def states(conn, grid):
    return [(c["key"], c["state"]) for c in dashboard(conn, grid)[0]]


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
            seen.append([(c["key"], c["state"], c["step"]) for c in dashboard(other, grid)[0]])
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
    assert states(conn, grid) == [("good.com", "waiting"), ("later.com", "waiting")]
    world.during = lambda: None
    assert go(conn, grid)["done"] == 2
    assert db.overview(conn)[0]["state"] == "done"


def test_api_starts_one_run_at_a_time_and_protects_the_schedule(conn, world, monkeypatch):
    started, grid = [], MemoryGrid(["Good", "good.com"])
    monkeypatch.setattr(api.config, "load", lambda: SETTINGS)
    monkeypatch.setattr(api.runner, "start", lambda s: started.append(1))
    monkeypatch.setattr(api.runner, "open_sheet",
                        lambda s, **_: Sheet(grid))
    monkeypatch.setattr(live, "view", live.SheetView())
    api.app.dependency_overrides[api.connection] = lambda: conn
    client = TestClient(api.app)  # not used as a context manager, so startup does not run
    try:
        first = client.post("/runs").json()
        assert client.post("/runs").json() == {**first, "already_running": True}
        status = client.get("/status").json()  # visible before any worker has started
        assert [(c["key"], c["state"]) for c in status["companies"]] == [("good.com", "queued")]
        go(conn, grid)  # the worker takes over the queued run
        assert client.get(f"/runs/{first['run_id']}").json()["status"] == "completed"
        done = client.get("/status").json()["companies"][0]
        assert (done["state"], done["verdict"]) == ("done", "partial_fit")
        too_soon = client.post("/runs")
        assert too_soon.status_code == 429 and 0 < int(too_soon.headers["Retry-After"]) <= 60
        bearer = {"Authorization": "Bearer secret-token"}
        assert client.post("/runs", headers={"Authorization": "Bearer x"}).status_code == 401
        # Nothing is waiting, so the run ends at once and no worker is started or paid for.
        assert client.post("/runs", headers=bearer).json()["status"] == "completed"
        assert len(started) == 1
        assert client.get("/companies").json()[0]["domain"] == "good.com"
        assert client.get("/companies/www.good.com").json()["route"] == "both"
        assert client.get("/companies/unknown.com").status_code == 404
    finally:
        api.app.dependency_overrides.clear()


def test_a_row_deleted_during_the_run_costs_no_llm_call_and_leaves_the_dashboard(conn, world):
    grid = MemoryGrid(["Good", "good.com"], ["Later", "later.com"])
    world.during = lambda: grid.rows.pop(1) if len(grid.rows) == 3 else None
    result = go(conn, grid)
    assert (result["removed"], result["done"], world.llm) == (1, 1, 1)
    assert states(conn, grid) == [("later.com", "done")] and count(conn, "queue") == 0
    grid.rows.append(["Good again", "good.com"] + [""] * 10)
    assert go(conn, grid)["done"] == 1


def test_a_finished_row_that_becomes_another_company_is_judged_again(conn, world):
    grid = MemoryGrid(["Good", "good.com"])
    go(conn, grid)
    grid.rows.append(["Copy", "copy.com", *grid.rows[1][2:]])
    grid.rows[1][:2] = ["Other", "other.com"]
    assert states(conn, grid) == [("other.com", "new"), ("copy.com", "new")]
    assert go(conn, grid)["done"] == 2
    assert [r[7] for r in grid.rows[1:]] == ["why 2", "why 3"]
    assert {k for k, _ in states(conn, grid)} == {"other.com", "copy.com"}


def test_clearing_the_status_during_the_run_asks_for_another_try(conn, world):
    grid, cleared = MemoryGrid(["Good", "good.com"], ["Later", "later.com"]), []

    def during():
        if world.signals == 2:
            cleared.append(grid.rows[1].__setitem__(2, ""))

    world.during = during
    assert go(conn, grid)["done"] == 3 and len(cleared) == 1
    assert [r[2] for r in grid.rows[1:]] == [DONE, DONE]


@pytest.mark.parametrize("found", ["wrong.com", None])
def test_a_website_typed_during_the_lookup_wins_over_our_guess(conn, world, monkeypatch, found):
    grid = MemoryGrid(["Acme", ""])

    def find(name):
        grid.rows[1][1] = "right.com"
        return found, "a guess"

    monkeypatch.setattr(find_website, "find", find)
    result = go(conn, grid)
    assert (result["removed"], result["done"]) == (1, 1) and world.llm == 1
    assert grid.rows[1][1:3] == ["right.com", DONE]
    assert states(conn, grid) == [("right.com", "done")]


def test_the_dashboard_follows_the_sheet_without_a_run(conn, world):
    grid = MemoryGrid(["Good", "good.com"], ["Gone", "gone.com"])
    go(conn, grid)
    del grid.rows[2]
    grid.rows[1][0], grid.rows[1][3] = "Renamed", "not_fit"
    grid.rows += [["New", "new.com"] + [""] * 10, ["Bad", "nonsense"] + [""] * 10]
    before = [list(r) for r in grid.rows]
    rows, problem = dashboard(conn, grid)
    assert [(c["name"], c["state"]) for c in rows] == [
        ("New", "new"), ("Bad", "needs_website"), ("Renamed", "done")]
    assert rows[2]["verdict"] == "partial_fit" and rows[2]["sheet_verdict"] == "not_fit"
    assert problem is None and grid.rows == before  # looking changes nothing


def test_an_unreadable_sheet_ends_the_run_and_the_list_stays(conn, world, monkeypatch):
    grid = MemoryGrid(["Good", "good.com"])
    go(conn, grid)
    view = live.view = live.SheetView()
    view.sheet = Sheet(grid)
    live.companies(conn, SETTINGS)
    grid.rows[0][5] = "Rating"
    view.checked = -1e9
    rows, problem = live.companies(conn, SETTINGS)
    assert [c["key"] for c in rows] == ["good.com"] and "Score" in problem

    def refuse(settings, **options):
        raise SheetError("The app is not allowed to edit the Sheet")

    db.request_run(conn, "dashboard", 0)
    monkeypatch.setattr(runner, "open_sheet", refuse)
    runner._run_here(SimpleNamespace(database_url=os.environ["TEST_DATABASE_URL"]))
    run = db.current_run(conn)
    assert (run["status"], run["error"]) == ("failed", "The app is not allowed to edit the Sheet")


def test_a_person_can_retry_a_failed_company(conn, world):
    grid = MemoryGrid(["Broken", "broken.com"])
    for _ in range(3):
        go(conn, grid)
    assert states(conn, grid) == [("broken.com", "failed")]
    assert go(conn, grid)["failed"] == 0  # left alone until someone asks
    grid.rows[1][2] = ""
    assert go(conn, grid)["failed"] == 1 and grid.rows[1][2] == PENDING


def test_a_name_that_cannot_be_found_is_asked_about_once(conn, world, monkeypatch):
    lookups = []
    monkeypatch.setattr(find_website, "find", lambda n: lookups.append(n) or (None, "Please add"))
    grid = MemoryGrid(["Acme", ""])
    for _ in range(3):
        go(conn, grid)
    assert len(lookups) == 1 and grid.rows[1][2] == NEEDS_WEBSITE


def test_a_sort_between_our_read_and_write_repairs_itself(conn, world):
    grid = MemoryGrid(["Beta", "beta.com"], ["Alpha", "alpha.com"])
    write = grid.write

    def unlucky(cells):
        if any(text == "why 2" for _, _, text in cells):  # Alpha's verdict lands on Beta's row
            grid.rows[1:] = [grid.rows[2], grid.rows[1]]
            grid.write = write
        write(cells)

    grid.write = unlucky
    go(conn, grid)
    assert {r[0]: r[7] for r in grid.rows[1:]} == {"Alpha": "", "Beta": "why 2"}
    go(conn, grid)
    assert {r[0]: (r[2], r[7]) for r in grid.rows[1:]} == {
        "Alpha": (DONE, "why 2"), "Beta": (DONE, "why 1")}
    assert world.llm == 2  # the saved scores were reused


@pytest.fixture
def client(conn, monkeypatch):
    client = TestClient(api.app)
    client.grid, client.started = MemoryGrid(["Good", "good.com"]), []
    monkeypatch.setattr(api.config, "load", lambda: SETTINGS)
    monkeypatch.setattr(api.runner, "start", lambda s: client.started.append(1))
    monkeypatch.setattr(api.runner, "open_sheet", lambda s, **_: Sheet(client.grid))
    monkeypatch.setattr(live, "view", live.SheetView())
    api.app.dependency_overrides[api.connection] = lambda: conn
    yield client
    api.app.dependency_overrides.clear()


def test_visitors_can_add_a_company_up_to_a_daily_limit(conn, world, client):
    def add(**body):
        return client.post("/companies", json=body)

    assert add(name="  ").status_code == 422
    assert add(name="Local", website="http://localhost").status_code == 422
    assert add(name="Other name", website="www.good.com").json()["already_listed"]
    assert client.started == []  # none of these cost anything

    assert add(name="=1+1 Corp").json() == {"key": "name:=1+1 corp", "already_listed": False}
    assert add(name="New", website="new.com").json()["key"] == "new.com"
    assert client.started == [1]  # the second one joins the run that is already going
    assert [r[:2] for r in client.grid.rows[2:]] == [["=1+1 Corp", ""], ["New", "new.com"]]
    assert {c["key"]: c["state"] for c in client.get("/status").json()["companies"]}[
        "new.com"] in ("new", "queued")

    full = add(name="Third", website="third.com")
    assert full.status_code == 429 and "limit" in full.json()["detail"]
    assert client.get("/status").json()["additions_left"] == 0 and len(client.grid.rows) == 4


def test_the_live_card_shows_what_the_worker_reports(conn, world, client):
    seen = []
    world.during = lambda: seen.append(client.get("/status").json()["live"])
    go(conn, client.grid)
    assert seen[0]["key"] == "good.com" and seen[0]["activity"] == [
        {"topic": "page0", "text": "Read good.com", "status": "ok"}]
    assert client.get("/screenshots/good.com").content == b"jpeg"
    status = client.get("/status").json()
    assert status["live"] is None and status["run"]["summary"]["done"] == 1
    texts = {r["topic"]: r["text"] for r in db.get_activity(conn, "good.com")}
    assert texts["quotes"] == "10 of 10 quotes checked word for word and found real"


def test_new_rows_start_a_run_by_themselves(conn, world, client, monkeypatch):
    connects = []
    monkeypatch.setattr(api.db, "connect", lambda url: connects.append(1) or nullcontext(conn))
    monkeypatch.setattr(watch, "watch", watch.Watch())

    def check(minutes=2):
        watch.watch.checked -= 60 * minutes
        watch.watch.asked = {r: t - 60 * minutes for r, t in watch.watch.asked.items()}
        return client.post("/check").json()["started"]

    assert check() and client.started == [1]
    assert not check()  # that run is still going
    go(conn, client.grid)
    del connects[:]
    assert not check() and connects == []  # nothing new, so the database can sleep
    client.grid.rows.append(["New", "new.com", *[""] * 10])
    assert check() and not client.post("/check").json()["started"]
    world.llm_down = True
    go(conn, client.grid)
    assert client.grid.rows[2][2] == PENDING
    assert not check() and check(minutes=31)  # unfinished rows are tried again, but not at once
    assert len(client.started) == 3


def test_runs_per_day_are_limited(conn, world, client, monkeypatch):
    monkeypatch.setattr(SETTINGS, "daily_runs", 1)
    assert client.post("/runs").status_code == 202
    assert client.post("/companies", json={"name": "A", "website": "a.com"}).status_code == 202
    go(conn, client.grid)  # the added company joined the run that was going
    full = client.post("/companies", json={"name": "B", "website": "b.com"})
    assert full.status_code == 429 and "runs" in full.json()["detail"]
    assert len(client.grid.rows) == 3 and client.started == [1]


def test_github_is_only_checked_when_the_website_links_to_it(monkeypatch):
    site = SignalResult("website", "ok", meta={"github_orgs": []})
    monkeypatch.setattr(pipeline, "open_browser", lambda s: nullcontext())
    monkeypatch.setattr(pipeline.website, "collect", lambda *a: site)
    monkeypatch.setattr(pipeline.jobs, "collect", lambda *a: SignalResult("jobs", "empty"))
    monkeypatch.setattr(pipeline.news, "collect", lambda *a: SignalResult("news", "empty"))
    monkeypatch.setattr(pipeline.github, "collect", lambda *a: SignalResult("github", "ok"))

    def kinds():
        return [r.kind for r in pipeline.collect_signals(SETTINGS, "A", "a.com", Progress())]

    assert kinds() == ["website", "jobs", "news"]
    site.meta["github_orgs"] = ["a"]
    assert kinds() == ["website", "jobs", "news", "github"]


def test_an_old_github_result_is_removed(conn, world):
    grid = MemoryGrid(["Good", "good.com"])
    go(conn, grid)
    company = conn.execute("SELECT id FROM companies").fetchone()["id"]
    db.save_signal(conn, company, 1, SignalResult("github", "ok"))
    grid.rows[1][2] = ""
    go(conn, grid)
    assert {r["kind"] for r in conn.execute("SELECT kind FROM signals")} == {"website", "news"}

"""The web app: start a run, look up results, and a small dashboard on top of the same API."""

import hmac
import re
from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import config, db, live, pipeline, rubric, runner, watch
from app.netguard import UnsafeTarget, normalize_domain
from app.sheet import SheetError, Work, squash_spaces

PUBLIC_COOLDOWN_SECONDS = 60
WEB = Path(__file__).parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = config.load()
    with db.connect(settings.database_url) as conn:
        db.migrate(conn)
    yield


app = FastAPI(title="LH2 company intelligence", version="1.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)


def connection() -> Iterator:
    with db.connect(config.load().database_url) as conn:
        yield conn


Conn = Annotated[object, Depends(connection)]


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path == "/":
        # The component library adds small styles while running. Scripts stay limited to our own.
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'; img-src 'self' data:; font-src 'self'; "
            "base-uri 'none'; frame-ancestors 'none'"
        )
    return response


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    print("request failed:", config.redact(f"{type(exc).__name__}: {exc}"), flush=True)
    return JSONResponse({"detail": "Something went wrong on our side"}, status_code=500)


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(WEB / "index.html")


# Built from frontend/ by Vite. check_dir=False: the tests do not need a built dashboard.
app.mount("/assets", StaticFiles(directory=WEB / "assets", check_dir=False), name="assets")


@app.get("/health")
def health() -> dict:
    """Does not touch the database, so uptime checks do not keep it awake."""
    return {"status": "ok"}


@app.post("/runs", status_code=202)
def start_run(conn: Conn, authorization: Annotated[str | None, Header()] = None) -> dict:
    """Process every waiting row in the Sheet.

    Anyone may call this, at most once a minute. A caller with the trigger token (the GitHub
    schedule) skips that wait. If a run is already going, that run is returned instead.
    """
    settings = config.load()
    trusted = False
    if authorization is not None:
        expected = f"Bearer {settings.trigger_token}"
        trusted = bool(settings.trigger_token) and hmac.compare_digest(
            authorization.encode(), expected.encode()
        )
        if not trusted:
            raise HTTPException(401, "Wrong trigger token")
    return _begin(conn, settings, "schedule" if trusted else "dashboard",
                  0 if trusted else PUBLIC_COOLDOWN_SECONDS)


@app.post("/check")
def check_sheet() -> dict:
    """Start a run if the Sheet has a row that needs one. Called by Cloud Scheduler."""
    settings = config.load()
    try:
        rows = watch.watch.due(
            lambda: runner.open_sheet(settings, waits=(0,), timeout=8).unfinished())
    except SheetError as exc:
        raise HTTPException(503, str(exc)) from exc
    if not rows:
        return {"started": False}
    with db.connect(settings.database_url) as conn:
        try:
            reply = _begin(conn, settings, "sheet", 0)
        except HTTPException:
            watch.watch.started(rows)  # not again every 2 minutes
            raise
    if not reply["already_running"]:  # otherwise look again: that run may have ended too early
        watch.watch.started(rows)
    return {"started": not reply["already_running"], "run_id": reply["run_id"]}


def _limit_runs(conn, settings) -> None:
    """Joining a run that is already going is always allowed."""
    db.expire_runs(conn)
    run = db.current_run(conn)
    is_active = run and run["status"] in ("queued", "running")
    if not is_active and db.runs_today(conn) >= settings.daily_runs:
        raise HTTPException(429, "Today's limit of runs is reached. Waiting companies continue "
                                 "tomorrow")


def _begin(conn, settings, trigger: str, cooldown: int) -> dict:
    _limit_runs(conn, settings)
    state, run = db.request_run(conn, trigger, cooldown)
    if state == "cooldown":
        raise HTTPException(
            429, f"Runs can start once a minute. Try again in {run['seconds']} seconds",
            headers={"Retry-After": str(run["seconds"])},
        )
    if state == "new":
        try:
            # Shown at once, because a Cloud Run worker needs a while to start.
            if not pipeline.queue_waiting(conn, runner.open_sheet(settings), run["id"], set()):
                db.finish_run(conn, run["id"], "completed")  # nothing to do, so no worker to pay
                return {"run_id": run["id"], "status": "completed", "already_running": False}
        except Exception as exc:  # the worker reads the Sheet itself, and reports what is wrong
            print("could not show the queue early:", config.redact(exc), flush=True)
        try:
            runner.start(settings)
        except Exception as exc:
            db.finish_run(conn, run["id"], "failed", config.redact(exc))
            raise HTTPException(502, "The run could not be started") from exc
    return {"run_id": run["id"], "status": run["status"], "already_running": state == "active"}


class NewCompany(BaseModel):
    name: str = Field("", max_length=80)
    website: str = Field("", max_length=200)


@app.post("/companies", status_code=202)
def add_company(new: NewCompany, conn: Conn) -> dict:
    """Add a company to the Sheet and start on it. Public, with a daily limit for everyone together.

    A company that is already listed is not added again.
    """
    settings = config.load()
    name, website = squash_spaces(new.name), squash_spaces(new.website)
    if not re.search(r"\w", name + website):
        raise HTTPException(422, "Please enter a company name")
    if website:
        try:
            normalize_domain(website)
        except UnsafeTarget as exc:
            raise HTTPException(422, f"This website cannot be used: {exc}") from exc
    try:
        key, is_new = _add_to_sheet(conn, settings, name, website)
    except SheetError as exc:
        raise HTTPException(503, str(exc)) from exc
    if is_new:
        _begin(conn, settings, "dashboard", 0)  # a run that is already going will include it
    return {"key": key, "already_listed": not is_new}


def _add_to_sheet(conn, settings, name: str, website: str) -> tuple[str, bool]:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(727403)")  # two visitors take turns
        sheet = runner.open_sheet(settings)
        domain = normalize_domain(website) if website else ""
        item = Work(name or domain, website, domain)
        for known in sheet.companies(db.saved_results(conn, pipeline.MAX_FAILURES)):
            same_name = known.name.casefold() == item.name.casefold()
            if known.key == item.key or (same_name and not website):
                return known.key, False
        if db.additions_today(conn) >= settings.daily_additions:
            raise HTTPException(429, f"Today's limit of {settings.daily_additions} added companies "
                                     "is reached. You can still add a row to the Sheet")
        _limit_runs(conn, settings)
        sheet.add(item.name, website)
        conn.execute("INSERT INTO additions DEFAULT VALUES")
    live.view.forget()
    return item.key, True


@app.get("/status")
def status(conn: Conn) -> dict:
    """The current or last run, and every company that is in the Sheet, with its progress."""
    db.expire_runs(conn)
    run = db.current_run(conn)
    settings = config.load()
    rows, problem = live.companies(conn, settings)
    return {
        "run": _run(run) if run else None, "companies": rows, "sheet_problem": problem,
        "live": live.now_working_on(conn, rows),
        "additions_left": max(0, settings.daily_additions - db.additions_today(conn)),
        "links": {"sheet": settings.public_sheet_url, "code": settings.repo_url},
    }


@app.get("/screenshots/{key}", include_in_schema=False)
def screenshot(key: str, conn: Conn) -> Response:
    image = db.get_screenshot(conn, key)
    if not image:
        raise HTTPException(404, "No picture of this company's website")
    # The address contains the time it was taken, so a new picture has a new address.
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@app.get("/runs")
def runs(conn: Conn) -> list[dict]:
    return [_run(r) for r in db.recent_runs(conn)]


@app.get("/runs/{run_id}")
def run_status(run_id: int, conn: Conn) -> dict:
    run = db.get_run(conn, run_id)
    if not run:
        raise HTTPException(404, "No such run")
    return _run(run)


@app.get("/companies")
def companies(conn: Conn) -> list[dict]:
    """Every verdict ever saved, including companies that were removed from the Sheet."""
    return [
        {**c, "score": float(c["score"]), "confidence": live.number(c["confidence"])}
        for c in db.list_companies(conn)
    ]


@app.get("/companies/{website:path}")
def company(website: str, conn: Conn) -> dict:
    """Accepts a domain or a full address, e.g. /companies/deepgram.com"""
    try:
        found = db.get_company(conn, normalize_domain(website))
    except UnsafeTarget as exc:
        raise HTTPException(422, str(exc)) from exc
    if not found or not found["verdict"]:
        raise HTTPException(404, "No verdict for this company yet. Add it to the Sheet first")
    c, v = found["company"], found["verdict"]
    details = v["details"]
    return {
        "name": c["name"], "domain": c["domain"], "website_source": c["website_source"],
        "verdict": v["verdict"], "route": v["route"], "score": float(v["score"]),
        "confidence": live.number(v["confidence"]), "confidence_details": details.get("confidence"),
        "cap_reason": v["cap_reason"], "reasoning": v["reasoning"],
        "follow_up_question": v["follow_up_question"],
        "sides": {
            side: {**data, "criteria": [
                {"name": name, **data["criteria"][name],
                 "meaning": rubric.LEVEL_MEANINGS[side][name][data["criteria"][name]["score"]]}
                for name in rubric.WEIGHTS[side]
            ]}
            for side, data in details["sides"].items()
        },
        "rejected_quotes": details["rejected_citations"],
        "best_side": details.get("best_side"),
        "screenshot": db.screenshot_info(conn, c["domain"]),
        "signals": found["signals"], "evidence": v["evidence"],
        "judged_by": {"provider": v["provider"], "model": v["model"], "usage": v["usage"],
                      "prompt_version": v["prompt_version"], "rubric_version": v["rubric_version"]},
        "updated_at": v["updated_at"],
    }


def _run(r: dict) -> dict:
    keys = ("id", "trigger", "status", "started_at", "finished_at", "summary", "error")
    return {k: r[k] for k in keys}

"""The web app: start a run, look up results, and a small dashboard on top of the same API."""

import hmac
from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from app import config, db, rubric, runner
from app.netguard import UnsafeTarget, normalize_domain

PUBLIC_COOLDOWN_SECONDS = 60
WEB = Path(__file__).parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = config.load()
    with db.connect(settings.database_url) as conn:
        db.migrate(conn)
    yield


app = FastAPI(title="LH2 company intelligence", version="1.0", lifespan=lifespan)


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
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; "
            "img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'"
        )
    return response


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    print("request failed:", config.redact(f"{type(exc).__name__}: {exc}"), flush=True)
    return JSONResponse({"detail": "Something went wrong on our side"}, status_code=500)


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(WEB / "index.html")


@app.get("/web/{name}", include_in_schema=False)
def asset(name: str):
    if name not in ("app.js", "style.css"):
        raise HTTPException(404)
    return FileResponse(WEB / name)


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
    state, run = db.request_run(
        conn, "schedule" if trusted else "dashboard", 0 if trusted else PUBLIC_COOLDOWN_SECONDS
    )
    if state == "cooldown":
        raise HTTPException(429, "A run just happened. Please wait a minute and try again")
    if state == "new":
        try:
            runner.start(settings)
        except Exception as exc:
            db.finish_run(conn, run["id"], "failed", config.redact(exc))
            raise HTTPException(502, "The run could not be started") from exc
    return {"run_id": run["id"], "status": run["status"], "already_running": state == "active"}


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
    return [
        {**c, "score": float(c["score"]), "confidence": _number(c["confidence"])}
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
        "confidence": _number(v["confidence"]), "confidence_details": details.get("confidence"),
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
        "signals": found["signals"], "evidence": v["evidence"],
        "judged_by": {"provider": v["provider"], "model": v["model"], "usage": v["usage"],
                      "prompt_version": v["prompt_version"], "rubric_version": v["rubric_version"]},
        "updated_at": v["updated_at"],
    }


def _number(value) -> float | None:
    return None if value is None else float(value)


def _run(r: dict) -> dict:
    keys = ("id", "trigger", "status", "started_at", "finished_at", "summary", "error")
    return {k: r[k] for k in keys}

"""Starts a queued run. This is the only part of the web app that depends on where it is hosted.

local:     a background thread in this process (a laptop, or Render)
cloud_run: a Cloud Run job, so the work does not depend on the web request staying open
"""

import threading

import google.auth
from google.auth.transport.requests import AuthorizedSession

from app import db, pipeline
from app.config import Settings, redact
from app.google_sheet import GoogleGrid
from app.sheet import Sheet


def open_sheet(settings: Settings, **options) -> Sheet:
    return Sheet(GoogleGrid(settings.sheet_id, settings.sheet_tab, **options))


def start(settings: Settings) -> None:
    if settings.runner == "cloud_run":
        _start_job(settings.cloud_run_job)
    else:
        threading.Thread(target=_run_here, args=(settings,), daemon=True).start()


def _run_here(settings: Settings) -> None:
    try:
        with db.connect(settings.database_url) as conn:
            pipeline.run(conn, settings, lambda: open_sheet(settings), "local")
    except Exception as exc:  # pipeline.run has already recorded a failed run
        print("run failed:", redact(exc), flush=True)


def _start_job(job: str) -> None:
    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    response = AuthorizedSession(credentials).post(
        f"https://run.googleapis.com/v2/{job}:run", json={}, timeout=30
    )
    if response.status_code != 200:
        raise RuntimeError(f"Cloud Run did not start the job: HTTP {response.status_code}")

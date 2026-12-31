"""What the dashboard shows. The Sheet decides which companies are listed; the database adds live
progress, verdicts and evidence.

The Sheet is read at most every few seconds however many dashboards are open, because Google allows
60 reads a minute. It is read again at once when a run has changed something.
"""

import threading
import time

from app import db, runner
from app.config import redact
from app.pipeline import MAX_FAILURES
from app.sheet import SheetError, Work

MAX_AGE_SECONDS = 10
ORDER = ["in_progress", "queued", "new", "needs_website", "failed", "pending", "waiting", "done"]


class SheetView:
    def __init__(self):
        self.lock = threading.Lock()
        self.sheet = None
        self.companies: list[Work] | None = None  # None until the Sheet was read once
        self.problem: str | None = None
        self.read_at = None        # on the database's clock
        self.checked = -1e9        # on this process's clock

    def refresh(self, conn, settings) -> None:
        with self.lock:
            now, changed = db.last_change(conn)
            is_recent = time.monotonic() - self.checked < MAX_AGE_SECONDS
            outdated = not self.problem and self.read_at and changed and changed > self.read_at
            if is_recent and not outdated:
                return
            try:
                if not self.sheet:
                    self.sheet = runner.open_sheet(settings, waits=(0,), timeout=8)
                self.companies = self.sheet.companies(db.saved_results(conn, MAX_FAILURES))
                self.problem, self.read_at = None, now
            except Exception as exc:
                print("dashboard could not read the Sheet:", redact(exc), flush=True)
                self.problem = (str(exc) if isinstance(exc, SheetError)
                                else "The Sheet could not be read")
            self.checked = time.monotonic()


    def forget(self) -> None:
        """Read the Sheet again next time, because we just changed it ourselves."""
        self.checked = -1e9


view = SheetView()


def now_working_on(conn, rows: list[dict]) -> dict | None:
    """The company in progress, with everything the worker has reported about it so far."""
    row = next((r for r in rows if r["state"] == "in_progress"), None)
    if not row:
        return None
    return {"key": row["key"], "activity": db.get_activity(conn, row["key"]),
            "screenshot": db.screenshot_info(conn, row["key"])}


def companies(conn, settings) -> tuple[list[dict], str | None]:
    """Returns the list, and what is wrong with the Sheet if it could not be read."""
    known = {r["key"]: r for r in db.overview(conn)}  # before the Sheet, so it is never newer
    view.refresh(conn, settings)
    if view.companies is None:
        rows = [_row(None, r) for r in known.values()]
    else:
        rows = [_row(item, known.get(item.key)) for item in view.companies]
    # Newest results first; everything else in the order of the Sheet.
    rows.sort(key=lambda r: -r["updated_at"].timestamp() if r["state"] == "done" else 0)
    rows.sort(key=lambda r: ORDER.index(r["state"]))
    return rows, view.problem


def _row(item: Work | None, r: dict | None) -> dict:
    r = r or {"key": item.key, "name": item.name, "state": "done", "note": ""}
    state, note = _state(item, r)
    verdict = r.get("verdict")
    edited = item.verdict if item and state == "done" and item.verdict.lower() != verdict else None
    return {
        "key": r["key"], "name": item.name if item else r["name"], "state": state, "note": note,
        "step": r.get("step") if state == "in_progress" else None,
        "elapsed_seconds": r.get("elapsed_seconds") if state == "in_progress" else None,
        "verdict": verdict, "route": r.get("route"), "score": number(r.get("score")),
        "confidence": number(r.get("confidence")), "updated_at": r.get("updated_at"),
        "sheet_verdict": edited,
    }


def _state(item: Work | None, r: dict) -> tuple[str, str]:
    progress = r["state"]
    is_live = progress in ("queued", "in_progress") and r["run_is_active"]
    if is_live and not (item and item.state == "done" and r["verdict"]):
        return progress, ""
    if item and item.state in ("needs_website", "failed"):
        return item.state, item.note
    if item and item.state == "done" and r.get("verdict"):
        return "done", ""
    if item and item.state == "new":
        return "new", "Added to the Sheet, but not started yet"
    if item is None and progress == "done":
        return "done", ""
    # Nobody is working on it, so do not pretend. The next run picks it up.
    if progress == "in_progress":
        return "waiting", ("The last run stopped halfway through this company. The next run "
                           "starts it again")
    if progress in ("queued", "done"):
        return "waiting", ("The last run ended before finishing this company. The next run picks "
                           "it up")
    return progress, r["note"]


def number(value) -> float | None:
    return None if value is None else float(value)

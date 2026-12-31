"""Notices new rows in the Sheet, so nobody has to press a button. Cloud Scheduler asks every 2
minutes.

It reads only the Sheet. The database is used once there is something to do, because asking it all
day would keep the free Neon database awake all month.
"""

import threading
import time

MIN_SECONDS = 20      # the address is public, so repeated calls must not use up Google's read limit
RETRY_SECONDS = 1800  # a row that stays unfinished gets another run after this long


class Watch:
    def __init__(self):
        self.lock = threading.Lock()
        self.checked = -1e9
        self.asked: dict[tuple[str, str], float] = {}  # row -> when we started a run for it

    def due(self, read_rows) -> set[tuple[str, str]]:
        """The rows that need a run now. Empty when somebody asked a moment ago."""
        with self.lock:
            now = time.monotonic()
            if now - self.checked < MIN_SECONDS:
                return set()
            self.checked = now
            rows = read_rows()
            self.asked = {r: t for r, t in self.asked.items() if r in rows}
            return {r for r in rows if now - self.asked.get(r, -1e9) >= RETRY_SECONDS}

    def started(self, rows: set[tuple[str, str]]) -> None:
        with self.lock:
            self.asked |= dict.fromkeys(rows, time.monotonic())


watch = Watch()

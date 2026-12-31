"""How the pipeline tells people what it is doing right now.

The base class does nothing, so the same steps can run without an audience (tests, evaluate).
"""

from app import db


class Progress:
    def step(self, name: str) -> None:
        """One of the big steps has started."""

    def say(self, topic: str, text: str, status: str = "ok") -> None:
        """One line of the activity feed. Saying something new on a topic replaces its line.
        Status: now (still busy), ok, or miss (nothing found, blocked or unavailable)."""

    def page(self, url: str, image: bytes) -> None:
        """A picture of the page that is open in the browser."""


class LiveProgress(Progress):
    """Saves everything in the database, where the web app can see it."""

    def __init__(self, conn, run_id: int, key: str):
        self.conn, self.run_id, self.key = conn, run_id, key

    def start(self) -> None:
        db.clear_activity(self.conn, self.key)

    def step(self, name: str) -> None:
        db.set_step(self.conn, self.run_id, self.key, name)

    def say(self, topic: str, text: str, status: str = "ok") -> None:
        db.save_activity(self.conn, self.key, topic, text[:200], status)
        db.heartbeat(self.conn, self.run_id)

    def page(self, url: str, image: bytes) -> None:
        db.save_screenshot(self.conn, self.key, url, image)

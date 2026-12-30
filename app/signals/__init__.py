"""Every signal returns a SignalResult and never raises: one failure cannot stop a run."""

import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from app.config import redact


@dataclass
class Snippet:
    text: str
    url: str
    kind: str


@dataclass
class SignalResult:
    kind: str
    status: str  # ok | empty | blocked | error
    snippets: list[Snippet] = field(default_factory=list)
    error: str | None = None
    duration_ms: int = 0
    meta: dict = field(default_factory=dict)

    def payload(self) -> dict:
        return {"snippets": [asdict(s) for s in self.snippets], "meta": self.meta}

    @classmethod
    def from_row(cls, row: dict) -> "SignalResult":
        return cls(
            row["kind"], row["status"], [Snippet(**s) for s in row["payload"].get("snippets", [])],
            row["error"], row["duration_ms"], row["payload"].get("meta", {}),
        )


def isolated(kind: str, work: Callable[[], SignalResult]) -> SignalResult:
    """The isolation boundary: whatever goes wrong inside becomes a recorded 'error'."""
    started = time.monotonic()
    try:
        result = work()
    except Exception as exc:
        result = SignalResult(kind, "error", error=redact(f"{type(exc).__name__}: {exc}"))
    result.duration_ms = int((time.monotonic() - started) * 1000)
    return result


def squash(text: str) -> str:
    """'Qure.ai' and 'qure-ai' both become 'qureai', for comparing names."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def core_name(name: str) -> str:
    """Company name without legal endings, squashed."""
    return squash(re.sub(
        r"\b(inc|llc|ltd|limited|pvt|private|corp|corporation|gmbh|plc|technologies)\b\.?", "",
        name or "", flags=re.I,
    ))


def mentions(name: str, text: str) -> bool:
    """Whole word and same capitals, so 'Indeed' does not match 'shifting indeed'."""
    return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(name.strip())}(?![A-Za-z0-9])", text))

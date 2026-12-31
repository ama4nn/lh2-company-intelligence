"""The Sheet as the pipeline sees it. The same logic runs on the fake and the real Sheet.

A 'grid' is any object with read() -> rows of text, and write([(row, column, text), ...]).
FakeGrid is a CSV file; GoogleGrid (google_sheet.py) is the real Sheet.
"""

import contextlib
import csv
import os
import time
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from app.netguard import UnsafeTarget, normalize_domain

INPUT_COLUMNS = ["Company", "Website"]
RESULT_COLUMNS = [
    "Verdict", "Route", "Score", "Confidence", "Reasoning", "Evidence", "Follow-up question",
    "Last updated",
]
HEADERS = [
    *INPUT_COLUMNS, "Status", "Verdict", "Route", "Score", "Confidence", "Reasoning", "Evidence",
    "Follow-up question", "Notes", "Last updated",
]

QUEUED, PROCESSING, PENDING, DONE = "QUEUED", "PROCESSING", "PENDING", "DONE"
NEEDS_WEBSITE, FAILED = "NEEDS_WEBSITE", "FAILED"


class SheetError(RuntimeError):
    """Something is wrong with the Sheet itself. The message is written for the person using it."""


class Grid(Protocol):
    def read(self) -> list[list[str]]: ...
    def write(self, cells: list[tuple[int, int, str]]) -> None: ...


@dataclass
class Saved:
    """What the database knows. Anyone can type DONE or move a verdict, so the Sheet alone is not
    proof that a row is finished."""

    owners: dict[str, set[str]] = field(default_factory=dict)  # reasoning -> its companies
    judged: set[str] = field(default_factory=set)              # domains with a verdict
    gave_up: set[str] = field(default_factory=set)             # domains that failed too often
    asked: set[str] = field(default_factory=set)               # rows we asked a website for


@dataclass
class Work:
    name: str
    website: str
    domain: str  # empty when the row has only a company name
    website_source: str | None = None  # set when we found the website ourselves
    state: str = "new"  # new | waiting | needs_website | failed | done
    status: str = ""    # the Status cell as it is now
    note: str = ""
    verdict: str = ""   # the Verdict cell as it is now
    old_note: str = ""
    misplaced: bool = False  # the row still shows another company's result

    @property
    def key(self) -> str:
        """What identifies the company until and after its website is known."""
        return self.domain or f"name:{self.name.lower()}"


def squash_spaces(text: str) -> str:
    return " ".join(text.split())


class Sheet:
    def __init__(self, grid: Grid):
        self.grid = grid

    def _rows(self, create_header: bool = True) -> tuple[dict[str, int], list[tuple[int, list]]]:
        """Returns the columns by name, and every other row with its number."""
        values = self.grid.read()
        if not any(cell.strip() for row in values for cell in row):
            # Only a completely empty tab gets headers. Existing content is never overwritten.
            if create_header:
                self.grid.write([(0, column, name) for column, name in enumerate(HEADERS)])
            return {name: column for column, name in enumerate(HEADERS)}, []
        # Sorting a whole Sheet can move the header row, so look for it instead of assuming row 1.
        header_at, header = next(
            ((n, names) for n, names in enumerate([c.strip().casefold() for c in row]
                                                  for row in values)
             if "company" in names and "website" in names), (None, []))
        missing = [name for name in HEADERS if name.casefold() not in header]
        if missing:
            where = "has no header row" if header_at is None else "is missing a column"
            raise SheetError(f"The Sheet {where}. Please add this to the header row: "
                             f"{', '.join(missing)}")
        columns = {name: header.index(name.casefold()) for name in HEADERS}
        width = max(columns.values()) + 1
        rows = [(n, row + [""] * (width - len(row))) for n, row in enumerate(values)
                if n != header_at]
        # Above the header, a line without a website or status is a title, not a company.
        return columns, [
            (n, row) for n, row in rows if n > header_at
            or row[columns["Website"]].strip() or row[columns["Status"]].strip()
        ]

    def _items(self, saved: Saved, create_header: bool = True):
        columns, rows = self._rows(create_header)
        items = [(n, _read_row(row, columns, saved)) for n, row in rows]
        return columns, [(n, item) for n, item in items if item]

    def companies(self, saved: Saved) -> list[Work]:
        """Every company in the Sheet, once, in order. Changes nothing."""
        _, items = self._items(saved, create_header=False)
        order = ["new", "waiting", "needs_website", "failed", "done"]
        found: dict[str, Work] = {}
        for _, item in items:  # when a company is listed twice, the unfinished row counts
            known = found.get(item.key)
            if not known or order.index(item.state) < order.index(known.state):
                found[item.key] = item
        return list(found.values())

    def find_work(self, saved: Saved, busy: Collection[str] = (),
                  tried: Collection[str] = ()) -> tuple[list[Work], list[Work]]:
        """Returns (waiting, stuck), one entry per company.

        Waiting rows are marked QUEUED so people can see that they were noticed. Nothing depends
        on that mark, so rows left behind by a crash are picked up again. Stuck rows need a person.
        Companies another run is working on (busy) are skipped, and so are those this run has tried,
        unless someone cleared the Status to ask for another try.
        """
        columns, items = self._items(saved)
        waiting: dict[str, Work] = {}
        stuck: dict[str, Work] = {}
        cells = []
        for number, item in items:
            if item.state == "done" or item.key in busy or (item.key in tried and item.status):
                continue
            if item.state in ("new", "waiting"):
                status = QUEUED
                waiting.setdefault(item.key, item)
            else:
                status = item.state.upper()
                stuck.setdefault(item.key, item)
            if item.status != status:
                cells.append((number, columns["Status"], status))
            if item.misplaced:
                cells += [(number, columns[name], "") for name in RESULT_COLUMNS]
            if item.note != item.old_note:
                cells.append((number, columns["Notes"], item.note))
        if cells:
            self.grid.write(cells)
        return list(waiting.values()), [s for k, s in stuck.items() if k not in waiting]

    def add(self, name: str, website: str) -> None:
        """Add a company in the first free row below everything else."""
        columns, _ = self._rows()  # also creates or checks the header
        number = len(self.grid.read())
        self.grid.write([(number, columns["Company"], name), (number, columns["Website"], website)])

    def unfinished(self) -> set[tuple[str, str]]:
        """Rows that seem to need a run, judged by the Sheet alone, without the database."""
        columns, rows = self._rows(create_header=False)
        found = set()
        for _, row in rows:
            name, website, status, verdict = (
                row[columns[c]].strip() for c in ("Company", "Website", "Status", "Verdict"))
            status = status.upper()
            is_finished = status == FAILED or (status == DONE and verdict)
            needs_person = status == NEEDS_WEBSITE and not (website and _domain(website))
            if (name or website) and not is_finished and not needs_person:
                found.add((name, website))
        return found

    def contains(self, domain: str) -> bool:
        columns, rows = self._rows()
        return any(_domain(row[columns["Website"]]) == domain for _, row in rows)

    def update_nameless(self, name: str, values: dict[str, str]) -> int:
        """Write to rows that have this company name and still have no website."""
        columns, rows = self._rows()
        cells, matches = [], 0
        for number, row in rows:
            same = row[columns["Company"]].strip().lower() == name.lower()
            if same and not row[columns["Website"]].strip():
                matches += 1
                cells += [(number, columns[key], text) for key, text in values.items()]
        if cells:
            self.grid.write(cells)
        return matches

    def update(self, domain: str, values: dict[str, str]) -> int:
        """Write to every row for this domain.

        Rows are looked up again right before writing, because someone may have sorted the Sheet
        or added rows while we were working. Returns how many rows were updated.
        """
        columns, rows = self._rows()
        cells, matches = [], 0
        for number, row in rows:
            if _domain(row[columns["Website"]]) != domain:
                continue
            matches += 1
            cells += [(number, columns[name], text) for name, text in values.items()]
        if cells:
            self.grid.write(cells)
        return matches


def _domain(website: str) -> str | None:
    try:
        return normalize_domain(website)
    except UnsafeTarget:
        return None


def _read_row(row: list[str], columns: dict[str, int], saved: Saved) -> Work | None:
    """Decide what a row needs. A status word only counts if the database agrees with it."""
    name, website, status, note, verdict, reasoning = (
        row[columns[c]].strip()
        for c in ("Company", "Website", "Status", "Notes", "Verdict", "Reasoning")
    )
    if not (name or website):
        return None
    status = status.upper()
    item = Work(name or website, website, "", status=status, note=note, old_note=note,
                verdict=verdict)
    problem = None
    if website:
        try:
            item.domain = normalize_domain(website)
            item.name = name or item.domain
        except UnsafeTarget as exc:
            problem = f"This website cannot be used: {exc}. Please correct it in the Sheet"
    elif status == NEEDS_WEBSITE and item.key in saved.asked:
        # Looked up once. After that it waits for a person, unless the name was corrected.
        problem = note or "Please add the website in the Sheet"

    # Someone typed another company over a finished row, or copied one.
    owners = saved.owners.get(squash_spaces(reasoning), set())
    item.misplaced = bool(owners) and item.domain not in owners
    if item.misplaced:
        item.note = ""
    if problem:
        item.state, item.note = "needs_website", problem
    elif status == DONE and verdict and item.domain in saved.judged and not item.misplaced:
        item.state = "done"
    elif status == FAILED and item.domain in saved.gave_up:
        item.state = "failed"
    elif status in (QUEUED, PROCESSING, PENDING) and not item.misplaced:
        item.state = "waiting"
    return item


class FakeGrid:
    """A CSV file standing in for Google Sheets."""

    def __init__(self, path: str):
        self.path = Path(path)
        self.lock = self.path.with_suffix(".lock")

    def read(self) -> list[list[str]]:
        with self._locked():
            return self._load()

    def write(self, cells: list[tuple[int, int, str]]) -> None:
        if os.getenv("FAKE_SHEET_FAIL_VERDICTS") and len(cells) > 4:  # test switch
            raise ConnectionError("simulated Sheet outage")
        with self._locked():
            rows = self._load()
            for row, column, text in cells:
                rows += [[] for _ in range(row + 1 - len(rows))]
                rows[row] += [""] * (column + 1 - len(rows[row]))
                rows[row][column] = text
            with self.path.open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(rows)

    def _load(self) -> list[list[str]]:
        with self.path.open(newline="", encoding="utf-8-sig") as f:
            return [row for row in csv.reader(f)]

    @contextlib.contextmanager
    def _locked(self):
        # Creating a folder is atomic, so this works between two containers sharing the file.
        deadline = time.monotonic() + 15
        while True:
            try:
                self.lock.mkdir()
                break
            except FileExistsError:
                if time.monotonic() > deadline:
                    raise TimeoutError("fake sheet is locked") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            self.lock.rmdir()

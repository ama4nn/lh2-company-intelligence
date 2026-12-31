"""The Sheet as the pipeline sees it. The same logic runs on the fake and the real Sheet.

A 'grid' is any object with read() -> rows of text, and write([(row, column, text), ...]).
FakeGrid is a CSV file; GoogleGrid (google_sheet.py) is the real Sheet.
"""

import contextlib
import csv
import os
import time
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.netguard import UnsafeTarget, normalize_domain

INPUT_COLUMNS = ["Company", "Website"]
OUTPUT_COLUMNS = [
    "Status", "Verdict", "Route", "Score", "Confidence", "Reasoning", "Evidence",
    "Follow-up question", "Notes", "Last updated",
]
HEADERS = INPUT_COLUMNS + OUTPUT_COLUMNS

QUEUED, PROCESSING, PENDING, DONE = "QUEUED", "PROCESSING", "PENDING", "DONE"
NEEDS_WEBSITE, FAILED = "NEEDS_WEBSITE", "FAILED"


class Grid(Protocol):
    def read(self) -> list[list[str]]: ...
    def write(self, cells: list[tuple[int, int, str]]) -> None: ...


@dataclass
class Work:
    name: str
    website: str
    domain: str  # empty when the row has only a company name
    website_source: str | None = None  # set when we found the website ourselves
    status: str = QUEUED
    note: str = ""

    @property
    def key(self) -> str:
        """What identifies the company until and after its website is known."""
        return self.domain or f"name:{self.name.lower()}"


class Sheet:
    def __init__(self, grid: Grid):
        self.grid = grid

    def _rows(self) -> tuple[dict[str, int], list[list[str]]]:
        values = self.grid.read()
        if not any(cell.strip() for row in values for cell in row):
            # Only a completely empty tab gets headers. Existing content is never overwritten.
            self.grid.write([(0, column, name) for column, name in enumerate(HEADERS)])
            values = [HEADERS]
        header = [h.strip() for h in values[0]] if values else []
        columns = {name: header.index(name) for name in HEADERS if name in header}
        missing = [name for name in HEADERS if name not in columns]
        if missing:
            raise ValueError(f"The Sheet's first row is missing: {', '.join(missing)}")
        width = max(columns.values()) + 1
        return columns, [row + [""] * (width - len(row)) for row in values[1:]]

    def find_work(self, leave_alone: Collection[str] = ()) -> tuple[list[Work], list[Work]]:
        """Returns (waiting, stuck), one entry per company.

        Waiting rows are marked QUEUED so people can see that they were noticed. Nothing depends
        on that mark: every status except DONE, FAILED and NEEDS_WEBSITE counts as waiting, so
        rows left behind by a crash are picked up again. Stuck rows need a person.
        Companies in leave_alone are being handled already, so they are skipped.
        """
        columns, rows = self._rows()
        waiting: dict[str, Work] = {}
        stuck: dict[str, Work] = {}
        cells = []
        for number, row in enumerate(rows, start=1):
            name = row[columns["Company"]].strip()
            website = row[columns["Website"]].strip()
            status = row[columns["Status"]].strip().upper()
            note = row[columns["Notes"]].strip()
            if not (name or website) or status == DONE:
                continue
            item, problem = Work(name, website, ""), None
            if website:
                try:
                    domain = normalize_domain(website)
                    item = Work(name or domain, website, domain)
                except UnsafeTarget as exc:
                    item = Work(name or website, website, "")
                    problem = f"This website cannot be used: {exc}. Please correct it in the Sheet"
            elif status == NEEDS_WEBSITE:
                # Looked up once. After that the row waits for a person to add the website.
                problem = note or "Please add the website in the Sheet"
            if item.key in leave_alone:
                continue
            if problem or status == FAILED:
                item.status, item.note = (NEEDS_WEBSITE if problem else FAILED), problem or note
                stuck.setdefault(item.key, item)
            else:
                waiting.setdefault(item.key, item)
            if status != item.status:
                cells.append((number, columns["Status"], item.status))
            if problem and note != problem:
                cells.append((number, columns["Notes"], problem))
        if cells:
            self.grid.write(cells)
        return list(waiting.values()), [s for k, s in stuck.items() if k not in waiting]

    def update_nameless(self, name: str, values: dict[str, str]) -> int:
        """Write to rows that have this company name and still have no website."""
        columns, rows = self._rows()
        cells, matches = [], 0
        for number, row in enumerate(rows, start=1):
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
        for number, row in enumerate(rows, start=1):
            try:
                if normalize_domain(row[columns["Website"]]) != domain:
                    continue
            except UnsafeTarget:
                continue
            matches += 1
            cells += [(number, columns[name], text) for name, text in values.items()]
        if cells:
            self.grid.write(cells)
        return matches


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

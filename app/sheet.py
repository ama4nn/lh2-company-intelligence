"""The Sheet as the pipeline sees it. The same logic runs on the fake and the real Sheet.

A 'grid' is any object with read() -> rows of text, and write([(row, column, text), ...]).
FakeGrid is a CSV file; GoogleGrid (google_sheet.py) is the real Sheet.
"""

import contextlib
import csv
import os
import time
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

PENDING, PROCESSING, DONE = "PENDING", "PROCESSING", "DONE"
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

    def find_work(self) -> list[Work]:
        """Rows that need a verdict, one entry per domain. Also marks rows we cannot process."""
        columns, rows = self._rows()
        work: dict[str, Work] = {}
        problems = []
        for number, row in enumerate(rows, start=1):
            name = row[columns["Company"]].strip()
            website = row[columns["Website"]].strip()
            status = row[columns["Status"]].strip().upper()
            if not (name or website) or status in (DONE, FAILED):
                continue
            if not website:
                # Looked up once. If that fails the row waits for a person to add the website.
                if status != NEEDS_WEBSITE:
                    work.setdefault(f"name:{name.lower()}", Work(name, "", ""))
                continue
            try:
                domain = normalize_domain(website)
            except UnsafeTarget as exc:
                note = f"Website: {exc}"
                old = row[columns["Notes"]]
                if status != NEEDS_WEBSITE or old != note:
                    problems.append((number, columns["Status"], NEEDS_WEBSITE))
                    problems.append((number, columns["Notes"], note))
                continue
            work.setdefault(domain, Work(name or domain, website, domain))
        if problems:
            self.grid.write(problems)
        return list(work.values())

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

"""The real Google Sheet, with the same two methods as FakeGrid: read() and write().

Credentials come from Google's standard lookup, so no code changes between environments:
- on Cloud Run: the service account attached to the job, with no key file at all
- on a laptop: the key file named by GOOGLE_APPLICATION_CREDENTIALS
"""

import time
from urllib.parse import quote

import google.auth
import requests
from google.auth.exceptions import TransportError
from google.auth.transport.requests import AuthorizedSession

from app.sheet import SheetError

SCOPE = "https://www.googleapis.com/auth/spreadsheets"
API = "https://sheets.googleapis.com/v4/spreadsheets"


PLAIN = {
    403: "The app is not allowed to edit the Sheet. Please share it with the service account as "
         "an editor",
    404: "The Sheet was not found. It may have been deleted, or SHEET_ID is wrong",
}


class _BadRange(SheetError):
    pass


class GoogleGrid:
    def __init__(self, sheet_id: str, tab: str = "", session=None, waits=(2, 8, 0),
                 timeout: int = 30):
        # Pauses between tries, and how long one may take. The dashboard is less patient.
        self.waits, self.timeout = waits, timeout
        if session is None:
            credentials, _ = google.auth.default(scopes=[SCOPE])
            session = AuthorizedSession(credentials)
        self.session, self.sheet_id = session, sheet_id
        self.fixed_tab = tab
        self.tab = tab or self._find_tab()

    def read(self) -> list[list[str]]:
        def request():
            return self._call("GET", f"/values/{quote(_range(self.tab, 'A1:Z'), safe='')}")

        rows = self._even_if_renamed(request).get("values", [])
        return [[str(cell) for cell in row] for row in rows]

    def write(self, cells: list[tuple[int, int, str]]) -> None:
        """All cells go in one request. RAW means text such as '=IMPORTXML(...)' stays plain text,
        so a scraped page cannot plant a formula in the Sheet."""
        def request():
            data = [
                {"range": _range(self.tab, f"{_letter(column)}{row + 1}"), "values": [[text]]}
                for row, column, text in cells
            ]
            return self._call(
                "POST", "/values:batchUpdate", {"valueInputOption": "RAW", "data": data})

        self._even_if_renamed(request)

    def _even_if_renamed(self, request):
        try:
            return request()
        except _BadRange:
            if self.fixed_tab:
                raise
            self.tab = self._find_tab()
            return request()

    def _find_tab(self) -> str:
        """The first tab with our header, so a tab added in front of it does not matter."""
        info = self._call("GET", "?fields=sheets.properties(title,index,sheetType)")
        tabs = [s["properties"] for s in info["sheets"]]
        tabs = [t["title"] for t in sorted(tabs, key=lambda t: t.get("index", 0))
                if t.get("sheetType", "GRID") == "GRID"]
        if len(tabs) > 1:
            ranges = "&".join(f"ranges={quote(_range(t, 'A1:Z'), safe='')}" for t in tabs)
            found = self._call("GET", f"/values:batchGet?{ranges}")["valueRanges"]
            for title, content in zip(tabs, found, strict=True):
                for row in content.get("values", []):
                    if {"company", "website"} <= {str(c).strip().casefold() for c in row}:
                        return title
        return tabs[0]

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        problem = ""
        for wait in self.waits:
            try:
                r = self.session.request(
                    method, f"{API}/{self.sheet_id}{path}", json=body, timeout=self.timeout
                )
            except (requests.RequestException, TransportError) as exc:
                problem = type(exc).__name__
            else:
                if r.status_code == 200:
                    return r.json()
                problem = f"HTTP {r.status_code}"
                if r.status_code == 400:
                    raise _BadRange("Google did not accept the request. Was the tab renamed?")
                if r.status_code in PLAIN:
                    raise SheetError(PLAIN[r.status_code])
                if r.status_code != 429 and r.status_code < 500:
                    break  # a wrong ID or missing access will not fix itself
            time.sleep(wait)
        raise SheetError(f"Google Sheets is not answering at the moment ({problem})")


def _range(tab: str, cells: str) -> str:
    return "'{}'!{}".format(tab.replace("'", "''"), cells)


def _letter(column: int) -> str:
    return chr(ord("A") + column)  # we only ever read columns A to Z

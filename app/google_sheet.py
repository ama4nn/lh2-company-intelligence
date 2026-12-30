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

SCOPE = "https://www.googleapis.com/auth/spreadsheets"
API = "https://sheets.googleapis.com/v4/spreadsheets"


class SheetError(RuntimeError):
    pass


class GoogleGrid:
    def __init__(self, sheet_id: str, tab: str = "", session=None):
        if session is None:
            credentials, _ = google.auth.default(scopes=[SCOPE])
            session = AuthorizedSession(credentials)
        self.session, self.sheet_id = session, sheet_id
        self.tab = tab or self._first_tab()

    def read(self) -> list[list[str]]:
        path = f"/values/{quote(self._range('A1:Z'), safe='')}"
        rows = self._call("GET", path).get("values", [])
        return [[str(cell) for cell in row] for row in rows]

    def write(self, cells: list[tuple[int, int, str]]) -> None:
        """All cells go in one request. RAW means text such as '=IMPORTXML(...)' stays plain text,
        so a scraped page cannot plant a formula in the Sheet."""
        data = [
            {"range": self._range(f"{_letter(column)}{row + 1}"), "values": [[text]]}
            for row, column, text in cells
        ]
        self._call("POST", "/values:batchUpdate", {"valueInputOption": "RAW", "data": data})

    def _first_tab(self) -> str:
        info = self._call("GET", "?fields=sheets.properties(title,index)")
        return min(info["sheets"], key=lambda s: s["properties"].get("index", 0))[
            "properties"]["title"]

    def _range(self, cells: str) -> str:
        return "'{}'!{}".format(self.tab.replace("'", "''"), cells)

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        problem = ""
        for wait in (2, 8, 0):
            try:
                r = self.session.request(
                    method, f"{API}/{self.sheet_id}{path}", json=body, timeout=30
                )
            except (requests.RequestException, TransportError) as exc:
                problem = type(exc).__name__
            else:
                if r.status_code == 200:
                    return r.json()
                problem = f"HTTP {r.status_code}"
                if r.status_code != 429 and r.status_code < 500:
                    break  # a wrong ID or missing access will not fix itself
            time.sleep(wait)
        raise SheetError(f"Google Sheets request failed: {problem}")


def _letter(column: int) -> str:
    return chr(ord("A") + column)  # we only ever read columns A to Z

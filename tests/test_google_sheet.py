from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from app.google_sheet import GoogleGrid
from app.sheet import SheetError

HEADER = ["Company", "Website"]


class FakeGoogle:
    """Answers like the Sheets API for a spreadsheet with these tabs."""

    def __init__(self, tabs):
        self.tabs, self.status = tabs, 200

    def request(self, method, url, json=None, timeout=0):
        url, body = unquote(url), {}
        if self.status != 200:
            return SimpleNamespace(status_code=self.status)
        if "?fields" in url:
            body = {"sheets": [{"properties": {"title": t, "index": i}}
                               for i, t in enumerate(self.tabs)]}
        elif "batchGet" in url:
            body = {"valueRanges": [{"values": v} for v in self.tabs.values()]}
        else:
            tab = url.split("/values/")[1].split("'")[1]
            if tab not in self.tabs:
                return SimpleNamespace(status_code=400)
            body = {"values": self.tabs[tab]}
        return SimpleNamespace(status_code=200, json=lambda: body)


def test_a_tab_in_front_and_a_renamed_tab_do_not_matter():
    google = FakeGoogle({"Notes": [["hello"]], "Sheet1": [HEADER, ["A", "a.com"]]})
    grid = GoogleGrid("id", session=google)
    assert grid.read()[1] == ["A", "a.com"]
    google.tabs = {"Notes": [["hello"]], "Leads": google.tabs["Sheet1"]}
    assert grid.read()[1] == ["A", "a.com"]


def test_missing_access_is_explained():
    google = FakeGoogle({"Sheet1": [HEADER]})
    grid = GoogleGrid("id", session=google)
    google.status = 403
    with pytest.raises(SheetError, match="share it with the service account"):
        grid.read()

import pytest

from app.sheet import DONE, HEADERS, NEEDS_WEBSITE, Sheet


class MemoryGrid:
    def __init__(self, *rows):
        self.rows = [list(HEADERS)] + [list(r) + [""] * (len(HEADERS) - len(r)) for r in rows]

    def read(self):
        return [list(r) for r in self.rows]

    def write(self, cells):
        for row, column, text in cells:
            self.rows[row][column] = text


def test_sorting_the_sheet_mid_run_does_not_misplace_the_verdict():
    grid = MemoryGrid(["Alpha", "alpha.com"], ["Beta", "beta.com"])
    sheet = Sheet(grid)
    assert [w.domain for w in sheet.find_work()] == ["alpha.com", "beta.com"]
    grid.rows[1:] = [["New", "new.com"] + [""] * 10, grid.rows[2], grid.rows[1]]
    sheet.update("alpha.com", {"Status": DONE})
    assert {r[0]: r[2] for r in grid.rows[1:]} == {"New": "", "Beta": "", "Alpha": DONE}


def test_duplicates_are_one_job_but_both_rows_get_the_result():
    grid = MemoryGrid(["A", "https://www.alpha.com/x"], ["A again", "ALPHA.com"])
    sheet = Sheet(grid)
    assert len(sheet.find_work()) == 1
    assert sheet.update("alpha.com", {"Status": DONE}) == 2


def test_unusable_website_is_flagged_then_picked_up_once_fixed():
    grid = MemoryGrid(["A", "not a website"], ["B", "http://localhost"])
    sheet = Sheet(grid)
    assert sheet.find_work() == []
    assert [r[2] for r in grid.rows[1:]] == [NEEDS_WEBSITE, NEEDS_WEBSITE]
    grid.rows[1][1] = "alpha.com"
    assert [w.domain for w in sheet.find_work()] == ["alpha.com"]


def test_empty_tab_gets_headers_but_other_content_is_left_alone():
    grid = MemoryGrid()
    grid.rows = [[""] * len(HEADERS)]
    assert Sheet(grid).find_work() == [] and grid.rows[0] == HEADERS
    grid.rows = [["My own notes"] + [""] * 11]
    with pytest.raises(ValueError, match="missing"):
        Sheet(grid).find_work()
    assert grid.rows[0][0] == "My own notes"


def test_name_only_row_is_looked_up_once_and_then_waits_for_a_person():
    grid = MemoryGrid(["Alpha", ""])
    sheet = Sheet(grid)
    assert [(w.name, w.domain) for w in sheet.find_work()] == [("Alpha", "")]
    sheet.update_nameless("Alpha", {"Status": NEEDS_WEBSITE})
    assert sheet.find_work() == []
    grid.rows[1][1] = "alpha.com"
    assert [w.domain for w in sheet.find_work()] == ["alpha.com"]

import pytest

from app.sheet import (
    DONE,
    FAILED,
    HEADERS,
    NEEDS_WEBSITE,
    PENDING,
    PROCESSING,
    QUEUED,
    Saved,
    Sheet,
    SheetError,
)


class MemoryGrid:
    def __init__(self, *rows):
        self.rows = [list(HEADERS)] + [list(r) + [""] * (len(HEADERS) - len(r)) for r in rows]

    def read(self):
        return [list(r) for r in self.rows]

    def write(self, cells):
        for row, column, text in cells:
            while row >= len(self.rows):
                self.rows.append([""] * len(HEADERS))
            self.rows[row][column] = text


def waiting(sheet):
    return sheet.find_work(Saved())[0]


def test_sorting_the_sheet_mid_run_does_not_misplace_the_verdict():
    grid = MemoryGrid(["Alpha", "alpha.com"], ["Beta", "beta.com"])
    sheet = Sheet(grid)
    assert [w.domain for w in waiting(sheet)] == ["alpha.com", "beta.com"]
    grid.rows[1:] = [["New", "new.com"] + [""] * 10, grid.rows[2], grid.rows[1]]
    sheet.update("alpha.com", {"Status": DONE})
    assert {r[0]: r[2] for r in grid.rows[1:]} == {"New": "", "Beta": QUEUED, "Alpha": DONE}


def test_duplicates_are_one_job_but_both_rows_get_the_result():
    grid = MemoryGrid(["A", "https://www.alpha.com/x"], ["A again", "ALPHA.com"])
    sheet = Sheet(grid)
    assert len(waiting(sheet)) == 1
    assert sheet.update("alpha.com", {"Status": DONE}) == 2


def test_unusable_website_is_flagged_then_picked_up_once_fixed():
    grid = MemoryGrid(["A", "not a website"], ["B", "http://localhost"])
    sheet = Sheet(grid)
    assert waiting(sheet) == []
    assert [r[2] for r in grid.rows[1:]] == [NEEDS_WEBSITE, NEEDS_WEBSITE]
    grid.rows[1][1] = "alpha.com"
    assert [w.domain for w in waiting(sheet)] == ["alpha.com"]


def test_empty_tab_gets_headers_but_other_content_is_left_alone():
    grid = MemoryGrid()
    grid.rows = [[""] * len(HEADERS)]
    assert waiting(Sheet(grid)) == [] and grid.rows[0] == HEADERS
    grid.rows = [["My own notes"] + [""] * 11]
    with pytest.raises(SheetError, match="no header row"):
        waiting(Sheet(grid))
    assert grid.rows[0][0] == "My own notes"


def test_name_only_row_is_looked_up_once_and_then_waits_for_a_person():
    grid = MemoryGrid(["Alpha", ""])
    sheet = Sheet(grid)
    assert [(w.name, w.domain) for w in waiting(sheet)] == [("Alpha", "")]
    sheet.update_nameless("Alpha", {"Status": NEEDS_WEBSITE})
    asked = Saved(asked={"name:alpha"})
    assert sheet.find_work(asked)[0] == []
    grid.rows[1][0] = "Alpha Corrected"  # fixing a typo in the name asks for a new lookup
    assert [w.name for w in sheet.find_work(asked)[0]] == ["Alpha Corrected"]
    grid.rows[1][1] = "alpha.com"
    assert [w.domain for w in sheet.find_work(asked)[0]] == ["alpha.com"]


def test_waiting_rows_are_marked_queued_and_every_unfinished_row_is_picked_up_again():
    statuses = ["", QUEUED, PROCESSING, PENDING, DONE, FAILED]
    grid = MemoryGrid(*[[f"C{i}", f"c{i}.com", s, "partial_fit" if s == DONE else ""]
                        for i, s in enumerate(statuses)])
    waiting_rows, stuck = Sheet(grid).find_work(
        Saved(judged={"c4.com"}, gave_up={"c5.com"}), busy={"c2.com"})
    assert [w.domain for w in waiting_rows] == ["c0.com", "c1.com", "c3.com"]
    assert [(w.domain, w.state) for w in stuck] == [("c5.com", "failed")]
    assert [r[2] for r in grid.rows[1:]] == [QUEUED, QUEUED, PROCESSING, QUEUED, DONE, FAILED]


def test_a_finished_row_only_counts_for_the_company_it_was_written_for():
    saved = Saved(owners={"why alpha": {"alpha.com"}}, judged={"alpha.com", "beta.com"})
    result = [DONE, "strong_fit", "both", "80", "0.8", "why alpha"]
    grid = MemoryGrid(
        ["Alpha", "alpha.com", *result], ["Typed over", "gamma.com", *result],
        ["Copied", "beta.com", *result], ["Only the word", "delta.com", DONE],
        ["Edited by hand", "alpha.com", DONE, "not_fit", "", "", "", "my own words"],
    )
    found, _ = Sheet(grid).find_work(saved)
    assert [w.domain for w in found] == ["gamma.com", "beta.com", "delta.com"]
    assert grid.rows[1][3] == "strong_fit" and grid.rows[5][3] == "not_fit"
    assert [r[2:8] for r in grid.rows[2:4]] == [[QUEUED, "", "", "", "", ""]] * 2


def test_a_failed_row_with_a_corrected_website_runs_again():
    grid = MemoryGrid(["Alpha", "fixed.com", FAILED])
    assert [w.domain for w in Sheet(grid).find_work(Saved(gave_up={"broken.com"}))[0]] == [
        "fixed.com"]


def test_the_header_may_be_sorted_away_from_the_first_row_or_retyped():
    grid = MemoryGrid(["Alpha", "alpha.com"], ["New name only", ""])
    grid.rows = [grid.rows[1], [h.upper() for h in HEADERS], grid.rows[2]]
    sheet = Sheet(grid)
    assert [w.name for w in waiting(sheet)] == ["Alpha", "New name only"]
    sheet.update("alpha.com", {"Status": DONE})
    assert grid.rows[0][2] == DONE and grid.rows[1][2] == "STATUS"
    grid.rows[1][5] = "Rating"
    with pytest.raises(SheetError, match="missing a column.*Score"):
        waiting(sheet)


def test_a_profile_page_is_not_judged_as_the_company():
    grid = MemoryGrid(["Acme", "https://www.linkedin.com/company/acme"],
                      ["LinkedIn", "linkedin.com/"])
    assert [w.domain for w in waiting(Sheet(grid))] == ["linkedin.com"]
    assert grid.rows[1][2] == NEEDS_WEBSITE and "own website" in grid.rows[1][10]

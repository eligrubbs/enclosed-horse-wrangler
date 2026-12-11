import pytest

from horse.interactive.site_board import (
    BANNER_ID, THINKING_ID, SiteBoard, cell_center, level_url, open_level)
from horse.scraper.translate import SiteLevel


class FakeLocator:
    def __init__(self, page):
        self.page = page

    def bounding_box(self):
        return self.page.boxes.pop(0) if len(self.page.boxes) > 1 else self.page.boxes[0]


class FakePage:
    def __init__(self, boxes, eval_result=None, fail_eval=False):
        self.boxes = boxes
        self.eval_result = eval_result
        self.fail_eval = fail_eval
        self.clicks = []
        self.presses = []
        self.evals = []
        self.mouse = self
        self.keyboard = self

    def locator(self, sel):
        assert sel == "#game"
        return FakeLocator(self)

    def click(self, x, y):
        self.clicks.append((x, y))

    def press(self, key):
        self.presses.append(key)

    def evaluate(self, js, arg=None):
        self.evals.append((js, arg))
        if self.fail_eval:
            raise RuntimeError("boom")
        return self.eval_result


BOX = {"x": 100, "y": 50, "width": 184, "height": 184}


def test_cell_center_square():
    # tile = (184 - 4) / 18 = 10
    assert cell_center(BOX, 18, 18, 0) == (107.0, 57.0)
    assert cell_center(BOX, 18, 18, 18 * 3 + 5) == (100 + 2 + 5.5 * 10, 50 + 2 + 3.5 * 10)


def test_cell_center_non_square():
    box = {"x": 0, "y": 0, "width": 104, "height": 54}  # 4 cols of 25, 2 rows of 25
    assert cell_center(box, 2, 4, 5) == (2 + 1.5 * 25, 2 + 1.5 * 25)
    box = {"x": 0, "y": 0, "width": 204, "height": 54}  # 4 cols of 50, 2 rows of 25
    assert cell_center(box, 2, 4, 7) == (2 + 3.5 * 50, 2 + 1.5 * 25)


def test_click_uses_fresh_box():
    page = FakePage([BOX, {"x": 0, "y": 0, "width": 94, "height": 94}])
    board = SiteBoard(page, 9, 9)
    board.click(0)
    board.click(0)
    assert page.clicks == [(100 + 2 + 0.5 * 20, 50 + 2 + 0.5 * 20), (2 + 5, 2 + 5)]


def test_reset_presses_c_and_checks():
    page = FakePage([BOX], eval_result=[])
    SiteBoard(page, 2, 2).reset()
    assert page.presses == ["c"]
    page = FakePage([BOX], eval_result=[3])
    with pytest.raises(RuntimeError):
        SiteBoard(page, 2, 2).reset()


def test_read_walls():
    assert SiteBoard(FakePage([BOX], eval_result=[4, 9]), 2, 2).read_walls() == {4, 9}
    assert SiteBoard(FakePage([BOX], fail_eval=True), 2, 2).read_walls() is None


def test_banner_text_is_an_argument():
    page = FakePage([BOX])
    text = "<img src=x onerror=alert(1)> 'quote'"
    SiteBoard(page, 2, 2).show_banner(text, "optimal")
    js, arg = page.evals[0]
    assert text not in js
    assert arg[0] == BANNER_ID and arg[1] == text
    assert "textContent" in js and "innerHTML" not in js
    assert "pointer-events:none" in js


def test_thinking_text_is_an_argument():
    page = FakePage([BOX])
    text = "<img src=x onerror=alert(1)> 'quote'"
    board = SiteBoard(page, 2, 2)
    board.show_thinking(text)
    board.hide_thinking()
    js, arg = page.evals[0]
    assert text not in js and arg[0] == THINKING_ID and arg[2] == text
    assert "@keyframes" in js and "innerHTML" not in js and "pointer-events:none" in js
    hide_js, hide_arg = page.evals[1]
    assert hide_arg[0] == THINKING_ID and ".remove()" in hide_js


def level(kind="daily", id="abc", map="..\n.H"):
    return SiteLevel(id=id, kind=kind, number=1, date="2026-01-01", name="n", creator="c",
                     map=map, budget=3, bonus_type=None, optimal_score=None)


@pytest.mark.parametrize("kind", ["daily", "bonus", "weekly"])
def test_level_url(kind):
    assert level_url(level(kind)) == "https://enclose.horse/play/abc"


def test_open_level_wrong_id():
    class P:
        def add_init_script(self, s): pass
        def goto(self, url, wait_until): self.url = url
        def wait_for_function(self, js, arg, timeout): raise TimeoutError()
        def evaluate(self, js): return "other"

    with pytest.raises(RuntimeError, match="other"):
        open_level(P(), level(), timeout=0.1)


class _WaitPage:
    def __init__(self, closed=False, raises=False):
        self.closed, self.raises, self.waited = closed, raises, []

    def is_closed(self):
        return self.closed

    def wait_for_timeout(self, ms):
        if self.raises:
            raise RuntimeError("Target page, context or browser has been closed")
        self.waited.append(ms)


def test_wait_pumps_playwright_and_reports_closing():
    page = _WaitPage()
    assert SiteBoard(page, 3, 3).wait(0.2) is True and page.waited == [200.0]
    assert SiteBoard(_WaitPage(closed=True), 3, 3).wait(0.2) is False
    assert SiteBoard(_WaitPage(raises=True), 3, 3).wait(0.2) is False

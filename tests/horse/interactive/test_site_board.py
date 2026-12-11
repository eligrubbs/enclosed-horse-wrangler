import pytest

from horse.interactive.site_board import (
    BANNER_ID, CARD_FADE, CARD_HOLD, THINKING_FADE, THINKING_ID, THINKING_STYLE_ID, BrowserClosed,
    SiteBoard, cell_center, level_url, open_level, pick_walls)
from horse.interactive.events import LevelState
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

    def on(self, event, handler):
        self.handlers = getattr(self, "handlers", {})
        self.handlers[event] = handler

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
    page = FakePage([BOX], eval_result=WALLS3)
    with pytest.raises(RuntimeError):
        SiteBoard(page, 2, 2).reset()


def walls(progress=None, submission=None, on_board=0):
    return {"progress": progress, "submission": submission, "onBoard": on_board}


WALLS3 = walls(progress=[3], on_board=1)


def test_read_walls():
    assert SiteBoard(FakePage([BOX], eval_result=walls([4, 9], on_board=2)), 2, 2
                     ).read_walls() == {4, 9}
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


def bonus(parent_id="par"):
    lv = level("bonus", id="bon")
    return SiteLevel(**{**lv.__dict__, "parent_id": parent_id})


def test_level_url_per_kind():
    assert level_url(level("daily")) == "https://enclose.horse/play/2026-01-01"
    assert level_url(level("weekly")) == "https://enclose.horse/weekly/2026-01-01"
    # a bonus lives on its parent daily's page (the bonus carries the daily's date)
    assert level_url(bonus()) == "https://enclose.horse/play/2026-01-01"
    # community levels have no date: only their id addresses them
    assert level_url(level("community", id="RMAkBi")) == "https://enclose.horse/play/RMAkBi"


class _Loc:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    def count(self):
        return self.page.counts.get(self.sel, 0)


class FlowPage:
    """Just enough page for open_level: records navigation, clicks and evaluations."""

    def __init__(self, loaded_id, submitted=True, loaded_after=None, counts=None):
        self.loaded_id, self.submitted = loaded_id, submitted
        self.loaded_after = loaded_after
        self.counts = counts or {}
        self.log = []

    def on(self, event, handler): self.handlers = {event: handler}

    def add_init_script(self, s): pass

    def goto(self, url, wait_until):
        self.log.append(("goto", url))
        if self.loaded_after and len(self.log) > 1:
            self.loaded_id = self.loaded_after

    def wait_for_function(self, js, arg=None, timeout=None):
        self.log.append(("wait", arg if arg is not None else "bonus-active"))
        if "__LEVEL__" in js and arg != self.loaded_id:
            raise TimeoutError()

    def evaluate(self, js, arg=None):
        if "enclose_submissions" in js:
            return self.submitted
        return self.loaded_id

    def locator(self, sel): return _Loc(self, sel)

    def click(self, sel): self.log.append(("click", sel))


def test_open_bonus_switches_with_unicorn():
    page = FlowPage("par")
    board = open_level(page, bonus(), settle=0)
    assert page.log == [("goto", "https://enclose.horse/play/2026-01-01"), ("wait", "par"),
                        ("click", "#playButtons canvas >> nth=-1"), ("wait", "bonus-active")]
    assert board.level_id == "bon"


def test_open_bonus_closes_intro():
    page = FlowPage("par", counts={"#bonusGoBtnWrap canvas": 1})
    open_level(page, bonus(), settle=0)
    assert page.log[-1] == ("click", "#bonusGoBtnWrap canvas")


def test_open_bonus_locked_falls_back_with_warning():
    page = FlowPage("par", submitted=False, loaded_after="bon")
    warnings = []
    board = open_level(page, bonus(), settle=0, warn=warnings.append)
    assert [e for e in page.log if e[0] in ("goto", "click")] == [
        ("goto", "https://enclose.horse/play/2026-01-01"), ("goto", "https://enclose.horse/play/bon")]
    assert len(warnings) == 1 and "leaderboard" in warnings[0] and "par" in warnings[0]
    assert board.level_id == "bon"


def test_open_daily_and_weekly_use_their_own_ids():
    for kind, url in (("daily", "https://enclose.horse/play/2026-01-01"),
                      ("weekly", "https://enclose.horse/weekly/2026-01-01")):
        page = FlowPage("abc")
        board = open_level(page, level(kind), settle=0)
        assert page.log == [("goto", url), ("wait", "abc")] and board.level_id == "abc"


@pytest.mark.parametrize("data,expected", [
    (walls(progress=[1, 2], submission=[5], on_board=1), {1, 2}),   # progress wins
    (walls(progress=[], submission=[5, 6], on_board=2), set()),
    (walls(submission=[5, 6], on_board=2), {5, 6}),                  # board shows submission
    (walls(submission=[5, 6], on_board=0), set()),                   # cleared with Reset
    (walls(submission=[5, 6], on_board=1), None),                    # edited after Reset
    (walls(on_board=0), set()),
    (walls(on_board=3), None),
])
def test_pick_walls(data, expected):
    assert pick_walls(data) == expected


def test_level_state_on_demand():
    raw = {"id": "a", "kind": "daily", "pageId": "a", "submitted": True,
           "progressWalls": None, "submissionWalls": 3, "onBoard": 3}
    board = SiteBoard(FakePage([BOX], eval_result=raw), 2, 2)
    assert board.level_state() == LevelState("a", "daily", "a", True, None, 3, 3)
    assert SiteBoard(FakePage([BOX], eval_result=None), 2, 2).level_state() is None


def test_read_walls_keyed_by_played_level():
    page = FakePage([BOX], eval_result=walls([1], on_board=1))
    SiteBoard(page, 2, 2, "bon").read_walls()
    assert page.evals[0][1] == "bon"
    assert "levelId || window.__LEVEL__.id" in page.evals[0][0]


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

    def on(self, event, handler):
        self.handlers = getattr(self, "handlers", {})
        self.handlers[event] = handler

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


class PressPage:
    """Fake page whose locator(...).first.bounding_box() yields the queued boxes."""

    def __init__(self, boxes, finished=True):
        self.boxes = list(boxes)
        self.finished = finished
        self.clicks = []
        self.evals = []
        self.selectors = []
        self.first = self
        self.mouse = self

    def on(self, event, handler):
        self.handlers = getattr(self, "handlers", {})
        self.handlers[event] = handler

    def locator(self, sel):
        self.selectors.append(sel)
        return self

    def bounding_box(self):
        return self.boxes.pop(0) if len(self.boxes) > 1 else self.boxes[0]

    def click(self, x, y):
        self.clicks.append((x, y))

    def evaluate(self, js, arg=None):
        self.evals.append((js, arg))
        return self.finished if arg and arg[0] is not None and isinstance(arg[0], dict) else None


B1 = {"x": 10, "y": 20, "width": 40, "height": 20}
B2 = {"x": 110, "y": 20, "width": 40, "height": 20}


def test_press_clicks_centre_of_reread_box():
    page = PressPage([B1, B2])
    assert SiteBoard(page, 2, 2).press("#b", duration=1.5) is True
    assert page.clicks == [(130.0, 30.0)]
    assert page.selectors == ["#b"]
    js, arg = page.evals[0]
    assert arg == [B1, 1500.0, "horse-target"]  # data as arguments, seconds -> ms
    assert "Escape" in js and "B1" not in js
    assert page.evals[1][1][0] == "horse-target"  # the flash


def test_press_cancelled_does_not_click():
    page = PressPage([B1], finished=False)
    assert SiteBoard(page, 2, 2).press("#b") is False
    assert page.clicks == []
    assert len(page.evals) == 1


def test_press_not_visible_raises():
    page = PressPage([None])
    with pytest.raises(RuntimeError, match="not visible"):
        SiteBoard(page, 2, 2).press("#b")
    assert page.evals == []


def test_press_label_announces_fully_before_the_box_shrinks():
    page = PressPage([B1])
    board = SiteBoard(page, 2, 2)
    board.wait = lambda s: page.evals.append(("wait", s)) or True
    board.press("#b", "Pressing Reset", kind="optimal")
    kinds = [a[0] if a[0] == "wait" else (a[1][0] if isinstance(a[1][0], str) else "box")
             for a in page.evals]
    assert page.evals[0][1][:2] == [BANNER_ID, "Pressing Reset"]
    assert kinds == [BANNER_ID, "wait", BANNER_ID, "box", "horse-target"]
    assert page.evals[2][1][1] == CARD_FADE * 1000  # the fade, then the box
    assert len(page.evals) == 5


def test_announce_shows_waits_fades_and_removes_in_order():
    page = FakePage([BOX])
    board = SiteBoard(page, 2, 2)
    board.wait = lambda s: page.evals.append(("wait", s)) or True
    board.announce("hello", "optimal", hold=1.5, fade=0.2)
    (j1, a1), w, (j2, a2) = page.evals
    assert a1 == [BANNER_ID, "hello", "#2f855a"]
    assert w == ("wait", 1.5)
    assert a2 == [BANNER_ID, 200.0, None]
    assert "animate" in j2 and "finished" in j2 and ".remove()" in j2


def test_announce_defaults_are_the_module_constants():
    assert (CARD_HOLD, CARD_FADE) == (2.5, 0.4)
    page = FakePage([BOX])
    board = SiteBoard(page, 2, 2)
    waited = []
    board.wait = lambda s: waited.append(s) or True
    board.announce("x", "progress")
    assert waited == [CARD_HOLD] and page.evals[-1][1][1] == CARD_FADE * 1000


def test_announce_on_a_closed_browser_raises_and_does_not_fade():
    page = FakePage([BOX])
    board = SiteBoard(page, 2, 2)
    board.wait = lambda s: False
    with pytest.raises(BrowserClosed):
        board.announce("x", "progress")
    assert len(page.evals) == 1


def test_fade_thinking_fades_then_removes_dialog_and_style():
    page = FakePage([BOX])
    SiteBoard(page, 2, 2).fade_thinking()
    js, arg = page.evals[0]
    assert arg == [THINKING_ID, THINKING_FADE * 1000, THINKING_STYLE_ID]
    assert "animate" in js and ".remove()" in js


def test_press_without_label_shows_no_banner():
    page = PressPage([B1])
    SiteBoard(page, 2, 2).press("#b")
    assert all(a[0] != BANNER_ID for _, a in page.evals)


class Dialog:
    def __init__(self, message):
        self.message, self.dismissed = message, False

    def dismiss(self):
        self.dismissed = True


def test_dialogs_are_recorded_and_dismissed():
    page = PressPage([B1])
    board = SiteBoard(page, 2, 2)
    d = Dialog("Error: Failed to fetch")
    page.handlers["dialog"](d)
    assert d.dismissed
    assert board.take_dialogs() == ["Error: Failed to fetch"]
    assert board.take_dialogs() == []


def test_is_submitted_and_visible_and_hide_banner():
    page = PressPage([B1])
    page.evaluate = lambda js, arg=None: page.evals.append((js, arg)) or True
    board = SiteBoard(page, 2, 2, "lvl")
    assert board.is_submitted() is True and page.evals[-1][1] == "lvl"
    assert board.visible("#o") is True and page.evals[-1][1] == "#o"
    board.hide_banner()
    assert page.evals[-1][1] == BANNER_ID


def test_board_dismisses_showing_overlays_after_a_reload():
    class Page(FlowPage):
        def click(self, sel, timeout=None):
            if sel == "#weeklyIntroOverlay canvas":
                raise TimeoutError()  # went away meanwhile: skipped, not raised
            self.log.append(("click", sel, timeout))

    page = Page("x", counts={"#welcomeOverlay canvas": 1, "#weeklyIntroOverlay canvas": 1,
                             "#bonusGoBtnWrap canvas": 1})
    board = SiteBoard(page, 2, 2)
    assert board.dismiss_overlays() == ["#welcomeOverlay canvas", "#bonusGoBtnWrap canvas"]
    assert SiteBoard(Page("x"), 2, 2).dismiss_overlays() == []

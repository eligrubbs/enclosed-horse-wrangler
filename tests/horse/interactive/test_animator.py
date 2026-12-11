"""Tests for horse.interactive.animator with a fake board and a fake clock."""
from horse.interactive.animator import Animator, plan_clicks
from horse.interactive.buffer import Frame, FrameBuffer


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeBoard:
    """Toggles walls like the site. `ignore` clicks are silently lost; `blind` hides the walls."""

    def __init__(self, time: FakeTime, blind=False, ignore=()):
        self.time = time
        self.walls: set[int] = set()
        self.calls: list[tuple] = []
        self.banners: list[tuple[str, str]] = []
        self.blind = blind
        self.ignore = set(ignore)

    def click(self, i):
        self.calls.append(("click", i, self.time.now))
        if i not in self.ignore:
            self.walls ^= {i}

    def reset(self):
        self.calls.append(("reset",))
        self.walls = set()

    def read_walls(self):
        return None if self.blind else set(self.walls)

    def show_banner(self, text, kind):
        self.banners.append((text, kind))


def frame(walls, score, bound=None, elapsed=0.0):
    return Frame(frozenset(walls), score, float(score), float(bound or score), elapsed, budget=3)


def make(board_kw=None, **kw):
    t = FakeTime()
    board = FakeBoard(t, **(board_kw or {}))
    buf = FrameBuffer()
    anim = Animator(board, buf, budget=3, clock=t.clock, sleep=t.sleep, **kw)
    return anim, board, buf, t


def clicks(board):
    return [c[1] for c in board.calls if c[0] == "click"]


def test_plan_clicks_removes_before_adding():
    assert plan_clicks({5, 1, 9}, {9, 7, 2}) == [1, 5, 2, 7]
    assert plan_clicks({1}, {1}) == []


def test_resets_first_and_draws_final():
    anim, board, buf, _ = make()
    buf.finish(frame({4, 2}, 7), optimal=True)
    assert anim.run() == frozenset({2, 4})
    assert board.calls[0] == ("reset",)
    assert board.walls == {2, 4}
    assert board.banners[-1] == ("Optimal: score 7, 2/3 walls. Press Submit.", "optimal")


def test_unproven_banner():
    anim, board, buf, _ = make()
    buf.finish(frame({1}, 5), optimal=False)
    anim.run()
    assert board.banners[-1] == ("Best found, not proven optimal: score 5, 1/3 walls.", "unproven")


def test_none_final_shows_error_message():
    anim, board, buf, _ = make()
    buf.finish(None, optimal=False, message="solver crashed")
    anim.run()
    assert board.banners == [("solver crashed", "error")]
    buf2 = FrameBuffer()
    buf2.finish(None, optimal=False)
    anim2, board2, _, _ = make()
    anim2.buffer = buf2
    anim2.run()
    assert board2.banners[-1] == ("No solution found.", "error")


def test_one_frame_per_interval_and_click_gap():
    anim, board, buf, t = make(interval=1.0, click_gap=0.2)
    buf.put(frame({1, 2}, 3))
    buf.put(frame({1, 3}, 4))
    buf.finish(frame({1, 3}, 4), optimal=True)
    anim.run()
    first = [c for c in board.calls if c[0] == "click"]
    assert [c[1] for c in first] == [1, 2, 2, 3]  # draw {1,2}; then remove 2, add 3
    assert [round(c[2], 2) for c in first] == [0.0, 0.2, 1.0, 1.2]  # next frame one interval later
    assert [b[1] for b in board.banners] == ["progress", "progress", "optimal"]


def test_banners_false_shows_nothing_but_still_draws():
    anim, board, buf, _ = make(banners=False)
    buf.put(frame({1}, 5))
    buf.finish(frame({1, 2}, 7), True)
    anim.run()
    assert board.banners == [] and board.walls == {1, 2}


def test_progress_banner_text():
    anim, board, buf, _ = make()
    buf.put(frame({1}, 10, bound=12, elapsed=2.54))
    buf.finish(None, optimal=False)
    anim.run()
    # budget 3: bound_score = floor((12 + 3) / 4) = 3, but never below the score 10
    assert board.banners[0] == ("Score 10 (bound 10), 1/3 walls, 2.5s", "progress")


def test_skips_identical_frames():
    anim, board, buf, _ = make()
    buf.put(frame({1}, 3))
    buf.put(frame({1}, 3, elapsed=1.0))
    buf.finish(frame({1}, 3), optimal=True)
    anim.run()
    assert clicks(board) == [1]
    assert len(board.banners) == 3  # banner still refreshes


def test_desync_resets_and_redraws_once():
    anim, board, buf, _ = make(board_kw={"ignore": {2}})
    buf.finish(frame({1, 2}, 3), optimal=True)
    anim.run()
    resets = [c for c in board.calls if c[0] == "reset"]
    assert len(resets) == 2  # at start, then the redraw
    assert clicks(board) == [1, 2, 1, 2]  # bounded: no third attempt
    assert anim.current == {1}  # trusts the board afterwards


def test_blind_board_never_redraws():
    anim, board, buf, _ = make(board_kw={"blind": True, "ignore": {2}})
    buf.finish(frame({1, 2}, 3), optimal=True)
    anim.run()
    assert clicks(board) == [1, 2]


def test_stop_flag_exits_without_final():
    anim, board, buf, t = make()
    buf.put(frame({1}, 1))
    buf.put(frame({2}, 2))
    real_banner = board.show_banner

    def banner(text, kind):
        real_banner(text, kind)
        anim.stop.set()

    board.show_banner = banner
    assert anim.run() == frozenset({1})
    assert len(board.banners) == 1


def test_waits_for_producer():
    anim, board, buf, t = make()
    real_sleep = anim.sleep
    calls = []

    def sleep(s):
        calls.append(s)
        real_sleep(s)
        if len(calls) == 3:
            buf.finish(frame({1}, 1), optimal=True)

    anim.sleep = sleep
    anim.run()
    assert board.walls == {1}

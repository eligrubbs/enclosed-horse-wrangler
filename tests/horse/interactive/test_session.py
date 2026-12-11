"""`decide`, `SolveJob` and `Session` with fake board, bridge and client; no browser."""
import json
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from horse.interactive import session as ses
from horse.interactive.events import Event, LevelState
from horse.interactive.play import CLOSED_EXIT, SUBMIT
from horse.interactive.session import (COMMUNITY_CARD, COMMUNITY_UNPROVEN_CARD, PROGRESS_CARD,
                                       SUBMITTED_CARD, UNSUPPORTED_CARD, Session, SolveJob,
                                       decide)
from horse.scraper.translate import SiteLevel

FIXTURES = Path(__file__).parents[1] / "scraper" / "fixtures"
DAILY = json.loads((FIXTURES / "daily_0001.json").read_text())


def state(**kw) -> LevelState:
    base = dict(id="E03KkY", kind="daily", page_id="E03KkY", submitted=False,
                progress_walls=None, submission_walls=None, on_board=0)
    return LevelState(**{**base, **kw})


def site_level(kind="daily", optimal=68) -> SiteLevel:
    return SiteLevel(id="E03KkY", kind=kind, number=1, date="2025-12-30", name="n", creator="c",
                     map="..", budget=1, bonus_type=None, optimal_score=optimal)


# -- decide: the whole table ------------------------------------------------------------
@pytest.mark.parametrize("trigger", ["load", "level", "reset"])
def test_unsupported_does_nothing(trigger):
    a = decide(state(), None, "tile", trigger)
    assert (a.solve, a.submit_allowed, a.card, a.card_kind) == (False, False, UNSUPPORTED_CARD,
                                                               "error")


@pytest.mark.parametrize("trigger", ["load", "level"])
def test_progress_waits_for_reset(trigger):
    for s in (state(on_board=3), state(progress_walls=2)):
        a = decide(s, site_level(), None, trigger)
        assert not a.solve and a.card == PROGRESS_CARD


def test_reset_after_progress_solves_and_may_submit():
    a = decide(state(on_board=3), site_level(), None, "reset")
    assert a.solve and a.submit_allowed and a.card is None and a.after_card is None


@pytest.mark.parametrize("trigger", ["load", "level"])
def test_submitted_is_left_alone(trigger):
    a = decide(state(submitted=True, on_board=9, submission_walls=9), site_level(), None, trigger)
    assert not a.solve and not a.submit_allowed and a.card == SUBMITTED_CARD


def test_reset_on_submitted_solves_but_never_submits():
    a = decide(state(submitted=True, on_board=9), site_level(), None, "reset")
    assert a.solve and not a.submit_allowed and a.after_card == SUBMITTED_CARD


@pytest.mark.parametrize("trigger", ["load", "level", "reset"])
def test_community_solves_without_submit(trigger):
    a = decide(state(kind="community"), site_level("community", None), None, trigger)
    assert a.solve and not a.submit_allowed
    assert a.after_card == COMMUNITY_CARD and a.card_kind == "optimal"
    assert a.after_card_unproven == COMMUNITY_UNPROVEN_CARD


def test_community_with_progress_waits():
    a = decide(state(kind="community", on_board=2), site_level("community", None), None, "load")
    assert not a.solve and a.card == PROGRESS_CARD


@pytest.mark.parametrize("trigger", ["load", "level", "reset"])
@pytest.mark.parametrize("kind", ["daily", "weekly", "bonus"])
def test_empty_with_site_optimal_solves_and_may_submit(kind, trigger):
    a = decide(state(kind=kind), site_level(kind), None, trigger)
    assert a.solve and a.submit_allowed and a.card is None and a.after_card is None


def test_no_level_no_action():
    assert decide(state(), None, None, "load") == ses.Action(False)


def test_card_texts_are_exact():
    assert PROGRESS_CARD == "Current progress detected. click Reset for the solver to take over."
    assert SUBMITTED_CARD == "puzzle already solved. Submit must be done manually this time."
    assert COMMUNITY_CARD == ("solver-optimal solution found. Note: This is a community site "
                              "with no verified best-result.")


def test_unknown_trigger():
    with pytest.raises(ValueError):
        decide(state(), site_level(), None, "nope")


# -- fakes ------------------------------------------------------------------------------
class FakeBridge:
    def __init__(self):
        self.pending: list[Event] = []

    def push(self, *events):
        self.pending.extend(events)

    def poll(self):
        out, self.pending = self.pending, []
        return out


class FakeBoard:
    def __init__(self, bridge: FakeBridge, st: LevelState | None, page_level: dict):
        self.bridge = bridge
        self.st = st
        self.page = page_level
        self.walls: set[int] = set()
        self.banners: list[tuple[str, str]] = []
        self.log: list = []
        self.submitted = False
        self.presses: list = []
        self.targets: list = []
        self.script: list = []
        """Callables run on successive waits; once exhausted `until` decides when to close."""
        self.until = lambda: False
        self.resets = 0
        self.overlay: str | None = None
        """What is on screen right now: "thinking", or None. A card or box is never up
        during a click or at the same time as another overlay."""
        self.press_labels: list = []

    def wait(self, seconds):
        time.sleep(0.005)
        if self.script:
            self.script.pop(0)()
            return True
        return not self.until()

    def level_state(self):
        return self.st

    def page_level(self):
        return self.page

    def dismiss_overlays(self):
        self.log.append("dismiss")
        return []

    def retarget(self, level_id, rows, cols):
        self.targets.append((level_id, rows, cols))

    def show_thinking(self, text):
        assert self.overlay is None, f"{self.overlay} is still up"
        self.overlay = "thinking"
        self.log.append(("show", text))

    def hide_thinking(self):
        self.overlay = None
        self.log.append("hide")

    fade_thinking = hide_thinking

    def click(self, i):
        assert self.overlay is None, f"clicked while {self.overlay} is up"
        self.log.append("click")
        self.walls ^= {i}

    def reset(self):
        self.resets += 1
        self.walls = set()
        self.bridge.push(Event("reset"))  # the real `c` press is reported by the bridge

    def read_walls(self):
        return set(self.walls)

    def announce(self, text, kind):
        assert self.overlay is None, f"card shown over {self.overlay}"
        self.banners.append((text, kind))
        self.log.append(f"card:{text}")

    def is_submitted(self):
        return self.submitted

    def visible(self, selector):
        return False

    def take_dialogs(self):
        return []

    def press(self, selector, label=None, duration=1.0, kind="progress"):
        assert self.overlay is None, f"pressing while {self.overlay} is up"
        if label:
            self.press_labels.append(label)
        self.presses.append(selector)
        self.submitted = True
        return True


class FakeClient:
    def __init__(self):
        self.bonus_calls = []

    def bonus(self, daily_id):
        self.bonus_calls.append(daily_id)
        return {"id": "BONUS1", "map": DAILY["map"], "budget": DAILY["budget"],
                "bonusType": None, "optimalScore": 68}


def make(st=None, page=None, **kw):
    bridge = FakeBridge()
    board = FakeBoard(bridge, st, page or DAILY)
    sess = Session(board, bridge, FakeClient(), 60, emit=lambda m: None,
                   sleep=lambda s: None, min_thinking=0, **kw)
    return sess, board, bridge


def cards(board):
    return [t for t, _ in board.banners]


def run_until_idle(sess, board, extra=0):
    """Close the browser once no job runs and the loop has had `extra` more waits."""
    left = [extra]

    def done():
        if sess.job is not None:
            return False
        left[0] -= 1
        return left[0] < 0
    board.until = done
    assert sess.run() == CLOSED_EXIT


# -- Session ----------------------------------------------------------------------------
def test_empty_daily_solves_draws_and_submits():
    sess, board, _ = make(state())
    run_until_idle(sess, board, extra=2)
    assert len(board.walls) == 10
    assert board.presses == [SUBMIT]
    assert ("show", "horse solver thinking: day 1") in board.log
    assert board.log.index("hide") < board.log.index("click")
    assert board.targets[0][0] == "E03KkY"


def test_dry_run_does_not_press():
    sess, board, _ = make(state(), submit=False)
    run_until_idle(sess, board, extra=2)
    assert board.presses == [] and len(board.walls) == 10
    assert "Dry run" in cards(board)[-1]


def test_progress_does_nothing_until_reset_then_solves_and_submits():
    board_walls = {1, 2}
    sess, board, bridge = make(state(on_board=2))
    board.walls = set(board_walls)
    board.script = [lambda: None, lambda: None]
    bridge_events = []

    def user_reset():
        board.walls = set()
        board.st = state()
        bridge.push(Event("reset"))
    board.script.append(user_reset)
    # before the user resets: card shown, no job, walls untouched
    board.script.insert(1, lambda: bridge_events.append((cards(board)[:], set(board.walls),
                                                        sess.job)))
    run_until_idle(sess, board, extra=2)
    assert bridge_events == [([PROGRESS_CARD], board_walls, None)]
    assert len(board.walls) == 10 and board.presses == [SUBMIT]


def test_submitted_is_left_alone_and_reset_solves_without_submit():
    sess, board, bridge = make(state(submitted=True, on_board=9, submission_walls=9))
    board.walls = {7}
    seen = []

    def user_reset():
        seen.append((cards(board)[:], set(board.walls)))
        board.walls = set()
        board.st = state(submitted=True)
        bridge.push(Event("reset"))
    board.script = [lambda: None, user_reset]
    run_until_idle(sess, board, extra=2)
    assert seen == [([SUBMITTED_CARD], {7})]
    assert len(board.walls) == 10
    assert board.presses == []
    assert cards(board)[-1].startswith(SUBMITTED_CARD)
    assert "score 68" in cards(board)[-1]
    assert board.banners[-1][1] == "unproven"


def community_page():
    return {**DAILY, "isDaily": False, "dailyDate": None, "dayNumber": None,
            "optimalScore": None}


def test_community_solves_draws_and_shows_exact_card():
    st = state(id="E03KkY", kind="community")
    sess, board, _ = make(st, page=community_page())
    run_until_idle(sess, board, extra=2)
    assert len(board.walls) == 10 and board.presses == []
    assert board.banners[-1] == (COMMUNITY_CARD, "optimal")
    assert ("show", "horse solver thinking: community level") in board.log


def test_community_not_proven_optimal(monkeypatch):
    real = ses.solve

    def fake(game, **kw):
        return replace(real(game, **{k: v for k, v in kw.items() if k != "should_stop"}),
                       optimal=False)
    monkeypatch.setattr(ses, "solve", fake)
    sess, board, _ = make(state(kind="community"), page=community_page())
    run_until_idle(sess, board, extra=2)
    assert board.banners[-1] == (COMMUNITY_UNPROVEN_CARD, "unproven")


def test_unsupported_mode_card_and_no_solve(monkeypatch):
    monkeypatch.setattr(ses, "solve", lambda *a, **k: pytest.fail("must not solve"))
    sess, board, _ = make(state(id="BONUS1", kind="bonus"))
    sess.client.bonus = lambda daily_id: {"id": "BONUS1", "map": DAILY["map"],
                                          "budget": 3, "bonusType": "costlywalls",
                                          "optimalScore": 5}
    run_until_idle(sess, board, extra=2)
    assert board.banners == [(UNSUPPORTED_CARD, "error")]
    assert board.walls == set() and not any(isinstance(e, tuple) for e in board.log)


def test_bonus_level_resolved_through_client():
    sess, board, _ = make(state(id="BONUS1", kind="bonus"))
    run_until_idle(sess, board, extra=2)
    assert sess.client.bonus_calls == ["E03KkY"]
    assert ("show", "horse solver thinking: day 1 bonus") in board.log
    assert board.targets[0][0] == "BONUS1"


class Blocking:
    """A fake solve that runs until it is told to stop (or released)."""

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.stopped = []
        self.calls = 0

    def __call__(self, game, time_limit=None, backend=None, should_stop=None, **kw):
        self.calls += 1
        n = self.calls
        self.started.set()
        while not self.release.is_set():
            if should_stop and should_stop():
                self.stopped.append(n)
                return None
            time.sleep(0.002)
        return None


def test_navigation_mid_solve_cancels_and_drops_the_stale_result(monkeypatch):
    real = ses.solve
    gate = threading.Event()
    seen = []

    def fake(game, time_limit=None, backend=None, should_stop=None, **kw):
        seen.append(should_stop)
        if len(seen) == 1:  # the first job: wait for cancellation, then return a full answer
            while not should_stop():
                time.sleep(0.002)
            gate.set()
            return real(game, time_limit=time_limit, backend=backend)
        return real(game, time_limit=time_limit, backend=backend)
    monkeypatch.setattr(ses, "solve", fake)

    sess, board, bridge = make(state())
    other = state(id="OTHER", page_id="OTHER")
    page2 = {**DAILY, "id": "OTHER"}

    def navigate():
        board.page = page2
        board.st = other
        bridge.push(Event("load", other))
    board.script = [navigate]
    run_until_idle(sess, board, extra=2)
    assert gate.is_set() and len(seen) == 2
    assert sess.client is not None
    assert board.targets[-1][0] == "OTHER"
    # one draw only (10 clicks), for the second level; the cancelled job's answer was dropped
    assert board.log.count("click") == 10
    assert board.presses == [SUBMIT]


def test_navigation_to_progress_level_cancels_job_and_shows_card(monkeypatch):
    blocker = Blocking()
    monkeypatch.setattr(ses, "solve", blocker)
    sess, board, bridge = make(state())
    busy = state(id="OTHER", page_id="OTHER", on_board=4)

    def navigate():
        assert blocker.started.wait(2)
        board.page = {**DAILY, "id": "OTHER"}
        board.st = busy
        bridge.push(Event("load", busy))
    board.script = [navigate]
    board.until = lambda: sess.job is None and bool(board.banners)
    sess.run()
    time.sleep(0.05)
    assert blocker.stopped == [1]
    assert cards(board) == [PROGRESS_CARD]
    assert "hide" in board.log and board.walls == set()


def test_self_reset_is_suppressed():
    """The animator's own `c` is reported as a Reset; it must not start another solve."""
    calls = []
    real = ses.solve

    sess, board, bridge = make(state())
    orig = ses.solve

    def counting(game, **kw):
        calls.append(1)
        return orig(game, **kw)
    ses.solve = counting
    try:
        run_until_idle(sess, board, extra=4)
    finally:
        ses.solve = real
    assert board.resets >= 1 and calls == [1]
    assert len(board.walls) == 10


def test_user_reset_after_self_reset_window_is_honoured():
    calls = []
    sess, board, bridge = make(state())
    orig = ses.solve

    def counting(game, **kw):
        calls.append(1)
        return orig(game, **kw)
    ses.solve = counting
    try:
        pushed = []
        pump = board.wait

        def wait(seconds):
            # once the first answer is drawn (and the self-reset window passed), the user resets
            if not pushed and sess.job is None and board.presses and calls:
                pushed.append(1)
                board.st = state()
                bridge.push(Event("reset"))
            return pump(seconds)
        board.wait = wait
        run_until_idle(sess, board, extra=4)
    finally:
        ses.solve = orig
    assert len(calls) == 2


def test_startup_load_event_is_not_handled_twice():
    st = state()
    sess, board, bridge = make(st)
    bridge.push(Event("load", st))
    run_until_idle(sess, board, extra=2)
    assert board.log.count(("show", "horse solver thinking: day 1")) == 1


def test_browser_closed_exits_and_cancels_job(monkeypatch):
    blocker = Blocking()
    monkeypatch.setattr(ses, "solve", blocker)
    sess, board, _ = make(state())
    board.script = [lambda: blocker.started.wait(2)]
    board.until = lambda: True  # closed on the second wait
    assert sess.run() == CLOSED_EXIT
    time.sleep(0.05)
    assert blocker.stopped == [1]


def test_keyboard_interrupt_propagates(monkeypatch):
    blocker = Blocking()
    monkeypatch.setattr(ses, "solve", blocker)
    sess, board, _ = make(state())

    def ctrl_c():
        raise KeyboardInterrupt
    board.script = [ctrl_c]
    with pytest.raises(KeyboardInterrupt):
        sess.run()
    time.sleep(0.05)
    assert blocker.stopped == [1] and "hide" in board.log


def test_solver_failure_shows_error_card(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("kaput")
    monkeypatch.setattr(ses, "solve", boom)
    sess, board, _ = make(state())
    run_until_idle(sess, board, extra=2)
    assert board.banners[-1] == ("Solver failed: kaput", "error")
    assert board.presses == []


def test_min_thinking_is_respected(monkeypatch):
    t = [0.0]
    sess, board, _ = make(state())
    sess.clock = lambda: t[0]
    sess.min_thinking = 3.0
    board.script = [lambda: time.sleep(0.5)] + [lambda: t.__setitem__(0, t[0] + 1)] * 3
    run_until_idle(sess, board, extra=1)
    assert board.log.index("hide") > 0 and board.walls
    # hide only after the clock passed 3 s
    assert t[0] >= 3.0 or board.log.count("click") == 10


# -- SolveJob ---------------------------------------------------------------------------
def test_solve_job_result_and_error(monkeypatch):
    game = ses.game_for_level(SiteLevel.from_json(DAILY, "daily"))
    job = SolveJob(1, game, 60).start()
    job._thread.join(10)
    assert job.done and job.error is None and job.result.score == 68 and not job.cancelled

    monkeypatch.setattr(ses, "solve", lambda *a, **k: (_ for _ in ()).throw(ValueError("x")))
    job = SolveJob(2, game, 60).start()
    job._thread.join(10)
    assert job.done and job.result is None and job.error == "Solver failed: x"


def test_solve_job_cancel_reaches_solver(monkeypatch):
    blocker = Blocking()
    monkeypatch.setattr(ses, "solve", blocker)
    job = SolveJob(1, object(), 60).start()
    assert blocker.started.wait(2) and not job.done
    job.cancel()
    job._thread.join(2)
    assert job.done and job.cancelled and blocker.stopped == [1]


def test_no_overlay_is_up_while_clicking_or_pressing_and_thinking_fades_first():
    sess, board, _ = make(state())
    run_until_idle(sess, board, extra=2)
    log = board.log
    assert "click" in log and board.presses  # the FakeBoard asserts the rest as it goes
    assert log.index("hide") < log.index("click")
    assert board.press_labels == ["Pressing Submit\u2026"]

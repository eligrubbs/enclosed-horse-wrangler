"""An interactive session that follows the user around the site (see EPIC.md, Steps 12-15).

`decide` is the pure table of what to do for a level; `SolveJob` is a cancellable solve on a
daemon thread; `Session` is the loop that ties them to a board and an event bridge.
"""
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from horse.interactive import play as play_mod
from horse.interactive.animator import Animator
from horse.interactive.buffer import FrameBuffer
from horse.interactive.events import Event, LevelState
from horse.interactive.play import (CLOSED_EXIT, MIN_THINKING, SOLVE_POLL, SUBMIT_TIMEOUT,
                                    BrowserClosed, ThinkingBoard, final_frame, thinking_text)
from horse.interactive.resolve import resolve_level
from horse.scraper.translate import SiteLevel, UnsupportedLevel, to_game_text
from horse.solver.game import Game, GameFileError
from horse.solver.solution import Solution
from horse.solver.solver import solve

PROGRESS_CARD = "Current progress detected. click Reset for the solver to take over."
SUBMITTED_CARD = "puzzle already solved. Submit must be done manually this time."
COMMUNITY_CARD = ("solver-optimal solution found. "
                  "Note: This is a community site with no verified best-result.")
COMMUNITY_UNPROVEN_CARD = ("solver solution found, not proven optimal. "
                           "Note: This is a community site with no verified best-result.")
UNSUPPORTED_CARD = "This puzzle's mode isn't supported by the solver."

SELF_RESET_SETTLE = 0.15
"""Seconds pumped after drawing so the Reset events our own `c` presses caused arrive."""


@dataclass(frozen=True)
class Action:
    solve: bool
    """Start a solve (thinking card, solve, draw)."""
    submit_allowed: bool = False
    """After drawing, the Step 11 auto-submit rules may press Submit."""
    card: str | None = None
    """Shown now when not solving."""
    card_kind: str = "unproven"
    """Banner kind: progress, optimal, unproven or error."""
    after_card: str | None = None
    """Shown after drawing instead of the auto-submit flow (when `submit_allowed` is False)."""
    after_card_unproven: str | None = None
    """Used instead of `after_card` when our solution is not proven optimal."""


def decide(state: LevelState, level: SiteLevel | None, unsupported: str | None,
           trigger: str) -> Action:
    """What to do for the level on the board. trigger is "load", "level" or "reset"."""
    if trigger not in ("load", "level", "reset"):
        raise ValueError(f"unknown trigger {trigger!r}")
    if unsupported is not None:
        return Action(False, card=UNSUPPORTED_CARD, card_kind="error")
    if level is None:
        return Action(False)
    reset = trigger == "reset"
    if state.submitted:
        if not reset:
            return Action(False, card=SUBMITTED_CARD)
        return Action(True, after_card=SUBMITTED_CARD)
    if not reset and (state.on_board > 0 or (state.progress_walls or 0) > 0):
        return Action(False, card=PROGRESS_CARD)
    if state.kind == "community":
        return Action(True, after_card=COMMUNITY_CARD, card_kind="optimal",
                      after_card_unproven=COMMUNITY_UNPROVEN_CARD)
    return Action(True, submit_allowed=True)


def describe_level(level: SiteLevel) -> str:
    """One line for the terminal: which level is on the board now."""
    number = f" #{level.number}" if level.kind != "community" and level.number else ""
    return (f"Level opened: {level.kind}{number} {level.date or ''} {level.name!r} "
            f"(id {level.id}), budget {level.budget}, site optimal {level.optimal_score}"
            ).replace("  ", " ")


def game_for_level(level: SiteLevel) -> Game:
    """The solver's game for a level. Raises UnsupportedLevel, ValueError or GameFileError."""
    text = to_game_text(level)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "level.horse"
        path.write_text(text)
        return Game(path)


class SolveJob:
    """One solve on a daemon thread, with a sequence number and a stop flag."""

    def __init__(self, seq: int, game: Game, time_limit: float):
        self.seq = seq
        self.game = game
        self.time_limit = time_limit
        self.result: Solution | None = None
        self.error: str | None = None
        self.stop = threading.Event()
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> "SolveJob":
        self._thread.start()
        return self

    @property
    def done(self) -> bool:
        return self._done.is_set()

    def cancel(self) -> None:
        """Ask HiGHS to stop; whatever it then returns is not to be used."""
        self.stop.set()

    @property
    def cancelled(self) -> bool:
        return self.stop.is_set()

    def _run(self) -> None:
        try:
            self.result = solve(self.game, time_limit=self.time_limit, backend="highs",
                                should_stop=self.stop.is_set)
        except Exception as exc:  # the loop must always be released
            self.error = f"Solver failed: {exc}"
        finally:
            self._done.set()


class Session:
    """Follows the user: decides per level, solves, draws, and drops stale answers.

    `board` is a SiteBoard (or fake), `bridge` an EventBridge (`poll()`), `client` has `bonus()`.
    """

    def __init__(self, board: ThinkingBoard, bridge: Any, client: Any, time_limit: float,
                 emit: Callable[[str], None] = print,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep,
                 min_thinking: float = MIN_THINKING, submit: bool = True,
                 submit_timeout: float = SUBMIT_TIMEOUT):
        self.board, self.bridge, self.client = board, bridge, client
        self.time_limit, self.emit, self.clock, self.sleep = time_limit, emit, clock, sleep
        self.min_thinking, self.submit, self.submit_timeout = min_thinking, submit, submit_timeout
        self.state: LevelState | None = None
        self.level: SiteLevel | None = None
        self.game: Game | None = None
        self.unsupported: str | None = None
        self.action: Action | None = None
        self.job: SolveJob | None = None
        self._seq = 0
        self._shown_at = 0.0
        self._startup_state: LevelState | None = None

    # -- main loop ---------------------------------------------------------------------
    def run(self) -> int:
        """Run until the browser is closed (returns CLOSED_EXIT). Ctrl-C propagates."""
        try:
            try:
                state = self.board.level_state()
                if state is not None:
                    self._startup_state = state
                    self._on_navigation(state, "load")
                while True:
                    if not self.board.wait(SOLVE_POLL):
                        raise BrowserClosed
                    for event in self.bridge.poll():
                        self._on_event(event)
                    self._tick()
            except KeyboardInterrupt:
                self._cancel()
                raise
            except Exception as exc:
                # Any Playwright error once the window is gone means the user closed it.
                if isinstance(exc, BrowserClosed) or not self.board.wait(0):
                    self._cancel()
                    self.emit("Browser closed; stopping.")
                    return CLOSED_EXIT
                raise
        finally:
            if self.job is not None:
                self.job.cancel()

    # -- events ------------------------------------------------------------------------
    def _on_event(self, event: Event) -> None:
        if event.type == "reset":
            self._on_reset()
        elif event.state is not None:
            if event.type == "load" and event.state == self._startup_state:
                self._startup_state = None  # the load we already acted on at start
                return
            self._startup_state = None
            self._on_navigation(event.state, event.type)

    def _cancel(self) -> None:
        """Drop the running job (its answer will never be drawn) and its thinking card."""
        if self.job is not None:
            self.job.cancel()
            self.job = None
            play_mod._hide_quietly(self.board)

    def _on_navigation(self, state: LevelState, trigger: str) -> None:
        self._cancel()
        self.board.dismiss_overlays()  # a reload can bring the help or bonus intro back
        self.state = state
        self.level = self.game = self.unsupported = None
        try:
            self.level = resolve_level(self.client, state, self.board.page_level())
            self.game = game_for_level(self.level)
        except UnsupportedLevel as exc:
            self.unsupported = exc.reason
        except (ValueError, GameFileError) as exc:
            self.unsupported = str(exc)
        if self.level is not None:
            rows = self.level.map.split("\n")
            self.board.retarget(self.level.id, len(rows), len(rows[0]))
            self.emit(describe_level(self.level))
        else:
            self.emit(f"Level opened: {state.kind} {state.id or state.page_id}")
        self._act(decide(state, self.level, self.unsupported, trigger))

    def _on_reset(self) -> None:
        if self.state is None or self.job is not None:
            return  # nothing to take over, or already solving (the draw clears the board)
        fresh = self.board.level_state()
        if fresh is not None and fresh.key != self.state.key:
            self._on_navigation(fresh, "level")  # the page moved on without telling us yet
            return
        self.state = fresh or self.state
        self._act(decide(self.state, self.level, self.unsupported, "reset"))

    # -- acting ------------------------------------------------------------------------
    def _act(self, action: Action) -> None:
        self.action = action
        if action.solve and self.level is not None and self.game is not None:
            self.emit(f"Solving (time limit {self.time_limit:g}s)...")
            self._seq += 1
            self.job = SolveJob(self._seq, self.game, self.time_limit).start()
            self.board.show_thinking(thinking_text(self.level))
            self._shown_at = self.clock()
        elif action.card:
            self.emit(action.card)
            self.board.announce(action.card, action.card_kind)

    def _tick(self) -> None:
        job = self.job
        if job is None or not job.done:
            return
        if self.clock() - self._shown_at < self.min_thinking:
            return  # a fast solve still gets its thinking card
        self.job = None
        if job.cancelled:
            return
        assert self.level is not None and self.game is not None and self.action is not None
        self.board.fade_thinking()
        if job.error or job.result is None:
            msg = job.error or "No enclosure found."
            self.emit(msg)
            self.board.announce(msg, "error")
            return
        self._draw_and_finish(job.result)

    def _draw_and_finish(self, solution: Solution) -> None:
        level, game, action = self.level, self.game, self.action
        cols = len(level.map.split("\n")[0])
        buffer = FrameBuffer()
        buffer.finish(final_frame(solution, game, cols, 0.0), solution.optimal)
        # The animator clears the board with `c`, which the bridge reports as a Reset.
        Animator(self.board, buffer, game.budget, interval=0, sleep=self.sleep,
                 banners=False).run()
        later = self._drain_after_self_reset()
        if action.submit_allowed:
            play_mod._after_solve(self.board, level, game, solution, cols, self.submit,
                                  self.emit, self.submit_timeout)
        else:
            self._final_card(action, game, solution)
        for event in later:
            self._on_event(event)

    def _drain_after_self_reset(self) -> list[Event]:
        """Events since drawing began, minus the Resets our own clearing caused."""
        if not self.board.wait(SELF_RESET_SETTLE):
            raise BrowserClosed
        return [e for e in self.bridge.poll() if e.type != "reset"]

    def _final_card(self, action: Action, game: Game, solution: Solution) -> None:
        from horse.scraper.commands import describe
        describe(game, solution, self.emit)
        text = action.after_card
        if not solution.optimal and action.after_card_unproven:
            text = action.after_card_unproven
        kind = action.card_kind if solution.optimal or not action.after_card_unproven else "unproven"
        if text == SUBMITTED_CARD:
            text += f" (solver: score {solution.score}, {len(solution.walls)}/{game.budget} walls)"
        self.emit(text)
        self.board.announce(text, kind)

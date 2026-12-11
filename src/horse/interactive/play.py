"""`horse play --interactive`: a thinking dialog on the site while a worker solves, then the answer."""
import math
import time
from collections.abc import Callable
from typing import Any, Protocol

from horse.interactive.animator import Board
from horse.interactive.buffer import Frame
from horse.interactive.events import EventBridge
from horse.interactive.site_board import BrowserClosed, open_level
from horse.scraper.translate import SiteLevel, cell_to_site_index
from horse.solver.game import Game
from horse.solver.solution import Solution

MIN_THINKING = 3.0
"""Seconds the thinking dialog stays up at least, even when the solver is quicker."""

SOLVE_POLL = 0.2
"""Seconds between checks of the solver thread (and of the browser) while thinking."""

CLOSED_EXIT = 130
"""What `Session.run` returns when the browser is closed. `play_interactive` maps it to 0:
closing the window is how an interactive session normally ends (Ctrl-C is 130)."""


SUBMIT = "#playButtons canvas >> nth=1"
UNUSED_CONFIRM = "#unusedWallsTipOverlay #submitBtnContainer canvas"
UNUSED_OVERLAY = "#unusedWallsTipOverlay"
BETTER_OVERLAY = "#betterScoreOverlay"
BETTER_CANCEL = "#betterScoreCancelContainer canvas"

SUBMIT_TIMEOUT = 15.0
"""Seconds to wait for the site to accept a pressed Submit."""

SUBMIT_POLL = 0.25


def final_frame(solution: Solution, game: Game, cols: int, elapsed: float) -> Frame:
    """The solver's answer as a frame. Bound equals the objective when proven optimal."""
    n = len(solution.walls)
    objective = float((game.budget + 1) * solution.score - n)
    return Frame(
        walls=frozenset(cell_to_site_index(cell, cols) for cell in solution.walls),
        score=solution.score,
        objective=objective,
        bound=objective if solution.optimal else math.inf,
        elapsed=elapsed,
        budget=game.budget,
    )


class ThinkingBoard(Board, Protocol):
    def show_thinking(self, text: str) -> None:
        """Show a centred "solver is working" dialog."""

    def hide_thinking(self) -> None:
        """Remove that dialog."""

    def fade_thinking(self) -> None:
        """Fade that dialog out, then remove it; returns once it is gone."""

    def announce(self, text: str, kind: str) -> None:
        """Show a card, hold it, fade it out; returns once it is gone."""

    def wait(self, seconds: float) -> bool:
        """Wait while the browser stays responsive. False once it has been closed."""


def thinking_text(level: SiteLevel) -> str:
    """Dialog text. `number` is the day (a bonus uses its daily's) or the week."""
    if level.kind == "community":
        return "horse solver thinking: community level"
    if level.kind == "weekly":
        return f"horse solver thinking: week {level.number}"
    if level.kind == "bonus":
        return f"horse solver thinking: day {level.number} bonus"
    return f"horse solver thinking: day {level.number}"


def _hide_quietly(board: ThinkingBoard) -> None:
    try:
        board.hide_thinking()
    except Exception:  # page may already be gone
        pass


def _page_gone(page: Any) -> bool:
    """True if the user closed the browser (or Ctrl-C took it down with us)."""
    try:
        if page.is_closed():
            return True
        page.wait_for_timeout(0)
        return False
    except Exception:
        return True


def _wait(board: ThinkingBoard, seconds: float) -> None:
    if not board.wait(seconds):
        raise BrowserClosed


def play_interactive(client: Any, level: SiteLevel, game: Game, time_limit: float,
                     emit: Callable[[str], None] = print,
                     open_board: Callable[..., ThinkingBoard] = open_level,
                     sleep: Callable[[float], None] = time.sleep,
                     clock: Callable[[], float] = time.monotonic,
                     min_thinking: float = MIN_THINKING,
                     submit: bool = True,
                     submit_timeout: float = SUBMIT_TIMEOUT,
                     make_bridge: Callable[[Any], Any] = EventBridge) -> int:
    """Open the level, then follow the user around the site until the browser is closed.

    The event bridge is created first (its init script and binding only apply to loads that
    come after it). The session then decides per level whether to solve, wait for Reset or only
    draw; see `horse.interactive.session`. Submit is pressed (on the site's own button, never
    the API) only by the Step 11 rules and only if `submit` is True.

    Returns 0 when the browser is closed (the normal way to end), or the failure code of an
    error. Ctrl-C raises KeyboardInterrupt (the CLI turns it into 130). `game` is the first level's
    (already validated by `play`); the session builds each level's game itself.
    """
    from horse.interactive.session import Session
    bridge = make_bridge(client.page)
    try:
        board = open_board(client.page, level)
    except Exception:
        if _page_gone(client.page):
            emit("Browser closed; stopping.")
            return 0
        raise
    session = Session(board, bridge, client, time_limit, emit=emit, clock=clock, sleep=sleep,
                      min_thinking=min_thinking, submit=submit, submit_timeout=submit_timeout)
    emit("Following you around the site; close the browser or press Ctrl-C to stop.")
    code = session.run()
    return 0 if code == CLOSED_EXIT else code


def _after_solve(board: Any, level: SiteLevel, game: Game, solution: Solution, cols: int,
                 submit: bool, emit: Callable[[str], None], submit_timeout: float) -> int:
    """Report the answer, and press Submit if it is safe. Returns the exit code."""
    from horse.scraper.commands import describe
    describe(game, solution, emit)
    text = f"score {solution.score}, {len(solution.walls)}/{game.budget} walls"
    unproven = None
    if level.optimal_score is None:
        unproven = "The site gave no optimal score, so ours is unproven"
    elif solution.score != level.optimal_score:
        unproven = (f"Our score {solution.score} differs from the site's optimal "
                    f"{level.optimal_score}")
    if unproven:
        emit(unproven + "; not pressing Submit.")
        board.announce(unproven + ". Not pressing Submit.", "error")
        return 0
    drawn = {cell_to_site_index(cell, cols) for cell in solution.walls}
    if board.read_walls() != drawn:
        msg = "The board does not show our answer; not pressing Submit."
        emit(msg)
        board.announce(msg, "error")
        return 0
    if board.is_submitted():
        msg = f"Already submitted: score {solution.score}."
        emit(msg)
        board.announce(msg, "unproven")
        return 0
    if not submit:
        emit(f"Dry run: not pressing Submit. Optimal: {text}.")
        board.announce(f"Dry run: not pressing Submit. Optimal: {text}.", "optimal")
        return 0

    emit(f"Matches the site's optimal score {level.optimal_score}. Pressing Submit.")
    if not board.press(SUBMIT, "Pressing Submit\u2026", kind="optimal"):
        msg = "Cancelled. Press Submit yourself if you want."
        emit(msg)
        board.announce(msg, "unproven")
        return 0
    return _await_submission(board, game, solution, submit_timeout, emit)


def _fail(board: Any, emit: Callable[[str], None], msg: str) -> int:
    emit(msg)
    board.announce(msg, "error")
    return 1


def _await_submission(board: Any, game: Game, solution: Solution, timeout: float,
                      emit: Callable[[str], None]) -> int:
    confirmed = False
    unused = game.budget - len(solution.walls)
    for _ in range(max(1, math.ceil(timeout / SUBMIT_POLL))):
        _wait(board, SUBMIT_POLL)
        if board.is_submitted():
            msg = f"Submitted: score {solution.score}."
            emit(msg)
            board.announce(msg, "optimal")
            return 0
        dialogs = board.take_dialogs()
        if dialogs:
            return _fail(board, emit, f"Submit failed: {'; '.join(dialogs)}")
        if board.visible(BETTER_OVERLAY):
            board.press(BETTER_CANCEL, None)
            return _fail(board, emit, "The site has a better score on record; not submitting.")
        if not confirmed and board.visible(UNUSED_OVERLAY):
            confirmed = True
            if not board.press(UNUSED_CONFIRM, f"Confirming: {unused} unused walls",
                               kind="optimal"):
                board.announce("Cancelled. Press Submit yourself if you want.", "unproven")
                return 0
    return _fail(board, emit, "Submit did not complete; check the page.")

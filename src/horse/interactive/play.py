"""`horse play --interactive`: a thinking dialog on the site while a worker solves, then the answer."""
import math
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

from horse.interactive.animator import Animator, Board
from horse.interactive.buffer import Frame, FrameBuffer
from horse.interactive.site_board import open_level
from horse.scraper.translate import SiteLevel, cell_to_site_index
from horse.solver.game import Game
from horse.solver.solution import Solution
from horse.solver.solver import solve

MIN_THINKING = 3.0
"""Seconds the thinking dialog stays up at least, even when the solver is quicker."""

CLOSE_POLL = 0.5
"""Seconds between checks of whether the user closed the page."""

SOLVE_POLL = 0.2
"""Seconds between checks of the solver thread (and of the browser) while thinking."""

CLOSED_EXIT = 130
"""Exit code when the browser is closed before the answer is drawn, as for Ctrl-C."""


class BrowserClosed(Exception):
    """The user closed the browser."""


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

    def wait(self, seconds: float) -> bool:
        """Wait while the browser stays responsive. False once it has been closed."""


def thinking_text(level: SiteLevel) -> str:
    """Dialog text. `number` is the day (a bonus uses its daily's) or the week."""
    if level.kind == "weekly":
        return f"horse solver thinking: week {level.number}"
    if level.kind == "bonus":
        return f"horse solver thinking: day {level.number} bonus"
    return f"horse solver thinking: day {level.number}"


def _worker(game: Game, cols: int, time_limit: float, buffer: FrameBuffer,
            holder: list[Solution | None]) -> None:
    start = time.monotonic()
    try:
        solution = solve(game, time_limit=time_limit, backend="highs")
    except Exception as exc:  # the main thread must always be released
        buffer.finish(None, False, f"Solver failed: {exc}")
        return
    if solution is None:
        buffer.finish(None, False, "No enclosure found.")
        return
    holder.append(solution)
    buffer.finish(final_frame(solution, game, cols, time.monotonic() - start), solution.optimal)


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
                     leave_open: bool = True,
                     emit: Callable[[str], None] = print,
                     open_board: Callable[..., ThinkingBoard] = open_level,
                     sleep: Callable[[float], None] = time.sleep,
                     clock: Callable[[], float] = time.monotonic,
                     min_thinking: float = MIN_THINKING) -> int:
    """Show a thinking dialog while solving, then draw the final answer on the site's board.

    Never submits; the human presses Submit.
    """
    try:
        board = open_board(client.page, level)
    except Exception:
        if _page_gone(client.page):
            emit("Browser closed; stopping.")
            return CLOSED_EXIT
        raise
    cols = len(level.map.split("\n")[0])
    buffer = FrameBuffer()
    solutions: list[Solution | None] = []
    try:
        board.reset()
        board.show_thinking(thinking_text(level))
        shown_at = clock()
        # Daemon: if the user quits, a solve still running must not keep the program alive.
        thread = threading.Thread(target=_worker, args=(game, cols, time_limit, buffer, solutions),
                                  daemon=True)
        thread.start()
        while thread.is_alive():
            _wait(board, SOLVE_POLL)  # also notices the browser being closed
        # A fast solve still gets a few seconds of thinking on screen.
        remaining = min_thinking - (clock() - shown_at)
        if remaining > 0:
            _wait(board, remaining)
        board.hide_thinking()
        # The buffer holds only the final answer, so the animator clears the board and draws it.
        Animator(board, buffer, game.budget, interval=0, sleep=sleep).run()
    except KeyboardInterrupt:
        _hide_quietly(board)
        raise
    except Exception as exc:
        # Any Playwright error once the window is gone means the user closed it: stop.
        if isinstance(exc, BrowserClosed) or not board.wait(0):
            emit("Browser closed; stopping.")
            return CLOSED_EXIT
        raise

    if not solutions:
        emit(buffer.message or "No solution found.")
        warning = None
    else:
        from horse.scraper.commands import describe
        solution = solutions[0]
        describe(game, solution, emit)
        warning = None
        if level.optimal_score is None:
            warning = "The site gave no optimal score, so ours is unproven"
        elif solution.score != level.optimal_score:
            warning = (f"Our score {solution.score} differs from the site's optimal "
                       f"{level.optimal_score}")
        if warning:
            emit(warning + "; check before submitting.")
            try:
                board.show_banner(warning + ". Check before submitting.", "error")
            except Exception:  # closed in the meantime; the leave-open wait below notices
                pass
        else:
            emit(f"Matches the site's optimal score {level.optimal_score}. Press Submit in the browser.")

    if leave_open:
        emit("Leave the browser open; close it or press Ctrl-C when done.")
        try:
            while board.wait(CLOSE_POLL):
                pass
        except KeyboardInterrupt:
            pass
    return 0 if solutions else 1

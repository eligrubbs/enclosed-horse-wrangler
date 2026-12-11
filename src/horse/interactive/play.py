"""`horse play --interactive`: solve on a worker thread while the main thread draws on the site."""
import math
import threading
import time
from collections.abc import Callable
from typing import Any

from horse.interactive.animator import Animator, Board
from horse.interactive.buffer import Frame, FrameBuffer
from horse.interactive.site_board import open_level
from horse.scraper.translate import SiteLevel, cell_to_site_index
from horse.solver.game import Game
from horse.solver.solution import Solution
from horse.solver.solver import solve

CLOSE_POLL = 0.5
"""Seconds between checks of whether the user closed the page."""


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


def _worker(game: Game, cols: int, time_limit: float, buffer: FrameBuffer,
            holder: list[Solution | None]) -> None:
    start = time.monotonic()
    try:
        solution = solve(game, time_limit=time_limit, backend="highs",
                         on_incumbent=buffer.on_incumbent(game.budget, cols))
    except Exception as exc:  # the main thread must always be released
        buffer.finish(None, False, f"Solver failed: {exc}")
        return
    if solution is None:
        buffer.finish(None, False, "No enclosure found.")
        return
    holder.append(solution)
    buffer.finish(final_frame(solution, game, cols, time.monotonic() - start), solution.optimal)


def _wait_until_closed(page: Any, sleep: Callable[[float], None]) -> None:
    try:
        while not page.is_closed():
            sleep(CLOSE_POLL)
    except Exception:  # context or browser already gone
        pass


def play_interactive(client: Any, level: SiteLevel, game: Game, time_limit: float,
                     interval: float = 1.0, leave_open: bool = True,
                     emit: Callable[[str], None] = print,
                     open_board: Callable[..., Board] = open_level,
                     sleep: Callable[[float], None] = time.sleep) -> int:
    """Show the solve live on the site's board. Never submits; the human presses Submit."""
    page = client.page
    board = open_board(page, level)
    cols = len(level.map.split("\n")[0])
    buffer = FrameBuffer()
    solutions: list[Solution | None] = []
    threading.Thread(target=_worker, args=(game, cols, time_limit, buffer, solutions),
                     daemon=True).start()
    animator = Animator(board, buffer, game.budget, interval, sleep=sleep)
    try:
        animator.run()
    except KeyboardInterrupt:
        animator.stop.set()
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
            board.show_banner(warning + ". Check before submitting.", "error")
        else:
            emit(f"Matches the site's optimal score {level.optimal_score}. Press Submit in the browser.")

    if leave_open:
        emit("Leave the browser open; close it or press Ctrl-C when done.")
        try:
            _wait_until_closed(page, sleep)
        except KeyboardInterrupt:
            pass
    return 0 if solutions else 1

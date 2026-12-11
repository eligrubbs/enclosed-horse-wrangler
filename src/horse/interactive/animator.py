"""Draws solver frames onto a board, paced so a human can watch."""
import logging
import threading
import time
from collections.abc import Callable
from typing import Protocol

from horse.interactive.buffer import Frame, FrameBuffer

log = logging.getLogger(__name__)

POLL = 0.05
"""Seconds between checks of an empty buffer."""


class Board(Protocol):
    """What the animator needs from a game board. Step 4 implements it on the site."""

    def click(self, site_index: int) -> None:
        """Toggle the cell: grass becomes a wall, a wall becomes grass."""

    def reset(self) -> None:
        """Remove every wall."""

    def read_walls(self) -> set[int] | None:
        """Walls actually on the board, or None if that can't be told."""

    def show_banner(self, text: str, kind: str) -> None:
        """kind is one of "progress", "optimal", "unproven", "error"."""


def plan_clicks(current: set[int], target: set[int]) -> list[int]:
    """Cells to click to turn `current` into `target`.

    Clicks toggle, so a click is just an index. Removals come first so the board never
    holds more walls than the budget allows (extra placements are silently ignored).
    """
    return sorted(current - target) + sorted(target - current)


class Animator:
    def __init__(
        self,
        board: Board,
        buffer: FrameBuffer,
        budget: int,
        interval: float = 1.0,
        click_gap: float = 0.15,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        banners: bool = True,
    ):
        self.board = board
        self.buffer = buffer
        self.budget = budget
        self.interval = interval
        self.click_gap = click_gap
        self.clock = clock
        self.sleep = sleep
        self.banners = banners
        """False draws the walls with nothing else on screen (interactive mode)."""
        self.stop = threading.Event()
        """Set it (e.g. on Ctrl-C) to leave `run` after the current frame."""
        self.current: set[int] = set()
        """The walls we believe are on the board."""

    def run(self) -> frozenset[int]:
        """Animate until the buffer is drained or `stop` is set. Returns the walls drawn."""
        self.board.reset()
        self.current = set()
        self._check(set())

        while not self.stop.is_set():
            frame = self.buffer.pop()
            if frame is None:
                if self.buffer.drained:
                    self._finish()
                    break
                self.sleep(POLL)
                continue
            started = self.clock()
            self._show(frame, "progress")
            self.sleep(max(0.0, self.interval - (self.clock() - started)))
        return frozenset(self.current)

    def _show(self, frame: Frame, kind: str) -> None:
        if set(frame.walls) != self.current:
            self._draw(set(frame.walls))
        if self.banners:
            self.board.show_banner(self._progress_text(frame), kind)

    def _progress_text(self, frame: Frame) -> str:
        bound = "?" if frame.bound_score is None else frame.bound_score
        return (
            f"Score {frame.score} (bound {bound}), "
            f"{len(frame.walls)}/{self.budget} walls, {frame.elapsed:.1f}s"
        )

    def _draw(self, target: set[int]) -> None:
        for i, cell in enumerate(plan_clicks(self.current, target)):
            if i:
                self.sleep(self.click_gap)
            self.board.click(cell)
        self.current = set(target)
        self._check(target)

    def _check(self, intended: set[int]) -> None:
        """If the board disagrees with `intended`, reset and redraw once, then trust the board."""
        seen = self.board.read_walls()
        if seen is None or seen == intended:
            return
        log.warning("board differs from intended walls (%s vs %s); redrawing", sorted(seen), sorted(intended))
        self.board.reset()
        for i, cell in enumerate(sorted(intended)):
            if i:
                self.sleep(self.click_gap)
            self.board.click(cell)
        seen = self.board.read_walls()
        if seen is not None and seen != intended:
            log.error("board still differs after redraw (%s vs %s)", sorted(seen), sorted(intended))
            self.current = set(seen)

    def _finish(self) -> None:
        if not self.banners:
            final = self.buffer.final
            if final is not None and set(final.walls) != self.current:
                self._draw(set(final.walls))
            return
        final = self.buffer.final
        if final is None:
            self.board.show_banner(self.buffer.message or "No solution found.", "error")
            return
        if set(final.walls) != self.current:
            self._draw(set(final.walls))
        text = f"score {final.score}, {len(final.walls)}/{self.budget} walls"
        if self.buffer.optimal:
            self.board.show_banner(f"Optimal: {text}. Press Submit.", "optimal")
        else:
            self.board.show_banner(f"Best found, not proven optimal: {text}.", "unproven")

"""Frames from the solver and the thread-safe buffer that hands them to the animator."""
import math
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from horse.scraper.translate import cell_to_site_index

BOUND_EPSILON = 1e-6
"""Slack so a bound like 14.999999 from the solver still floors to 15."""


@dataclass(frozen=True)
class Frame:
    """One incumbent solution, in the site's terms."""

    walls: frozenset[int]
    """Site flat indices."""
    score: int
    objective: float
    bound: float
    elapsed: float
    budget: int

    @classmethod
    def from_incumbent(
        cls,
        walls_padded: frozenset[int],
        objective: float,
        bound: float,
        elapsed: float,
        budget: int,
        cols: int,
    ) -> "Frame":
        """Build a frame from the `on_incumbent` arguments of `solve`.

        The solver's objective is `(budget + 1) * score - n_walls`, so
        `score = (objective + n_walls) / (budget + 1)`, rounded to absorb float noise.
        """
        n_walls = len(walls_padded)
        return cls(
            # Padded ids are flat over a grid two cells wider than the site's (the sentinel border).
            walls=frozenset(cell_to_site_index(divmod(p, cols + 2), cols) for p in walls_padded),
            score=round((objective + n_walls) / (budget + 1)),
            objective=objective,
            bound=bound,
            elapsed=elapsed,
            budget=budget,
        )

    @property
    def bound_score(self) -> int | None:
        """Best score the solver's bound still allows, or None while there is no finite bound.

        `bound >= (budget + 1) * s - n` for any solution with score s and n <= budget walls,
        so `s <= (bound + n) / (budget + 1) <= (bound + budget) / (budget + 1)`. We floor
        that, and never report less than the score already found. HiGHS can report the
        first incumbent before it has any bound (infinity).
        """
        if not math.isfinite(self.bound):
            return None
        loosest = math.floor((self.bound + self.budget) / (self.budget + 1) + BOUND_EPSILON)
        return max(loosest, self.score)


class FrameBuffer:
    """Bounded, thread-safe hand-off from the solver thread to the animator.

    The producer calls `put` (never blocks, drops the oldest frame when full) and then
    `finish`. The consumer calls `pop` until it returns None and `finished` is true.
    """

    def __init__(self, maxlen: int = 8):
        self._frames: deque[Frame] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._finished = False
        self._final: Frame | None = None
        self._optimal = False
        self._message: str | None = None

    def put(self, frame: Frame) -> None:
        with self._lock:
            self._frames.append(frame)

    def finish(self, final: Frame | None, optimal: bool, message: str | None = None) -> None:
        """Mark the end. `final` is kept apart from the queue, so it is never dropped.

        `final=None` means no solution (or an error); `message` then says why.
        """
        with self._lock:
            self._final = final
            self._optimal = optimal
            self._message = message
            self._finished = True

    def pop(self) -> Frame | None:
        """Oldest waiting frame, or None if there is none right now."""
        with self._lock:
            return self._frames.popleft() if self._frames else None

    @property
    def drained(self) -> bool:
        """True once `finish` was called and every queued frame has been popped."""
        with self._lock:
            return self._finished and not self._frames

    @property
    def final(self) -> Frame | None:
        return self._final

    @property
    def optimal(self) -> bool:
        return self._optimal

    @property
    def message(self) -> str | None:
        return self._message

    def on_incumbent(self, budget: int, cols: int) -> Callable[[frozenset, float, float, float], None]:
        """A callback for `solve(..., on_incumbent=...)` that queues each incumbent."""

        def callback(walls: frozenset, objective: float, bound: float, elapsed: float) -> None:
            self.put(Frame.from_incumbent(walls, objective, bound, elapsed, budget, cols))

        return callback

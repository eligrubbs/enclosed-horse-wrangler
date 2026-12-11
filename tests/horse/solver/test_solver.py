"""Tests for horse.solver.solver.

Two kinds of checks:
- hand-worked answers for small puzzles in games/solver/
- a brute-force cross-check: try every wall placement up to the budget and compare
  the best score, for every game mode. The brute force only uses the public Game API
  (game[r, c], budget, mode) and its own flood fill, so it shares no code with the solver.

All (row, col) here are padded: the file's cell (r, c) is (r+1, c+1).
"""
import re
import time
from collections import deque
from itertools import combinations
from pathlib import Path

import pytest

from horse.solver.cell import Cell
from horse.solver.game import Game
from horse.solver.mode import GameMode
from horse.solver.solution import Solution, solution_path
from horse.solver.solver import SolverError, solve

REPO_GAMES = Path(__file__).parents[3] / "data" / "games"
BACKENDS = ["cbc", "highs"]
GAMES_DIR = Path(__file__).parent / "games"
SOLVER_DIR = GAMES_DIR / "solver"
VALID_DIR = GAMES_DIR / "valid"

ALL_GAMES = sorted(SOLVER_DIR.glob("*.horse")) + sorted(VALID_DIR.glob("*.horse"))


def _game(path: Path, budget: int | None = None) -> Game:
    """Load a game, optionally trying it with a different budget than its file says."""
    game = Game(path)
    if budget is not None:
        game.budget = budget
    return game


def _file_pairs(path: Path) -> list[tuple[int, int]]:
    return [(int(a), int(b)) for a, b in re.findall(r"\((\d+),(\d+)\)", path.read_text())]


def _brute_force(path: Path, budget: int) -> int | None:
    """Best score over every placement of up to `budget` walls, or None if the mode's
    rules can never be met. Rules, straight from the game modes:
      Regular:   the horse is enclosed.
      Lovebirds: both horses enclosed and able to reach each other; one area, scored once.
      Breakup:   both horses enclosed and unable to reach each other; scores add.
      Divorce:   as Breakup, and both areas score the same.
    """
    game = Game(path)
    rows, cols = game.height, game.width

    def padded_rc(file_idx: int) -> tuple[int, int]:
        r, c = divmod(file_idx, cols - 2)
        return r + 1, c + 1

    partner = {}
    for a, b in _file_pairs(path):
        partner[padded_rc(a)] = padded_rc(b)
        partner[padded_rc(b)] = padded_rc(a)
    cells = [(r, c) for r in range(1, rows - 1) for c in range(1, cols - 1)]
    horses = [rc for rc in cells if game[rc] is Cell.HORSE]
    grass = [rc for rc in cells if game[rc] is Cell.GRASS]

    def reach(start, walls: set) -> set | None:
        seen, queue = {start}, deque([start])
        while queue:
            r, c = queue.popleft()
            steps = [(r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)]
            if (r, c) in partner:
                steps.append(partner[(r, c)])
            for nr, nc in steps:
                if game[nr, nc] is Cell.BORDER:
                    return None  # walked off the grid
                if (nr, nc) in seen or (nr, nc) in walls or game[nr, nc] in (Cell.WATER, Cell.WALL):
                    continue
                seen.add((nr, nc))
                queue.append((nr, nc))
        return seen

    def points(area: set) -> int:
        return sum(game[rc].weight for rc in area)

    def score(walls: set) -> int | None:
        areas = [reach(h, walls) for h in horses]
        if any(a is None for a in areas):
            return None
        if game.mode is GameMode.REGULAR:
            return points(areas[0])
        together = horses[1] in areas[0]
        if game.mode is GameMode.LOVEBIRDS:
            return points(areas[0]) if together else None
        if together:
            return None
        a, b = points(areas[0]), points(areas[1])
        if game.mode is GameMode.DIVORCE and a != b:
            return None
        return a + b

    best = None
    for n in range(min(budget, len(grass)) + 1):
        for walls in combinations(grass, n):
            s = score(set(walls))
            if s is not None and (best is None or s > best):
                best = s
    return best


# --------------------------------------------------------------------------- #
# Hand-worked answers
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    ("name", "budget", "score", "walls"),
    [
        ("rock_enclosure", 0, 3, ()),
        ("water_moat", 0, 1, ()),
        ("unreachable_apple", 0, 3, ()),              # the walled-off apple is not scored
        ("bee_in_corridor", 0, 0, ()),                # enclosed, bee included: 1+1+1+1-4
        ("bee_in_corridor", 1, 2, ((2, 4),)),         # one wall cuts off the bee
        ("portal_to_pocket", 1, 15, ((6, 5),)),       # portal reaches the apple; seal the exit
        ("minimal_3x3", 4, 1, ((1, 2), (2, 1), (2, 3), (3, 2))),
        ("adjacent_portals", 8, 4, ((1, 2), (1, 3), (2, 1), (2, 4), (3, 2), (3, 5), (4, 3), (4, 4))),
        ("lovebirds_corridor", 0, 1, ()),            # H__H_b all shared: 5 - 4
        ("lovebirds_corridor", 1, 4, ((2, 6),)),      # wall off the bee, keep both horses
        ("divorce_corridor", 2, 4, ((2, 4), (2, 5))),  # H_ | __ | _H: 2 == 2, middle unscored
        ("divorce_equal_by_score", 1, 10, ((2, 4),)),  # Hc | ____H: 1+4 == 4+1, 2 cells vs 5
    ],
)
def test_known_answers(name, budget, score, walls, backend):
    path = SOLVER_DIR / f"{name}.horse"
    if not path.exists():
        path = VALID_DIR / f"{name}.horse"
    solution = solve(_game(path, budget), backend=backend)
    assert solution is not None
    assert solution.score == score
    assert solution.walls == walls
    assert solution.optimal


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    ("name", "budget"),
    [
        ("portal_leaks_to_edge", 10),   # portal partner is on the edge: nothing can stop it
        ("portal_to_pocket", 0),
        ("minimal_3x3", 3),             # needs all four sides of the horse
        ("breakup_corridor", 0),        # nothing keeps the horses apart
        ("divorce_corridor", 1),        # one wall splits 5 cells unevenly
    ],
)
def test_impossible_returns_none(name, budget, backend):
    path = SOLVER_DIR / f"{name}.horse"
    if not path.exists():
        path = VALID_DIR / f"{name}.horse"
    assert solve(_game(path, budget), backend=backend) is None


@pytest.mark.parametrize("name", ["rock_enclosure", "water_moat"])
def test_extra_budget_adds_no_walls(name):
    """Tie-break: spare budget must not produce pointless walls (water_moat has free grass outside)."""
    solution = solve(_game(SOLVER_DIR / f"{name}.horse", 8))
    assert solution.walls == ()


def test_enclosed_cells_are_padded_coordinates():
    """File row 1, cols 1-3 -> padded row 2, cols 2-4."""
    solution = solve(Game(SOLVER_DIR / "rock_enclosure.horse"))
    assert solution.enclosed == {(2, 2), (2, 3), (2, 4)}


def test_breakup_gives_each_horse_its_own_area():
    """H___H with one wall: 1 + 3 or 2 + 2 both score 4, so check the shape, not the wall."""
    solution = solve(Game(SOLVER_DIR / "breakup_corridor.horse"))
    assert solution.score == 4
    assert len(solution.walls) == 1
    first, second = solution.areas
    assert (2, 2) in first and (2, 6) in second
    assert not first & second


def test_lovebirds_share_one_area():
    solution = solve(Game(SOLVER_DIR / "lovebirds_corridor.horse"))
    (area,) = solution.areas
    assert {(2, 2), (2, 5)} <= area
    assert solution.scores == (4,)


def test_divorce_scores_match_not_sizes():
    solution = solve(Game(SOLVER_DIR / "divorce_equal_by_score.horse"))
    assert solution.scores == (5, 5)
    assert sorted(len(a) for a in solution.areas) == [2, 5]


@pytest.mark.parametrize("name", ["breakup_corridor", "divorce_corridor"])
def test_spare_budget_never_merges_kept_apart_horses(name):
    """More walls must never be needed to *join* horses; the answer stays two areas."""
    solution = solve(_game(SOLVER_DIR / f"{name}.horse", 4))
    assert len(solution.areas) == 2


def test_budget_comes_from_the_game():
    """minimal_3x3 says Budget: 4, exactly enough to box the horse in; 3 is not."""
    game = Game(VALID_DIR / "minimal_3x3.horse")
    assert game.budget == 4
    assert solve(game) is not None
    game.budget = 3
    assert solve(game) is None


# --------------------------------------------------------------------------- #
# Brute-force cross-check
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("budget", [0, 1, 2, 3, 4])
@pytest.mark.parametrize("path", ALL_GAMES, ids=lambda p: p.stem)
def test_matches_brute_force(path, budget, backend):
    solution = solve(_game(path, budget), backend=backend)
    expected = _brute_force(path, budget)
    assert (solution.score if solution else None) == expected
    if solution:
        assert len(solution.walls) <= budget


# --------------------------------------------------------------------------- #
# HiGHS backend: incumbent hook and real puzzles
# --------------------------------------------------------------------------- #
def _collect_incumbents(game: Game):
    calls = []
    solution = solve(game, backend="highs", on_incumbent=lambda *a: calls.append(a))
    return solution, calls


@pytest.mark.parametrize("name", ["minimal_3x3", "bee_in_corridor", "lovebirds_corridor"])
def test_on_incumbent_fires_and_ends_on_the_answer(name):
    path = SOLVER_DIR / f"{name}.horse"
    if not path.exists():
        path = VALID_DIR / f"{name}.horse"
    game = _game(path, 4)
    solution, calls = _collect_incumbents(game)
    assert solution is not None
    assert calls
    walls, objective, bound, elapsed = calls[-1]
    assert isinstance(walls, frozenset)
    assert sorted(game._to_rc(p) for p in walls) == list(solution.walls)
    assert objective == pytest.approx((game.budget + 1) * solution.score - len(solution.walls))
    assert bound >= objective - 1e-6
    assert elapsed >= 0


def test_on_incumbent_objective_never_decreases():
    game = Game(REPO_GAMES / "daily" / "0001_2025-12-30_inspiration.horse")
    _, calls = _collect_incumbents(game)
    objectives = [c[1] for c in calls]
    assert objectives == sorted(objectives)
    assert [c[3] for c in calls] == sorted(c[3] for c in calls)


def test_on_incumbent_needs_highs():
    game = Game(VALID_DIR / "minimal_3x3.horse")
    with pytest.raises(ValueError):
        solve(game, backend="cbc", on_incumbent=lambda *a: None)


def test_unknown_backend():
    with pytest.raises(ValueError):
        solve(Game(VALID_DIR / "minimal_3x3.horse"), backend="gurobi")


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(
    "rel",
    [
        "daily/0062_2026-03-01_unlucky.horse",
        "daily/0234_2026-08-20_mini-corners.horse",
        "daily/0222_2026-08-08_mini-dots.horse",
        "bonus/0230_2026-08-16_mini-ladder-bonus.horse",
    ],
)
def test_real_puzzles_match_site_optimum(rel, backend):
    path = REPO_GAMES / rel
    if not solution_path(path).exists():
        pytest.skip("puzzle data not present")
    game = Game(path)
    solution = solve(game, backend=backend)
    assert solution.optimal
    assert solution.score == Solution.load(solution_path(path), game).score


# --------------------------------------------------------------------------- #
# HiGHS backend: cancellation
# --------------------------------------------------------------------------- #
def test_should_stop_needs_highs():
    game = _game(VALID_DIR / "minimal_3x3.horse", 1)
    with pytest.raises(ValueError):
        solve(game, backend="cbc", should_stop=lambda: True)


def test_should_stop_interrupts_a_slow_solve():
    """This daily takes ~10 s with HiGHS; an immediate stop must end it in a few seconds."""
    game = Game(REPO_GAMES / "daily" / "0335_2026-11-29_dry-viii.horse")
    polls = []
    started = time.monotonic()
    try:
        solve(game, backend="highs", should_stop=lambda: polls.append(1) or True)
    except SolverError:
        pass  # interrupted before any answer: allowed
    assert time.monotonic() - started < 4.0
    assert polls


def test_should_stop_false_changes_nothing():
    game = _game(SOLVER_DIR / "bee_in_corridor.horse", 4)
    plain = solve(game, backend="highs")
    watched = solve(game, backend="highs", should_stop=lambda: False,
                    on_incumbent=lambda *a: None)
    assert watched.walls == plain.walls and watched.optimal

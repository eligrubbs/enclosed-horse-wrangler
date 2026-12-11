"""Tests for horse.solver.solution.

Sample solution files live in ./solutions (see solutions/README.md).
Each one sits next to its game: `x.horse` is solved by `x.horse.solution`.
"""
from pathlib import Path

import pytest

from horse.solver.game import Game
from horse.solver.solution import Solution, SolutionFileError, flood_fill, solution_path
from horse.solver.solver import solve

SOLUTIONS_DIR = Path(__file__).parent / "solutions"
VALID_DIR = SOLUTIONS_DIR / "valid"
INVALID_DIR = SOLUTIONS_DIR / "invalid"
SOLVER_GAMES = sorted((Path(__file__).parent / "games" / "solver").glob("*.horse"))

VALID_SOLUTIONS = sorted(VALID_DIR.glob("*.horse.solution"))

# (file stem without `.horse.solution`, substring expected in the error message)
INVALID_SOLUTIONS = [
    ("width_too_narrow", "width must be 5"),
    ("width_too_wide", "width must be 5"),
    ("height_too_short", "height is 2"),
    ("height_too_tall", "height is 4"),
    ("cell_differs_from_game", "but the game has 'H'"),
    ("wall_on_horse", "walls only go on grass"),
    ("wall_on_water", "walls only go on grass"),
    ("over_budget", "budget is 3"),
    ("horse_escapes", "can escape"),
    ("breakup_shared_area", "separate areas"),
    ("lovebirds_apart", "one shared area"),
    ("divorce_scores_differ", "must score the same"),
    ("score_missing", "Missing header 'Score'"),
    ("score_duplicate", "more than once"),
    ("score_not_a_number", "whole number"),
    ("score_wrong", "does not match"),
    ("unknown_header", "Unknown header 'Walls'"),
    ("empty_line_in_grid", "empty"),
    ("unknown_char", "Invalid Grid line"),
    ("comment_mid_grid", "only comments may follow"),
    ("comment_before_score", "only comments may follow"),
    ("text_after_comment", "only comments may follow"),
    ("grid_row_after_header", "must come before headers"),
]


def _load(path: Path) -> Solution:
    game_path = path.with_name(path.name.removesuffix(Solution.FILE_SUFFIX))
    return Solution.load(path, Game(game_path))


class TestSolutionPath:
    def test_appends_suffix(self):
        assert solution_path(Path("a/x.horse")) == Path("a/x.horse.solution")

    def test_keeps_directory_and_name(self):
        assert solution_path(Path("x.horse")).name == "x.horse.solution"


class TestLoad:
    @pytest.mark.parametrize("path", VALID_SOLUTIONS, ids=lambda p: p.name)
    def test_valid_solutions_load(self, path):
        solution = _load(path)
        assert not solution.optimal

    @pytest.mark.parametrize(("name", "match"), INVALID_SOLUTIONS)
    def test_invalid_solutions_rejected(self, name, match):
        with pytest.raises(SolutionFileError, match=match):
            _load(INVALID_DIR / f"{name}.horse.solution")

    def test_every_invalid_solution_is_listed(self):
        """Catch solution files added to invalid/ without an expected error."""
        listed = {name for name, _ in INVALID_SOLUTIONS}
        on_disk = {p.name.removesuffix(".horse.solution") for p in INVALID_DIR.glob("*.horse.solution")}
        assert on_disk == listed

    def test_every_solution_has_its_game(self):
        for path in [*VALID_SOLUTIONS, *INVALID_DIR.glob("*.horse.solution")]:
            assert path.with_name(path.name.removesuffix(".solution")).exists()

    def test_error_is_value_error(self):
        assert issubclass(SolutionFileError, ValueError)

    def test_rejects_wrong_suffix(self, tmp_path):
        game_path = VALID_DIR / "regular_ring.horse"
        path = tmp_path / "regular_ring.horse.txt"
        path.write_text((VALID_DIR / "regular_ring.horse.solution").read_text())
        with pytest.raises(SolutionFileError, match=Solution.FILE_SUFFIX):
            Solution.load(path, Game(game_path))

    def test_ring_result(self):
        s = _load(VALID_DIR / "regular_ring.horse.solution")
        assert s.walls == ((1, 3), (2, 2), (2, 4), (3, 3))
        assert s.areas == (frozenset({(2, 3)}),)
        assert s.scores == (1,)
        assert s.comments == ()

    def test_comments_loaded(self):
        s = _load(VALID_DIR / "trailing_comments.horse.solution")
        assert s.comments == ("source: hand made", "", "two walls apart")

    def test_lovebirds_scores_shared_area_once(self):
        s = _load(VALID_DIR / "lovebirds_shared.horse.solution")
        assert len(s.areas) == 1
        assert s.scores == (3,)

    def test_breakup_one_score_per_horse(self):
        s = _load(VALID_DIR / "breakup_apart.horse.solution")
        assert s.scores == (1, 1)
        assert s.score == 2


class TestFromWalls:
    GAME = VALID_DIR / "regular_ring.horse"

    def test_duplicate_wall_rejected(self):
        game = Game(self.GAME)
        with pytest.raises(SolutionFileError, match="more than once"):
            Solution.from_walls(game, [(1, 3), (1, 3), (2, 2), (2, 4)])

    def test_wall_outside_grid_rejected(self):
        with pytest.raises(SolutionFileError, match="outside"):
            Solution.from_walls(Game(self.GAME), [(9, 9)])

    def test_wall_on_border_rejected(self):
        with pytest.raises(SolutionFileError, match="cannot hold a wall"):
            Solution.from_walls(Game(self.GAME), [(0, 0)])

    def test_walls_in_any_order(self):
        game = Game(self.GAME)
        a = Solution.from_walls(game, [(3, 3), (2, 4), (2, 2), (1, 3)])
        assert a.walls == tuple(sorted(a.walls))

    def test_comments_kept(self):
        game = Game(self.GAME)
        s = Solution.from_walls(game, [(1, 3), (2, 2), (2, 4), (3, 3)], comments=("hi",))
        assert s.comments == ("hi",)


class TestSave:
    @pytest.mark.parametrize("path", VALID_SOLUTIONS, ids=lambda p: p.name)
    def test_round_trip(self, path, tmp_path):
        game = Game(path.with_name(path.name.removesuffix(".solution")))
        original = Solution.load(path, game)
        out = tmp_path / "out.horse.solution"
        original.save(out, game)
        assert Solution.load(out, game) == original

    def test_empty_comment_written_as_bare_hash(self, tmp_path):
        game = Game(VALID_DIR / "regular_ring.horse")
        s = Solution.from_walls(game, [(1, 3), (2, 2), (2, 4), (3, 3)], comments=("a", "", "b"))
        out = tmp_path / "out.horse.solution"
        s.save(out, game)
        assert out.read_text().splitlines()[-3:] == ["# a", "#", "# b"]

    @pytest.mark.parametrize("path", SOLVER_GAMES, ids=lambda p: p.stem)
    def test_solver_answer_round_trips(self, path, tmp_path):
        game = Game(path)
        solved = solve(game)
        if solved is None:
            pytest.skip("no enclosure exists")
        out = solution_path(tmp_path / path.name)
        solved.save(out, game)
        loaded = Solution.load(out, game)
        assert loaded.score == solved.score
        assert loaded.walls == solved.walls
        assert loaded.areas == solved.areas
        assert loaded.scores == solved.scores

    @pytest.mark.parametrize("path", SOLVER_GAMES, ids=lambda p: p.stem)
    def test_from_walls_matches_solver(self, path):
        game = Game(path)
        solved = solve(game)
        if solved is None:
            pytest.skip("no enclosure exists")
        rebuilt = Solution.from_walls(game, solved.walls)
        assert rebuilt == Solution(
            solved.walls, solved.areas, solved.scores, optimal=False, comments=()
        )


def test_flood_fill_escape_is_none():
    game = Game(VALID_DIR / "regular_ring.horse")
    assert flood_fill(game, game._horse_cells[0], set()) is None

"""Tests for horse.solver.game.

Sample game files live in ./games (see games/README.md).
"""
import re
from pathlib import Path

import pytest

from horse.solver.cell import Cell
from horse.solver.game import GameFileError, Grid

GAMES_DIR = Path(__file__).parent / "games"
VALID_DIR = GAMES_DIR / "valid"
INVALID_DIR = GAMES_DIR / "invalid"

VALID_GAMES = sorted(VALID_DIR.glob("*.horse"))
each_valid_game = pytest.mark.parametrize("path", VALID_GAMES, ids=lambda p: p.stem)

# (filename, substring expected in the error message)
INVALID_GAMES = [
    ("empty_line_in_grid", "empty"),
    ("unknown_char", "Invalid Grid line"),
    ("ragged_width", "width"),
    ("too_short", "at least 3"),
    ("odd_portal_count", "even number"),
    ("malformed_portal_pair", "portal definition"),
    ("portal_pair_not_in_grid", "not found in Grid"),
    ("portal_listed_twice", "already listed"),
    ("portal_paired_with_itself", "already listed"),
    ("unpaired_portals", "not accounted for"),
    ("portal_pair_trailing_text", "portal definition"),
    ("border_char_in_grid", "Invalid Grid line"),
    ("no_horse", "Horse not found"),
    ("two_horses_different_rows", "Two horses"),
    ("two_horses_same_row", "Two horses"),
    ("portals_without_break", "line and portal pairs are required"),
    ("too_short_no_break", "at least 3"),
    ("duplicate_portal_break", "only one Portal break"),
]


def _file_rows(path: Path) -> list[str]:
    """The grid rows of a game file, read independently of the code under test."""
    lines = path.read_text().splitlines()
    return lines[: lines.index("===")] if "===" in lines else lines


def _file_pairs(path: Path) -> list[tuple[int, int]]:
    """The portal pairs of a game file, as flat game indices."""
    return [(int(a), int(b)) for a, b in re.findall(r"\((\d+),(\d+)\)", path.read_text())]


# --------------------------------------------------------------------------- #
# Loading and validating game files
# --------------------------------------------------------------------------- #
class TestLoadGame:
    @each_valid_game
    def test_valid_games_load(self, path):
        Grid(path)

    @pytest.mark.parametrize(("name", "match"), INVALID_GAMES)
    def test_invalid_games_rejected(self, name, match):
        with pytest.raises(GameFileError, match=match):
            Grid(INVALID_DIR / f"{name}.horse")

    def test_every_invalid_game_is_listed(self):
        """Catch game files added to invalid/ without an expected error."""
        listed = {name for name, _ in INVALID_GAMES}
        on_disk = {p.stem for p in INVALID_DIR.glob("*.horse")}
        assert on_disk == listed

    def test_game_file_error_is_value_error(self):
        assert issubclass(GameFileError, ValueError)

    def test_rejects_wrong_suffix(self, tmp_path):
        path = tmp_path / "minimal_3x3.txt"
        path.write_text((VALID_DIR / "minimal_3x3.horse").read_text())
        with pytest.raises(ValueError, match=Grid.FILE_SUFFIX):
            Grid(path)


# --------------------------------------------------------------------------- #
# Public interface: game coordinates, no border visible
# --------------------------------------------------------------------------- #
class TestCellAccess:
    @each_valid_game
    def test_size_matches_file(self, path):
        rows = _file_rows(path)
        grid = Grid(path)
        assert (grid.width, grid.height) == (len(rows[0]), len(rows))

    @each_valid_game
    def test_every_cell_matches_file(self, path):
        grid = Grid(path)
        for r, row in enumerate(_file_rows(path)):
            for c, char in enumerate(row):
                assert grid[r, c].char == char, f"mismatch at ({r}, {c})"

    def test_returns_cell_members(self):
        grid = Grid(VALID_DIR / "minimal_3x3.horse")
        assert grid[1, 1] is Cell.HORSE
        assert grid[0, 0] is Cell.GRASS

    @pytest.mark.parametrize("rc", [(-1, 0), (0, -1), (3, 0), (0, 3), (3, 3)])
    def test_out_of_range_raises(self, rc):
        grid = Grid(VALID_DIR / "minimal_3x3.horse")
        with pytest.raises(IndexError):
            grid[rc]

    @each_valid_game
    def test_iterates_in_file_order(self, path):
        """Row by row, border excluded. Non-square games catch swapped row/col."""
        assert "".join(c.char for c in Grid(path)) == "".join(_file_rows(path))

    def test_contains(self):
        grid = Grid(VALID_DIR / "minimal_3x3.horse")
        assert Cell.HORSE in grid
        assert Cell.BORDER not in grid


# --------------------------------------------------------------------------- #
# Internal padded layout: deliberately tests private attributes.
# These are the only tests that should change if the padding is redesigned.
# --------------------------------------------------------------------------- #
class TestPaddedLayout:
    @each_valid_game
    def test_array_size(self, path):
        grid = Grid(path)
        assert grid._stride == grid.width + 2
        assert grid._height == grid.height + 2
        assert len(grid._cells) == grid._stride * grid._height

    @each_valid_game
    def test_border_is_all_border_cells(self, path):
        grid = Grid(path)
        s, h = grid._stride, grid._height
        ring = [p for p in range(s * h) if p // s in (0, h - 1) or p % s in (0, s - 1)]
        assert all(grid._cells[p] == Cell.BORDER for p in ring)

    @each_valid_game
    def test_index_conversions_agree(self, path):
        grid = Grid(path)
        for idx in range(grid.width * grid.height):
            r, c = divmod(idx, grid.width)
            assert grid._to_internal(idx) == grid._rc_to_internal(r, c)
            assert grid._to_external(grid._to_internal(idx)) == idx

    def test_portal_links_known_values(self):
        """one_portal_pair: game indices 0 and 2 on a 3-wide grid -> internal 6 and 8."""
        grid = Grid(VALID_DIR / "one_portal_pair.horse")
        assert grid._portal_links[6] == 8
        assert grid._portal_links[8] == 6

    @each_valid_game
    def test_portal_links_match_file(self, path):
        grid = Grid(path)
        expected = {}
        for a, b in _file_pairs(path):
            ia, ib = grid._to_internal(a), grid._to_internal(b)
            expected[ia], expected[ib] = ib, ia
        # Every other cell links to 0 (the top-left border corner): "no partner".
        assert {p: q for p, q in enumerate(grid._portal_links) if q} == expected

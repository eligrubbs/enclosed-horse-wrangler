"""Basic tests for horse.solver.game.

Sample game files live in ./games (see games/README.md).

Tests marked ``xfail`` document known bugs or missing validation.
``xfail_strict = true`` is set in pyproject.toml, so once one is fixed its
test reports XPASS as a failure: remove the marker at that point.
"""
from pathlib import Path

import pytest

from horse.solver.cell import Cell
from horse.solver.game import GameFileError, Grid

GAMES_DIR = Path(__file__).parent / "games"
VALID_DIR = GAMES_DIR / "valid"
INVALID_DIR = GAMES_DIR / "invalid"


def _not_validated(what: str):
    return pytest.mark.xfail(reason=f"load_game does not reject {what} yet")


# (filename, substring expected in the error message; None = any message)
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


def _load(path: Path) -> Grid:
    grid = Grid(3, 3)
    grid.load_game(path)
    return grid


# --------------------------------------------------------------------------- #
# Grid construction
# --------------------------------------------------------------------------- #
class TestGridInit:
    def test_dimensions(self):
        grid = Grid(4, 3)
        assert grid.width == 4
        assert grid.height == 3

    def test_default_cells_include_border_padding(self):
        grid = Grid(4, 3)
        assert len(grid.cells) == (4 + 2) * (3 + 2)
        assert all(b == 0 for b in grid.cells)

    def test_uses_provided_cells(self):
        cells = bytearray(9)
        assert Grid(1, 1, cells).cells is cells

    @pytest.mark.parametrize(("width", "height"), [(0, 3), (-1, 3), (3, 0), (3, -1)])
    def test_rejects_non_positive_dimensions(self, width, height):
        with pytest.raises(ValueError):
            Grid(width, height)

    def test_has_slots(self):
        with pytest.raises(AttributeError):
            Grid(3, 3).something_else = 1


# --------------------------------------------------------------------------- #
# Grid.load_game
# --------------------------------------------------------------------------- #
class TestLoadGame:
    @pytest.mark.parametrize("path", sorted(VALID_DIR.glob("*.horse")), ids=lambda p: p.stem)
    def test_valid_games_load(self, path):
        _load(path)

    @pytest.mark.parametrize(("name", "match"), INVALID_GAMES)
    def test_invalid_games_rejected(self, name, match):
        with pytest.raises(GameFileError, match=match):
            _load(INVALID_DIR / f"{name}.horse")

    def test_every_invalid_game_is_listed(self):
        """Catch game files added to invalid/ without an expected error."""
        listed = {getattr(p, "values", p)[0] for p in INVALID_GAMES}
        on_disk = {p.stem for p in INVALID_DIR.glob("*.horse")}
        assert on_disk == listed

    def test_game_file_error_is_value_error(self):
        assert issubclass(GameFileError, ValueError)

    def test_rejects_wrong_suffix(self, tmp_path):
        path = tmp_path / "minimal_3x3.txt"
        path.write_text((VALID_DIR / "minimal_3x3.horse").read_text())
        with pytest.raises(ValueError, match=Grid.FILE_SUFFIX):
            _load(path)

    @pytest.mark.xfail(reason="load_game validates the file but never writes into self.cells")
    def test_populates_cells(self):
        grid = _load(VALID_DIR / "minimal_3x3.horse")
        assert Cell.HORSE in grid.cells

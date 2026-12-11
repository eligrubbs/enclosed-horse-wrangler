"""Tests for horse.solver.game.

Sample game files live in ./games (see games/README.md).
"""
import re
from pathlib import Path

import pytest

from horse.solver.cell import Cell
from horse.solver.game import Game, GameFileError
from horse.solver.mode import GameMode

GAMES_DIR = Path(__file__).parent / "games"
VALID_DIR = GAMES_DIR / "valid"
SOLVER_DIR = GAMES_DIR / "solver"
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
    ("horses_adjacent", "can always reach each other"),
    ("horses_adjacent_vertically", "can always reach each other"),
    ("horses_joined_by_cherry", "can always reach each other"),
    ("horses_joined_by_portal", "can always reach each other"),
    ("lovebirds_walled_apart", "can never reach each other"),
    ("regular_with_two_horses", "needs 1 horse"),
    ("breakup_with_one_horse", "needs 2 horse"),
    ("missing_budget", "Missing header 'Budget'"),
    ("missing_mode", "Missing header 'Mode'"),
    ("unknown_mode", "Unknown mode 'Polyamory'"),
    ("unknown_header", "Unknown header 'Walls'"),
    ("duplicate_header", "more than once"),
    ("budget_not_a_number", "whole number"),
    ("budget_negative", "whole number"),
    ("header_after_portal_pair", "before portal pairs"),
    ("comment_mid_grid", "only comments may follow"),
    ("comment_before_headers", "only comments may follow"),
    ("comment_before_portal_pairs", "only comments may follow"),
]


def _file_rows(path: Path) -> list[str]:
    """The grid rows of a game file, read independently of the code under test."""
    lines = path.read_text().splitlines()
    return [line for line in lines if line and not any(ch in line for ch in ":(#")]


def _file_pairs(path: Path) -> list[tuple[int, int]]:
    """The portal pairs of a game file, as flat file indices (no border)."""
    return [(int(a), int(b)) for a, b in re.findall(r"\((\d+),(\d+)\)", path.read_text())]


def _padded_id(file_idx: int, file_width: int) -> int:
    """A file index (no border) as a padded cell id. Independent of the code under test."""
    r, c = divmod(file_idx, file_width)
    return (r + 1) * (file_width + 2) + (c + 1)


# --------------------------------------------------------------------------- #
# Loading and validating game files
# --------------------------------------------------------------------------- #
class TestLoadGame:
    @each_valid_game
    def test_valid_games_load(self, path):
        Game(path)

    @pytest.mark.parametrize(("name", "match"), INVALID_GAMES)
    def test_invalid_games_rejected(self, name, match):
        with pytest.raises(GameFileError, match=match):
            Game(INVALID_DIR / f"{name}.horse")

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
        with pytest.raises(ValueError, match=Game.FILE_SUFFIX):
            Game(path)


# --------------------------------------------------------------------------- #
# Headers: Budget and Mode
# --------------------------------------------------------------------------- #
class TestHeaders:
    @pytest.mark.parametrize(
        ("name", "budget", "mode"),
        [
            ("minimal_3x3", 4, GameMode.REGULAR),
            ("two_horses_same_row", 4, GameMode.BREAKUP),
            ("two_horses_row_wrap", 4, GameMode.DIVORCE),
            ("two_horses_lovebirds", 6, GameMode.LOVEBIRDS),
            ("headers_ignore_case", 4, GameMode.REGULAR),
            ("headers_in_any_order", 4, GameMode.REGULAR),
        ],
    )
    def test_reads_budget_and_mode(self, name, budget, mode):
        game = Game(VALID_DIR / f"{name}.horse")
        assert (game.budget, game.mode) == (budget, mode)

    @each_valid_game
    def test_horse_count_matches_mode(self, path):
        game = Game(path)
        assert len(game._horse_cells) == game.mode.horses


# --------------------------------------------------------------------------- #
# Cell access: padded (row, col), the file's cell (r, c) is at (r+1, c+1)
# --------------------------------------------------------------------------- #
class TestCellAccess:
    @each_valid_game
    def test_size_is_file_plus_border(self, path):
        rows = _file_rows(path)
        game = Game(path)
        assert (game.width, game.height) == (len(rows[0]) + 2, len(rows) + 2)

    @each_valid_game
    def test_every_cell_matches_file(self, path):
        game = Game(path)
        for r, row in enumerate(_file_rows(path)):
            for c, char in enumerate(row):
                assert game[r + 1, c + 1].char == char, f"mismatch at file ({r}, {c})"

    def test_returns_cell_members(self):
        game = Game(VALID_DIR / "minimal_3x3.horse")
        assert game[2, 2] is Cell.HORSE
        assert game[1, 1] is Cell.GRASS
        assert game[0, 0] is Cell.BORDER

    @pytest.mark.parametrize("rc", [(-1, 0), (0, -1), (5, 0), (0, 5), (5, 5)])
    def test_out_of_range_raises(self, rc):
        game = Game(VALID_DIR / "minimal_3x3.horse")
        with pytest.raises(IndexError):
            game[rc]

    def test_not_iterable(self):
        """Iteration is switched off; it must fail cleanly, not via __getitem__(0)."""
        with pytest.raises(TypeError, match="not iterable"):
            iter(Game(VALID_DIR / "minimal_3x3.horse"))


# --------------------------------------------------------------------------- #
# Internal padded layout: deliberately tests private attributes.
# These are the only tests that should change if the padding is redesigned.
# --------------------------------------------------------------------------- #
class TestPaddedLayout:
    @each_valid_game
    def test_array_size(self, path):
        game = Game(path)
        assert len(game._cells) == game.width * game.height

    @each_valid_game
    def test_border_is_all_border_cells(self, path):
        game = Game(path)
        w, h = game.width, game.height
        ring = [p for p in range(w * h) if p // w in (0, h - 1) or p % w in (0, w - 1)]
        assert all(game._cells[p] == Cell.BORDER for p in ring)

    @each_valid_game
    def test_no_border_inside(self, path):
        game = Game(path)
        assert game._cells.count(Cell.BORDER) == 2 * (game.width + game.height) - 4

    def test_portal_links_known_values(self):
        """one_portal_pair: file indices 0 and 2 on a 3-wide grid -> padded ids 6 and 8."""
        game = Game(VALID_DIR / "one_portal_pair.horse")
        assert game._portal_links[6] == 8
        assert game._portal_links[8] == 6

    @each_valid_game
    def test_portal_links_match_file(self, path):
        game = Game(path)
        file_width = len(_file_rows(path)[0])
        expected = {}
        for a, b in _file_pairs(path):
            ia, ib = _padded_id(a, file_width), _padded_id(b, file_width)
            expected[ia], expected[ib] = ib, ia
        # Every other cell links to 0 (the top-left border corner): "no partner".
        assert {p: q for p, q in enumerate(game._portal_links) if q} == expected


# --------------------------------------------------------------------------- #
# Trailing comments and saving
# --------------------------------------------------------------------------- #
def _state(game: Game) -> tuple:
    """Everything that makes up a game, for comparing two of them."""
    return (
        game.width, game.height, bytes(game._cells), game._portal_links,
        game._horse_cells, game.budget, game.mode, game.comments,
    )


class TestComments:
    def test_comments_parsed(self):
        game = Game(VALID_DIR / "trailing_comments.horse")
        assert game.comments == ("A plain comment", "", " extra indent", "#double hash")

    @each_valid_game
    def test_comments_default_to_empty_tuple_without_hash_lines(self, path):
        has_hash = any(line.strip().startswith("#") for line in path.read_text().splitlines())
        assert bool(Game(path).comments) == has_hash


class TestSave:
    @pytest.mark.parametrize(
        "path",
        [*VALID_GAMES, *sorted(SOLVER_DIR.glob("*.horse"))],
        ids=lambda p: f"{p.parent.name}-{p.stem}",
    )
    def test_save_then_load_round_trips(self, path, tmp_path):
        game = Game(path)
        out = tmp_path / "saved.horse"
        game.save(out)
        assert _state(Game(out)) == _state(game)

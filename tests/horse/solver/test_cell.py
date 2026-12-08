"""Basic tests for horse.solver.cell."""
import pytest

from horse.solver.cell import Cell


@pytest.mark.parametrize(
    ("name", "weight", "char"),
    [
        ("GRASS", 1, "_"),
        ("HORSE", 1, "H"),
        ("PORTAL", 1, "O"),
        ("WATER", 0, "~"),
        ("WALL", 0, "I"),
        ("BORDER", 0, "."),
        ("CHERRY", 4, "c"),
        ("APPLE", 11, "a"),
        ("SWARM", -4, "b"),
    ],
)
def test_weight_and_char(name, weight, char):
    cell = Cell[name]
    assert cell.weight == weight
    assert cell.char == char


def test_values_are_unique():
    """Duplicate values silently turn a member into an alias of another."""
    assert len(Cell.__members__) == len(Cell)


def test_chars_are_unique():
    assert len(Cell.CHARS) == len(Cell)


def test_is_int():
    assert isinstance(Cell.HORSE, int)


def test_char_map_round_trips():
    for cell in Cell:
        assert Cell.CHAR_MAP[cell.char] is cell


def test_chars_matches_char_map():
    assert Cell.CHARS == frozenset(Cell.CHAR_MAP)


def test_lookup_tables_indexed_by_value():
    for cell in Cell:
        assert Cell.ID_MAP[cell] == cell.char
        assert Cell.WEIGHT_MAP[cell] == cell.weight

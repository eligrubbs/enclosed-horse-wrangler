from typing import TypeVar
from enum import IntEnum


T = TypeVar("T", bound="Cell")


def build_cell_tables(cls: type[T]) -> type[T]:
    """small decorator to build class-level types once at import as C-cached class attributes instead of @property ones."""
    cls.CHARS = frozenset(c.char for c in cls)
    cls.GAME_CHARS = frozenset(c.char for c in cls if not c.internal)
    cls.CHAR_MAP = {c.char: c for c in cls}
    cls.ID_MAP = "".join(c.char for c in cls)
    cls.WEIGHT_MAP = tuple(c.weight for c in cls)
    return cls


@build_cell_tables
class Cell(IntEnum):
    CHARS: frozenset[str]
    """All chars possible for representing a Cell."""
    GAME_CHARS: frozenset[str]
    """All chars valid for gameplay."""
    CHAR_MAP: dict[str, "Cell"]
    """From str to Cell."""
    ID_MAP: str
    """String of all chars. Use value of Cell to access corresponding one."""
    WEIGHT_MAP: tuple[int, ...]
    """tuple of all weights. Use value of Cell to access corresponding one."""
    
    weight: int
    char: str
    internal: bool


    def __new__(cls, v: int, w: int, c: str, i: bool = False) -> "Cell":
        obj = int.__new__(cls, v)
        obj._value_ = v
        obj.weight = w
        obj.char = c
        obj.internal = i
        return obj


    GRASS = (0, 1, "_")
    HORSE = (1, 1, "H")
    # Pairing logic is not in this class
    PORTAL = (2, 1, "O")

    WATER = (3, 0, "~")
    WALL = (4, 0, "I")
    BORDER = (5, 0, ".", True)
    """Sentinel border to enhance speed of internal game logic."""

    CHERRY = (6, 4, "c")
    APPLE = (7, 11, "a")
    SWARM = (8, -4, "b")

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
    barrier: bool
    """Blocks the horse: it can never stand here (water, pre-placed walls)."""
    internal: bool
    """Not part of the game, only the sentinel border. Reaching one means the horse escaped."""


    def __new__(cls, v: int, w: int, c: str, b: bool, i: bool) -> "Cell":
        obj = int.__new__(cls, v)
        obj._value_ = v
        obj.weight = w
        obj.char = c
        obj.barrier = b
        obj.internal = i
        return obj


    BORDER = (0, 0, ".", False, True)
    """Sentinel border to enhance speed of internal game logic."""
    GRASS = (1, 1, "_", False, False)
    HORSE = (2, 1, "H", False, False)
    # Pairing logic is not in this class
    PORTAL = (3, 1, "O", False, False)

    WATER = (4, 0, "~", True, False)
    WALL = (5, 0, "I", True, False)

    CHERRY = (6, 4, "c", False, False)
    APPLE = (7, 11, "a", False, False)
    BEES = (8, -4, "b", False, False)

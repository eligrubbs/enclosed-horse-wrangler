from enum import Enum


class GameMode(Enum):

    horses: int
    """Exactly this many H cells must be in the grid."""
    shared_area: bool
    """True: all horses must end up in one enclosure (scored once).
    False with 2 horses: each gets its own enclosure, and they must never meet."""
    equal_score: bool
    """The horses' enclosures must score exactly the same."""

    def __new__(cls, label: str, horses: int, shared_area: bool, equal_score: bool) -> "GameMode":
        obj = object.__new__(cls)
        obj._value_ = label
        obj.horses = horses
        obj.shared_area = shared_area
        obj.equal_score = equal_score
        return obj

    @classmethod
    def _missing_(cls, value: object) -> "GameMode | None":
        if isinstance(value, str):
            for mode in cls:
                if mode.value.lower() == value.strip().lower():
                    return mode
        return None

    REGULAR = ("Regular", 1, False, False)
    """One horse. Maximise its enclosure's score."""
    DIVORCE = ("Divorce", 2, False, True)
    """Two horses kept apart, enclosures of equal score. Maximise the sum."""
    BREAKUP = ("Breakup", 2, False, False)
    """Two horses kept apart. Maximise the sum of both enclosures."""
    LOVEBIRDS = ("Lovebirds", 2, True, False)
    """Two horses sharing one enclosure. Maximise its score (counted once)."""

"""Efficient game representation"""
import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

from horse.solver.cell import Cell


class GameFileError(ValueError):
    ...


@dataclass
class _ParsedGameData:
    """Internal data structure holding raw information about the game from the parser.
    
    Useful because validating already has to gather this stuff, but the extracted data is not
    in an efficient data structure. So, this intermediate one makes loading the info into the Grid
    easier.
    """

    width: int
    height: int
    cells: list[Cell]
    portal_pairs: set[tuple[int, int]]


class Grid:
    """Game Grid.
    
    Holds the representation for a game of enclosed.horse.
    """

    FILE_SUFFIX=".horse"
    """All acceptable game files must end in this suffix."""

    PORTAL_BREAK_STR="==="
    """This line is expected immediately after the grid. What follows is the portal list."""

    PORTAL_PAIR_REGEX=r"\((\d+),(\d+)\)"
    """Regex expression used when loading games to decipher what cells are portal pairs"""

    __slots__ = ("width", "height", "_cells", "_stride", "_height", "_portal_links")
    """Note: There is an internal representation that relies on a sentinel-padded Grid.
    
    This adds borders on the outsides so checking edge behavior is not a bounds check.

    All internal representations are prefixed with and underscore.    
    """

    def __init__(self, path: Path):
        """Create a game."""
        self.load_game_file(path)


    def _to_internal(self, idx: int) -> int:
        """Convert a client-facing Cell index into the index of our internal padded-grid Cell."""
        r, c = divmod(idx, self.width)
        return (r+1) * self._stride + (c + 1)

    def _to_external(self, p: int) -> int:
        """Convert an internal padded-grid Cell index to a client facing """
        r, c = divmod(p, self._stride)
        return (r-1) * self.width + (c-1)

    def _rc_to_internal(self, row: int, col: int) -> int:
        """Turn user passed (row, col) to internal padded Cell ID."""
        return (row + 1) * self._stride + (col + 1)

    def __getitem__(self, rc: tuple[int, int]) -> Cell:
        """The Cell at (row, col) as you would find it in the game file."""
        row, col = rc
        if not (0 <= row < self.height and 0 <= col < self.width):
            raise IndexError(f"({row}, {col}) is outside the {self.width}x{self.height} grid")
        return Cell(self._cells[self._rc_to_internal(row,col)])

    def __iter__(self) -> Iterator[Cell]:
        """Every Cell row by row, as in the game file (border excluded)."""
        for row in range(self.height):
            for col in range(self.width):
                yield self[row, col]

    def _init_grid(self, data: _ParsedGameData):
        """Take the internal game representation and instantiate this game."""
        w, h = data.width, data.height
        self.width, self.height = w, h
        self._stride = w + 2
        self._height = h + 2

        self._cells = bytearray( self._stride * self._height )
        
        for i in range(self.height):
            start = (i + 1) * self._stride + 1
            self._cells[start:start + w] = (
                data.cells[(w * i):(w * (i + 1))]
            )

        # implicitely the BORDER of top left corner
        links = [0] * len(self._cells)
        for portal_pair in data.portal_pairs:
            _1 = self._to_internal(portal_pair[0])
            _2 = self._to_internal(portal_pair[1])
            links[_1] = _2
            links[_2] = _1
        self._portal_links = tuple(links)

    def load_game_file(self, path: Path):
        """Fill the grid with the contents of one game file."""
        data: _ParsedGameData = self.validate_game_file(path)
        self._init_grid(data)
        return

    def validate_game_file(self, path: Path) -> _ParsedGameData:
        """Validate whether a game file is valid or not.
        
        Throws a GameFileError if not.
        """
        if path.suffix != self.FILE_SUFFIX:
            raise ValueError(f"Valid game files must end in {self.FILE_SUFFIX}")

        with open(path, 'r') as f:
            lines = f.readlines()

        # validating logic
        class ParseStage(IntEnum):
            GRID = 0
            PORTAL_BREAK = 1
            PORTALS = 2
        stage = ParseStage.GRID

        cells: list = []
        p_pairs: set[tuple[int, int]] = set()
        width, height = 0, 0
        horse_cell: int | None = None
        portal_cells_accounted_for, portal_cells, portals_seen_count = set(), set(), 0

        for i, line in enumerate(lines):
            _line = line.strip()

            if not _line:
                raise GameFileError("No empty lines allowed ever.")

            # Transition here, maybe
            if _line == self.PORTAL_BREAK_STR:
                if stage != ParseStage.GRID:
                    raise GameFileError("Expected only one Portal break, immediately after the Grid.")
                stage = ParseStage.PORTAL_BREAK
            elif stage == ParseStage.PORTAL_BREAK:
                stage = ParseStage.PORTALS

            match stage:
                case ParseStage.GRID:
                    if not Cell.GAME_CHARS.issuperset(_line):
                        raise GameFileError("Invalid Grid line. Contains Chars not valid for a Cell")
                    
                    if width == 0:
                        width = len(_line)
                    elif len(_line) != width:
                        raise GameFileError("Grid width must be consistent in all lines.")
    
                    maybe_horse = _line.find(Cell.HORSE.char)
                    if maybe_horse != -1:
                        if horse_cell is not None or _line.count(Cell.HORSE.char) > 1:
                            raise GameFileError("Two horses are not supported currently.")
                        horse_cell = (i * width) + maybe_horse

                    cells.extend(Cell.CHAR_MAP[x] for x in _line)
    
                    portals_seen_count += _line.count(Cell.PORTAL.char)
                    portal_cells.update(
                        [(i * width) + j for j, x in enumerate(_line) if x == Cell.PORTAL.char]
                    )

                case ParseStage.PORTAL_BREAK:
                    height = i

                case ParseStage.PORTALS:
                    match = re.fullmatch(self.PORTAL_PAIR_REGEX, _line)
                    if not match:
                        raise GameFileError(f"Expected portal definition to conform to pattern: {self.PORTAL_PAIR_REGEX}")

                    def _check_portal(portal_cell: int):
                        if portal_cell not in portal_cells:
                            raise GameFileError(f"Portal {portal_cell} not found in Grid, but provided in pair: {_line}")
                        if portal_cell in portal_cells_accounted_for:
                            raise GameFileError(f"Portal {portal_cell} already listed in a pair. This may include the same pair! {_line}")
                        return

                    p1 = int(match.group(1))
                    _check_portal(p1)
                    portal_cells_accounted_for.add(p1)
                    p2 = int(match.group(2))
                    _check_portal(p2)
                    portal_cells_accounted_for.add(p2)

                    p_pairs.add((p1, p2))
        
        if stage == ParseStage.GRID:
            if portal_cells:
                raise GameFileError(f"Grid has portals, so a {self.PORTAL_BREAK_STR} line and portal pairs are required.")
            height = len(lines)
        if horse_cell is None:
            raise GameFileError("Horse not found in Grid!")
        if height < 3:
            raise GameFileError(f"A valid horse game must be at least 3 Cells tall, not {height}.")
        if portals_seen_count % 2 != 0:
            raise GameFileError(f"There must be an even number of portal Cells, not {portals_seen_count}")
        if not portal_cells_accounted_for.issuperset(portal_cells):
            raise GameFileError("There are portal cells in the Grid not accounted for.")


        data = _ParsedGameData(
            width = width,
            height = height,
            cells = cells,
            portal_pairs = p_pairs
        )
        return data

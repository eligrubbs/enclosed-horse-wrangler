"""Efficient game representation"""
import re
from enum import IntEnum
from pathlib import Path

from horse.solver.cell import Cell


class GameFileError(ValueError):
    ...


class Grid:
    """Game grid."""

    FILE_SUFFIX=".horse"
    """All acceptable game files must end in this suffix."""

    PORTAL_BREAK_STR="==="
    """This line is expected immediately after the grid. What follows is the portal list."""

    PORTAL_PAIR_REGEX=r"\((\d+),(\d+)\)"
    """Regex expression used when loading games to decipher what cells are portal pairs"""

    __slots__ = ("width", "height", "cells")

    def __init__(self, width: int, height: int, cells: bytearray | None = None):
        """Create an empty grid."""
        if width <= 0:
            raise ValueError("width must be > 0")
        if height <= 0:
            raise ValueError("height must be > 0")

        self.width = width
        self.height = height
        # padding for border
        self.cells = cells if cells is not None else bytearray( (width+2) * (height+2) )


    def load_game(self, path: Path):
        """Fill the grid with the contents of one game file."""
        self.validate_game_file(path)

        return

    def validate_game_file(self, path: Path) -> bool:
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

                    for pc_str in match.groups():
                        portal_cell = int(pc_str)
                        if portal_cell not in portal_cells:
                            raise GameFileError(f"Portal {portal_cell} not found in Grid, but provided in pair: {_line}")
                        if portal_cell in portal_cells_accounted_for:
                            raise GameFileError(f"Portal {portal_cell} already listed in a pair. This may include the same pair! {_line}")
                        
                        portal_cells_accounted_for.add(portal_cell)
        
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
        return True

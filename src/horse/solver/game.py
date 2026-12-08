"""Efficient game representation"""
import re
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
        if path.suffix != self.FILE_SUFFIX:
            raise ValueError(f"Valid game files must end in {self.FILE_SUFFIX}")

        with open(path, 'r') as f:
            lines = f.readlines()

        # validating logic
        in_grid, width, height = True, 0, 0
        portal_cells_accounted_for, portal_cells, portals_seen_count = set(), set(), 0

        for i, line in enumerate(lines):
            _line = line.strip()

            if not _line:
                raise GameFileError("No empty lines allowed ever.")

            if _line == self.PORTAL_BREAK_STR:
                if i < 3:
                    raise GameFileError(f"A valid horse game must be at least 3 cells tall, not {height}.")
                if portals_seen_count % 2 != 0:
                    raise GameFileError(f"There must be an even number of portal Cells, not {portals_seen_count}")
                in_grid = False
                height = i
            elif in_grid:
                if not Cell.CHARS.issuperset(_line):
                    raise GameFileError("Invalid Grid line. Contains Chars not valid for a Cell")
                if width == 0:
                    width = len(_line)
                elif len(_line) != width:
                    raise GameFileError("Grid width must be consistent in all lines.")

                portals_seen_count += _line.count(Cell.PORTAL.char)
                portal_cells.update(
                    [(i * width) + j for j, x in enumerate(_line) if x == Cell.PORTAL.char]
                )
            else:
                match = re.match(self.PORTAL_PAIR_REGEX, _line)
                if not match:
                    raise GameFileError(f"Expected portal definition to conform to pattern: {self.PORTAL_PAIR_REGEX}")

                for pc_str in match.groups():
                    portal_cell = int(pc_str)
                    if portal_cell not in portal_cells:
                        raise GameFileError(f"Portal {portal_cell} not found in Grid, but provided in pair: {_line}")
                    if portal_cell in portal_cells_accounted_for:
                        raise GameFileError(f"Portal {portal_cell} already listed in a pair. This may include the same pair! {_line}")
                    
                    portal_cells_accounted_for.add(portal_cell)

        break_line = [i for i, x in enumerate(lines) if x == self.PORTAL_BREAK_STR]

        return

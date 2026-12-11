"""Efficient game representation"""
import re
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

from horse.solver.cell import Cell
from horse.solver.mode import GameMode


class GameFileError(ValueError):
    ...


@dataclass
class _ParsedGameData:
    """Internal data structure holding raw information about the game from the parser.

    Everything is already in the padded layout: width/height include the border,
    and every index is a padded cell id.
    
    Useful because validating already has to gather this stuff, but the extracted data is not
    in an efficient data structure. So, this intermediate one makes loading the info into the Game
    easier.
    """

    width: int
    height: int
    cells: list[Cell]
    portal_pairs: set[tuple[int, int]]
    horse_cells: set[int]
    budget: int
    mode: GameMode
    comments: tuple[str, ...]


class Game:
    """An enclosed.horse game: the grid, its portals, horses, budget and mode."""

    FILE_SUFFIX=".horse"
    """All acceptable game files must end in this suffix."""

    HEADER_REGEX=r"([A-Za-z][A-Za-z ]*):\s*(.*)"
    """A `Key: value` line. These follow the grid and come before any portal pair."""

    REQUIRED_HEADERS=("budget", "mode")
    """Every game file must set each of these exactly once (keys ignore case)."""

    PORTAL_PAIR_REGEX=r"\((\d+),(\d+)\)"
    """Regex expression used when loading games to decipher what cells are portal pairs"""

    # The grid is sentinel-padded: a ring of BORDER cells surrounds the game.
    # This adds borders on the outsides so checking edge behavior is not a bounds check.
    # width, height and every cell id include that border. Game files leave it out;
    # the parser is the only place that translates.
    # All internal representations are prefixed with an underscore.
    __slots__ = (
        "width",
        "height",
        "budget",
        "mode",
        "comments",
        "_cells",
        "_portal_links",
        "_horse_cells",
        "_open_cells"
    )

    width: int
    """width of grid with sentinel border included."""

    height: int
    """height of grid with sentinel border included."""

    budget: int
    """number of walls specified."""

    mode: GameMode
    """game mode specified."""

    comments: tuple[str, ...]
    """trailing `#` lines of the file, each without its `#` and one following space."""

    _cells: bytearray
    """list of Cell types. Represenation includes Sentinel Border."""

    _portal_links: tuple[int, ...]
    """the corresponding cell ID index has a non-zero value if it is a portal, and it points to the cell ID of the linked portal"""

    _horse_cells: tuple[int] | tuple[int, int]
    """tuple of cell IDs where horses are. sorted ascending. At most 2 horses, depends on game mode."""

    _open_cells: tuple[int, ...]
    """cells which a horse can stand on - GRASS, BEES, PORTAL, etc. - sorted ascending. Border and barriers excluded."""


    def __init__(self, path: Path):
        """Create a game."""
        self._load_game_file(path)


    def __getitem__(self, rc: tuple[int, int]) -> Cell:
        """The Cell at padded (row, col). Row 0 and col 0 are border."""
        row, col = rc
        if not (0 <= row < self.height and 0 <= col < self.width):
            raise IndexError(f"({row}, {col}) is outside the {self.width}x{self.height} grid")
        return Cell(self._cells[row * self.width + col])

    # Not iterable, on purpose. Without this line Python would fall back to calling
    # __getitem__(0), (1), ... and fail with a confusing unpacking error.
    __iter__ = None

    def _init_grid(self, data: _ParsedGameData):
        """Take the internal game representation and instantiate this game."""
        self.width, self.height = data.width, data.height
        self.budget, self.mode = data.budget, data.mode
        self.comments = data.comments
        self._cells = bytearray(data.cells)

        # id 0 is the top-left border corner.
        # Benefit of sentinel represenation! 0 for checking things, not -1 (less clean imo).
        links = [0] * len(self._cells)
        for a, b in data.portal_pairs:
            links[a], links[b] = b, a
        self._portal_links = tuple(links)

        match sorted(data.horse_cells):
            case [h]:
                self._horse_cells = (h,)
            case [a, b]:
                self._horse_cells = (a, b)
            case horses:
                raise GameFileError(f"Expected 1 or 2 horses, not {len(horses)}.")

        # The only place barrier and internal are combined.
        self._open_cells = tuple(
            p for p, c in enumerate(self._cells)
            if not Cell(c).barrier and not Cell(c).internal
        )

    def _is_border(self, p: int) -> bool:
        return self._cells[p] == Cell.BORDER

    def _neighbours(self, p: int) -> list[int]:
        """Cells the horse can step to from p: 4-adjacent plus portal partner.

        Barriers are left out. Border cells are kept: stepping onto one means escaping,
        and each caller decides what that means.
        """
        w = self.width
        out = [q for q in (p - 1, p + 1, p - w, p + w) if not Cell(self._cells[q]).barrier]
        partner = self._portal_links[p]
        if partner and partner not in out:  # paired portals can also be adjacent
            out.append(partner)
        return out

    def _reach(self, start: int, through_grass: bool) -> set[int]:
        """Cells reachable from start without leaving the grid.

        through_grass=False: grass blocks too, so this is what no wall placement can cut.
        through_grass=True:  only barriers block, so this is the most any placement allows.
        """
        seen = {start}
        stack = [start]
        while stack:
            for q in self._neighbours(stack.pop()):
                if q in seen or self._is_border(q) or (not through_grass and self._can_wall(q)):
                    continue
                seen.add(q)
                stack.append(q)
        return seen

    def _check_horses(self):
        """Two-horse modes: kept-apart horses must be separable, sharing ones joinable."""
        if len(self._horse_cells) == 1:
            return
        a, b = self._horse_cells
        # Shown to a person, so report file positions (no border).
        (r1, c1), (r2, c2) = self._to_rc(a), self._to_rc(b)
        where = f"Horses at ({r1 - 1}, {c1 - 1}) and ({r2 - 1}, {c2 - 1})"
        if self.mode.shared_area:
            if b not in self._reach(a, through_grass=True):
                raise GameFileError(
                    f"{where} can never reach each other, but {self.mode.value} needs one shared enclosure."
                )
        elif b in self._reach(a, through_grass=False):
            raise GameFileError(f"{where} can always reach each other, no wall can separate them.")

    def _can_wall(self, p: int) -> bool:
        """Can a wall be placed on p. Only grass can hold one."""
        return self._cells[p] == Cell.GRASS

    def _weight(self, p: int) -> int:
        return Cell.WEIGHT_MAP[self._cells[p]]

    def _to_rc(self, p: int) -> tuple[int, int]:
        return divmod(p, self.width)

    def _to_file_idx(self, p: int) -> int:
        """A padded cell id as a flat file index (no border). Inverse of the parser's translation."""
        r, c = self._to_rc(p)
        return (r - 1) * (self.width - 2) + (c - 1)

    def save(self, path: Path):
        """Write this game as a game file that loads back to an equal game."""
        w = self.width
        lines = [
            "".join(Cell(self._cells[r * w + c]).char for c in range(1, w - 1))
            for r in range(1, self.height - 1)
        ]
        lines.append(f"Budget: {self.budget}")
        lines.append(f"Mode: {self.mode.value}")
        # Each pair once, from its lower id: enumerate order also sorts by first index.
        lines.extend(
            f"({self._to_file_idx(p)},{self._to_file_idx(q)})"
            for p, q in enumerate(self._portal_links) if q > p
        )
        lines.extend(f"# {c}" if c else "#" for c in self.comments)
        Path(path).write_text("\n".join(lines) + "\n")

    def _load_game_file(self, path: Path):
        """Fill the grid with the contents of one game file."""
        data: _ParsedGameData = self._validate_game_file(path)
        self._init_grid(data)
        self._check_horses()

    def _validate_game_file(self, path: Path) -> _ParsedGameData:
        """Validate whether a game file is valid or not.
        
        Throws a GameFileError if not.
        """
        if path.suffix != self.FILE_SUFFIX:
            raise ValueError(f"Valid game files must end in {self.FILE_SUFFIX}")

        with open(path, 'r') as f:
            lines = f.readlines()

        # validating logic. Sections, in order: grid rows, `Key: value` headers, portal pairs,
        # then `#` comments. Comments are last so a `#` line never needs to be told apart from the rest.
        class ParseStage(IntEnum):
            GRID = 0
            HEADERS = 1
            PORTALS = 2
            COMMENTS = 3
        stage = ParseStage.GRID

        cells: list = []
        p_pairs: set[tuple[int, int]] = set()
        width, height = 0, 0
        horse_cells: set[int] = set()
        portal_cells_accounted_for: set[int] = set()
        portal_cells: set[int] = set()
        headers: dict[str, str] = {}
        comments: list[str] = []
        seen_blank = False  # blank lines are only fine at the very end, after the comments

        for line_no, line in enumerate(lines, start=1):
            _line = line.strip()

            if stage == ParseStage.COMMENTS:
                if not _line:
                    seen_blank = True
                    continue
                if seen_blank or not _line.startswith("#"):
                    raise GameFileError(f"Line {line_no}: only comments may follow a comment")
            elif not _line:
                raise GameFileError("No empty lines allowed ever.")

            if _line.startswith("#"):
                stage = ParseStage.COMMENTS
                text = _line[1:]
                comments.append(text[1:] if text.startswith(" ") else text)
                continue

            header = re.fullmatch(self.HEADER_REGEX, _line)

            if stage == ParseStage.GRID and not header:
                if not Cell.GAME_CHARS.issuperset(_line):
                    raise GameFileError("Invalid Grid line. Contains Chars not valid for a Cell")

                if width == 0:
                    width = len(_line)
                elif len(_line) != width:
                    raise GameFileError("Grid width must be consistent in all lines.")

                # Padded id of this row's first game cell (row height+1, col 1).
                row_start = (height + 1) * (width + 2) + 1
                height += 1

                horse_cells.update(row_start + j for j, x in enumerate(_line) if x == Cell.HORSE.char)

                cells.append(Cell.BORDER)
                cells.extend(Cell.CHAR_MAP[x] for x in _line)
                cells.append(Cell.BORDER)

                portal_cells.update(
                    row_start + j for j, x in enumerate(_line) if x == Cell.PORTAL.char
                )

            elif header:
                if stage == ParseStage.PORTALS:
                    raise GameFileError(f"Headers must come before portal pairs: {_line}")
                stage = ParseStage.HEADERS
                key, value = header.group(1).strip().lower(), header.group(2).strip()
                if key not in self.REQUIRED_HEADERS:
                    raise GameFileError(f"Unknown header {header.group(1)!r}. Expected one of {self.REQUIRED_HEADERS}.")
                if key in headers:
                    raise GameFileError(f"Header {header.group(1)!r} given more than once.")
                headers[key] = value

            else:
                stage = ParseStage.PORTALS
                match = re.fullmatch(self.PORTAL_PAIR_REGEX, _line)
                if not match:
                    raise GameFileError(f"Expected portal definition to conform to pattern: {self.PORTAL_PAIR_REGEX}")

                def _check_portal(file_idx: int) -> int:
                    """Translate a file index (no border) to a padded id, and check it."""
                    r, c = divmod(file_idx, width)
                    portal_cell = (r + 1) * (width + 2) + (c + 1)
                    if portal_cell not in portal_cells:
                        raise GameFileError(f"Portal {file_idx} not found in Grid, but provided in pair: {_line}")
                    if portal_cell in portal_cells_accounted_for:
                        raise GameFileError(f"Portal {file_idx} already listed in a pair. This may include the same pair! {_line}")
                    return portal_cell

                p1 = _check_portal(int(match.group(1)))
                portal_cells_accounted_for.add(p1)
                p2 = _check_portal(int(match.group(2)))
                portal_cells_accounted_for.add(p2)

                p_pairs.add((p1, p2))

        if height < 3:
            raise GameFileError(f"A valid horse game must be at least 3 Cells tall, not {height}.")
        for key in self.REQUIRED_HEADERS:
            if key not in headers:
                raise GameFileError(f"Missing header {key.capitalize()!r}, e.g. 'Budget: 7' / 'Mode: Regular'.")
        if not headers["budget"].isdigit():
            raise GameFileError(f"Budget must be a whole number >= 0, not {headers['budget']!r}.")
        budget = int(headers["budget"])
        try:
            mode = GameMode(headers["mode"])
        except ValueError:
            raise GameFileError(
                f"Unknown mode {headers['mode']!r}. Expected one of {[m.value for m in GameMode]}."
            ) from None
        if not horse_cells:
            raise GameFileError("Horse not found in Grid!")
        if len(horse_cells) != mode.horses:
            raise GameFileError(
                f"Mode {mode.value} needs {mode.horses} horse(s), but the Grid has {len(horse_cells)}."
            )
        if len(portal_cells) % 2 != 0:
            raise GameFileError(f"There must be an even number of portal Cells, not {len(portal_cells)}")
        if not portal_cells_accounted_for.issuperset(portal_cells):
            raise GameFileError("There are portal cells in the Grid not accounted for.")

        # Close the padding: a border row above and below.
        width, height = width + 2, height + 2
        cells = [Cell.BORDER] * width + cells + [Cell.BORDER] * width

        data = _ParsedGameData(
            width = width,
            height = height,
            cells = cells,
            portal_pairs = p_pairs,
            horse_cells = horse_cells,
            budget = budget,
            mode = mode,
            comments = tuple(comments),
        )
        return data

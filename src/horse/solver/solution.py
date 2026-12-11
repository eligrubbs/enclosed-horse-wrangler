"""A placement of walls for a game: checking it, and reading and writing `.solution` files."""
import re
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

from horse.solver.cell import Cell
from horse.solver.game import Game


class SolutionFileError(ValueError):
    ...


def solution_path(game_path: Path) -> Path:
    """The solution file that goes with a game file: `x.horse` becomes `x.horse.solution`."""
    game_path = Path(game_path)
    return game_path.with_name(game_path.name + Solution.FILE_SUFFIX)


def flood_fill(game: Game, horse: int, walls: set[int]) -> set[int] | None:
    """Cells the horse can reach given extra walls, or None if it reaches the border."""
    seen = {horse}
    queue = deque(seen)
    while queue:
        p = queue.popleft()
        for q in game._neighbours(p):
            if q in seen or q in walls:
                continue
            if game._is_border(q):
                return None
            seen.add(q)
            queue.append(q)
    return seen


@dataclass(frozen=True)
class Solution:
    """An enclosure, in padded (row, col): add 1 to each to compare with the game file."""

    FILE_SUFFIX = ".solution"
    """Appended to the game file's full name, e.g. `x.horse.solution`."""

    WALL_CHAR = "X"
    """Marks a placed wall in the grid of a solution file."""

    walls: tuple[tuple[int, int], ...]
    areas: tuple[frozenset[tuple[int, int]], ...]
    """One per enclosure, in horse order (top-left horse first). Lovebirds has one."""
    scores: tuple[int, ...]
    """Score of each area, same order."""
    optimal: bool
    """False if the solver stopped at its time limit with a good, but unproven, answer.

    Also False for a solution built from walls (`from_walls`, `load`): nothing is known
    about whether a better one exists.
    """
    comments: tuple[str, ...] = ()
    """trailing `#` lines of the file, each without its `#` and one following space."""

    @property
    def enclosed(self) -> frozenset[tuple[int, int]]:
        """Every enclosed cell, all areas together."""
        return frozenset().union(*self.areas)

    @property
    def score(self) -> int:
        """The game's score: the sum over areas (a shared area counts once)."""
        return sum(self.scores)

    @classmethod
    def from_walls(
        cls,
        game: Game,
        walls: Iterable[tuple[int, int]],
        comments: tuple[str, ...] = (),
    ) -> "Solution":
        """Check walls (padded (row, col)) against the game and work out areas and scores.

        Raises SolutionFileError if a wall can't go where it is, the budget is exceeded,
        a horse escapes, or the mode's rules fail. `optimal` is False: walls alone
        can't say whether a better placement exists.
        """
        wall_ids: set[int] = set()
        for r, c in walls:
            # Shown to a person, so report file positions (no border).
            where = f"({r - 1}, {c - 1})"
            if not (0 <= r < game.height and 0 <= c < game.width):
                raise SolutionFileError(f"Wall at {where} is outside the grid.")
            p = r * game.width + c
            if not game._can_wall(p):
                raise SolutionFileError(f"Wall at {where} is on a cell that cannot hold a wall.")
            if p in wall_ids:
                raise SolutionFileError(f"Wall at {where} is placed more than once.")
            wall_ids.add(p)

        if len(wall_ids) > game.budget:
            raise SolutionFileError(f"{len(wall_ids)} walls placed, but the budget is {game.budget}.")

        mode = game.mode
        horses = game._horse_cells
        groups = (horses[:1],) if mode.shared_area else tuple((h,) for h in horses)
        areas: list[set[int]] = []
        for group in groups:
            area = flood_fill(game, group[0], wall_ids)
            if area is None:
                raise SolutionFileError("A horse can escape.")
            areas.append(area)

        if mode.shared_area:
            if not set(horses) <= areas[0]:
                raise SolutionFileError(f"{mode.value} needs the horses in one shared area.")
        elif len(areas) == 2 and areas[0] & areas[1]:
            raise SolutionFileError(f"{mode.value} needs the horses in separate areas.")

        scores = tuple(sum(game._weight(p) for p in area) for area in areas)
        if mode.equal_score and len(set(scores)) > 1:
            raise SolutionFileError(f"Areas must score the same, got {scores}.")

        return cls(
            walls=tuple(sorted(game._to_rc(p) for p in wall_ids)),
            areas=tuple(frozenset(game._to_rc(p) for p in area) for area in areas),
            scores=scores,
            optimal=False,
            comments=tuple(comments),
        )

    @classmethod
    def load(cls, path: Path, game: Game) -> "Solution":
        """Read a solution file for this game. Raises SolutionFileError if it is not valid."""
        path = Path(path)
        if not path.name.endswith(cls.FILE_SUFFIX):
            raise SolutionFileError(f"Valid solution files must end in {cls.FILE_SUFFIX}")

        lines = path.read_text().splitlines()

        class ParseStage(IntEnum):
            GRID = 0
            HEADERS = 1
            COMMENTS = 2
        stage = ParseStage.GRID

        rows: list[str] = []
        headers: dict[str, str] = {}
        comments: list[str] = []
        seen_blank = False  # blank lines are only fine at the very end, after the comments
        allowed = Cell.GAME_CHARS | {cls.WALL_CHAR}

        for line_no, line in enumerate(lines, start=1):
            _line = line.strip()

            if stage == ParseStage.COMMENTS:
                if not _line:
                    seen_blank = True
                    continue
                if seen_blank or not _line.startswith("#"):
                    raise SolutionFileError(f"Line {line_no}: only comments may follow a comment")
            elif not _line:
                raise SolutionFileError("No empty lines allowed ever.")

            if _line.startswith("#"):
                stage = ParseStage.COMMENTS
                text = _line[1:]
                comments.append(text[1:] if text.startswith(" ") else text)
                continue

            header = re.fullmatch(Game.HEADER_REGEX, _line)
            if header:
                stage = ParseStage.HEADERS
                key, value = header.group(1).strip().lower(), header.group(2).strip()
                if key != "score":
                    raise SolutionFileError(f"Unknown header {header.group(1)!r}. Expected 'Score'.")
                if key in headers:
                    raise SolutionFileError(f"Header {header.group(1)!r} given more than once.")
                headers[key] = value
            elif stage != ParseStage.GRID:
                raise SolutionFileError(f"Line {line_no}: grid rows must come before headers")
            else:
                if not allowed.issuperset(_line):
                    raise SolutionFileError("Invalid Grid line. Contains Chars not valid for a Cell")
                rows.append(_line)

        # The game's size without its border ring.
        width, height = game.width - 2, game.height - 2
        if len(rows) != height:
            raise SolutionFileError(f"Grid height is {len(rows)}, but the game's is {height}.")
        if any(len(row) != width for row in rows):
            raise SolutionFileError(f"Grid width must be {width}, the game's, in every line.")
        if "score" not in headers:
            raise SolutionFileError("Missing header 'Score', e.g. 'Score: 12'.")
        # Bees can make a score negative, so a leading '-' is allowed.
        if not re.fullmatch(r"-?\d+", headers["score"]):
            raise SolutionFileError(f"Score must be a whole number, not {headers['score']!r}.")

        walls: list[tuple[int, int]] = []
        for r, row in enumerate(rows):
            for c, char in enumerate(row):
                cell = game[r + 1, c + 1]
                if char == cls.WALL_CHAR:
                    if cell != Cell.GRASS:
                        raise SolutionFileError(
                            f"Wall at ({r}, {c}) is on {cell.char!r}, but walls only go on grass."
                        )
                    walls.append((r + 1, c + 1))
                elif char != cell.char:
                    raise SolutionFileError(
                        f"Cell ({r}, {c}) is {char!r}, but the game has {cell.char!r}."
                    )

        solution = cls.from_walls(game, walls, tuple(comments))
        if int(headers["score"]) != solution.score:
            raise SolutionFileError(
                f"Score {headers['score']} does not match the walls, which score {solution.score}."
            )
        return solution

    def grid_lines(self, game: Game) -> list[str]:
        """The game's grid without its border, with `WALL_CHAR` on each placed wall."""
        w = game.width
        walls = set(self.walls)
        return [
            "".join(
                self.WALL_CHAR if (r, c) in walls else Cell(game._cells[r * w + c]).char
                for c in range(1, w - 1)
            )
            for r in range(1, game.height - 1)
        ]

    def save(self, path: Path, game: Game):
        """Write this solution as a solution file that loads back to an equal solution."""
        lines = self.grid_lines(game)
        lines.append(f"Score: {self.score}")
        lines.extend(f"# {c}" if c else "#" for c in self.comments)
        Path(path).write_text("\n".join(lines) + "\n")

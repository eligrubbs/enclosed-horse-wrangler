"""Translate enclose.horse API levels into `.horse` game text. No network access."""
import base64
import re
import unicodedata
from dataclasses import dataclass

from horse.solver.mode import GameMode

SITE_URL = "https://enclose.horse"

KINDS = ("daily", "weekly", "bonus", "community")

TILE_CHARS = {
    ".": "_", "~": "~", "H": "H", "U": "H", "C": "c", "G": "a", "S": "b", "W": "I",
}
"""Site map character -> `.horse` grid character."""

PORTAL_CHARS = frozenset("0123456789abcdefghijklmnopqrstuvwxyz")
"""The site's parser only reads `0-9` and `a-z` as portal channels (36 in all). Any other
character, uppercase letters included, it silently treats as grass."""

UNSUPPORTED_CHARS = {"K": "lava gate", "P": "pressure pad"}

BONUS_MODES = {
    None: GameMode.REGULAR,
    "lovebirds": GameMode.LOVEBIRDS,
    "loversquarrel": GameMode.BREAKUP,
    "bitterdivorce": GameMode.DIVORCE,
}
UNSUPPORTED_BONUS_TYPES = ("costlywalls", "lavagates")

SLUG_MAX = 40
BONUS_SUFFIX = " bonus"


class UnsupportedLevel(Exception):
    """The level uses a mode or tile the solver doesn't support."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class SiteLevel:
    """A puzzle as the site describes it."""

    id: str
    kind: str
    number: int
    date: str
    name: str
    creator: str
    map: str
    budget: int
    bonus_type: str | None
    optimal_score: int | None
    parent_id: str | None = None

    @classmethod
    def from_json(cls, raw: dict, kind: str, parent: "SiteLevel | None" = None) -> "SiteLevel":
        """Build a level from an archive item, `/daily`, `/weekly` or `/daily/bonus` response.

        A bonus response has no number, date or name of its own, so `parent` (the daily it
        belongs to) supplies them. The name is "<parent name> bonus". A community level (the
        page's `__LEVEL__` or `/levels/<id>`) has no number, date or optimal score: they become
        0, "" and None. Its `bonusType` describes its bonus, so the level itself plays Regular.
        """
        if kind not in KINDS:
            raise ValueError(f"Unknown kind {kind!r}, expected one of {KINDS}.")

        if kind == "bonus" and parent is not None:
            number, date = parent.number, parent.date
            name = f"{parent.name}{BONUS_SUFFIX}"
            creator = parent.creator
            parent_id = parent.id
        elif kind == "community":
            number, date = 0, ""
            name = raw.get("name") or ""
            creator = raw.get("creatorName") or ""
            parent_id = None
        else:
            number = _first(raw, "number", "dayNumber", "weekNumber")
            date = _first(raw, "date", "dailyDate", "weeklyDate")
            if number is None or date is None:
                raise ValueError("Level has no number or date; a bonus needs its parent daily.")
            name = raw.get("name") or ""
            creator = raw.get("creatorName") or ""
            parent_id = None

        return cls(
            id=raw["id"],
            kind=kind,
            number=int(number),
            date=date,
            name=name,
            creator=creator,
            map=raw["map"],
            budget=int(raw["budget"]),
            bonus_type=raw.get("bonusType"),
            optimal_score=raw.get("optimalScore"),
            parent_id=parent_id,
        )


def _first(raw: dict, *keys: str):
    for key in keys:
        if raw.get(key) is not None:
            return raw[key]
    return None


def level_mode(level: SiteLevel) -> GameMode:
    """The game mode. Only a bonus puzzle uses its `bonusType`: a daily or weekly always
    plays Regular, and its `bonusType` describes the bonus round."""
    if level.kind != "bonus":
        return GameMode.REGULAR
    if level.bonus_type in UNSUPPORTED_BONUS_TYPES:
        raise UnsupportedLevel(f"Bonus type {level.bonus_type!r} is not supported.")
    if level.bonus_type not in BONUS_MODES:
        raise UnsupportedLevel(f"Unknown bonus type {level.bonus_type!r}.")
    return BONUS_MODES[level.bonus_type]


def to_game_text(level: SiteLevel) -> str:
    """The level as `.horse` file text, ending with the source comments."""
    mode = level_mode(level)
    rows = level.map.strip().split("\n")
    cols = len(rows[0])
    if any(len(row) != cols for row in rows):
        raise ValueError("Map rows are not all the same length.")

    out_rows: list[str] = []
    channels: dict[str, list[int]] = {}
    for r, row in enumerate(rows):
        out = []
        for c, ch in enumerate(row):
            if ch in TILE_CHARS:
                out.append(TILE_CHARS[ch])
            elif ch in UNSUPPORTED_CHARS:
                raise UnsupportedLevel(f"Tile {ch!r} ({UNSUPPORTED_CHARS[ch]}) is not supported.")
            elif ch in PORTAL_CHARS:
                channels.setdefault(ch, []).append(r * cols + c)
                out.append("O")
            else:
                raise ValueError(f"Unknown map character {ch!r} at row {r}, column {c}.")
        out_rows.append("".join(out))

    pairs = []
    for ch, cells in channels.items():
        if len(cells) != 2:
            raise ValueError(f"Portal {ch!r} appears {len(cells)} times, expected exactly 2.")
        pairs.append((cells[0], cells[1]))
    pairs.sort()

    lines = [
        *out_rows,
        f"Budget: {level.budget}",
        f"Mode: {mode.value}",
        *(f"({a},{b})" for a, b in pairs),
        f"# source: {SITE_URL}",
        f"# kind: {level.kind}",
        f"# id: {level.id}",
        f"# number: {level.number}",
        f"# date: {level.date}",
        f"# name: {level.name}",
        f"# creator: {level.creator}",
        f"# optimal score: {level.optimal_score}",
        f"# url: {SITE_URL}/play/{level.id}",
    ]
    return "\n".join(lines) + "\n"


def slugify(text: str, max_len: int = SLUG_MAX) -> str:
    """Lowercase ASCII words joined by `-`, cut to `max_len` characters. Empty becomes "untitled"."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = "-".join(re.findall(r"[a-z0-9]+", ascii_text.lower()))[:max_len].strip("-")
    return slug or "untitled"


def game_filename(level: SiteLevel) -> str:
    """`NNNN_YYYY-MM-DD_slug.horse` (daily, bonus) or `NNN_YYYY-MM-DD_slug.horse` (weekly).

    A bonus slug always ends in `-bonus`, so it never collides with its daily's file.
    """
    if level.kind == "weekly":
        number = f"{level.number:03d}"
    else:
        number = f"{level.number:04d}"
    if level.kind == "bonus":
        base = level.name.removesuffix(BONUS_SUFFIX)
        slug = f"{slugify(base, SLUG_MAX - len('-bonus'))}-bonus"
    else:
        slug = slugify(level.name)
    return f"{number}_{level.date}_{slug}.horse"


def decode_wall_data(b64: str, rows: int, cols: int) -> list[int]:
    """Site indices of the walls in a submission's `wallData` (row-major bitmask, high bit first)."""
    # The site can leave out trailing all-zero base64 characters (and the `=` padding), so pad
    # the text back to the length the grid needs before decoding.
    nbytes = (rows * cols + 7) // 8
    b64 = b64.rstrip("=").ljust(-(-nbytes * 4 // 3), "A")
    raw = base64.b64decode(b64 + "=" * (-len(b64) % 4))
    return [i for i in range(rows * cols) if raw[i // 8] >> (7 - i % 8) & 1]


def site_index_to_cell(i: int, cols: int) -> tuple[int, int]:
    """Site flat index to a padded `(row, col)`."""
    return i // cols + 1, i % cols + 1


def cell_to_site_index(cell: tuple[int, int], cols: int) -> int:
    """Padded `(row, col)` to a site flat index."""
    r, c = cell
    return (r - 1) * cols + (c - 1)

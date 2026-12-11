"""Tests for horse.scraper.translate. Offline: every input is a JSON file in ./fixtures."""
import json
import re
from pathlib import Path

import pytest

from horse.scraper.translate import (
    SiteLevel,
    UnsupportedLevel,
    cell_to_site_index,
    decode_wall_data,
    game_filename,
    site_index_to_cell,
    slugify,
    to_game_text,
)
from horse.solver.cell import Cell
from horse.solver.game import Game
from horse.solver.mode import GameMode
from horse.solver.solution import Solution
from horse.solver.solver import solve

FIXTURES = Path(__file__).parent / "fixtures"

CHAR_TABLE = {
    ".": Cell.GRASS, "~": Cell.WATER, "H": Cell.HORSE, "U": Cell.HORSE, "C": Cell.CHERRY,
    "G": Cell.APPLE, "S": Cell.BEES, "W": Cell.WALL,
}


def load_json(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def boot_entry(daily_id: str) -> dict:
    """A daily from the boot list. It has no map, so give it an empty one to stand as a parent."""
    entry = next(d for d in load_json("boot")["dailyLevels"] if d["id"] == daily_id)
    return {**entry, "map": "", "budget": 0}


def parent_daily(daily_id: str) -> SiteLevel:
    return SiteLevel.from_json(boot_entry(daily_id), "daily")


def level(name: str) -> SiteLevel:
    """Every fixture as a SiteLevel."""
    if name.startswith("bonus_"):
        parent = {"bonus_divorce": "umOW_Q", "bonus_lovebirds": "hmSdF4", "bonus_breakup": "aw6oa2"}[name]
        return SiteLevel.from_json(load_json(name), "bonus", parent_daily(parent))
    kind = "weekly" if name.startswith("weekly") else "daily"
    return SiteLevel.from_json(load_json(name), kind)


def game_from(lv: SiteLevel, tmp_path: Path) -> Game:
    path = tmp_path / game_filename(lv)
    path.write_text(to_game_text(lv))
    return Game(path)


TRANSLATABLE = [
    "daily_0001", "daily_0346", "weekly_latest", "many_portals",
    "bonus_divorce", "bonus_lovebirds", "bonus_breakup",
]
SOLVABLE = ["daily_0001", "bonus_divorce", "bonus_lovebirds", "bonus_breakup"]


@pytest.mark.parametrize("name", TRANSLATABLE)
def test_fixture_loads_and_cells_match(name, tmp_path):
    lv = level(name)
    game = game_from(lv, tmp_path)
    rows = lv.map.split("\n")
    assert (game.height, game.width) == (len(rows) + 2, len(rows[0]) + 2)
    assert game.budget == lv.budget
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            cell = game[r + 1, c + 1]
            if ch in CHAR_TABLE:
                assert cell == CHAR_TABLE[ch], (r, c, ch)
            else:
                assert cell == Cell.PORTAL, (r, c, ch)


@pytest.mark.parametrize("name", TRANSLATABLE)
def test_portal_pairs_match(name):
    lv = level(name)
    rows = lv.map.split("\n")
    cols = len(rows[0])
    expected = {}
    for i, ch in enumerate("".join(rows)):
        if ch.isalnum() and ch not in "HUCGSW":
            expected.setdefault(ch, []).append(i)
    text = to_game_text(lv)
    pairs = [tuple(map(int, m)) for m in re.findall(r"^\((\d+),(\d+)\)$", text, re.M)]
    assert pairs == sorted(tuple(v) for v in expected.values())
    assert all(a < cols * len(rows) and b < cols * len(rows) for a, b in pairs)


def test_more_than_ten_pairs(tmp_path):
    lv = level("many_portals")
    game = game_from(lv, tmp_path)
    assert len(re.findall(r"^\(\d+,\d+\)$", to_game_text(lv), re.M)) == 13
    # (0,11) is channel z's first cell; its partner is (7,0).
    assert game._portal_links[1 * game.width + 12] == 8 * game.width + 1


def test_unpaired_portal_raises():
    with pytest.raises(ValueError, match="'z' appears 1 times"):
        to_game_text(level("unpaired_portal"))


def test_comments_present(tmp_path):
    game = game_from(level("daily_0001"), tmp_path)
    assert game.comments[:3] == ("source: https://enclose.horse", "kind: daily", "id: E03KkY")
    assert "optimal score: 68" in game.comments
    assert "name: Inspiration" in game.comments


def with_map(lv: SiteLevel, text: str, **kw) -> SiteLevel:
    return SiteLevel(**{**lv.__dict__, "map": text, **kw})


@pytest.mark.parametrize("tile", ["K", "P"])
def test_lava_tiles_unsupported(tile):
    lv = level("daily_0001")
    with pytest.raises(UnsupportedLevel):
        to_game_text(with_map(lv, lv.map.replace("~", tile, 1)))


def test_other_uppercase_is_rejected():
    # The site reads it as grass, so refuse rather than guess.
    lv = level("daily_0001")
    with pytest.raises(ValueError, match="Unknown map character"):
        to_game_text(with_map(lv, lv.map.replace("~", "Q", 1)))


def test_costlywalls_unsupported():
    bonus = {"id": "x", "map": "H.", "budget": 1, "bonusType": "costlywalls", "optimalScore": 1}
    lv = SiteLevel.from_json(bonus, "bonus", parent_daily("umOW_Q"))
    with pytest.raises(UnsupportedLevel, match="costlywalls"):
        to_game_text(lv)


def test_daily_with_unsupported_bonus_type_still_translates(tmp_path):
    lv = level("daily_0001")
    lv = with_map(lv, lv.map, bonus_type="costlywalls")
    assert game_from(lv, tmp_path).mode is GameMode.REGULAR


def test_daily_and_weekly_are_always_regular(tmp_path):
    daily = level("daily_0346")
    assert daily.bonus_type == "bitterdivorce"
    assert game_from(daily, tmp_path).mode is GameMode.REGULAR
    assert game_from(level("weekly_latest"), tmp_path).mode is GameMode.REGULAR


@pytest.mark.parametrize(
    ("name", "mode"),
    [
        ("bonus_divorce", GameMode.DIVORCE),
        ("bonus_lovebirds", GameMode.LOVEBIRDS),
        ("bonus_breakup", GameMode.BREAKUP),
    ],
)
def test_bonus_modes(name, mode, tmp_path):
    assert game_from(level(name), tmp_path).mode is mode


def test_from_json_shapes():
    d1 = level("daily_0001")
    assert (d1.kind, d1.number, d1.date, d1.name, d1.creator) == ("daily", 1, "2025-12-30", "Inspiration", "Shivers")
    assert (d1.optimal_score, d1.budget, d1.parent_id) == (68, 10, None)
    w = level("weekly_latest")
    assert (w.kind, w.number, w.date) == ("weekly", 21, "2026-12-09")
    archive = {"id": "a", "date": "2026-01-02", "map": "H.", "budget": 1, "optimalScore": 2,
               "name": "Item", "creatorName": "me", "bonusType": None, "number": 5}
    a = SiteLevel.from_json(archive, "daily")
    assert (a.number, a.date, a.name) == (5, "2026-01-02", "Item")
    b = level("bonus_divorce")
    assert (b.kind, b.number, b.date, b.name, b.parent_id) == (
        "bonus", 346, "2026-12-10", "Packet bonus", "umOW_Q",
    )
    assert b.optimal_score == 60


def test_bonus_without_parent_raises():
    with pytest.raises(ValueError):
        SiteLevel.from_json(load_json("bonus_divorce"), "bonus")


def test_filenames():
    assert game_filename(level("daily_0001")) == "0001_2025-12-30_inspiration.horse"
    assert game_filename(level("daily_0346")) == "0346_2026-12-10_packet.horse"
    assert game_filename(level("weekly_latest")) == "021_2026-12-09_tetromino-planet.horse"
    assert game_filename(level("bonus_divorce")) == "0346_2026-12-10_packet-bonus.horse"
    assert game_filename(level("bonus_lovebirds")) == "0345_2026-12-09_get-your-apples-bonus.horse"


def test_slugs():
    assert slugify("Car at Red Light") == "car-at-red-light"
    assert slugify("  Café -- Déjà vu!! ") == "cafe-deja-vu"
    assert slugify("???") == "untitled"
    long = slugify("word " * 30)
    assert len(long) <= 40 and not long.endswith("-")
    lv = with_map(level("bonus_divorce"), "H.", name="x" * 60 + " bonus")
    name = game_filename(lv)
    assert name.endswith("-bonus.horse")
    assert len(name.split("_", 2)[2]) <= 40 + len(".horse")


def test_index_conversion():
    assert site_index_to_cell(0, 19) == (1, 1)
    assert site_index_to_cell(19 * 7 + 9, 19) == (8, 10)
    for i in range(15 * 19):
        assert cell_to_site_index(site_index_to_cell(i, 19), 19) == i


def test_decode_wall_data(tmp_path):
    lv = level("daily_0001")
    sub = load_json("submission_13")
    rows = lv.map.split("\n")
    walls = decode_wall_data(sub["wallData"], len(rows), len(rows[0]))
    assert len(walls) == 10
    flat = "".join(rows)
    assert all(flat[i] == "." for i in walls)
    game = game_from(lv, tmp_path)
    solution = Solution.from_walls(game, [site_index_to_cell(i, len(rows[0])) for i in walls])
    assert solution.score == sub["score"] == 68


@pytest.mark.parametrize("name", SOLVABLE)
def test_solver_matches_optimal_score(name, tmp_path):
    lv = level(name)
    solution = solve(game_from(lv, tmp_path))
    assert solution is not None
    assert solution.score == lv.optimal_score


def test_decode_wall_data_with_trimmed_trailing_zeros():
    # 17x17 = 289 bits = 37 bytes = 50 characters; the site sent 49 (trailing "A" left out).
    full = "BQgAAAAASAAIAAAAAACAAEAAAgAAAEAAQABABEAAAAAAAAAAA"[:48] + "AA"
    from horse.scraper.translate import decode_wall_data
    assert decode_wall_data(full[:49], 17, 17) == decode_wall_data(full, 17, 17)
    assert decode_wall_data("AAgA", 3, 8) == [12]

"""Tests for `horse solve` and `horse play`, with a fake client and no network."""
import json
from pathlib import Path

import pytest

from horse import cli
from horse.scraper import commands
from horse.solver.game import Game
from horse.solver.solution import Solution, solution_path

FIXTURES = Path(__file__).parent / "fixtures"
GAMES = Path(__file__).parents[1] / "solver" / "games" / "solver"


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class FakePlayClient:
    def __init__(self, daily=None, bonus=None, weekly=None):
        self._daily, self._bonus, self._weekly = daily, bonus, weekly
        self.calls: list[tuple] = []

    def daily(self, date):
        self.calls.append(("daily", date))
        return self._daily

    def weekly(self, date):
        self.calls.append(("weekly", date))
        return self._weekly

    def bonus(self, daily_id):
        self.calls.append(("bonus", daily_id))
        return self._bonus

    def submit(self, level_id, walls):
        self.calls.append(("submit", level_id, walls))
        return {"score": 68, "rank": 3, "percentile": 99}


def submits(client):
    return [c for c in client.calls if c[0] == "submit"]


def test_solve_prints_and_saves(tmp_path, capsys):
    game_file = tmp_path / "water_moat.horse"
    game_file.write_text((GAMES / "water_moat.horse").read_text())
    assert commands.solve_file(game_file, save=True, time_limit=30) == 0
    out = capsys.readouterr().out
    game = Game(game_file)
    assert "Score:" in out and f"of {game.budget}" in out and "Optimal: yes" in out
    saved = solution_path(game_file)
    assert saved.exists() and not list(tmp_path.glob("*.tmp"))
    Solution.load(saved, game)


def test_solve_without_save_writes_nothing(tmp_path):
    game_file = tmp_path / "g.horse"
    game_file.write_text((GAMES / "water_moat.horse").read_text())
    assert commands.solve_file(game_file) == 0
    assert not solution_path(game_file).exists()


def test_solve_bad_file_exits_1(tmp_path):
    assert commands.solve_file(tmp_path / "missing.horse") == 1


def test_dry_run_never_submits(capsys):
    client = FakePlayClient(daily=fixture("daily_0001.json"))
    assert commands.play(client, "2025-12-30", dry_run=True, time_limit=60) == 0
    assert submits(client) == []
    assert "Walls to submit" in capsys.readouterr().out


def test_play_submits_site_indices():
    raw = fixture("daily_0001.json")
    client = FakePlayClient(daily=raw)
    assert commands.play(client, "2025-12-30", time_limit=60) == 0
    (_, level_id, walls), = submits(client)
    assert level_id == raw["id"]
    assert len(walls) == len(set(walls)) <= raw["budget"]
    flat = raw["map"].replace("\n", "")
    assert walls and all(flat[i] == "." for i in walls)


def test_play_refuses_on_score_mismatch(capsys):
    raw = fixture("daily_0001.json") | {"optimalScore": 999}
    client = FakePlayClient(daily=raw)
    assert commands.play(client, "2025-12-30") == 1
    assert submits(client) == []
    assert "refusing to submit" in capsys.readouterr().err


def test_play_refuses_without_optimal_score():
    raw = fixture("daily_0001.json") | {"optimalScore": None}
    client = FakePlayClient(daily=raw)
    assert commands.play(client, "2025-12-30") == 1
    assert submits(client) == []


def test_bonus_uses_bonus_endpoint_and_parent():
    daily = fixture("daily_0001.json")
    bonus = fixture("bonus_lovebirds.json")
    client = FakePlayClient(daily=daily, bonus=bonus)
    code = commands.play(client, "2025-12-30", bonus=True, dry_run=True, time_limit=60)
    assert ("bonus", daily["id"]) in client.calls
    assert submits(client) == []
    assert code in (0, 1)  # 1 only if our score were not optimal


def test_unsupported_bonus_exits_1(capsys):
    daily = fixture("daily_0001.json")
    bonus = fixture("bonus_lovebirds.json") | {"bonusType": "costlywalls"}
    client = FakePlayClient(daily=daily, bonus=bonus)
    assert commands.play(client, "2025-12-30", bonus=True) == 1
    assert submits(client) == []
    assert "Unsupported" in capsys.readouterr().err


def test_weekly_uses_weekly_endpoint():
    # The real weekly is 27x27 and slow to solve; only the routing matters here, so use day 1's map.
    day1 = fixture("daily_0001.json")
    weekly = fixture("weekly_latest.json") | {
        "map": day1["map"], "budget": day1["budget"], "optimalScore": day1["optimalScore"]}
    client = FakePlayClient(weekly=weekly)
    commands.play(client, "2026-01-05", weekly=True, dry_run=True, time_limit=60)
    assert client.calls[0] == ("weekly", "2026-01-05")


def test_cli_parsing():
    args = cli.build_parser().parse_args(["solve", "x.horse", "--save", "--time-limit", "5"])
    assert (str(args.file), args.save, args.time_limit) == ("x.horse", True, 5.0)
    args = cli.build_parser().parse_args(
        ["play", "--date", "2026-01-02", "--bonus", "--dry-run", "--time-limit", "9"])
    assert (args.date, args.bonus, args.weekly, args.dry_run, args.time_limit) == (
        "2026-01-02", True, False, True, 9.0)
    assert cli.build_parser().parse_args(["play"]).date is None


def test_cli_solve_and_play_run(tmp_path, monkeypatch, capsys):
    game_file = tmp_path / "g.horse"
    game_file.write_text((GAMES / "water_moat.horse").read_text())
    assert cli.main(["solve", str(game_file), "--save"]) == 0
    assert solution_path(game_file).exists()

    fake = FakePlayClient(daily=fixture("daily_0001.json"))

    class Ctx:
        def __init__(self, *a, **kw):
            pass
        def __enter__(self):
            return fake
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli, "SiteClient", Ctx)
    assert cli.main(["--data-dir", str(tmp_path), "play", "--dry-run", "--date", "2025-12-30"]) == 0
    assert submits(fake) == []

"""Tests for horse.scraper.commands, using a fake client: no network."""
import pytest

from horse.scraper import commands
from horse.scraper.client import ApiError, Blocked
from horse.scraper.store import Store

MAP = "~~~~~\n~.H.~\n~...~\n~~~~~"
LOVE_MAP = "~~~~~~\n~.H.U~\n~....~\n~~~~~~"


def item(n: int, kind="daily", bonus_type=None, map_=MAP, id_=None) -> dict:
    return {"id": id_ or f"{kind[0]}{n:04d}", "date": f"2026-01-{n:02d}", "map": map_,
            "budget": 3, "optimalScore": 5, "name": f"Puzzle {n}", "creatorName": "Anon",
            "bonusType": bonus_type, "number": n}


class FakeClient:
    """Serves archive pages of `size` items, newest first, from `data[tab]`."""

    def __init__(self, data: dict[str, list[dict]], size: int = 3):
        self.data = {k: sorted(v, key=lambda i: -i["number"]) for k, v in data.items()}
        self.size = size
        self.calls: list[tuple[str, int]] = []
        self.failing_pages: set[tuple[str, int]] = set()
        self.blocked = False

    def archive(self, tab, page, before, limit=24):
        self.calls.append((tab, page))
        if self.blocked:
            raise Blocked(403, "not the official site")
        if (tab, page) in self.failing_pages:
            raise ApiError(500, "boom")
        items = self.data[tab]
        chunk = items[(page - 1) * self.size: page * self.size]
        return {"items": chunk, "total": len(items), "page": page,
                "hasMore": page * self.size < len(items)}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


def quiet(_msg):
    pass


def run_fetch(store, client, **kw):
    kw.setdefault("today", "2026-02-01")
    return commands.fetch(store, client, log=quiet, **kw)


def dailies(n=7):
    return [item(i, bonus_type="lovebirds" if i % 2 else None) for i in range(1, n + 1)]


def test_fetch_pages_until_no_more(store):
    client = FakeClient({"daily": dailies()})
    s = run_fetch(store, client, kind="daily")
    assert s.fetched["daily"] == 7
    assert [c[1] for c in client.calls] == [1, 2, 3]
    assert store.load_raw("d0003")["_kind"] == "daily"


def test_fetch_is_idempotent(store):
    client = FakeClient({"daily": dailies()})
    run_fetch(store, client, kind="daily")
    client.calls.clear()
    s = run_fetch(store, client, kind="daily")
    assert s.fetched["daily"] == 0 and s.present["daily"] == 3
    assert client.calls == [("daily", 1)]  # a fully stored page stops the run


def test_refresh_does_not_stop_early(store):
    client = FakeClient({"daily": dailies()})
    run_fetch(store, client, kind="daily")
    s = run_fetch(store, client, kind="daily", refresh=True)
    assert s.fetched["daily"] == 7


def test_resume_after_partial_run(store):
    client = FakeClient({"daily": dailies()})
    run_fetch(store, client, kind="daily", limit=4)
    s = run_fetch(store, client, kind="daily")
    assert s.fetched["daily"] == 3 and s.present["daily"] == 4


def test_limit_and_since(store):
    client = FakeClient({"daily": dailies()})
    s = run_fetch(store, client, kind="daily", limit=4)
    assert s.fetched["daily"] == 4
    assert store.has_raw("d0007") and not store.has_raw("d0003")

    store2 = Store(store.root / "other")
    s = run_fetch(store2, client, kind="daily", since="2026-01-05")
    assert s.fetched["daily"] == 3  # days 7, 6, 5
    assert not store2.has_raw("d0004")


def test_bonus_parents_are_linked_by_number(store):
    bonus = [item(i, "bonus", "lovebirds", LOVE_MAP, f"b{i:04d}") for i in (1, 3, 5, 7)]
    client = FakeClient({"daily": dailies(), "bonus": bonus, "weekly": []})
    s = run_fetch(store, client, kind="all")
    assert s.fetched["bonus"] == 4 and s.failed["bonus"] == 0
    assert store.load_raw("b0005")["_parent"] == "d0005"
    assert [lv.kind for lv in store.iter_raw_levels()].count("bonus") == 4


def test_bonus_without_stored_parent_fails_softly(store):
    client = FakeClient({"bonus": [item(1, "bonus", "lovebirds", LOVE_MAP, "b0001")]})
    s = run_fetch(store, client, kind="bonus")
    assert s.failed["bonus"] == 1 and not store.has_raw("b0001")


def test_failed_page_is_counted_and_run_continues(store):
    client = FakeClient({"daily": dailies()})
    client.failing_pages = {("daily", 2)}
    s = run_fetch(store, client, kind="daily")
    assert s.failed["daily"] == 1 and s.fetched["daily"] == 4
    assert not store.has_raw("d0004") and store.has_raw("d0001")


def test_repeated_page_failures_give_up(store):
    client = FakeClient({"daily": dailies(30)})
    client.failing_pages = {("daily", p) for p in range(1, 20)}
    s = run_fetch(store, client, kind="daily")
    assert s.failed["daily"] == commands.MAX_PAGE_FAILURES


def test_blocked_propagates_with_counts(store):
    client = FakeClient({"daily": dailies(), "weekly": []})
    summary = commands.FetchSummary()
    run_fetch(store, client, kind="daily", limit=3, summary=summary)
    client.blocked = True
    with pytest.raises(Blocked):
        run_fetch(store, client, kind="all", refresh=True, summary=summary)
    assert summary.fetched["daily"] == 3


# ---- translate

def fill_for_translate(store):
    days = dailies(4)
    days[2]["bonusType"] = "costlywalls"
    client = FakeClient({
        "daily": days,
        "bonus": [item(1, "bonus", "lovebirds", LOVE_MAP, "b0001"),
                  item(3, "bonus", "costlywalls", MAP, "b0003")],
        "weekly": [item(1, "weekly", None, MAP, "w0001")],
    })
    run_fetch(store, client, kind="all")
    # a level with an unpaired portal
    bad = item(9, id_="d0009", map_="~~~~~\n~.H0~\n~...~\n~~~~~")
    store.save_raw("d0009", bad, "daily")
    store.save_raw("orphan", item(8, "bonus", "lovebirds", LOVE_MAP, "orphan"), "bonus",
                   parent="gone")


def test_translate_writes_loadable_files_and_skips(store):
    from horse.solver.game import Game
    fill_for_translate(store)
    s = commands.translate(store, log=quiet)
    assert s.written == 6 and s.unchanged == 0
    assert s.counts[("daily", "REGULAR")] == 4
    assert s.counts[("bonus", "LOVEBIRDS")] == 1
    assert s.counts[("weekly", "REGULAR")] == 1
    files = sorted(store.games_dir.glob("*/*.horse"))
    assert len(files) == 6
    for f in files:
        Game(f)
    lines = store.skipped_path.read_text().splitlines()
    assert len(lines) == 3
    assert any(l.startswith("bonus b0003 Puzzle 3 bonus:") and "costlywalls" in l for l in lines)
    assert any(l.startswith("daily d0009 Puzzle 9:") for l in lines)
    assert any(l.startswith("bonus orphan ") and "parent" in l for l in lines)


def test_translate_is_idempotent(store):
    fill_for_translate(store)
    commands.translate(store, log=quiet)
    before = store.skipped_path.read_text()
    s = commands.translate(store, log=quiet)
    assert s.written == 0 and s.unchanged == 6
    assert store.skipped_path.read_text() == before
    assert not list(store.root.rglob("*.tmp"))


def test_translate_kind_filter(store):
    fill_for_translate(store)
    s = commands.translate(store, "weekly", log=quiet)
    assert s.written == 1 and not (store.games_dir / "daily").exists()


# ---- solutions and verify

import base64
import json
from pathlib import Path

from horse.solver.game import Game
from horse.solver.solution import Solution

FIXTURES = Path(__file__).parent / "fixtures"


def wall_data(indices, total) -> str:
    raw = bytearray((total + 7) // 8)
    for i in indices:
        raw[i // 8] |= 1 << (7 - i % 8)
    return base64.b64encode(bytes(raw)).decode()


class SolutionClient:
    """Serves stats and submissions; counts GETs."""

    def __init__(self, boards: dict[str, list[dict]], subs: dict[int, dict]):
        self.boards, self.subs = boards, subs
        self.calls: list[tuple[str, object]] = []
        self.failing: set[str] = set()
        self.blocked = False

    def stats(self, level_id):
        self.calls.append(("stats", level_id))
        if self.blocked:
            raise Blocked(403, "no")
        if level_id in self.failing:
            raise ApiError(500, "boom")
        return {"levelId": level_id, "leaderboard": self.boards.get(level_id, [])}

    def submission(self, sub_id):
        self.calls.append(("submission", sub_id))
        return self.subs[sub_id]


def entry(sub_id, score, name="p", rank=1):
    return {"id": sub_id, "rank": rank, "playerName": name, "score": score}


def stored_daily(store, n=1, **kw):
    """One tiny stored daily, translated; its empty-walls score is its optimal score."""
    raw = item(n, **kw)
    store.save_raw(raw["id"], raw, "daily")
    commands.translate(store, "daily", log=quiet)
    game_path = next((store.games_dir / "daily").glob(f"{n:04d}_*.horse"))
    score = Solution.from_walls(Game(game_path), []).score
    return raw, score


def test_solutions_picks_first_optimal_entry(store):
    raw, score = stored_daily(store)
    subs = {7: {"id": 7, "wallData": wall_data([], 20), "playerName": "a"},
            8: {"id": 8, "wallData": wall_data([], 20), "playerName": "b"}}
    client = SolutionClient({raw["id"]: [entry(6, score + 1, "x", 1), entry(7, score, "a", 2),
                                         entry(8, score, "b", 3)]}, subs)
    # optimalScore of the item is 5; make it match the walls-free score
    raw["optimalScore"] = score
    store.save_raw(raw["id"], raw, "daily")
    s = commands.solutions(store, client, today="2026-02-01", log=quiet)
    assert s.saved["daily"] == 1 and not s.failed
    assert [c for c in client.calls if c[0] == "submission"] == [("submission", 7)]
    assert store.has_submission(7)
    path = next((store.games_dir / "daily").glob("*.solution"))
    loaded = Solution.load(path, Game(path.with_suffix("")))
    assert loaded.score == score
    assert loaded.comments == ("source submission: 7", "player: a", "leaderboard rank: 2",
                               "fetched: 2026-02-01")
    # no temporary file left behind
    assert not list(path.parent.glob("*.tmp"))


def test_solutions_no_optimal_entry(store, capsys):
    raw, score = stored_daily(store)
    client = SolutionClient({raw["id"]: [entry(6, 1)]}, {})
    s = commands.solutions(store, client, log=quiet)
    assert s.no_optimal["daily"] == 1 and not s.failed
    assert not list((store.games_dir / "daily").glob("*.solution"))
    assert "no optimal submission" in capsys.readouterr().err


def test_solutions_is_idempotent_and_refresh(store):
    raw, score = stored_daily(store)
    raw["optimalScore"] = score
    store.save_raw(raw["id"], raw, "daily")
    client = SolutionClient({raw["id"]: [entry(7, score)]},
                            {7: {"id": 7, "wallData": wall_data([], 20)}})
    commands.solutions(store, client, log=quiet)
    n = len(client.calls)
    s = commands.solutions(store, client, log=quiet)
    assert s.present["daily"] == 1 and len(client.calls) == n
    s = commands.solutions(store, client, refresh=True, log=quiet)
    assert s.saved["daily"] == 1
    # the stored submission is reused: one more stats call, no more submission calls
    assert [c[0] for c in client.calls] == ["stats", "submission", "stats"]


def test_solutions_scoring_disagreement(store, capsys):
    raw, score = stored_daily(store)
    raw["optimalScore"] = score + 10
    store.save_raw(raw["id"], raw, "daily")
    client = SolutionClient({raw["id"]: [entry(7, score + 10)]},
                            {7: {"id": 7, "wallData": wall_data([], 20)}})
    s = commands.solutions(store, client, log=quiet)
    assert s.disagreements["daily"] == 1 and s.failed
    assert f"expected {score + 10}, got {score}" in capsys.readouterr().err
    assert not list((store.games_dir / "daily").glob("*.solution"))


def test_solutions_invalid_walls_are_a_disagreement(store, capsys):
    raw, score = stored_daily(store)
    # a wall on the horse's own cell (row 1, col 2) is not allowed
    client = SolutionClient({raw["id"]: [entry(7, 5)]},
                            {7: {"id": 7, "wallData": wall_data([7], 20)}})
    s = commands.solutions(store, client, log=quiet)
    assert s.disagreements["daily"] == 1
    assert "got invalid" in capsys.readouterr().err


def test_solutions_api_error_counted_blocked_propagates(store):
    for n in (1, 2):
        stored_daily(store, n)
    client = SolutionClient({}, {})
    client.failing = {"d0001"}
    s = commands.solutions(store, client, log=quiet)
    assert s.errors["daily"] == 1 and s.no_optimal["daily"] == 1 and s.failed
    client.blocked = True
    with pytest.raises(Blocked):
        commands.solutions(store, client, refresh=True, log=quiet)


def test_solutions_limit_and_kind(store):
    for n in (1, 2, 3):
        stored_daily(store, n)
    client = SolutionClient({}, {})
    commands.solutions(store, client, "weekly", log=quiet)
    assert client.calls == []
    commands.solutions(store, client, "daily", limit=2, log=quiet)
    assert len(client.calls) == 2


def test_solutions_real_day_one(store):
    raw = json.loads((FIXTURES / "daily_0001.json").read_text())
    sub = json.loads((FIXTURES / "submission_13.json").read_text())
    store.save_raw(raw["id"], raw, "daily")
    commands.translate(store, "daily", log=quiet)
    client = SolutionClient({raw["id"]: [entry(5, 60, "low"), entry(13, 68, "jiratickets", 2)]},
                            {13: sub})
    s = commands.solutions(store, client, today="2026-12-10", log=quiet)
    assert s.saved["daily"] == 1 and not s.failed
    path = next((store.games_dir / "daily").glob("*.solution"))
    assert Solution.load(path, Game(path.with_suffix(""))).score == 68
    assert "# player: jiratickets" in path.read_text()


def test_verify_ok_and_mismatch(store, tmp_path):
    games = store.games_dir / "daily"
    games.mkdir(parents=True)
    src = Path(__file__).parents[1] / "solver" / "games" / "solver" / "rock_enclosure.horse"
    for name in ("a.horse", "b.horse"):
        (games / name).write_text(src.read_text())
    game = Game(games / "a.horse")
    from horse.solver.solver import solve
    best = solve(game)
    best.save(games / "a.horse.solution", game)
    # b: a valid but weaker solution (no walls), if the puzzle allows it
    weak = Solution.from_walls(game, [])
    if weak.score < best.score:
        weak.save(games / "b.horse.solution", game)
    lines = []
    s = commands.verify(store, "daily", time_limit=30, emit=lines.append)
    assert s.count("OK") >= 1 and len(lines) == len(s.results)
    assert lines[0].startswith("OK")
    assert "slowest:" in "\n".join(s.lines())


def test_verify_mismatch_when_solution_claims_more(store, monkeypatch):
    games = store.games_dir / "daily"
    games.mkdir(parents=True)
    src = Path(__file__).parents[1] / "solver" / "games" / "solver" / "rock_enclosure.horse"
    (games / "a.horse").write_text(src.read_text())
    game = Game(games / "a.horse")
    from horse.solver.solver import solve
    best = solve(game)
    best.save(games / "a.horse.solution", game)
    real = Solution.from_walls(game, best.walls)
    import dataclasses
    worse = dataclasses.replace(real, optimal=True, scores=tuple(x - 1 for x in real.scores))
    monkeypatch.setattr(commands, "solve", lambda g, time_limit=None, backend="cbc": worse)
    s = commands.verify(store, "daily", emit=quiet)
    assert s.count("MISMATCH") == 1 and s.failed
    monkeypatch.setattr(commands, "solve", lambda g, time_limit=None, backend="cbc": None)
    s = commands.verify(store, "daily", emit=quiet)
    assert s.count("NONE") == 1 and s.failed
    monkeypatch.setattr(commands, "solve", lambda g, time_limit=None, backend="cbc":
                        dataclasses.replace(real, optimal=False))
    s = commands.verify(store, "daily", emit=quiet)
    assert s.count("TIMEOUT") == 1 and not s.failed


def test_verify_mode_filter(store):
    games = store.games_dir / "daily"
    games.mkdir(parents=True)
    src = Path(__file__).parents[1] / "solver" / "games" / "solver" / "rock_enclosure.horse"
    (games / "a.horse").write_text(src.read_text())
    game = Game(games / "a.horse")
    from horse.solver.solver import solve
    solve(game).save(games / "a.horse.solution", game)
    assert commands.verify(store, "daily", mode="lovebirds", emit=quiet).results == []
    assert len(commands.verify(store, "daily", mode="regular", emit=quiet).results) == 1


def test_verify_solver_time_limit_without_answer_is_timeout(store, monkeypatch):
    from horse.solver.solver import SolverError
    games = store.games_dir / "daily"
    games.mkdir(parents=True)
    src = Path(__file__).parents[1] / "solver" / "games" / "solver" / "rock_enclosure.horse"
    (games / "a.horse").write_text(src.read_text())
    game = Game(games / "a.horse")
    from horse.solver.solver import solve
    solve(game).save(games / "a.horse.solution", game)

    def boom(g, time_limit=None, backend="cbc"):
        raise SolverError("solver stopped without an answer: TimeLimit")

    monkeypatch.setattr(commands, "solve", boom)
    s = commands.verify(store, "daily", emit=quiet)
    assert s.count("TIMEOUT") == 1 and not s.failed

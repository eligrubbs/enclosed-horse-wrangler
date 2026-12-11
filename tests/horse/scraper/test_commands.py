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

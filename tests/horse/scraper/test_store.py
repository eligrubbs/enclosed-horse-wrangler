"""Tests for horse.scraper.store. Offline: everything lives in pytest's tmp_path."""
import json
import os
from pathlib import Path

import pytest

from horse.scraper.store import Store
from horse.scraper.translate import SiteLevel, game_filename

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def boot_entry(daily_id: str) -> dict:
    entry = next(d for d in fixture("boot")["dailyLevels"] if d["id"] == daily_id)
    return {**entry, "map": "", "budget": 0}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


def fill(store: Store) -> None:
    store.save_raw("p8jU9o", fixture("weekly_latest"), "weekly")
    store.save_raw("OXOLeo", fixture("bonus_lovebirds"), "bonus", parent="hmSdF4")
    store.save_raw("hmSdF4", boot_entry("hmSdF4"), "daily")
    store.save_raw("umOW_Q", fixture("daily_0346"), "daily")
    store.save_raw("E03KkY", fixture("daily_0001"), "daily")


def test_raw_round_trip(store):
    assert not store.has_raw("E03KkY")
    store.save_raw("E03KkY", fixture("daily_0001"), "daily")
    assert store.has_raw("E03KkY")
    assert store.load_raw("E03KkY") == {**fixture("daily_0001"), "_kind": "daily", "_parent": None}

    store.save_raw("OXOLeo", fixture("bonus_lovebirds"), "bonus", parent="hmSdF4")
    raw = store.load_raw("OXOLeo")
    assert (raw["_kind"], raw["_parent"]) == ("bonus", "hmSdF4")
    assert raw["map"] == fixture("bonus_lovebirds")["map"]


def test_save_raw_validates(store):
    with pytest.raises(ValueError):
        store.save_raw("x", {"id": "x"}, "nope")
    with pytest.raises(ValueError):
        store.save_raw("x", {"id": "x"}, "bonus")


def test_iter_raw_levels_order_and_parents(store):
    fill(store)
    levels = list(store.iter_raw_levels())
    assert [(lv.kind, lv.number) for lv in levels] == [
        ("daily", 1), ("daily", levels[1].number), ("daily", 346), ("bonus", levels[3].number),
        ("weekly", 21),
    ]
    assert all(isinstance(lv, SiteLevel) for lv in levels)
    assert [lv.kind for lv in levels] == ["daily", "daily", "daily", "bonus", "weekly"]
    assert [lv.number for lv in levels[:3]] == sorted(lv.number for lv in levels[:3])
    bonus = levels[3]
    parent = next(lv for lv in levels if lv.id == "hmSdF4")
    assert bonus.parent_id == "hmSdF4"
    assert (bonus.number, bonus.date) == (parent.number, parent.date)
    assert bonus.name == f"{parent.name} bonus"


def test_bonus_without_parent_raises(store):
    store.save_raw("OXOLeo", fixture("bonus_lovebirds"), "bonus", parent="missing")
    with pytest.raises(ValueError, match="parent"):
        list(store.iter_raw_levels())


def test_submissions_round_trip(store):
    data = fixture("submission_13")
    assert not store.has_submission(13)
    store.save_submission(13, data)
    assert store.has_submission(13)
    assert store.load_submission(13) == data
    assert list(store.iter_submissions()) == [data]


def test_paths(store, tmp_path):
    root = tmp_path / "data"
    fill(store)
    for lv in store.iter_raw_levels():
        game = root / "games" / lv.kind / game_filename(lv)
        assert store.game_path(lv) == game
        assert store.solution_path(lv) == game.with_name(game.name + ".solution")
    assert store.profile_dir == root / "profile"
    assert store.skipped_path == root / "skipped.txt"
    assert store.levels_dir == root / "raw" / "levels"
    assert store.submissions_dir == root / "raw" / "submissions"
    assert (root / "raw" / "levels" / "E03KkY.json").exists()


def test_write_text_creates_parents_and_leaves_no_tmp(store, tmp_path):
    path = tmp_path / "a" / "b" / "f.txt"
    store.write_text(path, "hello")
    assert path.read_text() == "hello"
    assert list((tmp_path / "a" / "b").iterdir()) == [path]


def test_write_text_failure_keeps_original(store, tmp_path, monkeypatch):
    path = tmp_path / "f.txt"
    store.write_text(path, "old")

    def boom(*args, **kwargs):
        raise OSError("boom")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.write_text(path, "new")
    assert path.read_text() == "old"
    assert list(tmp_path.glob("*.tmp")) == []


def test_write_text_if_changed(store, tmp_path):
    path = tmp_path / "f.txt"
    assert store.write_text_if_changed(path, "one") is True
    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    before = path.stat().st_mtime_ns
    assert store.write_text_if_changed(path, "one") is False
    assert path.stat().st_mtime_ns == before
    assert store.write_text_if_changed(path, "two") is True
    assert path.read_text() == "two"
    assert path.stat().st_mtime_ns != before


def test_iter_raw_levels_tolerant_mode(store):
    fill(store)
    store.save_raw("OXOLeo", fixture("bonus_lovebirds"), "bonus", parent="missing")
    store.write_json(store.levels_dir / "bad.json", {"id": "bad", "_kind": "daily"})
    errors = []
    levels = list(store.iter_raw_levels(on_error=lambda raw, exc: errors.append(raw["id"])))
    assert sorted(errors) == ["OXOLeo", "bad"]
    assert all(lv.id not in errors for lv in levels) and len(levels) == 4

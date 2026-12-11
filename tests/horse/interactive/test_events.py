from horse.interactive.events import BRIDGE_JS, EventBridge, LevelState, parse_event
from horse.interactive.resolve import resolve_level
from horse.scraper.translate import SiteLevel, to_game_text, UnsupportedLevel
import pytest


def raw_state(id="a", kind="daily", page="a", **kw):
    base = {"id": id, "kind": kind, "pageId": page, "submitted": False,
            "progressWalls": None, "submissionWalls": None, "onBoard": 0}
    return {**base, **kw}


class FakePage:
    def __init__(self):
        self.bindings, self.scripts = {}, []

    def expose_binding(self, name, fn):
        self.bindings[name] = fn

    def add_init_script(self, s):
        self.scripts.append(s)


def bridge():
    page = FakePage()
    b = EventBridge(page)
    return b, page.bindings["horseEvent"]


def test_installs_binding_and_script():
    page = FakePage()
    EventBridge(page)
    assert "horseEvent" in page.bindings and page.scripts == [BRIDGE_JS]
    assert "enclose_progress" in BRIDGE_JS


def test_parse_event():
    ev = parse_event({"type": "load", "state": raw_state(submitted=True, submissionWalls=4)})
    assert ev.type == "load" and ev.state == LevelState("a", "daily", "a", True, None, 4, 0)
    assert parse_event({"type": "reset"}).state is None
    assert parse_event({"type": "load"}) is None
    assert parse_event({"type": "wat"}) is None
    assert parse_event("junk") is None


def test_poll_drains_in_order_and_empties():
    b, send = bridge()
    send(None, {"type": "load", "state": raw_state()})
    send(None, {"type": "reset"})
    send(None, {"type": "nonsense"})
    assert [e.type for e in b.poll()] == ["load", "reset"]
    assert b.poll() == []


def test_debounce_collapses_repeated_level_but_keeps_loads_and_resets():
    b, send = bridge()
    bonus = raw_state(id="bon", kind="bonus", page="par")
    send(None, {"type": "load", "state": bonus})
    send(None, {"type": "level", "state": {**bonus, "onBoard": 2}})   # same level: dropped
    send(None, {"type": "reset"})
    send(None, {"type": "reset"})
    send(None, {"type": "load", "state": bonus})                      # a reload: kept
    send(None, {"type": "level", "state": raw_state(id="par", page="par")})  # left the bonus
    send(None, {"type": "level", "state": raw_state(id="par", page="par")})
    assert [e.type for e in b.poll()] == ["load", "reset", "reset", "load", "level"]
    send(None, {"type": "level", "state": raw_state(id="par", page="par")})  # across polls too
    assert b.poll() == []


def state(kind, id="a", page="a"):
    return LevelState(id, kind, page, False, None, None, 0)


class FakeClient:
    def __init__(self):
        self.calls = []

    def bonus(self, daily_id):
        self.calls.append(daily_id)
        return {"id": "bon", "map": "..\n.H", "budget": 2, "bonusType": "lovebirds",
                "optimalScore": 9}


DAILY = {"id": "d1", "map": "..\n.H", "budget": 3, "name": "Dd", "creatorName": "Me",
         "isDaily": True, "dailyDate": "2026-12-01", "dayNumber": 337, "optimalScore": 7,
         "bonusType": "lovebirds"}
COMMUNITY = {"id": "3FQoFL", "map": "..\n.H", "budget": 3, "name": "Cc", "creatorName": "You",
             "description": None, "playCount": 5, "createdAt": 1, "hasBonus": True,
             "bonusType": "lovebirds"}


def test_community_from_json():
    lv = SiteLevel.from_json(COMMUNITY, "community")
    assert (lv.kind, lv.number, lv.date, lv.optimal_score, lv.name, lv.creator) == (
        "community", 0, "", None, "Cc", "You")
    assert "Mode: " in to_game_text(lv)


def test_resolve_daily_and_weekly_use_the_page_json():
    client = FakeClient()
    lv = resolve_level(client, state("daily", "d1", "d1"), DAILY)
    assert (lv.kind, lv.date, lv.number, lv.optimal_score) == ("daily", "2026-12-01", 337, 7)
    weekly = {**DAILY, "isDaily": False, "isWeekly": True, "weeklyDate": "2026-12-07",
              "weekNumber": 12}
    weekly.pop("dailyDate"); weekly.pop("dayNumber")
    lv = resolve_level(client, state("weekly", "d1", "d1"), weekly)
    assert (lv.kind, lv.date, lv.number) == ("weekly", "2026-12-07", 12)
    assert client.calls == []


def test_resolve_bonus_fetches_by_page_id():
    client = FakeClient()
    lv = resolve_level(client, state("bonus", "bon", "d1"), DAILY)
    assert client.calls == ["d1"]
    assert (lv.id, lv.kind, lv.parent_id, lv.date, lv.optimal_score, lv.bonus_type) == (
        "bon", "bonus", "d1", "2026-12-01", 9, "lovebirds")
    assert lv.name == "Dd bonus"


def test_resolve_community_and_community_bonus():
    client = FakeClient()
    lv = resolve_level(client, state("community", "3FQoFL", "3FQoFL"), COMMUNITY)
    assert lv.kind == "community" and lv.optimal_score is None
    lv = resolve_level(client, state("bonus", None, "3FQoFL"), COMMUNITY)
    assert lv.kind == "bonus" and client.calls == ["3FQoFL"] and lv.parent_id == "3FQoFL"


def test_unsupported_bonus_is_rejected_by_translation():
    class Costly(FakeClient):
        def bonus(self, daily_id):
            return {**super().bonus(daily_id), "bonusType": "costlywalls"}
    lv = resolve_level(Costly(), state("bonus", "bon", "d1"), DAILY)
    with pytest.raises(UnsupportedLevel):
        to_game_text(lv)

"""Tests for horse.scraper.client. Offline: a fake transport stands in for the browser."""
import json
from pathlib import Path

import pytest

from horse.scraper.client import ApiError, Blocked, NotFound, SiteClient


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, Exception):
            raise r
        return r


class FakeTime:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


def make(*responses, **kw):
    t = FakeTransport(*responses)
    ft = FakeTime()
    c = SiteClient(Path("unused"), transport=t, clock=ft.clock, sleep=ft.sleep, **kw)
    return c, t, ft


def test_get_builds_url_and_headers():
    c, t, _ = make((200, {"ok": 1}))
    c.player_id = "abc"
    assert c.get("/boot") == {"ok": 1}
    method, url, headers, body = t.calls[0]
    assert (method, url, body) == ("GET", "https://api.enclose.horse/api/boot", None)
    assert headers == {"x-player-id": "abc"}


def test_no_player_id_header_when_unknown():
    c, t, _ = make((200, {}))
    c.get("/boot")
    assert t.calls[0][2] == {}


def test_post_body_and_content_type():
    c, t, _ = make((200, {}))
    c.player_id = "abc"
    c.post("/x", {"a": 1})
    method, _, headers, body = t.calls[0]
    assert method == "POST"
    assert headers == {"x-player-id": "abc", "Content-Type": "application/json"}
    assert json.loads(body) == {"a": 1}


def test_submit_is_anonymous():
    c, t, _ = make((200, {}))
    c.submit("lvl", [1, 2, 3])
    _, url, _, body = t.calls[0]
    assert url.endswith("/levels/lvl/submit")
    assert json.loads(body) == {"walls": [1, 2, 3], "name": ""}


def test_helper_paths():
    c, t, _ = make((200, {}), delay=0)
    c.archive("daily", 2, "2025-01-01")
    c.daily("2025-01-02")
    c.weekly("2025-01-06")
    c.bonus("d1")
    c.level("l1")
    c.stats("l1")
    c.submission("s1")
    c.boot()
    urls = [call[1].removeprefix("https://api.enclose.horse/api") for call in t.calls]
    assert urls == [
        "/archive?tab=daily&page=2&limit=24&before=2025-01-01",
        "/daily/2025-01-02", "/weekly/2025-01-06", "/daily/bonus/d1", "/levels/l1",
        "/levels/l1/stats", "/levels/submission/s1", "/boot",
    ]


def test_pacing():
    c, _, ft = make((200, {}), delay=1.0)
    c.get("/a")
    assert ft.sleeps == []
    c.get("/b")
    assert ft.sleeps == [pytest.approx(1.0)]
    ft.now += 5
    c.get("/c")
    assert ft.sleeps == [pytest.approx(1.0)]


def test_retry_on_5xx_then_success():
    c, t, ft = make((503, "down"), (500, "err"), (200, {"ok": 1}), delay=0)
    assert c.get("/a") == {"ok": 1}
    assert len(t.calls) == 3
    assert ft.sleeps == [1.0, 2.0]


def test_retry_5xx_exhausted_raises_last():
    c, t, _ = make((502, "bad"), delay=0, retries=2)
    with pytest.raises(ApiError) as e:
        c.get("/a")
    assert e.value.status == 502
    assert len(t.calls) == 3


def test_retry_on_transport_exception():
    c, t, _ = make(TimeoutError("t"), (200, {"ok": 1}), delay=0)
    assert c.get("/a") == {"ok": 1}
    assert len(t.calls) == 2


def test_transport_exception_exhausted_raises():
    c, t, _ = make(TimeoutError("t"), delay=0, retries=1)
    with pytest.raises(TimeoutError):
        c.get("/a")
    assert len(t.calls) == 2


def test_404_not_found_no_retry():
    c, t, _ = make((404, {"error": "nope"}))
    with pytest.raises(NotFound) as e:
        c.get("/a")
    assert e.value.status == 404 and e.value.body == {"error": "nope"}
    assert len(t.calls) == 1


def test_403_blocked_no_retry():
    c, t, _ = make((403, "forbidden"))
    with pytest.raises(Blocked):
        c.get("/a")
    assert len(t.calls) == 1


def test_not_official_site_blocked():
    c, t, _ = make((400, {"error": "This is not the official site..."}))
    with pytest.raises(Blocked):
        c.get("/a")
    assert len(t.calls) == 1


def test_other_4xx_is_api_error():
    c, _, _ = make((422, "bad"))
    with pytest.raises(ApiError) as e:
        c.get("/a")
    assert not isinstance(e.value, (NotFound, Blocked))
    assert e.value.status == 422


def test_subclasses():
    assert issubclass(NotFound, ApiError) and issubclass(Blocked, ApiError)

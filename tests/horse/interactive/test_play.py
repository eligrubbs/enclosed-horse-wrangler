"""`horse play --interactive` with a fake client and board, a real worker thread, no browser."""
import json
from pathlib import Path

import pytest

from horse import cli
from horse.interactive import play as play_mod
from horse.scraper import commands
from horse.scraper.translate import SiteLevel

FIXTURES = Path(__file__).parents[1] / "scraper" / "fixtures"


class FakePage:
    closed = True

    def is_closed(self):
        return self.closed


class FakeBoard:
    def __init__(self, open_for: int | None = None):
        self.walls: set[int] = set()
        self.banners: list[tuple[str, str]] = []
        self.events: list = []
        self.open_for = open_for
        """How many more waits until the user "closes the browser"; None = never."""

    def wait(self, seconds):
        self.events.append(("wait", seconds))
        if self.open_for is None:
            return True
        self.open_for -= 1
        return self.open_for >= 0

    def show_thinking(self, text):
        self.events.append("show")
        self.thinking = text

    def hide_thinking(self):
        self.events.append("hide")

    def click(self, i):
        self.events.append("click")
        self.walls ^= {i}

    def reset(self):
        self.walls = set()

    def read_walls(self):
        return set(self.walls)

    def show_banner(self, text, kind):
        self.banners.append((text, kind))


class FakeClient:
    def __init__(self, daily):
        self._daily = daily
        self.page = FakePage()
        self.calls = []

    def daily(self, date):
        return self._daily

    def submit(self, level_id, walls):
        self.calls.append(("submit", level_id, walls))
        return {}


@pytest.fixture
def board(monkeypatch):
    b = FakeBoard()
    monkeypatch.setattr(play_mod, "open_level", lambda page, level, *a, **k: b)
    monkeypatch.setattr(play_mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(play_mod, "play_interactive",
                        _no_wait(play_mod.play_interactive))
    return b


def _no_wait(fn):
    def wrapper(*a, **kw):
        kw.setdefault("sleep", lambda s: None)
        kw["leave_open"] = False
        kw["open_board"] = play_mod.open_level
        return fn(*a, **kw)
    return wrapper


def run(daily, capsys=None):
    client = FakeClient(daily)
    code = commands.play(client, "2025-12-30", time_limit=60, interactive=True, dry_run=True)
    return client, code


def test_interactive_draws_optimal_and_never_submits(board, capsys):
    client, code = run(json.loads((FIXTURES / "daily_0001.json").read_text()))
    assert code == 0 and client.calls == []
    text, kind = board.banners[-1]
    assert kind == "optimal" and "Optimal" in text and "score 68" in text
    assert len(board.walls) == 10
    assert not any(k == "error" for _, k in board.banners)
    assert "Optimal: yes" in capsys.readouterr().out
    assert board.thinking == "horse solver thinking: day 1"
    ev = board.events
    assert ev.count("show") == 1 and ev.count("hide") == 1
    assert ev.index("show") < ev.index("hide") < ev.index("click")
    assert not any(k == "progress" for _, k in board.banners)


def test_interactive_warns_when_score_differs(board):
    daily = json.loads((FIXTURES / "daily_0001.json").read_text())
    daily["optimalScore"] = 99
    client, code = run(daily)
    text, kind = board.banners[-1]
    assert kind == "error" and "differs from the site's optimal 99" in text
    assert client.calls == []


def test_interactive_warns_without_site_optimal(board):
    daily = json.loads((FIXTURES / "daily_0001.json").read_text())
    daily["optimalScore"] = None
    _, _ = run(daily)
    assert board.banners[-1][1] == "error" and "no optimal score" in board.banners[-1][0]


def test_interactive_solver_exception(board, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("kaput")
    monkeypatch.setattr(play_mod, "solve", boom)
    client, code = run(json.loads((FIXTURES / "daily_0001.json").read_text()))
    assert code == 1 and client.calls == []
    assert board.banners[-1] == ("Solver failed: kaput", "error")
    assert [e for e in board.events if isinstance(e, str)] == ["show", "hide"]


def test_thinking_shown_before_solve_finishes(board, monkeypatch):
    seen = []
    real = play_mod.solve

    def spy(*a, **kw):
        seen.append(list(board.events))
        assert "on_incumbent" not in kw and kw["backend"] == "highs"
        return real(*a, **kw)
    monkeypatch.setattr(play_mod, "solve", spy)
    run(json.loads((FIXTURES / "daily_0001.json").read_text()))
    assert seen == [["show"]]


@pytest.mark.parametrize("kind,number,text", [
    ("daily", 7, "horse solver thinking: day 7"),
    ("bonus", 7, "horse solver thinking: day 7 bonus"),
    ("weekly", 21, "horse solver thinking: week 21"),
])
def test_thinking_text(kind, number, text):
    level = SiteLevel(id="x", kind=kind, number=number, date="2026-01-01", name="n",
                      creator="c", map="..", budget=1, bonus_type=None, optimal_score=None)
    assert play_mod.thinking_text(level) == text


def test_cli_interactive_is_headed(tmp_path, monkeypatch):
    seen = {}

    class Ctx:
        def __init__(self, *a, **kw):
            seen.update(kw)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def fake_play(client, *a, **kw):
        seen["interactive"] = kw["interactive"]
        return 0

    monkeypatch.setattr(cli, "SiteClient", Ctx)
    monkeypatch.setattr(commands, "play", fake_play)
    assert cli.main(["--data-dir", str(tmp_path), "play", "--interactive"]) == 0
    assert seen["headed"] is True and seen["interactive"] is True
    cli.main(["--data-dir", str(tmp_path), "play"])
    assert seen["headed"] is False


def test_thinking_dialog_stays_up_for_the_minimum(monkeypatch):
    """A solve faster than MIN_THINKING still waits, before the dialog goes and walls appear."""
    b = FakeBoard()
    now = [100.0]  # a fake clock the solve barely moves

    real = play_mod.play_interactive

    def play(*a, **kw):
        kw.update(leave_open=False, clock=lambda: now[0], min_thinking=3.0,
                  open_board=lambda page, level, *a, **k: b)
        return real(*a, **kw)

    monkeypatch.setattr(play_mod, "play_interactive", play)
    run(json.loads((FIXTURES / "daily_0001.json").read_text()))
    ev = b.events
    waits = [e for e in ev if isinstance(e, tuple) and e[0] == "wait" and e[1] == 3.0]
    assert len(waits) == 1
    assert ev.index("show") < ev.index(waits[0]) < ev.index("hide") < ev.index("click")


def _play_with(monkeypatch, b, **extra):
    real = play_mod.play_interactive

    def play(*a, **kw):
        kw.update(sleep=lambda s: None, open_board=lambda page, level, *x, **k: b, **extra)
        return real(*a, **kw)

    monkeypatch.setattr(play_mod, "play_interactive", play)


def test_closing_the_browser_while_thinking_stops_everything(monkeypatch, capsys):
    b = FakeBoard(open_for=0)  # closed at the first check
    _play_with(monkeypatch, b, leave_open=True)
    client, code = run(json.loads((FIXTURES / "daily_0001.json").read_text()))
    assert code == play_mod.CLOSED_EXIT
    assert "click" not in b.events and client.calls == []
    assert "Browser closed" in capsys.readouterr().out


def test_closing_the_browser_after_the_answer_ends_the_program(monkeypatch):
    b = FakeBoard()
    _play_with(monkeypatch, b, leave_open=True, min_thinking=0)
    real_wait = b.wait

    def wait(seconds):  # open while solving and drawing, closed once we wait to finish
        if seconds == play_mod.CLOSE_POLL:
            return False
        return real_wait(seconds)

    b.wait = wait
    client, code = run(json.loads((FIXTURES / "daily_0001.json").read_text()))
    assert code == 0 and len(b.walls) == 10 and client.calls == []

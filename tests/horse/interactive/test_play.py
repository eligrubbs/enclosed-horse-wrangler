"""`horse play --interactive`: the session wired to the CLI, with fake board, bridge and client."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # reuse test_session's fakes
from test_session import FakeBoard, FakeBridge, state  # noqa: E402

from horse import cli
from horse.interactive import play as play_mod
from horse.interactive.events import Event
from horse.scraper import commands
from horse.scraper.translate import SiteLevel

FIXTURES = Path(__file__).parents[1] / "scraper" / "fixtures"
SUBMIT = play_mod.SUBMIT


def daily_json(**over):
    d = json.loads((FIXTURES / "daily_0001.json").read_text())
    d.update(over)
    return d


class FakePage:
    closed = False

    def is_closed(self):
        return self.closed


class FakeClient:
    def __init__(self, daily):
        self._daily = daily
        self.page = FakePage()
        self.calls = []

    def daily(self, date):
        return self._daily

    def bonus(self, daily_id):
        raise AssertionError("not used")

    def submit(self, level_id, walls):
        self.calls.append(("submit", level_id, walls))
        return {}


def run(monkeypatch, daily=None, dry_run=False, st=None, board_setup=None, close_after=2, idle=2000):
    """commands.play(interactive) with a fake board that "closes the browser" once idle."""
    daily = daily or daily_json()
    bridge = FakeBridge()
    board = FakeBoard(bridge, st or state(), daily)
    order = []
    if board_setup:
        board_setup(board, bridge)
    left, waits = [close_after], [0]

    def until():
        # The browser stays open while a solve is pending; it "closes" shortly after the
        # answer is shown, or after `idle` waits when no solve is expected.
        waits[0] += 1
        if "hide" not in board.log:
            return waits[0] > idle
        left[0] -= 1
        return left[0] < 0
    board.until = until

    def fake_bridge(page):
        order.append("bridge")
        return bridge

    def open_board(page, level, *a, **k):
        order.append("open")
        return board

    real = play_mod.play_interactive

    def play(*a, **kw):
        kw.update(make_bridge=fake_bridge, open_board=open_board, sleep=lambda s: None,
                  min_thinking=0, submit_timeout=0.5)
        return real(*a, **kw)

    monkeypatch.setattr(play_mod, "play_interactive", play)
    client = FakeClient(daily)
    code = commands.play(client, "2025-12-30", time_limit=60, interactive=True, dry_run=dry_run)
    return client, board, code, order


def test_bridge_is_created_before_the_level_is_opened(monkeypatch):
    _, _, code, order = run(monkeypatch, dry_run=True)
    assert order == ["bridge", "open"] and code == 0


def test_event_bridge_is_the_default_and_hooks_the_page(monkeypatch):
    calls = []

    class Page:
        def expose_binding(self, name, fn):
            calls.append("binding")

        def add_init_script(self, script):
            calls.append("init")

        def is_closed(self):
            return False

        def wait_for_timeout(self, ms):
            pass

    def open_board(page, level, *a, **k):
        calls.append("open")
        raise RuntimeError("stop here")

    client = FakeClient(daily_json())
    client.page = Page()
    level = SiteLevel.from_json(daily_json(), "daily")
    with pytest.raises(RuntimeError):
        play_mod.play_interactive(client, level, None, 60, open_board=open_board)
    assert calls == ["binding", "init", "open"]


def test_empty_level_is_solved_drawn_and_submitted(monkeypatch, capsys):
    client, board, code, _ = run(monkeypatch)
    assert code == 0 and client.calls == []
    assert board.presses == [SUBMIT] and len(board.walls) == 10
    out = capsys.readouterr().out
    assert "Level opened: daily #1" in out and "Solving" in out and "Optimal: yes" in out
    assert "Pressing Submit" in out
    assert ("show", "horse solver thinking: day 1") in board.log


def test_dry_run_draws_but_does_not_press(monkeypatch):
    client, board, code, _ = run(monkeypatch, dry_run=True)
    assert code == 0 and board.presses == [] and len(board.walls) == 10
    assert board.banners[-1][0].startswith("Dry run: not pressing Submit. Optimal: score 68")


def test_progress_level_is_left_alone(monkeypatch, capsys):
    def setup(board, bridge):
        board.walls = {1, 2}
    _, board, code, _ = run(monkeypatch, st=state(on_board=2), board_setup=setup, idle=20)
    assert code == 0 and board.walls == {1, 2} and board.presses == []
    assert "Current progress detected" in capsys.readouterr().out


def test_closing_the_browser_is_a_normal_exit(monkeypatch, capsys):
    bridge = FakeBridge()
    board = FakeBoard(bridge, state(), daily_json())
    board.until = lambda: True  # closed at the first check
    real = play_mod.play_interactive
    monkeypatch.setattr(play_mod, "play_interactive", lambda *a, **kw: real(
        *a, **{**kw, "make_bridge": lambda p: bridge, "open_board": lambda p, l, *x, **k: board}))
    client = FakeClient(daily_json())
    code = commands.play(client, "2025-12-30", interactive=True)
    assert code == 0 and board.presses == []
    assert "Browser closed" in capsys.readouterr().out


def test_browser_gone_while_opening_is_a_normal_exit(monkeypatch):
    client = FakeClient(daily_json())
    client.page.closed = True

    def boom(page, level, *a, **k):
        raise RuntimeError("Target closed")
    real = play_mod.play_interactive
    monkeypatch.setattr(play_mod, "play_interactive", lambda *a, **kw: real(
        *a, **{**kw, "make_bridge": lambda p: FakeBridge(), "open_board": boom}))
    assert commands.play(client, "2025-12-30", interactive=True) == 0


def test_ctrl_c_propagates(monkeypatch):
    bridge = FakeBridge()
    board = FakeBoard(bridge, state(), daily_json())
    board.script = [lambda: (_ for _ in ()).throw(KeyboardInterrupt)]
    real = play_mod.play_interactive
    monkeypatch.setattr(play_mod, "play_interactive", lambda *a, **kw: real(
        *a, **{**kw, "make_bridge": lambda p: bridge, "open_board": lambda p, l, *x, **k: board}))
    with pytest.raises(KeyboardInterrupt):
        commands.play(FakeClient(daily_json()), "2025-12-30", interactive=True, dry_run=True)


def test_submit_failure_is_narrated(monkeypatch, capsys):
    def setup(board, bridge):
        board.press = lambda *a, **k: board.presses.append(a[0]) or True
        board.take_dialogs = lambda: ["Error: Failed to fetch"]
    _, board, code, _ = run(monkeypatch, board_setup=setup)
    assert board.banners[-1] == ("Submit failed: Error: Failed to fetch", "error")
    assert "Submit failed: Error: Failed to fetch" in capsys.readouterr().out


def test_reset_event_after_progress_hands_level_to_solver(monkeypatch):
    def setup(board, bridge):
        board.walls = {1}

        def user_reset():
            board.walls = set()
            board.st = state()
            bridge.push(Event("reset"))
        board.script = [lambda: None, user_reset]
    _, board, _, _ = run(monkeypatch, st=state(on_board=1), board_setup=setup, dry_run=True)
    assert len(board.walls) == 10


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



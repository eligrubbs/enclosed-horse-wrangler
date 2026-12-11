"""Tests for the argparse wiring in horse.cli."""
import pytest

from horse.scraper.store import Store

from horse import cli
from horse.scraper import commands
from tests.horse.scraper.test_commands import FakeClient, dailies


def test_defaults():
    args = cli.build_parser().parse_args(["fetch"])
    assert (str(args.data_dir), args.delay, args.verbose) == ("data", 1.0, False)
    assert (args.kind, args.since, args.limit, args.refresh) == ("all", None, None, False)


def test_options_parse():
    args = cli.build_parser().parse_args(
        ["--data-dir", "x", "--delay", "0.5", "-v", "fetch", "--kind", "bonus",
         "--since", "2026-01-02", "--limit", "5", "--refresh"])
    assert (str(args.data_dir), args.delay, args.verbose) == ("x", 0.5, True)
    assert (args.kind, args.since, args.limit, args.refresh) == ("bonus", "2026-01-02", 5, True)
    assert cli.build_parser().parse_args(["translate", "--kind", "weekly"]).kind == "weekly"


@pytest.mark.parametrize("argv", [[], ["nope"], ["fetch", "--kind", "x"],
                                  ["fetch", "--since", "yesterday"]])
def test_bad_arguments_exit(argv):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(argv)


def test_translate_runs_end_to_end(tmp_path, capsys):
    data = tmp_path / "data"
    from horse.scraper.store import Store
    commands.fetch(Store(data), FakeClient({"daily": dailies(3)}), "daily",
                   today="2026-02-01", log=lambda m: None)
    assert cli.main(["--data-dir", str(data), "translate"]) == 0
    out = capsys.readouterr().out
    assert "written: 3" in out
    assert len(list((data / "games" / "daily").glob("*.horse"))) == 3


def test_fetch_uses_client_and_reports(tmp_path, monkeypatch, capsys):
    fake = FakeClient({"daily": dailies(4)})

    class Ctx:
        def __init__(self, *a, **kw):
            pass
        def __enter__(self):
            return fake
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli, "SiteClient", Ctx)
    assert cli.main(["--data-dir", str(tmp_path), "fetch", "--kind", "daily"]) == 0
    assert "4 fetched, 0 already present, 0 failed" in capsys.readouterr().out


def test_fetch_ctrl_c_exits_130(tmp_path, monkeypatch):
    class Boom(FakeClient):
        def archive(self, *a, **kw):
            raise KeyboardInterrupt

    class Ctx:
        def __init__(self, *a, **kw):
            pass
        def __enter__(self):
            return Boom({})
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli, "SiteClient", Ctx)
    assert cli.main(["--data-dir", str(tmp_path), "fetch"]) == 130


def test_solutions_and_verify_parse():
    args = cli.build_parser().parse_args(["solutions", "--kind", "weekly", "--limit", "3",
                                          "--refresh"])
    assert (args.kind, args.limit, args.refresh) == ("weekly", 3, True)
    args = cli.build_parser().parse_args(["verify", "--mode", "divorce", "--time-limit", "5"])
    assert (args.kind, args.mode, args.time_limit, args.limit) == ("all", "divorce", 5.0, None)
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["verify", "--mode", "x"])


def _patch_client(monkeypatch, fake):
    class Ctx:
        def __init__(self, *a, **kw):
            pass
        def __enter__(self):
            return fake
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cli, "SiteClient", Ctx)


def test_solutions_cli_exit_codes(tmp_path, monkeypatch, capsys):
    from tests.horse.scraper.test_commands import SolutionClient, stored_daily
    store = Store(tmp_path)
    stored_daily(store)
    fake = SolutionClient({}, {})
    _patch_client(monkeypatch, fake)
    assert cli.main(["--data-dir", str(tmp_path), "solutions"]) == 0
    assert "1 no optimal submission" in capsys.readouterr().out
    fake.failing = {"d0001"}
    assert cli.main(["--data-dir", str(tmp_path), "solutions"]) == 1
    fake.blocked = True
    fake.failing = set()
    assert cli.main(["--data-dir", str(tmp_path), "solutions"]) == 2


def test_verify_cli_empty_store(tmp_path, capsys):
    assert cli.main(["--data-dir", str(tmp_path), "verify"]) == 0
    assert "OK: 0, MISMATCH: 0" in capsys.readouterr().out

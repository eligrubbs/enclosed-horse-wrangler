"""Tests for the argparse wiring in horse.cli."""
import pytest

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

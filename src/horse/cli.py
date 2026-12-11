"""cli entrypoint for the horse commands"""
import argparse
import datetime
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from horse.scraper import commands
from horse.scraper.client import Blocked, SiteClient
from horse.scraper.store import Store


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="horse", description="enclose.horse puzzle tools.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"),
                        help="folder for raw data, games and solutions (default: ./data)")
    parser.add_argument("--delay", type=float, default=1.0,
                        help="seconds between site requests (default: 1.0)")
    parser.add_argument("-v", "--verbose", action="store_true", help="print progress")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("fetch", help="download puzzles from the site into data/raw")
    p.add_argument("--kind", choices=commands.KIND_CHOICES, default="all")
    p.add_argument("--since", metavar="YYYY-MM-DD", type=_date,
                   help="stop at puzzles older than this date")
    p.add_argument("--limit", type=int, metavar="N", help="at most N puzzles per kind")
    p.add_argument("--refresh", action="store_true",
                   help="re-save puzzles already stored and don't stop at stored pages")
    p.set_defaults(func=_fetch)

    p = sub.add_parser("translate", help="turn stored puzzles into .horse files (offline)")
    p.add_argument("--kind", choices=commands.KIND_CHOICES, default="all")
    p.set_defaults(func=_translate)

    p = sub.add_parser("solutions", help="download optimal site solutions into .solution files")
    p.add_argument("--kind", choices=commands.KIND_CHOICES, default="all")
    p.add_argument("--limit", type=int, metavar="N", help="at most N puzzles per kind")
    p.add_argument("--refresh", action="store_true",
                   help="redo puzzles that already have a .solution")
    p.set_defaults(func=_solutions)

    p = sub.add_parser("verify", help="check our solver against stored solutions (offline)")
    p.add_argument("--kind", choices=commands.KIND_CHOICES, default="all")
    p.add_argument("--mode", choices=("regular", "lovebirds", "breakup", "divorce"))
    p.add_argument("--time-limit", type=float, default=60.0, metavar="S",
                   help="seconds per puzzle (default: 60)")
    p.add_argument("--limit", type=int, metavar="N", help="at most N puzzles per kind")
    p.add_argument("--backend", choices=("cbc", "highs"), default="cbc",
                   help="ILP solver backend (default: cbc)")
    p.set_defaults(func=_verify)

    p = sub.add_parser("solve", help="solve a .horse file with our solver (offline)")
    p.add_argument("file", type=Path, metavar="FILE.horse")
    p.add_argument("--save", action="store_true", help="write FILE.horse.solution")
    p.add_argument("--time-limit", type=float, default=60.0, metavar="S",
                   help="solver time limit in seconds (default: 60)")
    p.add_argument("--backend", choices=("cbc", "highs"), default="cbc",
                   help="ILP solver backend (default: cbc)")
    p.set_defaults(func=_solve)

    p = sub.add_parser("play", help="solve a site puzzle and submit it if optimal")
    p.add_argument("--date", type=_date, metavar="YYYY-MM-DD",
                   help="puzzle date (default: today)")
    p.add_argument("--bonus", action="store_true", help="play the day's bonus puzzle")
    p.add_argument("--weekly", action="store_true", help="play the weekly puzzle")
    p.add_argument("--dry-run", action="store_true", help="solve and show, but never submit")
    p.add_argument("--time-limit", type=float, default=60.0, metavar="S",
                   help="solver time limit in seconds (default: 60)")
    p.add_argument("--interactive", action="store_true",
                   help="watch the solver on the site in a browser; you press Submit")
    p.set_defaults(func=_play)
    return parser


def _date(text: str) -> str:
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {text!r}") from None
    return text


def _fetch(args: argparse.Namespace, store: Store, log: Callable[[str], None]) -> int:
    summary = commands.FetchSummary()
    code = 0
    try:
        with SiteClient(store.profile_dir, delay=args.delay) as client:
            commands.fetch(store, client, args.kind, args.since, args.limit, args.refresh,
                           today=datetime.date.today().isoformat(), summary=summary, log=log)
    except Blocked as exc:
        print(f"Blocked by the site, giving up: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("Interrupted; stored data is intact, run again to resume.", file=sys.stderr)
        code = 130
    for line in summary.lines():
        print(line)
    return code or (1 if sum(summary.failed.values()) else 0)


def _translate(args: argparse.Namespace, store: Store, log: Callable[[str], None]) -> int:
    summary = commands.translate(store, args.kind, log=log)
    for line in summary.lines():
        print(line)
    return 0


def _solutions(args: argparse.Namespace, store: Store, log: Callable[[str], None]) -> int:
    summary = commands.SolutionsSummary()
    code = 0
    try:
        with SiteClient(store.profile_dir, delay=args.delay) as client:
            commands.solutions(store, client, args.kind, args.limit, args.refresh,
                               today=datetime.date.today().isoformat(), summary=summary, log=log)
    except Blocked as exc:
        print(f"Blocked by the site, giving up: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("Interrupted; stored data is intact, run again to resume.", file=sys.stderr)
        code = 130
    for line in summary.lines():
        print(line)
    return code or (1 if summary.failed else 0)


def _verify(args: argparse.Namespace, store: Store, log: Callable[[str], None]) -> int:
    summary = commands.VerifySummary()
    try:
        commands.verify(store, args.kind, args.mode, args.time_limit, args.limit, summary,
                        emit=lambda line: print(line, flush=True), backend=args.backend)
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    for line in summary.lines():
        print(line)
    return 1 if summary.failed else 0


def _solve(args: argparse.Namespace, store: Store, log: Callable[[str], None]) -> int:
    return commands.solve_file(args.file, args.save, args.time_limit, backend=args.backend)


def _play(args: argparse.Namespace, store: Store, log: Callable[[str], None]) -> int:
    try:
        with SiteClient(store.profile_dir, delay=args.delay, headed=args.interactive) as client:
            return commands.play(client, args.date, args.bonus, args.weekly, args.dry_run,
                                 args.time_limit, interactive=args.interactive)
    except Blocked as exc:
        print(f"Blocked by the site, giving up: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130


def main(argv: Sequence[str] | None = None) -> int:
    """main entrypoint for cli"""
    args = build_parser().parse_args(argv)
    log = (lambda msg: print(msg, file=sys.stderr)) if args.verbose else (lambda msg: None)
    return args.func(args, Store(args.data_dir), log)


if __name__ == "__main__":
    sys.exit(main())

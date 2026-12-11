"""The `fetch` and `translate` commands as plain functions over a Store (and a client), so they
can be tested with a fake client and no network."""
import datetime
import os
import tempfile
import time
from collections import Counter
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from horse.scraper.client import ApiError, Blocked, NotFound
from horse.scraper.store import KIND_KEY, Store
from horse.scraper.translate import (
    SiteLevel, UnsupportedLevel, cell_to_site_index, decode_wall_data, site_index_to_cell,
    to_game_text,
)
from horse.solver.game import Game, GameFileError
from horse.solver.mode import GameMode
from horse.solver.solution import Solution, SolutionFileError, solution_path
from horse.solver.solver import SolverError, solve

KIND_CHOICES = ("daily", "weekly", "bonus", "all")
MAX_PAGE_FAILURES = 3
"""Consecutive failed archive pages before a kind is abandoned."""
_TABS = ("daily", "bonus", "weekly")
"""Fetch order: bonus puzzles need their parent dailies stored first."""


class ArchiveClient(Protocol):
    def archive(self, tab: str, page: int, before: str, limit: int = 24) -> dict: ...


class SolutionClient(Protocol):
    def stats(self, level_id: str) -> dict: ...
    def submission(self, sub_id: str) -> dict: ...


def expand_kinds(kind: str) -> tuple[str, ...]:
    return _TABS if kind == "all" else (kind,)


# ---- fetch

@dataclass
class FetchSummary:
    fetched: Counter = field(default_factory=Counter)
    present: Counter = field(default_factory=Counter)
    failed: Counter = field(default_factory=Counter)

    def lines(self) -> list[str]:
        out = []
        for kind in _TABS:
            if self.fetched[kind] or self.present[kind] or self.failed[kind]:
                out.append(f"{kind}: {self.fetched[kind]} fetched, "
                           f"{self.present[kind]} already present, {self.failed[kind]} failed")
        out.append(f"total: {sum(self.fetched.values())} fetched, "
                   f"{sum(self.present.values())} already present, "
                   f"{sum(self.failed.values())} failed")
        return out


def fetch(store: Store, client: ArchiveClient, kind: str = "all", since: str | None = None,
          limit: int | None = None, refresh: bool = False, today: str = "",
          summary: FetchSummary | None = None,
          log: Callable[[str], None] = print) -> FetchSummary:
    """Page through the archive tab of each kind, newest first, saving every item raw.

    Stops a kind at `since` (items dated before it are not stored), after `limit` items, when
    the archive has no more pages, or after a fully stored page once the store holds as many
    levels of the kind as the site reports (so a run cut short resumes where it stopped; not
    with `refresh`, which re-saves everything). `limit` counts items seen, stored or not.

    A bonus item carries its map, but no parent id: its parent is the daily with the same
    number, which must be stored already (hence the fetch order). An `ApiError` is counted and
    logged (a failed page is skipped, and three in a row end the kind); `Blocked` propagates, with `summary` holding the counts so far.
    """
    summary = summary if summary is not None else FetchSummary()
    for k in expand_kinds(kind):
        _fetch_kind(store, client, k, since, limit, refresh, today, summary, log)
    return summary


def _fetch_kind(store, client, kind, since, limit, refresh, today, summary, log) -> None:
    seen = 0
    dailies = _dailies_by_number(store) if kind == "bonus" else {}
    stored = _count_stored(store, kind)
    page = 1
    page_failures = 0
    while True:
        try:
            data = client.archive(kind, page, before=today)
        except Blocked:
            raise
        except ApiError as exc:
            summary.failed[kind] += 1
            _warn(f"{kind}: archive page {page} failed: {exc}")
            page_failures += 1
            if page_failures >= MAX_PAGE_FAILURES:
                return
            page += 1
            continue
        page_failures = 0
        items = data.get("items", [])
        all_present = bool(items)
        done = False
        for item in items:
            if since and item["date"] < since:
                done = True
                break
            if limit is not None and seen >= limit:
                done = True
                break
            seen += 1
            present = store.has_raw(item["id"])
            all_present = all_present and present
            if present and not refresh:
                summary.present[kind] += 1
                continue
            parent = None
            if kind == "bonus":
                parent = dailies.get(item.get("number"))
                if parent is None or parent.get("bonusType") != item.get("bonusType"):
                    summary.failed[kind] += 1
                    _warn(f"bonus {item['id']}: no matching stored daily "
                          f"(number {item.get('number')})")
                    continue
                parent = parent["id"]
            store.save_raw(item["id"], item, kind, parent)
            summary.fetched[kind] += 1
            stored += 0 if present else 1
        log(f"{kind}: page {page} done ({seen} items seen)")
        if done or not data.get("hasMore") or (all_present and not refresh and stored >= data.get("total", 0)):
            return
        page += 1


def _warn(msg: str) -> None:
    print(msg, file=sys.stderr)


def _count_stored(store: Store, kind: str) -> int:
    return sum(1 for p in store.levels_dir.glob("*.json")
               if store.load_raw(p.stem).get(KIND_KEY) == kind)


def _dailies_by_number(store: Store) -> dict[int, dict]:
    out = {}
    for path in store.levels_dir.glob("*.json"):
        raw = store.load_raw(path.stem)
        if raw.get(KIND_KEY) == "daily":
            out[raw.get("number")] = raw
    return out


# ---- translate

@dataclass
class TranslateSummary:
    counts: Counter = field(default_factory=Counter)
    """(kind, mode name) -> number of levels with a valid `.horse` file."""
    written: int = 0
    unchanged: int = 0
    skipped: list[str] = field(default_factory=list)
    """The lines of skipped.txt."""

    def lines(self) -> list[str]:
        out = [f"{kind} {mode}: {n}" for (kind, mode), n in sorted(self.counts.items())]
        out.append(f"written: {self.written}, unchanged: {self.unchanged}, "
                   f"skipped: {len(self.skipped)}")
        return out


def translate(store: Store, kind: str = "all",
              log: Callable[[str], None] = print) -> TranslateSummary:
    """Translate every stored level of the chosen kinds to a `.horse` file. A level that is
    unsupported or fails validation never stops the run: it goes to skipped.txt."""
    kinds = expand_kinds(kind)
    summary = TranslateSummary()

    def broken(raw: dict, exc: Exception) -> None:
        summary.skipped.append(_skip_line(raw.get(KIND_KEY, "?"), raw.get("id", "?"),
                                          raw.get("name", ""), exc))

    with tempfile.TemporaryDirectory() as tmp:
        for level in store.iter_raw_levels(on_error=broken):
            if level.kind not in kinds:
                continue
            try:
                text = to_game_text(level)
                check = Path(tmp) / "check.horse"
                check.write_text(text)
                game = Game(check)
            except (UnsupportedLevel, ValueError, GameFileError) as exc:
                summary.skipped.append(_skip_line(level.kind, level.id, level.name, exc))
                continue
            summary.counts[(level.kind, game.mode.name)] += 1
            if store.write_text_if_changed(store.game_path(level), text):
                summary.written += 1
            else:
                summary.unchanged += 1
    summary.skipped.sort()
    store.write_text(store.skipped_path, "".join(line + "\n" for line in summary.skipped))
    return summary


def _skip_line(kind: str, level_id: str, name: str, exc: Exception) -> str:
    reason = exc.reason if isinstance(exc, UnsupportedLevel) else str(exc)
    return f"{kind} {level_id} {name}: {reason}".replace("\n", " ")


# ---- solutions

@dataclass
class SolutionsSummary:
    saved: Counter = field(default_factory=Counter)
    present: Counter = field(default_factory=Counter)
    no_optimal: Counter = field(default_factory=Counter)
    disagreements: Counter = field(default_factory=Counter)
    errors: Counter = field(default_factory=Counter)

    def lines(self) -> list[str]:
        out = []
        for kind in _TABS:
            parts = (self.saved[kind], self.present[kind], self.no_optimal[kind],
                     self.disagreements[kind], self.errors[kind])
            if any(parts):
                out.append(f"{kind}: {parts[0]} saved, {parts[1]} already present, "
                           f"{parts[2]} no optimal submission, {parts[3]} scoring "
                           f"disagreements, {parts[4]} errors")
        out.append(f"total: {sum(self.saved.values())} saved, "
                   f"{sum(self.present.values())} already present, "
                   f"{sum(self.no_optimal.values())} no optimal submission, "
                   f"{sum(self.disagreements.values())} scoring disagreements, "
                   f"{sum(self.errors.values())} errors")
        return out

    @property
    def failed(self) -> bool:
        return bool(sum(self.disagreements.values()) or sum(self.errors.values()))


def solutions(store: Store, client: SolutionClient, kind: str = "all", limit: int | None = None,
              refresh: bool = False, today: str = "", summary: SolutionsSummary | None = None,
              log: Callable[[str], None] = print) -> SolutionsSummary:
    """Fetch, for each stored level, the first leaderboard submission that reaches the optimal
    score, and save it as a `.solution` next to the `.horse` file.

    Levels without a `.horse` file (skipped by translate) are left out. `limit` counts levels
    per kind. A submission that doesn't score `optimalScore` under our rules is a scoring
    disagreement: it is printed and counted, and nothing is saved. A level with no optimal
    entry is counted separately. An `ApiError` is counted and the run goes on; `Blocked`
    propagates, with `summary` holding the counts so far.
    """
    summary = summary if summary is not None else SolutionsSummary()
    kinds = expand_kinds(kind)
    seen: Counter = Counter()
    for level in store.iter_raw_levels(on_error=lambda raw, exc: _warn(f"bad level: {exc}")):
        if level.kind not in kinds or not store.game_path(level).exists():
            continue
        if limit is not None and seen[level.kind] >= limit:
            continue
        seen[level.kind] += 1
        if store.solution_path(level).exists() and not refresh:
            summary.present[level.kind] += 1
            continue
        try:
            _solve_from_site(store, client, level, today, summary, log)
        except Blocked:
            raise
        except ApiError as exc:
            summary.errors[level.kind] += 1
            _warn(f"{level.kind} {level.id}: {exc}")
    return summary


def _solve_from_site(store, client, level: SiteLevel, today, summary, log) -> None:
    optimal = level.optimal_score
    if optimal is None:
        optimal = store.load_raw(level.id).get("optimalScore")
    stats = client.stats(level.id)
    entry = next((e for e in stats.get("leaderboard", []) if e.get("score") == optimal), None)
    if entry is None:
        summary.no_optimal[level.kind] += 1
        _warn(f"{level.kind} {level.id} {level.name}: no optimal submission "
              f"(optimal score {optimal})")
        return
    if store.has_submission(entry["id"]):
        sub = store.load_submission(entry["id"])
    else:
        sub = client.submission(entry["id"])
        store.save_submission(entry["id"], sub)
    rows = level.map.count("\n") + 1
    cols = len(level.map.split("\n")[0])
    walls = [site_index_to_cell(i, cols)
             for i in decode_wall_data(sub["wallData"], rows, cols)]
    game = Game(store.game_path(level))
    comments = (f"source submission: {entry['id']}",
                f"player: {entry.get('playerName', sub.get('playerName', ''))}",
                f"leaderboard rank: {entry.get('rank', '?')}",
                f"fetched: {today}")
    got, why = "invalid", ""
    try:
        solution = Solution.from_walls(game, walls, comments=comments)
        got = solution.score
    except SolutionFileError as exc:
        why = f" ({exc})"
    if got != optimal:
        summary.disagreements[level.kind] += 1
        print(f"SCORING DISAGREEMENT {level.kind} {level.id} {level.name} "
              f"(submission {entry['id']}): expected {optimal}, got {got}{why}",
              file=sys.stderr)
        return
    path = store.solution_path(level)
    tmp = path.with_name(path.name + ".tmp")
    try:
        solution.save(tmp, game)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    summary.saved[level.kind] += 1
    log(f"{level.kind} {level.id}: saved {path.name}")


# ---- verify

@dataclass
class VerifyResult:
    path: Path
    status: str
    seconds: float
    detail: str = ""


@dataclass
class VerifySummary:
    results: list[VerifyResult] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)

    @property
    def failed(self) -> bool:
        return bool(self.count("MISMATCH") or self.count("NONE"))

    def lines(self) -> list[str]:
        out = [f"OK: {self.count('OK')}, MISMATCH: {self.count('MISMATCH')}, "
               f"TIMEOUT: {self.count('TIMEOUT')}, NONE: {self.count('NONE')}, "
               f"total time: {sum(r.seconds for r in self.results):.1f}s"]
        slowest = sorted(self.results, key=lambda r: -r.seconds)[:10]
        if slowest:
            out.append("slowest:")
            out.extend(f"  {r.seconds:7.2f}s  {r.status:8} {r.path.name}" for r in slowest)
        return out


def verify(store: Store, kind: str = "all", mode: str | None = None, time_limit: float = 60.0,
           limit: int | None = None, summary: VerifySummary | None = None,
           emit: Callable[[str], None] = print, backend: str = "cbc") -> VerifySummary:
    """Solve every `.horse` that has a `.solution` and compare scores. TIMEOUT: the solver hit
    its time limit with an unproven answer (the score still agrees); MISMATCH: scores differ;
    NONE: the solver found no enclosure. A solver error that is a time limit
    with no answer yet is a TIMEOUT too."""
    summary = summary if summary is not None else VerifySummary()
    want = GameMode(mode) if mode else None
    for k in expand_kinds(kind):
        done = 0
        for path in sorted((store.games_dir / k).glob("*.horse")):
            sol_path = solution_path(path)
            if not sol_path.exists():
                continue
            game = Game(path)
            if want is not None and game.mode is not want:
                continue
            if limit is not None and done >= limit:
                break
            done += 1
            expected = Solution.load(sol_path, game)
            start = time.monotonic()
            try:
                ours = solve(game, time_limit=time_limit, backend=backend)
            except SolverError as exc:
                # e.g. the time limit ran out before any answer was found
                ours, error = None, str(exc)
            else:
                error = ""
            secs = time.monotonic() - start
            if error:
                status = "TIMEOUT" if "TimeLimit" in error else "NONE"
                result = VerifyResult(path, status, secs, f"{error}; expected {expected.score}")
            elif ours is None:
                result = VerifyResult(path, "NONE", secs, f"expected {expected.score}")
            elif ours.score > expected.score or (ours.optimal and ours.score != expected.score):
                result = VerifyResult(path, "MISMATCH", secs,
                                      f"expected {expected.score}, got {ours.score}")
            elif not ours.optimal:
                result = VerifyResult(path, "TIMEOUT", secs,
                                      f"score {ours.score}, expected {expected.score}")
            else:
                result = VerifyResult(path, "OK", secs)
            summary.results.append(result)
            emit(f"{result.status:8} {secs:7.2f}s  {k}/{path.name} {result.detail}".rstrip())
    return summary


# ---- solve and play

def _atomic_save(solution: Solution, path: Path, game: Game) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        solution.save(tmp, game)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def describe(game: Game, solution: Solution, emit: Callable[[str], None] = print) -> None:
    """Print the grid (X on walls), the score, per-area scores, walls used and optimality."""
    for line in solution.grid_lines(game):
        emit(line)
    emit(f"Score: {solution.score}")
    emit(f"Area scores: {', '.join(str(s) for s in solution.scores)}")
    emit(f"Walls: {len(solution.walls)} of {game.budget}")
    emit("Optimal: " + ("yes (proven)" if solution.optimal else "not proven (time limit reached)"))


def solve_file(path: Path, save: bool = False, time_limit: float = 60.0,
               emit: Callable[[str], None] = print, backend: str = "cbc") -> int:
    """Solve a `.horse` file and print the answer. Returns the exit code."""
    path = Path(path)
    try:
        game = Game(path)
    except (OSError, GameFileError) as exc:
        print(f"Cannot load {path}: {exc}", file=sys.stderr)
        return 1
    try:
        solution = solve(game, time_limit=time_limit, backend=backend)
    except SolverError as exc:
        print(f"Solver failed: {exc}", file=sys.stderr)
        return 1
    if solution is None:
        print("No enclosure found.", file=sys.stderr)
        return 1
    describe(game, solution, emit)
    if save:
        target = solution_path(path)
        _atomic_save(solution, target, game)
        emit(f"Saved {target}")
    return 0


class PlayClient(Protocol):
    def daily(self, date: str) -> dict: ...
    def weekly(self, date: str) -> dict: ...
    def bonus(self, daily_id: str) -> dict: ...
    def submit(self, level_id: str, walls: list[int]) -> dict: ...


def play(client: PlayClient, date: str | None = None, bonus: bool = False, weekly: bool = False,
         dry_run: bool = False, time_limit: float = 60.0,
         emit: Callable[[str], None] = print, interactive: bool = False) -> int:
    """Fetch a puzzle, solve it, and submit only if we match the site's optimal score.

    With `interactive`, the solve is drawn on the site's board and, if our score equals the
    site's optimal and the level is not yet submitted, the site's own Submit button is pressed
    (never the API). `dry_run` then means "draw, but don't press".
    """
    def fail(msg: str) -> int:
        print(msg, file=sys.stderr)
        return 1

    if bonus and weekly:
        return fail("--bonus and --weekly can't be used together.")
    date = date or datetime.date.today().isoformat()
    try:
        if weekly:
            level = SiteLevel.from_json(client.weekly(date), "weekly")
        else:
            daily = SiteLevel.from_json(client.daily(date), "daily")
            level = daily
            if bonus:
                level = SiteLevel.from_json(client.bonus(daily.id), "bonus", parent=daily)
    except NotFound:
        return fail(f"No {'bonus ' if bonus else 'weekly ' if weekly else ''}puzzle found for {date}.")
    except ApiError as exc:
        return fail(f"Site error: {exc}")
    emit(f"{level.kind} #{level.number} {level.date} {level.name!r} (id {level.id}), "
         f"budget {level.budget}, site optimal {level.optimal_score}")

    try:
        text = to_game_text(level)
    except UnsupportedLevel as exc:
        return fail(f"Unsupported puzzle, not solving: {exc.reason}")
    with tempfile.TemporaryDirectory() as tmp:
        game_file = Path(tmp) / "level.horse"
        game_file.write_text(text)
        try:
            game = Game(game_file)
        except GameFileError as exc:
            return fail(f"Translated game is invalid: {exc}")
    if interactive:
        from horse.interactive.play import play_interactive
        return play_interactive(client, level, game, time_limit, emit=emit,
                                submit=not dry_run)
    try:
        solution = solve(game, time_limit=time_limit)
    except SolverError as exc:
        return fail(f"Solver failed: {exc}")
    if solution is None:
        return fail("No enclosure found.")
    describe(game, solution, emit)

    if level.optimal_score is None:
        return fail("The site gave no optimal score; refusing to submit.")
    if solution.score != level.optimal_score:
        return fail(f"Our score {solution.score} differs from the site's optimal "
                    f"{level.optimal_score}; refusing to submit.")
    cols = len(level.map.split("\n")[0])
    walls = sorted(cell_to_site_index(cell, cols) for cell in solution.walls)
    if dry_run:
        emit(f"Dry run, not submitting. Walls to submit: {walls}")
        return 0
    try:
        result = client.submit(level.id, walls)
    except ApiError as exc:
        return fail(f"Submit failed: {exc}")
    emit(f"Submitted. Score: {result.get('score')}, rank: {result.get('rank')}, "
         f"percentile: {result.get('percentile')}")
    return 0

"""The `fetch` and `translate` commands as plain functions over a Store (and a client), so they
can be tested with a fake client and no network."""
import tempfile
from collections import Counter
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from horse.scraper.client import ApiError, Blocked
from horse.scraper.store import KIND_KEY, Store
from horse.scraper.translate import UnsupportedLevel, to_game_text
from horse.solver.game import Game, GameFileError

KIND_CHOICES = ("daily", "weekly", "bonus", "all")
MAX_PAGE_FAILURES = 3
"""Consecutive failed archive pages before a kind is abandoned."""
_TABS = ("daily", "bonus", "weekly")
"""Fetch order: bonus puzzles need their parent dailies stored first."""


class ArchiveClient(Protocol):
    def archive(self, tab: str, page: int, before: str, limit: int = 24) -> dict: ...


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

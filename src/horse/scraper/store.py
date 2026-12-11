"""On-disk store for scraped data: raw API JSON, `.horse` and `.solution` files. No network access."""
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path

from horse.scraper.translate import KINDS, SiteLevel, game_filename
from horse.solver.solution import solution_path as solution_path_for

KIND_KEY = "_kind"
PARENT_KEY = "_parent"
_KIND_ORDER = ("daily", "bonus", "weekly")


class Store:
    """The `data/` folder:

    raw/levels/{id}.json, raw/submissions/{subId}.json,
    games/{daily,bonus,weekly}/<game_filename>[.solution], skipped.txt, profile/
    """

    def __init__(self, root: Path):
        self.root = Path(root)

    # ---- locations

    @property
    def levels_dir(self) -> Path:
        return self.root / "raw" / "levels"

    @property
    def submissions_dir(self) -> Path:
        return self.root / "raw" / "submissions"

    @property
    def games_dir(self) -> Path:
        return self.root / "games"

    @property
    def profile_dir(self) -> Path:
        return self.root / "profile"

    @property
    def skipped_path(self) -> Path:
        return self.root / "skipped.txt"

    def game_path(self, level: SiteLevel) -> Path:
        return self.games_dir / level.kind / game_filename(level)

    def solution_path(self, level: SiteLevel) -> Path:
        return solution_path_for(self.game_path(level))

    # ---- raw levels

    def has_raw(self, level_id: str) -> bool:
        return self._level_file(level_id).exists()

    def save_raw(self, level_id: str, data: dict, kind: str, parent: str | None = None) -> None:
        """Store the API JSON as received, plus `_kind` and `_parent` (the parent daily's id
        for a bonus puzzle, otherwise None)."""
        if kind not in KINDS:
            raise ValueError(f"Unknown kind {kind!r}, expected one of {KINDS}.")
        if kind == "bonus" and parent is None:
            raise ValueError("A bonus puzzle needs its parent daily id.")
        self.write_json(self._level_file(level_id), {**data, KIND_KEY: kind, PARENT_KEY: parent})

    def load_raw(self, level_id: str) -> dict:
        return json.loads(self._level_file(level_id).read_text())

    def iter_raw_levels(self, on_error: Callable[[dict, Exception], None] | None = None
                        ) -> Iterator[SiteLevel]:
        """Every stored level as a SiteLevel: dailies, then bonus puzzles, then weeklies, each
        sorted by number. A bonus puzzle's parent is read from the store.

        A level that can't be built (a missing parent, bad data) raises, unless `on_error` is
        given: then it is called with the raw JSON and the exception, and the level is left out.
        """
        raws = [json.loads(p.read_text()) for p in sorted(self.levels_dir.glob("*.json"))]
        by_id = {raw.get("id"): raw for raw in raws}
        levels = []
        for raw in raws:
            try:
                kind = raw[KIND_KEY]
                parent = None
                if kind == "bonus":
                    parent_raw = by_id.get(raw[PARENT_KEY])
                    if parent_raw is None:
                        raise ValueError(
                            f"Bonus {raw['id']} has no stored parent {raw[PARENT_KEY]!r}.")
                    parent = SiteLevel.from_json(parent_raw, parent_raw[KIND_KEY])
                levels.append(SiteLevel.from_json(raw, kind, parent))
            except (ValueError, KeyError, TypeError) as exc:
                if on_error is None:
                    raise
                on_error(raw, exc)
        levels.sort(key=lambda lv: (_KIND_ORDER.index(lv.kind), lv.number, lv.id))
        yield from levels

    # ---- raw submissions

    def has_submission(self, sub_id: str | int) -> bool:
        return self._submission_file(sub_id).exists()

    def save_submission(self, sub_id: str | int, data: dict) -> None:
        self.write_json(self._submission_file(sub_id), data)

    def load_submission(self, sub_id: str | int) -> dict:
        return json.loads(self._submission_file(sub_id).read_text())

    def iter_submissions(self) -> Iterator[dict]:
        for p in sorted(self.submissions_dir.glob("*.json")):
            yield json.loads(p.read_text())

    # ---- writing

    def write_text(self, path: Path, text: str) -> None:
        """Atomic write: a `*.tmp` file in the same folder, then `os.replace`. Creates parent
        folders. A failure leaves the old file untouched and removes the temporary file."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_text(text)
            os.replace(tmp, path)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def write_text_if_changed(self, path: Path, text: str) -> bool:
        """Write only if the content differs. Returns whether the file was written."""
        path = Path(path)
        if path.exists() and path.read_text() == text:
            return False
        self.write_text(path, text)
        return True

    def write_json(self, path: Path, data: dict) -> None:
        self.write_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")

    def _level_file(self, level_id: str) -> Path:
        return self.levels_dir / f"{level_id}.json"

    def _submission_file(self, sub_id: str | int) -> Path:
        return self.submissions_dir / f"{sub_id}.json"

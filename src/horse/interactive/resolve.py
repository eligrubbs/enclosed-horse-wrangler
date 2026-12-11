"""Turn what the page shows into a `SiteLevel`."""
from typing import Any

from horse.interactive.events import LevelState
from horse.scraper.translate import SiteLevel


def resolve_level(client: Any, state: LevelState, page_level_json: dict) -> SiteLevel:
    """The level `state` describes. `page_level_json` is the page's `window.__LEVEL__`.

    A daily's or weekly's `__LEVEL__` already has its number, date and optimal score, and a
    community level's is all there is (no optimum). Only a bonus needs the API: its map, budget,
    bonus type and optimum come from `/daily/bonus/<page id>`, and its daily is the parent.
    An unsupported mode is not rejected here: `to_game_text` raises `UnsupportedLevel`.
    """
    if state.kind == "bonus":
        parent_kind = "daily" if page_level_json.get("isDaily") else "community"
        parent = SiteLevel.from_json(page_level_json, parent_kind)
        return SiteLevel.from_json(client.bonus(state.page_id), "bonus", parent)
    if state.kind in ("daily", "weekly", "community"):
        return SiteLevel.from_json(page_level_json, state.kind)
    raise ValueError(f"Unknown level kind {state.kind!r}.")

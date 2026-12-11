"""The enclose.horse board in a Playwright page: click cells, read walls, show a banner."""
import time
from typing import Any

from horse.scraper.translate import SITE_URL, SiteLevel

INSET = 2.0
"""CSS px between the canvas edge and the grid, on every side."""

SEEN_HELP_KEY = "enclose_seen_help"
WEEKLY_INTRO_KEY = "enclose_weekly_intro_seen"

BANNER_ID = "horse-banner"
BANNER_COLOURS = {
    "progress": "#4a5568",
    "optimal": "#2f855a",
    "unproven": "#b7791f",
    "error": "#c53030",
}

_WALLS_JS = """() => {
  const id = window.__LEVEL__.id;
  const all = JSON.parse(localStorage.getItem('enclose_progress') || '{}');
  return (all[id] || {walls: []}).walls;
}"""

_BANNER_JS = """([id, text, colour]) => {
  let el = document.getElementById(id);
  if (!el) {
    el = document.createElement('div');
    el.id = id;
    el.style.cssText = 'position:fixed;top:0;left:50%;transform:translateX(-50%);'
      + 'z-index:2147483647;pointer-events:none;padding:4px 14px;color:#fff;'
      + 'font:600 14px sans-serif;border-radius:0 0 8px 8px;max-width:90vw;'
      + 'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
    document.body.appendChild(el);
  }
  el.textContent = text;
  el.style.background = colour;
}"""

_LOADED_JS = """(id) => !!window.__LEVEL__ && window.__LEVEL__.id === id
  && !!document.getElementById('game')"""

_OVERLAYS = ("#welcomeOverlay", "#weeklyIntroOverlay")


def cell_center(box: dict, rows: int, cols: int, site_index: int) -> tuple[float, float]:
    """Page CSS px of the centre of a cell, given the canvas bounding box."""
    tile_x = (box["width"] - 2 * INSET) / cols
    tile_y = (box["height"] - 2 * INSET) / rows
    r, c = divmod(site_index, cols)
    return (box["x"] + INSET + (c + 0.5) * tile_x,
            box["y"] + INSET + (r + 0.5) * tile_y)


def level_url(level: SiteLevel) -> str:
    """Every kind opens at `/play/<id>`; weeklies were checked live too."""
    return f"{SITE_URL}/play/{level.id}"


class SiteBoard:
    def __init__(self, page: Any, rows: int, cols: int):
        self.page = page
        self.rows = rows
        self.cols = cols

    def click(self, site_index: int) -> None:
        box = self.page.locator("#game").bounding_box()
        if box is None:
            raise RuntimeError("The board canvas is not on the page.")
        x, y = cell_center(box, self.rows, self.cols, site_index)
        self.page.mouse.click(x, y)

    def reset(self) -> None:
        """Press `c` (clear all walls), after moving focus off any input."""
        self.page.evaluate("() => { const a = document.activeElement;"
                           " if (a && a !== document.body && a.blur) a.blur(); }")
        self.page.keyboard.press("c")
        walls = self.read_walls()
        if walls:
            raise RuntimeError(f"Reset left {len(walls)} walls on the board.")

    def read_walls(self) -> set[int] | None:
        try:
            walls = self.page.evaluate(_WALLS_JS)
            return {int(w) for w in walls}
        except Exception:
            return None

    def show_banner(self, text: str, kind: str) -> None:
        colour = BANNER_COLOURS.get(kind, BANNER_COLOURS["progress"])
        self.page.evaluate(_BANNER_JS, [BANNER_ID, text, colour])


def open_level(page: Any, level: SiteLevel, timeout: float = 20.0,
               settle: float = 1.5) -> SiteBoard:
    """Load the level's page, clear modals, wait for the board and return it."""
    page.add_init_script(
        f"try {{ localStorage.setItem('{SEEN_HELP_KEY}', '1');"
        f" localStorage.setItem('{WEEKLY_INTRO_KEY}', '1'); }} catch (e) {{}}")
    page.goto(level_url(level), wait_until="domcontentloaded")
    try:
        page.wait_for_function(_LOADED_JS, arg=level.id, timeout=timeout * 1000)
    except Exception as e:
        loaded = None
        try:
            loaded = page.evaluate("() => window.__LEVEL__ && window.__LEVEL__.id")
        except Exception:
            pass
        if loaded and loaded != level.id:
            raise RuntimeError(
                f"Opened level {loaded!r}, expected {level.id!r} ({level_url(level)}).") from e
        raise RuntimeError(f"Level {level.id!r} did not load in {timeout:g}s.") from e
    for sel in _OVERLAYS:
        if page.locator(sel).count():
            page.click(f"{sel} canvas")
    time.sleep(settle)
    rows = level.map.split("\n")
    return SiteBoard(page, len(rows), len(rows[0]))

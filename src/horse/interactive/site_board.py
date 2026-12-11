"""The enclose.horse board in a Playwright page: click cells, read walls, show a banner."""
import time
from typing import Any, Callable

from horse.interactive.events import STATE_JS, LevelState
from horse.scraper.translate import SITE_URL, SiteLevel

CARD_HOLD = 2.5
"""Seconds an announced card stays fully visible."""

CARD_FADE = 0.4
"""Seconds an announced card takes to fade out."""

THINKING_FADE = 0.3
"""Seconds the thinking dialog takes to fade out before the walls are drawn."""

INSET = 2.0
"""CSS px between the canvas edge and the grid, on every side."""

SEEN_HELP_KEY = "enclose_seen_help"
WEEKLY_INTRO_KEY = "enclose_weekly_intro_seen"



class BrowserClosed(Exception):
    """The user closed the browser."""


BANNER_ID = "horse-banner"
BANNER_COLOURS = {
    "progress": "#4a5568",
    "optimal": "#2f855a",
    "unproven": "#b7791f",
    "error": "#c53030",
}

_WALLS_JS = """(levelId) => {
  const id = levelId || window.__LEVEL__.id;
  const J = (k) => { try { return JSON.parse(localStorage.getItem(k) || '{}'); } catch (e) { return {}; } };
  const prog = J('enclose_progress')[id], sub = J('enclose_submissions')[id];
  return {
    progress: prog ? prog.walls : null,
    submission: sub ? sub.walls : null,
    onBoard: Number(document.getElementById('wallsBudget').innerText)
      - Number(document.getElementById('wallsUsed').innerText),
  };
}"""


def pick_walls(data: dict) -> set[int] | None:
    """The walls on the board, from `_WALLS_JS`'s answer.

    The saved progress wins. A submitted level has none (the board shows the submission, and
    Reset or new clicks write nothing), so then the page's counter decides: it matching the
    submission means the board shows it, 0 means an empty board. Anything else is unknown.
    """
    if data["progress"] is not None:
        return {int(w) for w in data["progress"]}
    if data["submission"] is not None and data["onBoard"] == len(data["submission"]):
        return {int(w) for w in data["submission"]}
    if data["onBoard"] == 0:
        return set()
    return None


_BANNER_JS = """([id, text, colour]) => {
  let el = document.getElementById(id);
  if (!el) {
    el = document.createElement('div');
    el.id = id;
    // Same card as the thinking dialog, minus the spinner; clicks pass through to Submit.
    el.style.cssText = 'position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);'
      + 'z-index:2147483647;pointer-events:none;padding:22px 32px;color:#fff;'
      + 'border-radius:12px;text-align:center;max-width:80vw;'
      + 'font:600 18px sans-serif;box-shadow:0 4px 24px rgba(0,0,0,0.5);';
    document.body.appendChild(el);
  }
  el.textContent = text;
  el.style.background = colour;
}"""

THINKING_ID = "horse-thinking"
THINKING_STYLE_ID = "horse-thinking-style"

_THINKING_JS = """([id, styleId, text]) => {
  if (!document.getElementById(styleId)) {
    const style = document.createElement('style');
    style.id = styleId;
    style.textContent = '@keyframes horse-spin { to { transform: rotate(360deg); } }';
    document.head.appendChild(style);
  }
  let el = document.getElementById(id);
  if (!el) {
    el = document.createElement('div');
    el.id = id;
    el.style.cssText = 'position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);'
      + 'z-index:2147483647;pointer-events:none;padding:22px 32px;color:#fff;'
      + 'background:rgba(20,24,32,0.88);border-radius:12px;text-align:center;'
      + 'font:600 18px sans-serif;box-shadow:0 4px 24px rgba(0,0,0,0.5);';
    const spinner = document.createElement('div');
    spinner.style.cssText = 'width:36px;height:36px;margin:0 auto 14px;box-sizing:border-box;'
      + 'border:4px solid rgba(255,255,255,0.25);border-top-color:#fff;border-radius:50%;'
      + 'animation:horse-spin 0.9s linear infinite;';
    const label = document.createElement('div');
    el.appendChild(spinner);
    el.appendChild(label);
    document.body.appendChild(el);
  }
  el.lastChild.textContent = text;
}"""

_HIDE_THINKING_JS = """([id, styleId]) => {
  for (const x of [document.getElementById(id), document.getElementById(styleId)]) {
    if (x) x.remove();
  }
}"""

_FADE_OUT_JS = """([id, ms, styleId]) => new Promise((resolve) => {
  const el = document.getElementById(id);
  const style = styleId && document.getElementById(styleId);
  const done = () => { el?.remove(); style?.remove(); resolve(); };
  if (!el) { style?.remove(); return resolve(); }
  el.animate([{opacity: 1}, {opacity: 0}], {duration: ms, easing: 'ease-out', fill: 'forwards'})
    .finished.then(done, done);
})"""

TARGET_ID = "horse-target"

_TARGET_JS = """([box, ms, id]) => new Promise((resolve) => {
  document.getElementById(id)?.remove();
  const el = document.createElement('div');
  el.id = id;
  el.style.cssText = `position:fixed;left:${box.x}px;top:${box.y}px;width:${box.width}px;`
    + `height:${box.height}px;box-sizing:border-box;border:3px solid #e53e3e;border-radius:8px;`
    + 'box-shadow:0 0 14px 4px rgba(229,62,62,0.6);pointer-events:none;z-index:2147483646;';
  document.body.appendChild(el);
  const anim = el.animate(
    [{transform: 'scale(2.5)', opacity: 0.3}, {transform: 'scale(1)', opacity: 1}],
    {duration: ms, easing: 'ease-in', fill: 'forwards'});
  const onKey = (e) => { if (e.key === 'Escape') anim.cancel(); };
  document.addEventListener('keydown', onKey, true);
  const done = (ok) => {
    document.removeEventListener('keydown', onKey, true);
    if (!ok) el.remove();
    resolve(ok);
  };
  anim.finished.then(() => done(true), () => done(false));
})"""

_FLASH_JS = """([id, ms]) => new Promise((resolve) => {
  const el = document.getElementById(id);
  if (!el) return resolve();
  el.style.background = 'rgba(229,62,62,0.45)';
  el.animate([{opacity: 1}, {opacity: 0}], {duration: ms, easing: 'ease-out', fill: 'forwards'})
    .finished.then(() => { el.remove(); resolve(); }, () => { el.remove(); resolve(); });
})"""

_LOADED_JS = """(id) => !!window.__LEVEL__ && window.__LEVEL__.id === id
  && !!document.getElementById('game')"""

_SUBMITTED_JS = """(id) => {
  try { return id in JSON.parse(localStorage.getItem('enclose_submissions') || '{}'); }
  catch (e) { return false; }
}"""

_VISIBLE_JS = """(sel) => { const e = document.querySelector(sel); return !!e && e.classList.contains('visible'); }"""

_HIDE_BANNER_JS = """(id) => { document.getElementById(id)?.remove(); }"""

_BONUS_ACTIVE_JS = """() => {
  const h1 = document.querySelector('h1');
  return !!document.getElementById('game') && !!h1 && /^How to Play\\s+-/.test(h1.textContent);
}"""

_UNICORN_BUTTON = "#playButtons canvas >> nth=-1"
_BONUS_INTRO_GO = "#bonusGoBtnWrap canvas"

_OVERLAYS = ("#welcomeOverlay", "#weeklyIntroOverlay")
_OVERLAY_BUTTONS = tuple(f"{sel} canvas" for sel in _OVERLAYS) + (_BONUS_INTRO_GO,)


def dismiss_overlays(page: Any, buttons: tuple[str, ...] = _OVERLAY_BUTTONS,
                     timeout: float | None = None) -> list[str]:
    """Click away the help, weekly-intro and bonus "Let's Go!" overlays that are showing.

    Returns the selectors clicked. With a `timeout` (seconds) a click that fails (the overlay
    went away meanwhile) is skipped instead of raised.
    """
    clicked = []
    for sel in buttons:
        if page.locator(sel).count():
            try:
                if timeout is None:
                    page.click(sel)
                else:
                    page.click(sel, timeout=timeout * 1000)
            except Exception:
                if timeout is None:
                    raise
                continue
            clicked.append(sel)
    return clicked


def cell_center(box: dict, rows: int, cols: int, site_index: int) -> tuple[float, float]:
    """Page CSS px of the centre of a cell, given the canvas bounding box."""
    tile_x = (box["width"] - 2 * INSET) / cols
    tile_y = (box["height"] - 2 * INSET) / rows
    r, c = divmod(site_index, cols)
    return (box["x"] + INSET + (c + 0.5) * tile_x,
            box["y"] + INSET + (r + 0.5) * tile_y)


def level_url(level: SiteLevel) -> str:
    """The page the site itself would show. Only there does Results show the histogram.

    Daily `/play/<date>`, weekly `/weekly/<date>`, bonus the parent daily's `/play/<date>`
    (the bonus is switched to in-page). `/play/<id>` loads a plain level with a bare
    leaderboard, so it is only the fallback for a locked bonus: see `bonus_fallback_url`.
    Community levels have no date and only exist at `/play/<id>`.
    """
    if level.kind == "community":
        return f"{SITE_URL}/play/{level.id}"
    if level.kind == "weekly":
        return f"{SITE_URL}/weekly/{level.date}"
    return f"{SITE_URL}/play/{level.date}"


def bonus_fallback_url(level: SiteLevel) -> str:
    return f"{SITE_URL}/play/{level.id}"


def _needs_switch(level: SiteLevel) -> bool:
    return level.kind == "bonus" and level.parent_id is not None


class SiteBoard:
    def __init__(self, page: Any, rows: int, cols: int, level_id: str | None = None):
        self.page = page
        self.level_id = level_id
        """Id the walls are saved under: the played level's, which for a bonus is not
        `window.__LEVEL__.id` (that stays the daily's). None means use `__LEVEL__.id`."""
        self.rows = rows
        self.cols = cols
        self._dialogs: list[str] = []
        self.watch_dialogs()

    def retarget(self, level_id: str | None, rows: int, cols: int) -> None:
        """Point the board at another level of the same page (after the user navigated)."""
        self.level_id, self.rows, self.cols = level_id, rows, cols

    def dismiss_overlays(self) -> list[str]:
        """After a reload: close the help / weekly intro / bonus intro overlays if showing."""
        return dismiss_overlays(self.page, timeout=3.0)

    def watch_dialogs(self) -> None:
        """Record and dismiss the page's `alert(...)`s (the site alerts when a submit fails)."""
        def on_dialog(dialog: Any) -> None:
            self._dialogs.append(dialog.message)
            dialog.dismiss()
        self.page.on("dialog", on_dialog)

    def take_dialogs(self) -> list[str]:
        """Messages of the dialogs seen since the last call."""
        taken, self._dialogs = self._dialogs, []
        return taken

    def is_submitted(self) -> bool:
        """True if the played level is in the site's `enclose_submissions`."""
        return bool(self.page.evaluate(_SUBMITTED_JS, self.level_id or self.page.evaluate(
            "() => window.__LEVEL__.id")))

    def visible(self, selector: str) -> bool:
        """True if the modal overlay matching the selector is open (has class `visible`)."""
        return bool(self.page.evaluate(_VISIBLE_JS, selector))

    def hide_banner(self) -> None:
        self.page.evaluate(_HIDE_BANNER_JS, BANNER_ID)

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

    def wait(self, seconds: float) -> bool:
        """Wait, letting Playwright handle browser events meanwhile. False once the page is gone.

        A plain `time.sleep` would never notice the user closing the window: the sync API
        only learns of it while one of its own calls is running.
        """
        try:
            if self.page.is_closed():
                return False
            self.page.wait_for_timeout(seconds * 1000)
            return not self.page.is_closed()
        except Exception:  # the page, context or browser has been closed
            return False

    def read_walls(self) -> set[int] | None:
        """Wall cells of the played level, or None if they can't be told (see `pick_walls`)."""
        try:
            return pick_walls(self.page.evaluate(_WALLS_JS, self.level_id))
        except Exception:
            return None

    def level_state(self) -> LevelState | None:
        """Which level is on the board now; None until the board exists."""
        raw = self.page.evaluate(STATE_JS)
        return None if raw is None else LevelState.from_json(raw)

    def page_level(self) -> dict:
        """The page's `window.__LEVEL__` (the daily's while a bonus is shown)."""
        return self.page.evaluate("() => window.__LEVEL__")

    def show_banner(self, text: str, kind: str) -> None:
        colour = BANNER_COLOURS.get(kind, BANNER_COLOURS["progress"])
        self.page.evaluate(_BANNER_JS, [BANNER_ID, text, colour])

    def announce(self, text: str, kind: str, hold: float | None = None,
                 fade: float | None = None) -> None:
        """Show a card for `hold` seconds, fade it out over `fade`, remove it. Blocks till gone.

        The hold goes through `wait`, so a closed browser raises `BrowserClosed`.
        """
        hold = CARD_HOLD if hold is None else hold
        fade = CARD_FADE if fade is None else fade
        self.show_banner(text, kind)
        if not self.wait(hold):
            raise BrowserClosed
        self.page.evaluate(_FADE_OUT_JS, [BANNER_ID, fade * 1000, None])

    def show_thinking(self, text: str) -> None:
        """Centre a dialog with a spinner over the page. Safe to call again with new text."""
        self.page.evaluate(_THINKING_JS, [THINKING_ID, THINKING_STYLE_ID, text])

    def hide_thinking(self) -> None:
        self.page.evaluate(_HIDE_THINKING_JS, [THINKING_ID, THINKING_STYLE_ID])

    def fade_thinking(self, fade: float | None = None) -> None:
        """Fade the thinking dialog out, then remove it. Blocks until gone."""
        fade = THINKING_FADE if fade is None else fade
        self.page.evaluate(_FADE_OUT_JS, [THINKING_ID, fade * 1000, THINKING_STYLE_ID])

    def press(self, selector: str, label: str | None = None, duration: float = 1.0,
              kind: str = "progress") -> bool:
        """Announce the label (fully faded), shrink a red box onto the element, then click it.

        False if Esc cancelled; nothing is clicked then. A closed browser makes `page.evaluate` raise, which is
        left to propagate.
        """
        target = self.page.locator(selector).first
        box = target.bounding_box()
        if box is None:
            raise RuntimeError(f"Cannot press {selector!r}: it is not visible.")
        if label:
            self.announce(label, kind)  # fully faded before the box appears
        if not self.page.evaluate(_TARGET_JS, [box, duration * 1000, TARGET_ID]):
            return False
        box = target.bounding_box() or box  # it may have moved while the box shrank
        self.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        self.page.evaluate(_FLASH_JS, [TARGET_ID, 300])
        return True


def _wait_loaded(page: Any, expected_id: str, url: str, timeout: float) -> None:
    try:
        page.wait_for_function(_LOADED_JS, arg=expected_id, timeout=timeout * 1000)
    except Exception as e:
        loaded = None
        try:
            loaded = page.evaluate("() => window.__LEVEL__ && window.__LEVEL__.id")
        except Exception:
            pass
        if loaded and loaded != expected_id:
            raise RuntimeError(f"Opened level {loaded!r}, expected {expected_id!r} ({url}).") from e
        raise RuntimeError(f"Level {expected_id!r} did not load in {timeout:g}s.") from e


def _switch_to_bonus(page: Any, level: SiteLevel, timeout: float) -> None:
    """Press the pink unicorn button, wait for the bonus to be active, close its intro.

    The site marks an active bonus by retitling the page's `h1` "How to Play - <label>". Pressed
    before the page has settled, the button reloads the page as `?bonus=1` instead, and the
    bonus is then opened by that load; waiting for the `h1` covers both.
    """
    page.click(_UNICORN_BUTTON)
    try:
        page.wait_for_function(_BONUS_ACTIVE_JS, timeout=timeout * 1000)
    except Exception as e:
        raise RuntimeError(f"The bonus {level.id!r} did not open after pressing the unicorn "
                           "button.") from e
    dismiss_overlays(page, (_BONUS_INTRO_GO,))


def open_level(page: Any, level: SiteLevel, timeout: float = 20.0, settle: float = 1.5,
               warn: Callable[[str], None] = print) -> SiteBoard:
    """Load the level's page the way the site does, clear modals, wait for the board.

    A bonus is opened on its daily's page and switched to with the unicorn button, which the
    site only enables once the daily is submitted. If it is not, open `/play/<bonusId>` and warn:
    that page works for solving, but its Results is only the leaderboard.
    """
    page.add_init_script(
        f"try {{ localStorage.setItem('{SEEN_HELP_KEY}', '1');"
        f" localStorage.setItem('{WEEKLY_INTRO_KEY}', '1'); }} catch (e) {{}}")
    switch = _needs_switch(level)
    url = level_url(level) if level.kind != "bonus" or switch else bonus_fallback_url(level)
    page_id = level.parent_id if switch else level.id
    page.goto(url, wait_until="domcontentloaded")
    _wait_loaded(page, page_id, url, timeout)
    if switch and not page.evaluate(_SUBMITTED_JS, level.parent_id):
        url = bonus_fallback_url(level)
        warn(f"The daily {level.parent_id!r} is not submitted, so its bonus is locked. "
             f"Opening {url} instead; Results there shows only the leaderboard, not the "
             "histogram.")
        page.goto(url, wait_until="domcontentloaded")
        _wait_loaded(page, level.id, url, timeout)
        switch = False
    dismiss_overlays(page, tuple(f"{sel} canvas" for sel in _OVERLAYS))
    time.sleep(settle)
    if switch:
        _switch_to_bonus(page, level, timeout)
        time.sleep(settle)
    rows = level.map.split("\n")
    return SiteBoard(page, len(rows), len(rows[0]), level.id)

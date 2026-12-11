# Board UI notes

Notes on driving the board at `https://enclose.horse` with Playwright, gathered by probing on
2026-12-11. Nothing was submitted. The site is an Angular-style single-page app whose game code is a
minified bundle, so some answers below come from reading that code and were then confirmed by clicking.

## URLs and "board is loaded"

- Today's daily: `/` (also `/play/<YYYY-MM-DD>`, e.g. `/play/2026-12-11`; the URL stays `/` for today).
- **Open puzzles the way the site does.** `/play/<date>` gives `__LEVEL__.isDaily` and `/weekly/<date>` gives
  `__LEVEL__.isWeekly` (past ones included; `/weekly` is the current week). Only then does Results show the full
  card (tier label such as "PERFECT!", `#histSvg` score histogram, Share, View Optimal, "Up next"). The site's
  `show()` takes that branch only for an official daily/weekly with a day number.
  Checked 2026-12-11: `/play/2026-12-11` (BgFRfL) and `/play/2026-12-01` (JUhJnq) -> `isDaily: true`;
  `/weekly` and `/weekly/2026-12-09` (p8jU9o) -> `isWeekly: true`. Results on submitted BgFRfL showed `#histSvg`.
- `/play/<levelId>` loads the level as a plain level (`isDaily`/`isWeekly` unset): the board works, but Results is
  only a "Leaderboard" card. It is the fallback for a locked bonus, e.g. `/play/sfvOD1`.
- **Bonus round** is played inside its daily's page, not on its own URL. The bonus id comes from the API
  (`bonusId` in `__DAILY_LEVELS__` / `/daily/{date}`; `/daily/bonus/<dailyId>` returns the bonus level).
  - Once the daily is in `enclose_submissions`, the pink unicorn button (the last canvas in `#playButtons`; the
    2nd and 3rd are zero-size placeholders on that page) switches the board in-page. If the daily is not
    submitted the button does nothing useful: the bonus is locked.
  - `window.__LEVEL__` stays the **daily's** (`BgFRfL`), the URL stays `/play/<date>`.
  - Signals the bonus is active: the page `h1` changes from "How to Play enclose.horse" to
    "How to Play - Lovebirds" (`How to Play - <label>`), `#wallsBudget` becomes the bonus budget (16 vs 14),
    the unicorn button becomes a back arrow, "Results" becomes "Submit" until the bonus is submitted, and a
    "<Label> Round" intro modal appears (`#bonusGoBtnWrap canvas` = "Let's Go!") the first time.
  - Bonus walls are saved in `enclose_progress` under the **bonus id** (`sfvOD1`), not the daily's. The entry
    is created on the switch. So `read_walls` must key by the level being played.
  - Pressed before the page has settled, the button reloads the page as `/play/<date>?bonus=1` instead, and
    the bonus then opens by that load. (Opening `/?bonus=1` directly just shows the daily.)
  - The bonus's Results card (`isBonusRound`) could not be checked: the only submitted levels in the probe
    profile were dailies (BgFRfL, and hmSdF4 which is the 2026-12-09 daily, not a bonus).
- Loaded when `canvas#game` exists **and** `window.__LEVEL__` is set. Both were ready by the time
  `domcontentloaded` + `wait_for_selector("canvas#game")` returned, but wait ~1-3 s more before clicking: the
  app builds the board after the first frame.
  - Safer condition:
    `() => window.__LEVEL__ && document.getElementById('wallsBudget')?.innerText === String(window.__LEVEL__.budget)`
    (true on a fresh board; with restored walls compare against `__LEVEL__.id` in `enclose_progress` instead).
- `window.__LEVEL__` is the level JSON for the page: `{id, map, budget, name, optimalScore, isDaily|isWeekly, ...}`.
  `map` is the same row string as the API's. Rows = `map.split('\n').length`, cols = `rows[0].length`.

## Cell to pixel mapping

Canvas `#game`: `width`/`height` attributes = CSS size x `devicePixelRatio`; CSS size is set inline.

- Fit to the window: CSS size is `min(available width, available height)`-limited, square for square maps.
  The grid is inset by **2 CSS px** on every side (`t = 2` in `fitCanvas`), so
  `tile = (canvasCssWidth - 4) / cols` (a fractional number, tile capped at 64 css px).
- Measured (rows = cols; every row except the 12x12 one was verified by clicking):

  | viewport | dpr | map | canvas CSS | tile |
  |---|---|---|---|---|
  | 1280x900 | 1 | 18x18 | 622 | 34.33 |
  | 800x600 | 1 | 18x18 | 308 | 16.89 |
  | 1920x1080 | 1 | 18x18 | 788 | 43.56 |
  | 390x844 | 1 | 18x18 | 374 | 20.56 |
  | 1280x900 | 2 | 18x18 | 621 (pixel 1242) | 34.28 |
  | 1280x900 | 1 | 27x27 (weekly) | 626 | 23.04 |
  | 1280x900 | 1 | 12x12 | 622 | 51.5 |

- So it **does** change with viewport (and slightly with dpr, by rounding). Never hard-code it. Read the box
  each time (and after any resize):

  ```python
  box = page.locator("#game").bounding_box()          # CSS px, relative to the page viewport
  tile = (box["width"] - 4) / cols                    # box["height"] equals width for square maps
  def cell_xy(site_index):                            # site index = row * cols + col
      r, c = divmod(site_index, cols)
      return box["x"] + 2 + (c + 0.5) * tile, box["y"] + 2 + (r + 0.5) * tile
  ```

  The site's own hit test is `floor(((clientX - rect.left) * dpr - 2*dpr) / (tile*dpr))`, which is the same
  thing. Clicking the cell centre is safe.
- The page does not scroll at 1280x900. At small viewports (`<768` px wide) there is pinch zoom, which does not
  matter for mouse input. For non-square maps use `tile = (height - 4) / rows` too (the fit keeps tiles square;
  not tested on a non-square map).
- Verified: clicked cells 45, 53, 162 (row 2 col 9, row 2 col 17, row 9 col 0) and checked the stone walls on a
  screenshot and `enclose_progress` (below); also first/middle/last grass cells at all sizes above, on the
  18x18 daily and the 27x27 weekly.

## What clicks do

Clicks are `mousedown` on the canvas (`mouseup` is listened for on `window`), so `page.mouse.click` works
without any prior hover. Touch events are handled too.

- Grass: toggles a wall on. Clicking the wall again removes it (toggle).
- Water, horse, unicorn: no change. Clicking the horse plays a thought-bubble animation only.
- Cherry, gem, skull, portal: no change (a short "blocked" animation/text).
- Drag paints. The first cell fixes the action: starting on grass paints walls on every grass cell the
  pointer enters (skipping water/fruit/portals/horse, and stopping at the budget); starting on a wall **erases**
  walls. Pointer must move cell to cell, a fast jump skips the cells between (use `steps=`).
  One drag is one undo step.
- Score text `#areaValuePlay` shows `N/A` while the horse can escape, and the number once it is enclosed
  (e.g. walls at 20 and 37 around the horse gave `1`).

## Wall budget

- `#wallsUsed` is the number of walls **remaining**, not used (`14` at the start, `0` when full), and
  `#wallsBudget` is the budget. The "Walls: 11/14" label means 11 left of 14.
- At the limit a click on an empty grass cell does nothing (no wall, no error); the Walls stat just flashes.
  Dragging at the limit places nothing. Removing a wall frees a slot.

## Reset, undo

- Reset button: the first `<canvas>` in `#playButtons` (all buttons are canvases, no text in the DOM).
  `page.locator("#playButtons canvas").first.click()`. It clears every wall, takes one undo step.
- Keyboard (any time, not while typing in an input): `c` = clear all walls; `Ctrl+Z` = undo;
  `Ctrl+Shift+Z` or `Ctrl+Y` = redo. Undo is multi-level (per click or per drag). Reset and `c` are undoable too.
  `c` is the simplest reset: `page.keyboard.press("c")`.

## Reading state back

- No game object on `window` (globals: only `__LEVEL__`, `__DAILY_LEVELS__`, `__WEEKLY_LEVELS__`, `__DAILY_MODE__`,
  `__COMMUNITY_PICK__`). The wall array lives inside module scope.
- **Walls are readable from localStorage** `enclose_progress`, written on every change:

  ```js
  (() => { const id = window.__LEVEL__.id;
    return (JSON.parse(localStorage.getItem('enclose_progress') || '{}')[id] || {walls: []}).walls; })()
  ```

  Site indices (`row * cols + col`), in placement order. Entry shape: `{walls, savedAt, bestWalls?, bestScore?}`.
  Checked after every click, drag, undo, reset, `c`.
- DOM fallbacks: `#wallsUsed` (remaining), `#wallsBudget`, `#areaValuePlay` (score, `N/A` = not enclosed).
  So walls placed = `budget - Number(wallsUsed)`.
- `#areaValuePlay` is not the submitted score in two-area modes. On the Divorce bonus `hoYTMb`
  (optimal 60 = 30 + 30) it showed 30, apparently one area's score. Compare against the API's
  `optimalScore`, not this text.

## Submit (not pressed)

- The second `<canvas>` in `#playButtons`: `page.locator("#playButtons canvas").nth(1)`. Disabled
  (`cursor: not-allowed`) until the horse is enclosed. Its label becomes "Results" if already submitted.
- From the code, clicking it opens, as needed, "unused walls" and "better score exists" confirmation modals
  (`#unusedWallsTipOverlay`, `#betterScoreOverlay`, `#checkSolutionOverlay`), then POSTs
  `/levels/{id}/submit` with the walls and shows the results modal (`#resultsOverlay`). Treat any click on it as a
  real submission. Interactive mode must not click it.
- A third (hidden) canvas holds the optimal-overlay toggle and a fourth is the pink horse button.

## Modals on load

- Fresh profile: `#welcomeOverlay` ("Welcome to enclose.horse!") covers the board; clicks on the board
  just hit the overlay. Dismiss with `page.click("#welcomeOverlay canvas")` (the X; first canvas, 40x40).
  `Escape` does not close it. It appears once: it sets `localStorage.enclose_seen_help = "1"` on first load,
  so pre-setting that key (e.g. `add_init_script`) skips it.
- `/weekly`, first visit: `#weeklyIntroOverlay` ("The Weekly Puzzle"), same close X (`#weeklyIntroOverlay canvas`);
  likely skipped by `enclose_weekly_intro_seen` (not tested).
- Other pages seen with a persistent profile: no cookie banner, no modal on `/` or `/play/...`. Ad
  containers sit below the board (grey area) and a sticky-footer close button; they did not overlap the board
  at 1280x900.

## Other automation notes

- **In-progress walls persist.** `enclose_progress` is restored on reload (checked: 13 walls survive a reload),
  per level id (capped at 30 levels). So reset logic must clear them: press `c` (or Reset) before drawing, and
  clear at the end. Pressing `c` on a board with none is harmless.
- Pacing: clicks spaced 150-400 ms apart were
  all registered.
- Site indices equal the API's `map` indices (verified, see MAP_FORMAT.md): `idx = row * cols + col`. The
  daily map is 18x18 and has no pre-placed `W`s; if a map has any, they are stone cells you cannot click.
- Viewport 1280x900 puts the whole board on screen. A resize event re-fits the canvas, so recompute the box.

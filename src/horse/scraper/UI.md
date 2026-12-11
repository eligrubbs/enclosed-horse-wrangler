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

## Submit (not pressed on the real site)

- The second `<canvas>` in `#playButtons`: `page.locator("#playButtons canvas").nth(1)` (120x44 at 1280x900).
  Its label becomes "Results" if already submitted. The other canvases there are: 3rd and 4th zero-size
  placeholders, 5th the pink unicorn (60x44, "BONUS ROUND LOCKED" modal until the daily is submitted). The
  scale icon (44x44, opens `#checkSolutionOverlay`) is not shown in the headless run; it is a separate
  "check my solution" button, not part of the Submit button's path. Details in "Submit flow" below.

## Submit flow

Probed 2026-12-11 on the scratch profile, headless, with a route guard installed before any navigation
(`context.route("**/*", guard)`: abort any non-GET/HEAD/OPTIONS request to an `enclose.horse` host, and any URL
containing `/submit`, and log it). Old dailies only (2026-12-08, `rLbLnz`, 8 walls, optimal 34). Nothing was
sent; `enclose_submissions` stayed empty. Scripts: `probe.py`, `probe2.py` in the step 9 scratch directory.
Handler read from the bundle (`Xs()`), then confirmed by clicking.

**Order of checks when Submit is clicked** (`Xs`):

1. Already submitted (`enclose_submissions` has the id): just opens `#resultsOverlay`. No POST.
2. **Better score**: if the score on the board is lower than the best this browser has seen on this level
   (`bestScore` in `enclose_progress`), `#betterScoreOverlay` ("Hold Your Horses!").
3. **Unused walls**: if walls remain (and the level is not a costly-walls bonus) and
   `localStorage.unusedWallsTipDismissed !== "true"`, `#unusedWallsTipOverlay` ("Horse Tip!").
4. POST `https://api.enclose.horse/api/levels/<id>/submit`, body `{"walls":[site indices],"name"?,"isEasy"?}`
   (`name` from `localStorage.enclose_name`).

No name prompt, no keyboard shortcut. `#checkSolutionOverlay` ("Perfect!" / "So close!" ..., buttons "Keep Playing"
and "Submit") belongs to the scale-icon button, not Submit.

**Pop-ups**, all `.modal-overlay` divs that get class `visible` when open (screenshots: `A_2_after_submit.png`,
`C_betterscore.png` in the step 9 scratch directory). Buttons are canvases inside a container div. At 1280x900:

| overlay | shown when | confirm (proceed) | cancel |
|---|---|---|---|
| `#unusedWallsTipOverlay`, text "You have N unused wall(s) remaining. Are you sure you want to submit?" | walls left, tip not dismissed | `#submitBtnContainer canvas` "Submit" (120x48 at 646,479) | `#cancelBtnContainer canvas` "Go back" (514,479), or a mouse click on the backdrop |
| `#betterScoreOverlay`, text "You had a better run on this one. On the board 28 / Your best 34" | board score < best seen | `#betterScoreSubmitContainer canvas` "Submit 28" (116x42 at 491,496), or click `#betterScoreCurrentPanel` | `#betterScoreCancelContainer canvas` "Go back" (132x44 at 574,577) |
| (same) | | `#betterScoreRestoreContainer canvas` "Use 34" (673,496) swaps the best walls onto the board, no submit; or click `#betterScoreBestPanel` | |

- The unused-walls tip has a checkbox `#neverShowUnusedTip` ("Never show me this horse tip again"): ticking it and
  confirming writes `unusedWallsTipDismissed = "true"` for good. Leave it unticked.
- Confirming the better-score overlay with "Submit N" goes on to the unused-walls tip if walls are left.
- Cancel closes the overlay and nothing else changes (walls stay, no request). `Escape` and `Enter` do nothing:
  no key handler exists besides `c`, `Ctrl+Z`, `Ctrl+Shift+Z`/`Ctrl+Y`.
- Wait for the overlay with `.modal-overlay.visible` (it appears within about 1 s; the 1.2 s sleep in the probe was
  enough). The unused-walls modal's text is the cheapest check that the right overlay is up.

**Experiment A** (7 of 8 walls, score 28; made by solving with budget 7): Submit -> only
`#unusedWallsTipOverlay` ("You have 1 unused wall remaining."). "Go back" closed it, no request; a backdrop click
closed it. Re-open and "Submit" -> POST `{"walls":[7,14,24,34,54,70,94]}` (aborted).

**Experiment B** (all 8 walls, optimal 34): Submit -> no overlay at all; the POST goes out immediately.

**Experiment B2** (optimal drawn first, then cleared and 7 walls at 28): Submit -> `#betterScoreOverlay`; "Go back"
closed it with no request, "Submit 28" led to the unused-walls tip, "Use 34" put the 8 best walls back (score 34).
This shows up in practice when a run was drawn before: `bestScore` persists in `enclose_progress` across `c`.

**The aborted POST.** With the request aborted, `fetch` rejects with `TypeError: Failed to fetch`. The page runs
`alert("Error: Failed to fetch")` (a real JS dialog: Playwright auto-dismisses it unless a `page.on("dialog")`
handler is set; the probe recorded and dismissed it), then re-enables the button with text "Submit" (yellow, cursor
`pointer`). No overlay, walls untouched, `enclose_submissions` unchanged, console only "Failed to load resource:
net::ERR_FAILED". So a failure shows as: dialog event, no new `enclose_submissions` entry, button still "Submit".
Guard log for the runs listed the aborted `POST .../api/levels/rLbLnz/submit` and Cloudflare's `/cdn-cgi/rum` beacon.

**Enabled state.** The Submit canvas is `cursor: not-allowed` until the horse is enclosed (`areaValuePlay` is a
number), `cursor: pointer` after. The label cannot be read from the DOM (canvas); use `enclose_submissions` and
overlays instead. Pressing it while disabled did nothing. `Enter` did nothing in either state.

**What a successful submit changes** (from the code, not observed):

1. Button text "Submitting..." and disabled while the request is in flight.
2. `enclose_submissions[<id>] = {walls, score, isEasy}` (`localStorage`). The id is the played level's id
   (a bonus has its own id).
3. `enclose_progress[<id>]` is deleted.
4. The button becomes "Results", enabled; the scale button is hidden; the unicorn (bonus) button unlocks.
5. `#resultsOverlay` is shown (class `visible`) with the response's stats, immediately after the response (it
   first paints "Loading..." only on the already-submitted path). For a daily/weekly page it has the tier label and
   `#histSvg`; the stats fetch for already-submitted levels is a GET `/levels/<id>/stats`.

**Best signal for "submitted":** `id in JSON.parse(localStorage.enclose_submissions || "{}")` (the same
`_SUBMITTED_JS` as `site_board.py`), polled every ~0.5 s. It flips in the same tick as the modal opens, survives a
reload, and does not depend on layout. `#resultsOverlay.visible` is a good second signal but can be closed by the user.
Poll also for failure: a `dialog` event (`Error: ...`), which leaves the entry absent. Expect the round trip to the
API to be about a second or two (not measured; the real POST was never sent).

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

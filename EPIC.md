# EPIC: `horse play --interactive`

Watch the solver work on the real site. `horse play --interactive` opens a headed browser on
the day's puzzle and solves it with HiGHS. Each time HiGHS finds a better solution, that
solution goes into a small buffer. An animator takes one solution from the buffer about once a
second and clicks its walls onto the site's board. When the solve finishes, the final walls are
drawn and a banner tells you whether they are proven optimal. You press the site's own Submit
button. Interactive mode never posts anything itself.

Branch: `interactive-prototype`. This is a prototype, and it may not survive into `main`.

## Ground rules (all steps)

- Python 3.14, uv, src layout, package `horse`. Run tests with `uv run pytest`.
- Every step ends with its tests passing and one commit on `interactive-prototype`, pushed.
- Commit messages are one sentence, with no co-author lines. EPIC.md is never committed.
- Interactive mode never submits through the API.
- Probing the site's UI may place walls locally, but it never presses Submit.
- Sentinel-padded cells: file cell (r, c) is padded cell (r+1, c+1).
  - Site index = `(r-1) * cols + (c-1)` for padded (r, c).
  - `translate.cell_to_site_index` and `translate.site_index_to_cell` already do this.

## Step 1: HiGHS backend with an incumbent hook

Files: `src/horse/solver/solver.py`, `pyproject.toml`, `uv.lock`, tests.

- Add `highspy` as a dependency.
- Change `solve(game, time_limit=None)` to
  `solve(game, time_limit=None, backend="cbc", on_incumbent=None)`.
  - `backend="cbc"` keeps today's behaviour exactly.
  - `backend="highs"` builds the same PuLP model and solves it with HiGHS.
  - The model must not change. Keep the user's comments and constraints as they are.
  - Use `pl.HiGHS` if it allows a callback. Otherwise write the model to MPS and load it into
    `highspy.Highs`.
  - The proof of concept in
    `/tmp/claude-1000/s/589523411723/scratchpad/progress/poc.py` shows the MPS route works.
- Add `on_incumbent(walls: frozenset[int], objective: float, bound: float, elapsed: float)`,
  where `walls` are padded cell ids.
  - Call it from the HiGHS improving-solution callback (`kCallbackMipImprovingSolution`).
  - Walls are read from the `wall_on_cell=<id>` columns.
  - The callback must do no slow work: it runs inside the solver's search.
  - Ignored, or rejected with a clear error, when the backend is `cbc`.
- Optimality with HiGHS: `Solution.optimal` is True when the model status is Optimal.
- Keep the flood-fill and horse checks on the final answer for both backends.
- Tests:
  - Both backends give the same score on the small game fixtures and on a few
    `data/games` puzzles.
  - `on_incumbent` fires at least once, with the final call's walls equal to `solution.walls`.
  - The objective rises monotonically across calls.
- Add `--backend {cbc,highs}` to `horse solve` and `horse verify` (default `cbc`).

## Step 2: Probe the site's board UI

Files: `src/horse/scraper/UI.md` (new), a probe script in the scratchpad (not committed).

The board is a single `<canvas id="game">`, and walls are placed by clicking it. Use a
persistent profile in the scratchpad, not `data/profile`. Answer:

1. URLs for today's daily, a bonus and the weekly in the browser
   (e.g. `/play/<levelId>`), and how to tell that the board has loaded.
2. Cell-to-pixel mapping:
   - canvas size vs grid rows and columns;
   - any padding or border;
   - whether CSS size differs from canvas size;
   - whether it changes with window size or devicePixelRatio.
3. What a click does on grass, on an existing wall, and on water/horse/cherry. Is it a toggle?
   Does drag paint?
4. What happens when a click would exceed the wall budget.
5. Whether there is a reset or clear control, and its selector.
6. Whether page JS exposes the current walls, score or level (look at globals).
   - If it does, we can check the board after each frame.
   - Otherwise, record what a screenshot check would need.
7. The Submit button's selector, and what pressing it would do. Do not press it.
8. Any modals, tutorials or cookie banners that cover the board on first load, and how to
   dismiss them.

Commit only `UI.md`. Include the concrete selectors and the measured formula.

## Step 3: Frame buffer and animator core (no browser)

Files: `src/horse/interactive/` (new package): `buffer.py`, `animator.py`, tests.

- `FrameBuffer`:
  - Thread-safe, bounded (default 8); drops the oldest frame when full.
  - `put(frame)` never blocks.
  - `finish(final_frame, optimal: bool)` marks the end, and the final frame is never dropped.
- `Frame`: `walls` (site indices), `score`, `objective`, `bound`, `elapsed`.
  - `score` is derived from the objective: `objective = (budget+1)*score - walls`.
- `plan_clicks(current: set[int], target: set[int]) -> list[Click]` removes walls before it
  adds them, so the board never exceeds the budget.
- `Board` protocol: `click(site_index)`, `reset()`, `read_walls() -> set[int] | None`,
  `show_banner(text, kind)`.
- `Animator(board, buffer, interval=1.0, clock, sleep)`:
  - takes the next frame at most once per `interval`;
  - applies its clicks and updates the banner with score, bound and elapsed time;
  - after `finish`, draws the final frame and shows "Optimal: score N, W/B walls. Press Submit."
    or "Best found, not proven optimal: score N".
  - If `read_walls()` returns a set that differs from the intended walls, reset and redraw.
- Tests use a fake board and fake clocks, so there are no real sleeps or threads in the
  logic tests. Plus one small threaded test of the buffer.

## Step 4: Playwright board

Files: `src/horse/interactive/site_board.py`, tests.

- `SiteBoard(page, rows, cols)` implements `Board` using Step 2's findings:
  - `click` turns a site index into a canvas pixel and calls `page.mouse.click`;
  - `reset` and `read_walls` (or `None`, if the page doesn't expose walls);
  - `show_banner` injects a fixed DOM banner, not `alert()`: Playwright auto-dismisses dialogs,
    and an `alert()` blocks the page.
- `open_level(context, level)` goes to the level's page, dismisses any overlays and waits for
  the board.
- Unit tests: the pixel mapping, and the banner JS with a fake page.
- Manual check: a scratch script draws a known optimal solution from `data/games` onto the
  live board, and `read_walls` (or a screenshot) agrees. Nothing is submitted.

## Step 5: `horse play --interactive`

Files: `src/horse/scraper/commands.py`, `src/horse/cli.py`, `src/horse/scraper/client.py`
(only if `SiteClient` needs to expose its page or context), README, tests.

- `--interactive` implies `--backend highs` and a headed browser. It works with `--date`,
  `--bonus`, `--weekly` and `--time-limit`.
- Flow:
  1. Fetch the level through the API as today.
  2. Translate and build the `Game`.
  3. Open the board page.
  4. Run `solve(..., backend="highs", on_incumbent=...)` on a worker thread.
  5. Run the animator on the main thread, which owns Playwright.
  6. When the solve returns, call `buffer.finish(...)`.
  7. Draw the final walls and show the banner.
  8. Leave the browser open until the user closes it or presses Ctrl-C.
- Never call `client.submit` in interactive mode.
- Also compare our score with the site's optimal score, and say so in the banner if they
  differ.
- Tests: the play flow with a fake client, a fake board and a tiny game. The worker thread is
  real, but the solve is small.
- Add `--interactive` to the README's Usage section.

## Step 6 (optional): HiGHS vs CBC across the archive

- Run `horse verify --backend highs` on all puzzles. Compare its time, timeouts and
  GapLimit-style misreports with the CBC run (487 OK, 19 TIMEOUT, 1812 s).
- Report the numbers. Changing the default backend is the user's decision.

## Step 7: Final answer only, with a "thinking" dialog

The user's feedback after Step 5: the wall placing is good, but the intermediate frames aren't
wanted.

- In `horse play --interactive`, stop drawing incumbents. Draw only the final answer.
- While the solver runs, show a centred dialog over the page saying
  "horse solver thinking: day X", with a simple spinning bar.
  - X is the level's number. Use "week X" for weeklies and "day X bonus" for bonuses.
  - Inject it with JS, as a DOM element, not `alert()`.
- When the solve returns:
  1. remove the dialog;
  2. clear the board, then click the final walls;
  3. show the same top banner as now ("Optimal: ... Press Submit.", or the unproven or error
     text), and leave it up while the user submits.
- Keep the HiGHS backend, the wall-click mechanism, the read-back check and the
  site-optimal mismatch warning.
- The buffer, animator and incumbent hook stay in the library. Interactive mode just doesn't
  pass `on_incumbent` any more.

## Step 8: Open puzzles the way the site does, so Results shows the histogram

Found while investigating the user's report: after submitting in interactive mode, the results
modal had no score histogram and no tier label ("PERFECT!" etc.).

- **Cause:** `level_url` opens everything at `/play/<levelId>`, which loads the puzzle as a
  plain level, so `show()` takes its "Leaderboard" branch.
  - Opened at `/` (today) or `/play/<date>`, `__LEVEL__.isDaily` is true and Results shows the
    full card: tier, histogram, View Optimal, Up next.
  - Checked on `BgFRfL`, with submits blocked at the network layer.
- **Bonus rounds:** these are played inside the daily's page.
  - Once the daily is submitted, the pink unicorn button (4th canvas in `#playButtons`) switches
    the board to the bonus, and results then use `isBonusRound`.
  - `/play/<bonusId>` gives a plain level.
- **Fix:**
  - Daily: `/play/<date>` (or `/` for today).
  - Weekly: `/weekly/<date>` (or `/weekly`).
  - Bonus: open the parent daily's date page, then switch with the unicorn button. If the daily
    isn't submitted, the bonus is locked: fall back to `/play/<bonusId>` with a printed warning.
  - `SiteBoard.read_walls` must key `enclose_progress` by the level actually being played, not
    `__LEVEL__.id`, since the bonus shares the daily's page.
- Verify each kind's results modal on already-submitted levels, with every non-GET API request
  aborted.

## Step 9: Probe the Submit flow, guarded

The user wants interactive mode to press Submit itself. Before it does, map what pressing
Submit shows, without ever sending a submission.

- Scratch profile only. Install a route guard that aborts every non-GET request to
  `api.enclose.horse` and logs it. The guard is what makes pressing Submit safe here.
- Draw an optimal solution that leaves walls unused. Press Submit, and record:
  - each pop-up that appears (`#unusedWallsTipOverlay`, `#checkSolutionOverlay`,
    `#betterScoreOverlay`, ...);
  - the selector of the button that confirms each one, and the one that cancels it.
- Repeat with a solution that uses every wall.
- Record what the page does when the POST is aborted, and what a successful submit would
  change, inferred from the code: the button text becomes "Results", `enclose_submissions` gets
  the id, and `#resultsOverlay` opens.
- Write the findings into `UI.md` under "Submit flow".

## Step 10: `SiteBoard.press()`: a shrinking target box, then a real click

- `press(selector, label=None, duration=1.0) -> bool`:
  1. read the element's bounding box;
  2. inject a red-outlined box at about 2.5× its size and animate it down to exactly its size,
     using the Web Animations API, and await `animation.finished` from `page.evaluate`;
  3. click the centre with `page.mouse.click`;
  4. flash the box and fade it out.
- If `label` is given, show it in the centred card while the box shrinks
  (e.g. "Pressing Submit…").
- Pressing Esc while the box shrinks cancels: nothing is clicked, and `press` returns False.
  Closing the browser behaves as everywhere else.
- Unit tests with a fake page. A live check on a harmless button: the page's help "?" or the
  Reset button on the scratch profile.

## Step 11: Interactive mode submits the requested puzzle itself

The user wants it to work only on the puzzle in front of it: no continuing into the bonus.

- After the final walls are drawn, press Submit only if all of these hold:
  - our score equals the site's optimal score;
  - the level is not already in `enclose_submissions`;
  - `--dry-run` is not set. `--dry-run` with `--interactive` now means "draw, but don't press".
- Flow:
  1. the card says "Pressing Submit…" and `press()` clicks Submit;
  2. any confirmation pop-ups found in Step 9 are confirmed with `press()` too;
  3. wait until the submission shows up: `enclose_submissions` has the id, or `#resultsOverlay`
     is visible;
  4. leave the Results card up and wait for the user to close the browser.
- If anything doesn't match (score differs, already submitted, cancelled with Esc), don't
  press. Show why in the card and leave the page to the user.
- Never call the API's submit endpoint. The page's own Submit button does the POST.
- Tests use fake boards. The first real submission is the user's own run.

## Steps 12–15: an interactive session that follows the user around the site

`horse play --interactive` becomes a session. It opens the requested puzzle and then reacts to
what the user does in the browser: Prev/Next, switching to the bonus, community levels, Reset.

**Decisions (user, 2026-12-11).** The card texts are the user's own wording; use them exactly.

| Situation | Behaviour | Card text |
|---|---|---|
| Walls in progress, not submitted | Leave them. Wait for Reset (or `c`). | "Current progress detected. click Reset for the solver to take over." |
| Already submitted | Leave the board. After Reset, solve and draw, but never press Submit. | "puzzle already solved. Submit must be done manually this time." |
| Community level with no site optimal | Solve and draw, but don't press Submit. | "solver-optimal solution found. Note: This is a community site with no verified best-result." |
| Empty and unsubmitted, with a site optimal | Thinking card, solve, draw, then auto-submit by the Step 11 rules. | the existing cards |
| Unsupported mode | Do nothing. | a short "can't solve this mode" card |

### Step 12: Probe (guarded, read-only)

- What Prev/Next does: single-page `pushState` navigation or a full reload. Does
  `window.__LEVEL__` update?
- What `__LEVEL__` holds for a community level: map, budget, mode, `optimalScore`? Can
  `SiteLevel.from_json` take it directly? How does a community level's URL look, and where are
  community levels listed?
- On a submitted puzzle: the board shows the walls from `enclose_submissions[id].walls`, and
  `enclose_progress[id]` is deleted.
  - Does Reset (and `c`) still clear the board?
  - What does it write to `enclose_progress`?
  - Can walls be placed afterwards?
- After the bonus switch, where do the bonus's map, budget, mode and optimal score come from?
  The page fetches `/api/daily/bonus/<dailyId>`.
- How to tell from the page which level is being played, at any moment.

### Step 13: Event bridge

- `page.expose_binding("horseEvent", ...)` plus an init script that reports:
  - navigation (wrapped `pushState`/`replaceState`, `popstate`, load);
  - the bonus switch (a `MutationObserver` on the h1);
  - Reset clicks (a capture listener on the Reset canvas) and the `c` key.
- Events go into a queue that the main loop drains while `board.wait()` pumps Playwright.
  Debounce by level key (id, and whether it's the bonus).
- `read_walls` falls back to `enclose_submissions[id].walls` when there's no progress entry.

### Step 14: Session loop, as pure logic

- `decide(level_state) -> action`: the table above.
- Solve jobs get a sequence number. Navigating away interrupts HiGHS through its callback's
  interrupt flag, and a stale answer is dropped.
- Tested with fakes.

### Step 15: Wire it into `horse play --interactive`

- Start on the requested puzzle, then follow the user. It ends when the browser is closed or
  Ctrl-C is pressed.
- A live guarded run: Prev/Next, the bonus switch, Reset on a submitted puzzle, a community
  level.

## Step 16: Cards are moments, not fixtures

User feedback: the cards stay on screen permanently, even while walls are being placed. Each
card should get its own time on screen, fade away, and only then should the next action start.

- `SiteBoard.announce(text, kind, hold=2.5, fade=0.4)`:
  1. show the centred card;
  2. wait `hold` seconds through `board.wait`, so browser events and closing still work;
  3. fade it out with the Web Animations API, await that, then remove it.
  It blocks until the card is gone.
- Every informational card goes through `announce`:
  - the session's decision cards: progress, already solved, community, unsupported;
  - results: optimal, not proven, mismatch, dry run, submitted, failed, cancelled, timeout.
- The thinking dialog stays up for the whole solve (still at least 3 s), and fades out before
  the first wall is clicked.
- Nothing on screen while walls are drawn: the Animator's own progress and final banners are not
  shown in interactive mode.
- `press()`: announce the label (e.g. "Pressing Submit…") first and let it fade, then start the
  shrinking box. The box is the only thing on screen during the press.
- Exactly one overlay is up at a time. Nothing overlaps.

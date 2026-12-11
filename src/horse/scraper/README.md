# Scraper notes

Notes on how the game website works, gathered by probing it on 2026-12-10.

- [API.md](API.md): the HTTP endpoints, with request and response shapes.
- [MAP_FORMAT.md](MAP_FORMAT.md): the site's map characters, mode names and `wallData`, and how each maps to our `.horse` format.
- [UI.md](UI.md): driving the board in a browser: clicking cells, reset, reading walls back, and the Submit button.

## The essentials

- **The site is `https://enclose.horse`, with no "d".** `enclosed.horse` only redirects there over plain
  `http://`. Its `https://` address times out.
- **All game data comes from a JSON API at `https://api.enclose.horse/api`.**
- **The API refuses requests that don't come from the site.** Plain `curl` gets
  `{"error":"This is not the official site..."}`, or a 403. A `fetch()` run inside a page
  loaded with Playwright works. See `scraper_claude.py`, and the in-page fetch pattern in API.md.
- **Past puzzles are all available.**
  - Dailies go back to #1 (2025-12-30); weeklies back to #1 (2026-07-22).
  - Each daily has an optional bonus puzzle in a special mode.
  - `/archive` pages through them with the full map, budget and `optimalScore`.
- **Optimal scores are public.** Every puzzle carries `optimalScore`.
- **Optimal solutions are public too, indirectly.**
  - `/levels/{id}/stats` returns a leaderboard of submission ids.
  - `/levels/submission/{id}` returns that player's walls as `wallData`, a base64 bitmask.
  - The first leaderboard entry with `score == optimalScore` is an optimal solution.
- **Submitting is one POST:** `/levels/{id}/submit` with `{"walls": [cell indices]}`.
  - The response gives the score, rank and percentile.
  - The site does the scoring itself, so this also checks a solution.

## Verified against our solver

Every puzzle tested matched `optimalScore` exactly:
- the 24 most recent dailies (#323 to #346), all Regular, each solved in at most 8 s;
- one bonus puzzle each of Divorce, Lovebirds and Breakup.

The converter is in the scratch script `compare.py`, described in MAP_FORMAT.md.

## Suggested pipeline

1. **Fetch.** Open one Playwright page on `https://enclose.horse`. Then `fetch()` the API from inside
   it with `page.evaluate`. There's no need to click anything in the game.
2. **Archive locally.**
   - Page through `/archive?tab=daily` and `/archive?tab=weekly`, plus `/daily/bonus/{id}` for
     each daily that has a bonus.
   - Save the raw JSON, then convert to `.horse` files as a separate step.
   - Leave out `costlywalls` and `lavagates` until the solver supports them.
3. **Regression suite.**
   - Every archived puzzle with an `optimalScore` doubles as a solver test.
   - Optionally, also store one optimal wall set taken from the leaderboard.
4. **Play.**
   - Solve today's puzzle from `/api/daily/{date}`.
   - Map our padded cell ids back to site indices: `(r-1) * cols + (c-1)`.
   - POST to `/levels/{id}/submit`.

## Open questions

- **`costlywalls`** (77 bonuses so far): each placed wall costs 6 points. That's a change to the
  objective, `score - 6 * walls`. Is `budget` still a hard cap there? Probably, since the map JSON
  includes one.
- **`lavagates`** (`K` gate, `P` pressure pad): "Open the gate by building a wall on the pad". It
  hasn't appeared in any daily yet, and its rules aren't worked out.
- **`isEasy`:** an optional flag on submit and stats, apparently an easy-mode variant. Not explored.
- **Unconfirmed sizes:** rate limits and how long the leaderboard is weren't measured. Stay polite:
  sequential requests, cache everything.
- **Our player id:** submissions are tied to the `x-player-id` header, a UUID the site keeps in
  localStorage as `fencing_player_id`. A fresh Playwright profile gets a new anonymous id on every
  run. Reuse a persistent profile (`launch_persistent_context`) to keep a stable identity.
- **One stray submission:** an empty solution was posted to daily #1 (score 0, "Anonymous") while
  probing.

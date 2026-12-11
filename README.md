# enclosed-horse-wrangler

I was tired being only 1 or 2 points off the optimal solution on the daily [enclose.horse](https://enclose.horse) puzzle. "Ther

A solver for the https://enclose.horse web game.

## About

This web game lets you solve daily puzzles where the object is to enclose the horse using a fixed budget of walls to prevent it from wandering off into the outside world.

You get points for how big the region is and bonuses/penalties for including certain spaces too (sometimes the best score is the least negative!).

There are bonus game types which slightly different objectives which give you a little extra challenge and breaks up the monotiny of just enclosing the horse. Sometimes you want to enclose two horses together, keep two horses apart, or perfectly partition two regions so the scores are equal.

## Problem Specification

After doing some research, you can describe this problem in terms of a linear program. We have a goal we want to optimize, a budget, constraints, and zero non-linear relationships.

There are a few bonus game modes that I have encountered on the site that change the problem slightly:

- Love Birds: Two horses, need to share an enclosure
- Breakup: Two horses, need separate enclosures
- Bitter Divorce: Two horses, need separate enclosures that are the same size

### Components of the problem

Internally I represent the grid you see online pretty directly. To make the math easier in checking, I added a border that directly represents "outside". There's tradeoffs to this of course, especially during the initialization, but I found the simpler bound checking much more pleasant.

Game elements:

- G: the set of cells that make up the grid and border
- O: the set of cells that are "open" - a horse can walk over it
- h: The set cells that are horses
- W: The set of cells that are water
- y: the set of cells that represent the placed walls.
- b: total budget in problem definition
- E: A set of sets. Each outer set corresponds to a set of cells that are disjoint.
  - This helps capture the separate enclosures that may vary by game type.

### List of constraints

- There can be no more walls than the budget
- Every horse must be in their respective enclosure
  - For the Love Birds game mode, they share just one enclosure.
- open cells must either be empty, have wall over it, or belong to exactly 1 enclosure
- any open cell that is next to a border cannot belong to any enclosure
- for an open cell in an enclosure, it's open cell neighbors but be in the same enclosure, or there must be a wall on that neighbor 
- a family of constraints that built up how we can define what exactly an enclosure is. Standard "flow" modeling in linear programming:
  - flow conservation: one cells inflow must match it's outflow, save a budget of 1 for the cell itself that it takes up
  - flow source: the source cell must have a total flow equal to the number of cells in the enclosure.
    - Note: I just pick the horse with the lowest cell number to be the "source". That handles Love Birds where two horses are in one enclosure.
  - flow bounds: only cells in an enclosure can distribute flow between their neighbors.
    - This prevents flow from sneakily stretching across non-enclosed regions (through walls, over empty fields) to reach an isolated, enclosed pocket that might have lots of cherries or apples which would otherwise help raise the score.
- the optimization objectives
  - We want to maximize the score, and minimize having extra walls. We can ensure both are done by multiplying the score by a large number, then subtracting the number of uinplaced walls. If they are both on the same scale, I've observed some flip-flopping where the solution was 1 less than optimal. 
  - If we are playing in Bitter Divorce, the two enclosures must have the same score

## Usage

Claude helped out here building the pipes to reach the game, respect it while scraping, and collect games in a format compatible with what I decided on in the solver.

Build a local archive of the site's puzzles (`uv run horse ...`). Global options go before the
subcommand: `--data-dir DIR` (default `./data`), `--delay SECONDS` between site requests
(default 1.0) and `-v` for progress.

```
horse fetch [--kind daily|weekly|bonus|all] [--since YYYY-MM-DD] [--limit N] [--refresh]
horse translate [--kind daily|weekly|bonus|all]
horse solutions [--kind daily|weekly|bonus|all] [--limit N] [--refresh]
horse verify [--kind daily|weekly|bonus|all] [--mode regular|lovebirds|breakup|divorce] [--time-limit S] [--limit N]
horse solve FILE.horse [--save] [--time-limit S]
horse play [--date YYYY-MM-DD] [--bonus] [--weekly] [--dry-run] [--time-limit S] [--interactive]
```

- `fetch` pages through the site's archive (read-only requests, one at a time) and stores each
  puzzle as raw JSON in `data/raw/levels/`. It stops at `--since`, at `--limit`, or once the
  archive is already stored, so a second run fetches nothing. `--refresh` re-saves what is
  stored. Ctrl-C is safe: run it again to resume.
- `translate` works offline. It writes a `.horse` file per supported puzzle to
  `data/games/{daily,bonus,weekly}/`, and lists the puzzles it can't translate (Costly Walls,
  Lava Gates, bad data) in `data/skipped.txt`. Running it again changes nothing.
- `solutions` takes, for each `.horse` file without a `.solution`, the first leaderboard entry
  that reaches the optimal score, downloads that submission (read-only GETs, cached in
  `data/raw/submissions/`) and saves it as `x.horse.solution`. A puzzle with no optimal entry is
  reported and skipped. If the walls don't score the site's optimal score under our rules, it is
  reported as a scoring disagreement and the command exits non-zero. Resumable.
- `verify` works offline. It solves every puzzle that has a `.solution` and compares scores:
  `OK`, `MISMATCH`, `TIMEOUT` (time limit reached, default 60 s) or `NONE`. It exits non-zero
  on a MISMATCH or NONE and lists the 10 slowest puzzles.
- `solve` works offline. It solves one `.horse` file and prints the grid with `X` on each wall,
  the score, the per-area scores, walls used against the budget and whether the answer is proven
  optimal. `--save` writes `FILE.horse.solution`. Exits 1 if there is no answer.
- `play` fetches the puzzle for `--date` (default today; `--bonus` for its bonus, `--weekly` for the
  weekly), translates and solves it, and submits the walls anonymously only if our score equals
  the site's optimal score. `--dry-run` prints the grid, score and the walls (site indices) it
  would submit, without submitting. Unsupported puzzles (e.g. Costly Walls) exit 1.
  `--interactive` opens the puzzle in a visible browser, shows a centred "horse solver thinking"
  dialog with a spinner while the HiGHS solver runs (for at least 3 seconds), then removes it, clears the board, clicks the
  final walls onto it and shows a banner (optimal, not proven, or a warning if our score differs
  from the site's optimal). If our score equals the site's optimal and the level isn't already submitted, it
  then shrinks a red box onto the site's own Submit button and presses it (confirming the "unused walls" tip
  if shown; it never uses the API directly). Press Esc while the box shrinks to cancel. With `--dry-run` it
  draws but doesn't press. If anything doesn't match, nothing is pressed and the card says why. After a
  successful submit the site's Results is left up; the browser stays open until you close it or press
  Ctrl-C. Exit 1 if the submit fails or doesn't complete. `--time-limit` still applies.

# enclosed-horse-wrangler

A solver for the https://enclosed.horse web game.

## About

This web game lets you solve daily puzzles where the object is to enclose the horse using a fixed budget of walls to prevent it from wandering off into the outside world beyond the grid that defines the puzzle.

You get points for how big the region is and bonuses/penalties for including certain spaces too (sometimes the best score is the least negative!).

After playing for a while, I kept getting frustrated after submitting my answer and seeing it was just 2 points or so from optimal. I wanted to explore building a solver so I can understand the problem better, and maybe end up with some strategies to help me top each daily challenge.

## Problem Specification

After doing some research, you can describe this problem in terms of a linear program. We have a goal we want to optimize, a budget, constraints, and zero non-linear relationships.

Here are the components of the problem, and a linear program that can be solved

```
h x w grid, cells G: the 2D grid (height h, width w) which contains a set of cells G
H: the set of cells that has the horse in it (some game modes have two horses)
W: the set of cells natural barriers (water)
R: the set of cells with bonus rewards (cherries, apples) or penalties (bees)
P: the set of pairs of cells containing portals
k: The wall budget 
w: the weight of a given cell (1 for cells in P, H, and those only in G; whatever the type is of those in B)
g: a single cell in G
B: An extra set of cells that surround G that make up its border
```

### Linear Program

Variables:
1. x_g in {0,1} - cell in region of solution
2. y_g in {0,1} - cell has a wall placed

Maximize SUM_g w_g * x_g

such that

1. x_g = 1 for all g in H
2. x_g = 0 for all g in B
3. y_g = 0 for all g in N, R, H, or P
4. x_g + y_g <= 1
5. x_g' <= x_g + y_g for all (g, g') in E
6. 
## Usage

Build a local archive of the site's puzzles (`uv run horse ...`). Global options go before the
subcommand: `--data-dir DIR` (default `./data`), `--delay SECONDS` between site requests
(default 1.0) and `-v` for progress.

```
horse fetch [--kind daily|weekly|bonus|all] [--since YYYY-MM-DD] [--limit N] [--refresh]
horse translate [--kind daily|weekly|bonus|all]
horse solutions [--kind daily|weekly|bonus|all] [--limit N] [--refresh]
horse verify [--kind daily|weekly|bonus|all] [--mode regular|lovebirds|breakup|divorce] [--time-limit S] [--limit N]
horse solve FILE.horse [--save] [--time-limit S]
horse play [--date YYYY-MM-DD] [--bonus] [--weekly] [--dry-run] [--time-limit S]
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

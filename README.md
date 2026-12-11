# enclose-horse-wrangler

I was tired being only 1 or 2 points off the optimal solution on the daily [enclose.horse](https://enclose.horse) puzzle. So I wrote a little solver for it.

**Daily**

<img src="docs/media/daily.gif" width="450" alt="The solver enclosing the horse on the 2026-12-05 daily and submitting a perfect 93">

**Bonus (Lovebirds)**

<img src="docs/media/bonus.gif" width="450" alt="The solver enclosing two horses together on the 2026-12-05 Lovebirds bonus and submitting a perfect 96">

**Community levels**

<img src="docs/media/community.gif" width="450" alt="The solver enclosing the horse on the community level Bagua Square for a score of 346">

## About

This web game lets you solve daily puzzles where the object is to enclose the horse using a fixed budget of walls to prevent it from wandering off into the outside world.

You get points for how big the region is and bonuses/penalties for including certain spaces too (sometimes the best score is the least negative!).

There are bonus game types which slightly different objectives which give you a little extra challenge and breaks up the monotiny of just enclosing the horse. Sometimes you want to enclose two horses together, keep two horses apart, or perfectly partition two regions so the scores are equal.

## Problem Specification

After doing some research, you can describe this problem in terms of a linear program. We have a goal we want to optimize, a budget, constraints, and zero non-linear relationships.

Notably, some students at UC San Diego have done this exact project, although I found their code kind of hard to understand. I think I prefer mine.

K. Trinh, S. Gadient, A. Du, E. Tomson, and Ö. Özerdem, ["Solving enclose.horse to Optimality via Multi-Commodity Flow Integer Linear Programming Reduction"](https://kytrinh.me/papers/eh_ilp_solver.pdf), University of California, San Diego, 2026.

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
- a family of constraints that built up how we can define what exactly an enclosure is. [Standard "flow" modeling](https://en.wikipedia.org/wiki/Multi-commodity_flow_problem) in linear programming:
    Here, every open cell is a commodity, so every open cell needs to drain 1.
  - flow conservation: one cells inflow must match it's outflow, save a budget of 1 for the cell itself that it takes up
  - flow source: the source cell must have a total flow equal to the number of cells in the enclosure.
    - Note: I just pick the horse with the lowest cell number to be the "source". That handles Love Birds where two horses are in one enclosure.
  - flow bounds: only cells in an enclosure can distribute flow between their neighbors.
    - This prevents flow from sneakily stretching across non-enclosed regions (through walls, over empty fields) to reach an isolated, enclosed pocket that might have lots of cherries or apples which would otherwise help raise the score.
  - flow capacity: set that the flow can never exceed the number of open cells minus 1 (where the horse stands)
- the optimization objectives
  - We want to maximize the score, and minimize having extra walls. We can ensure both are done by multiplying the score by a large number, then subtracting the number of uinplaced walls. If they are both on the same scale, I've observed some flip-flopping where the solution was 1 less than optimal. 
  - If we are playing in Bitter Divorce, the two enclosures must have the same score

## Usage

Claude helped out here building the pipes to reach the game, respect it while scraping, and collect games in a format compatible with what I decided on in the solver.

Everything runs through one command, `uv run horse <subcommand>`; `--help` on any of them lists its options.

| Command | What it does |
|---|---|
| `horse fetch` | Downloads the site's archive of daily, weekly and bonus puzzles. Polite, resumable, read-only. |
| `horse translate` | Turns the downloaded puzzles into `.horse` files, offline. |
| `horse solutions` | Saves an optimal solution from each puzzle's leaderboard as a `.solution` file. |
| `horse verify` | Checks the solver against every stored optimal solution. |
| `horse solve FILE.horse` | Solves one puzzle file and prints the board, score and walls. |
| `horse play` | Solves today's puzzle (or `--date`, `--bonus`, `--weekly`) and submits it only if it matches the site's best score. |
| `horse play --interactive` | Opens the game in a browser and plays along with you: it solves whatever level you're on, draws the walls and presses Submit. Press Reset to hand a level you've started to the solver. |

Submissions are anonymous, and `--dry-run` solves without submitting.

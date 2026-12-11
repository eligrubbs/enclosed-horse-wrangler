# Test solution files

Sample `.solution` files used by `test_solution.py`.

## Pairing

Every solution file sits next to the game it solves, and is named after it with `.solution`
appended (the same rule as `solution_path`): `x.horse` goes with `x.horse.solution`.
Each case has its own small copy of the game, so a file shows everything it checks.

- `valid/`: every solution here must load against its game. New files are picked up automatically.
- `invalid/`: every solution here must be rejected. Add an entry for each new file to
  `INVALID_SOLUTIONS` in `test_solution.py` (a test fails if one is missing).

## Format reminder

```
__X__           <- the game's grid without the border, `X` on each placed wall
_XHX_
__X__
Score: 1        <- required, must equal the score of the walls
# a comment     <- comments last, same rules as game files
```

`X` may only replace grass (`_`). Every other cell must match the game.

# Test game files

Sample `.horse` files used by `test_game.py`. Each filename says what the file checks.

- `valid/`: every file here must load without errors. New files are picked up automatically.
- `invalid/`: every file here must be rejected. Add an entry for each new file to `INVALID_GAMES`
  in `test_game.py` (a test fails if one is missing).
- `solver/`: valid puzzles built to exercise the solver (barriers, unreachable pockets, bees,
  portals). `test_solver.py` checks every one against a brute-force search.

## Format reminder

```
O_O             <- grid rows, one char per Cell (see horse/solver/cell.py)
_H_
___
Budget: 4       <- headers, any order, keys and values ignore case. Both required.
Mode: Regular   <- Regular | Divorce | Breakup | Lovebirds (see horse/solver/mode.py)
(0,2)           <- portal pairs last, one per line: flat 0-based file indices, row * width + col
```

The mode fixes how many horses the grid must have: 1 for Regular, 2 for the others.
Divorce and Breakup horses must be separable by walls; Lovebirds horses must be able
to reach each other when no walls are placed.

Files never include the border. Inside the code the grid is padded with a ring of
`BORDER` cells, so the file's cell `(r, c)` is `(r+1, c+1)` and every width/height
is 2 larger. The parser is the only place that translates.

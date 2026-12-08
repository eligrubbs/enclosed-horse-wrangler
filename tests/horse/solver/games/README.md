# Test game files

Sample `.horse` files used by `test_game.py`. Each filename says what the file checks.

- `valid/`: every file here must load without errors. New files are picked up automatically.
- `invalid/`: every file here must be rejected. Add an entry for each new file to `INVALID_GAMES`
  in `test_game.py` (a test fails if one is missing).

## Format reminder

```
O_O      <- grid rows, one char per Cell (see horse/solver/cell.py)
_H_
___
===      <- break line, then one portal pair per line
(0,2)    <- flat 0-based indices into the grid: row * width + col
```

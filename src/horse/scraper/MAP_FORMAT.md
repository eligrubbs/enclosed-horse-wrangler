# Site map format and translation to `.horse`

## Map string

The map is rows joined by `\n`, one character per cell, and every row is the same length. The
map has no border: stepping off its edge is how the horse escapes, the same as our padded `BORDER`.

| Site | Meaning | Points (site text) | Our `Cell` | Our char |
|---|---|---|---|---|
| `.` | grass (wallable) | 1 | GRASS | `_` |
| `~` | water | n/a | WATER | `~` |
| `H` | horse | 1 | HORSE | `H` |
| `U` | unicorn, the second horse in two-horse modes | 1 | HORSE | `H` |
| `C` | cherry | +3 | CHERRY (4 = 1+3) | `c` |
| `G` | gem, which we call apple | +10 | APPLE (11 = 1+10) | `a` |
| `S` | skull, which we call bees | −5 | BEES (−4 = 1−5) | `b` |
| `W` | pre-placed wall | n/a | WALL | `I` |
| `0`-`9`, `a`-`z` | portal (36 channels; the site's parser reads no other characters, and treats unknown ones, uppercase included, as grass); the two cells with the same character are a pair | 1 | PORTAL | `O` + pair line |
| `K` / `P` | lava gate / pressure pad (`lavagates` mode only) | ? | none yet | n/a |

Walls can't be placed on fruit, gems, skulls, portals, water, the horse or the unicorn. That
matches our `_can_wall` (grass only).

The total score counts the 1 point for each enclosed cell, plus each tile's bonus. Our `Cell`
weights already include both, and the solver reproduced the site's `optimalScore` on every puzzle
tested.

## Modes

The main daily and weekly puzzles are always Regular. The mode only applies to the bonus puzzle,
through its `bonusType`.

| `bonusType` | Site label | Rule | Our `GameMode` |
|---|---|---|---|
| `null` | n/a | one horse | REGULAR |
| `lovebirds` | Lovebirds | one enclosure holds both the horse and the unicorn | LOVEBIRDS |
| `loversquarrel` | Lovers' Quarrel | separate enclosures | BREAKUP |
| `bitterdivorce` | Bitter Divorce | separate enclosures with exactly equal scores | DIVORCE |
| `costlywalls` | Costly Walls | one horse, and each wall costs 6 points | **not supported** |
| `lavagates` | Lava Gates | wall the pad to open the gate | **not supported** |

## Converting to `.horse`

1. Map each character with the table above.
2. Every portal character that appears twice becomes one `(a,b)` line, using the flat file index
   `row * cols + col`. Our file indices are the same as the site's indices.
3. Add `Budget: {budget}` and `Mode: {mapped mode}`.

The scratch script `/tmp/claude-1000/s/589523411723/scratchpad/si/compare.py` (function
`to_horse`) does this in about 20 lines. Move it into this package as the real converter.

Going back, our solver's padded `(r, c)` is site index `(r-1) * cols + (c-1)`, where `cols` is the
site's width (our `width - 2`).

## `wallData`

A submission's `wallData` is the base64 encoding of a bitmask over the map's cells in row-major
order, **high bit first** within each byte:

```python
raw = base64.b64decode(wall_data)
walls = [i for i in range(rows * cols) if raw[i // 8] >> (7 - i % 8) & 1]
```

This was checked on daily #1's top submission: it decodes to 10 walls, all on grass, with score 68,
which is the optimal score.

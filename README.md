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
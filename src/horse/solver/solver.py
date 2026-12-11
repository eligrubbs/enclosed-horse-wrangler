"""Solving the game."""

import time
from collections.abc import Callable

import highspy
import pulp as pl

from horse.solver.game import Game
from horse.solver.solution import Solution, flood_fill


class SolverError(RuntimeError):
    """The solver failed in a way that is not 'no enclosure exists'."""


def solve(
    game: Game,
    time_limit: float | None = None,
    backend: str = "cbc",
    on_incumbent: Callable[[frozenset[int], float, float, float], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> Solution | None:
    """solve the passed game.

    backend is "cbc" or "highs". With "highs", on_incumbent(walls, objective, bound, elapsed)
    is called from inside the solver each time it finds a better solution: walls are padded
    cell ids, objective and bound are in the maximization sense, elapsed is seconds since the
    solve started. It must be quick. CBC has no such hook, so passing it there is an error.

    should_stop (also "highs" only) is polled from HiGHS's interrupt callback; once it returns
    True the solve stops early. The result may then be a non-optimal solution, None, or a
    SolverError: callers that cancel must discard it.
    """
    if backend not in ("cbc", "highs"):
        raise ValueError(f"unknown backend {backend!r}; use 'cbc' or 'highs'")
    if on_incumbent is not None and backend != "highs":
        raise ValueError("on_incumbent is only supported by the 'highs' backend")
    if should_stop is not None and backend != "highs":
        raise ValueError("should_stop is only supported by the 'highs' backend")

    model = pl.LpProblem("enclosed_horse", pl.LpMaximize)

    mode = game.mode
    horses = game._horse_cells
    open_cells = game._open_cells
    
    # depending on Mode, we might need more than one enclosed region
    # or need one region to have >1 horses.
    enclosures: tuple[tuple[int, ...], ...] = (
        (horses,) if mode.shared_area
        else tuple((h,) for h in horses)
    )

    x = [
        {c_id: model.add_variable(f"cell={c_id:03d}_is_in_enc={enc_num}", cat="Binary") for c_id in open_cells}
        for enc_num in range(len(enclosures))
    ]
    y = {
        c_id: model.add_variable(f"wall_on_cell={c_id}", cat="Binary")
        for c_id in open_cells if game._can_wall(c_id)
    }

    def y_val(c_id: int):
        return y.get(c_id, 0)

    # Constraint: every horse must be in their respective enclosure
    for i, enc in enumerate(enclosures):
        for h in enc:
            model += x[i][h] == 1

    # Constraint: No more walls than budget
    model += pl.lpSum(y.values()) <= game.budget

    max_flow = len(open_cells) - 1

    flow_struct: dict[int, dict[tuple[int, int], pl.LpVariable]] = {
        i: {} for i in range(len(enclosures))
    }
    inflow_struct: dict[int, dict[int, list[pl.LpVariable]]] = {
        i: {c: [] for c in open_cells} for i in range(len(enclosures))
    }
    outflow_struct: dict[int, dict[int, list[pl.LpVariable]]] = {
        i: {c: [] for c in open_cells} for i in range(len(enclosures))
    }

    for c_id in open_cells:
        # Constraint: open cells must be either empty, a wall, or in only 1 enclosure
        model += pl.lpSum(x_enc[c_id] for x_enc in x) + y_val(c_id) <= 1

        # Constraint: Any cell with a border neighbor cannot be in any enclosure
        if any(game._is_border(n) for n in game._neighbours(c_id)):
            model += pl.lpSum(x_enc[c_id] for x_enc in x) == 0

        for n_id in game._neighbours(c_id):
            if game._is_border(n_id):
                continue

            for i, x_enc in enumerate(x):
                # Constraint: For every open cell p, it's open cell neighbor q must be in the same enclosure as p, or it must be a wall
                model += x_enc[c_id] <= x_enc[n_id] + y_val(n_id)

                # Define here the variables to use later relating to enclosure's flow constraint from the horse.
                flow_struct[i][(c_id, n_id)] = model.add_variable(f"flow_between_c_id={c_id:03d}_n_id={n_id:03d}_in_enc={i}", 0, max_flow)

                # Collect here that this variable's value defines the flow into the neighbor from the current cell
                inflow_struct[i][n_id].append(flow_struct[i][(c_id, n_id)])
                outflow_struct[i][c_id].append(flow_struct[i][(c_id, n_id)])

                # Constraint: Flow in enclosure i may only be passed between edges where both cells
                # are in the enclosure. This makes sure we don't create isolated pockets with walls to inflate
                # the score. Note: Only one of the below is necessary, but I have both for my own clarity
                model += flow_struct[i][(c_id, n_id)] <= max_flow * x_enc[c_id]
                model += flow_struct[i][(c_id, n_id)] <= max_flow * x_enc[n_id]

    enc_scores = []
    # Ensure flow constraints are set
    for i, (enc, xe) in enumerate(zip(enclosures, x)):
        # just pick the first horse as the source
        source_horse = enc[0]

        other_cells_in_enclosure = []
        enc_score = []
        for c_id in open_cells:
            enc_score.append(game._weight(c_id) * xe[c_id])

            if c_id == source_horse:
                continue

            other_cells_in_enclosure.append(xe[c_id])

            # Constraint: Every non-source cell in the enclosure must set aside 1 flow budget for itself
            model += pl.lpSum(inflow_struct[i][c_id]) - pl.lpSum(outflow_struct[i][c_id]) == xe[c_id]

        enc_scores.append(pl.lpSum(enc_score))

        # Constraint: The flow out of the source must equal the number of cells in the enclosure,
        # minus itself 
        model += (
            pl.lpSum(outflow_struct[i][source_horse]) -
            pl.lpSum(inflow_struct[i][source_horse])
            == pl.lpSum(other_cells_in_enclosure)
        )

    # Constraint: If equal scores are required between enclosures, enforce that
    if mode.equal_score:
        model += enc_scores[0] == enc_scores[1]

    # Objective: Maximize score. Among equal scores, prefer fewer walls.
    # At most `budget` walls are placed, so scaling the score by budget + 1 means one point
    # always outweighs every wall combined: the wall term only ever breaks ties.
    model += (game.budget + 1) * pl.lpSum(enc_scores) - pl.lpSum(y.values())

    if backend == "highs":
        # PuLP numbers columns by variable id, which is the index HiGHS reports solutions in.
        wall_cols = {v.id: p for p, v in y.items()}
        start = time.monotonic()

        cb_types = highspy.cb.HighsCallbackType

        def _callback(callback_type, message, data_out, data_in, user_data):
            # One callback serves every activated type, so dispatch on the type.
            if callback_type == cb_types.kCallbackMipImprovingSolution:
                sol = data_out.mip_solution
                on_incumbent(
                    frozenset(p for col, p in wall_cols.items() if sol[col] > 0.5),
                    data_out.objective_function_value,
                    data_out.mip_dual_bound,
                    time.monotonic() - start,
                )
            elif callback_type == cb_types.kCallbackMipInterrupt:
                if should_stop():
                    data_in.user_interrupt = True

        active = []
        if on_incumbent is not None:
            active.append(cb_types.kCallbackMipImprovingSolution)
        if should_stop is not None:
            active.append(cb_types.kCallbackMipInterrupt)
        solver = pl.HiGHS(
            msg=False,
            timeLimit=time_limit,
            callbackTuple=(_callback, None) if active else None,
            callbacksToActivate=active or None,
        )
    else:
        solver = pl.COIN_CMD(msg=False, timeLimit=time_limit)
    stats = model.solve(solver)
    
    if stats.status == pl.LpSolveStatus.Infeasible:
        return None
    if not stats.has_solution:
        raise SolverError(f"solver stopped without an answer: {stats.status.name}")

    walls = {p for p, v in y.items() if (v.value() or 0) > 0.5}
    areas = [{p for p, v in xk.items() if (v.value() or 0) > 0.5} for xk in x]

    # Independent check: each area must be exactly what a plain flood fill reaches,
    # and must hold the horses the mode says (no more, no less).
    for group, area in zip(enclosures, areas):
        if flood_fill(game, group[0], walls) != area:
            raise SolverError("model answer does not match a flood fill of its own walls")
        if set(game._horse_cells) & area != set(group):
            raise SolverError("an enclosure holds the wrong horses for this mode")
    area_scores = tuple(sum(game._weight(p) for p in area) for area in areas)
    if mode.equal_score and len(set(area_scores)) > 1:
        raise SolverError(f"areas must score the same, got {area_scores}")

    return Solution(
        walls=tuple(sorted(game._to_rc(p) for p in walls)),
        areas=tuple(frozenset(game._to_rc(p) for p in area) for area in areas),
        scores=area_scores,
        optimal=stats.status == pl.LpSolveStatus.Optimal,
    )

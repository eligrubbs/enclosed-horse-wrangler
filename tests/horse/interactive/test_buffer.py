"""Tests for horse.interactive.buffer."""
import threading

from horse.interactive.buffer import Frame, FrameBuffer


def frame(n: int = 0, walls=(1,)) -> Frame:
    return Frame(frozenset(walls), score=n, objective=float(n), bound=float(n), elapsed=0.0, budget=3)


def test_from_incumbent_converts_cells_and_score():
    # padded flat ids 7 = (1,1) and 15 = (2,3) on a 4-column board (padded width 6)
    # are site indices 0 and 6
    f = Frame.from_incumbent(frozenset({7, 15}), 4 * 10 - 2, 50.0, 1.5, budget=3, cols=4)
    assert f.walls == frozenset({0, 6})
    assert f.score == 10
    assert f.elapsed == 1.5


def test_bound_score_floors_and_never_below_score():
    f = Frame.from_incumbent(frozenset({7}), 4 * 10 - 1, 4 * 12 - 3 + 1e-9, 0.0, 3, 4)
    assert f.score == 10
    assert f.bound_score == 12  # floor((45 + 3) / 4) = 12
    exact = Frame(frozenset(), 10, 39.0, 39.0, 0.0, 3)
    assert exact.bound_score == 10  # floor(42 / 4) = 10
    tight = Frame(frozenset(), 10, 30.0, 30.0, 0.0, 3)
    assert tight.bound_score == 10  # never under the found score
    unbounded = Frame(frozenset(), 10, 39.0, float("inf"), 0.0, 3)
    assert unbounded.bound_score is None  # HiGHS may have no bound yet


def test_put_drops_oldest_when_full():
    buf = FrameBuffer(maxlen=2)
    for n in range(4):
        buf.put(frame(n))
    assert [buf.pop().score, buf.pop().score] == [2, 3]
    assert buf.pop() is None


def test_final_is_never_dropped():
    buf = FrameBuffer(maxlen=1)
    final = frame(9)
    buf.finish(final, optimal=True)
    for n in range(5):
        buf.put(frame(n))
    assert buf.final is final and buf.optimal


def test_drained_needs_finish_and_empty_queue():
    buf = FrameBuffer()
    buf.put(frame(1))
    assert not buf.drained
    buf.finish(None, optimal=False, message="boom")
    assert not buf.drained
    buf.pop()
    assert buf.drained
    assert buf.final is None and buf.message == "boom"


def test_on_incumbent_callback_queues_frames():
    buf = FrameBuffer()
    # padded flat id 8 = (1,2) on a 4-column board (padded width 6) is site index 1
    buf.on_incumbent(budget=3, cols=4)(frozenset({8}), 39.0, 40.0, 0.5)
    got = buf.pop()
    assert got.walls == frozenset({1}) and got.score == 10


def test_producer_thread():
    buf = FrameBuffer(maxlen=4)

    def produce():
        for n in range(20):
            buf.put(frame(n))
        buf.finish(frame(99), optimal=True)

    t = threading.Thread(target=produce)
    t.start()
    t.join(timeout=5)
    seen = []
    while (f := buf.pop()) is not None:
        seen.append(f.score)
    assert seen == [16, 17, 18, 19]
    assert buf.drained and buf.final.score == 99


def test_on_incumbent_matches_real_solver_output():
    """The callback must accept exactly what `solve` passes: flat padded cell ids."""
    from pathlib import Path

    from horse.solver.game import Game
    from horse.solver.solver import solve

    path = sorted(Path("data/games/daily").glob("0001_*.horse"))[0]
    game = Game(path)
    cols = game.width - 2
    buf = FrameBuffer()
    solution = solve(game, backend="highs", on_incumbent=buf.on_incumbent(game.budget, cols))
    frames = []
    while (f := buf.pop()) is not None:
        frames.append(f)
    assert frames
    assert frames[-1].walls == {(r - 1) * cols + (c - 1) for r, c in solution.walls}
    assert frames[-1].score == solution.score

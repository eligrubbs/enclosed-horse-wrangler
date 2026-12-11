"""What the user does on the site, as events: page loads, the bonus switch and Reset.

Prev/Next, community cards and entering a bonus reload the page; leaving a bonus changes the
`h1` and budget in place (see scraper/UI.md, "Navigation and level state"). An init script,
run again on every load, reports to Python through a Playwright binding. Callbacks run while
Playwright is pumped (`SiteBoard.wait`), so the queue is drained with `poll()` by the main loop.
"""
import queue
from dataclasses import dataclass
from typing import Any

BINDING = "horseEvent"

STATE_JS = r"""(() => {
  const L = window.__LEVEL__; if (!L || !document.getElementById('game')) return null;
  const h1 = document.querySelector('h1');
  const bonus = !!h1 && /^How to Play\s+-/.test(h1.textContent);
  const d = (window.__DAILY_LEVELS__ || []).find(x => x.id === L.id);
  const id = bonus ? (d ? d.bonusId : null) : L.id;
  const kind = bonus ? 'bonus' : L.isDaily ? 'daily' : L.isWeekly ? 'weekly' : 'community';
  const J = k => { try { return JSON.parse(localStorage.getItem(k) || '{}'); } catch (e) { return {}; } };
  const prog = J('enclose_progress')[id], sub = J('enclose_submissions')[id];
  const onBoard = Number(document.getElementById('wallsBudget').innerText)
    - Number(document.getElementById('wallsUsed').innerText);
  return {id, kind, pageId: L.id, submitted: !!sub,
          progressWalls: prog ? prog.walls.length : null,
          submissionWalls: sub ? sub.walls.length : null, onBoard};
})()"""

BRIDGE_JS = r"""(() => {
  if (window.top !== window || window.__horseBridge) return;
  window.__horseBridge = true;
  const state = () => { try { return %(state)s; } catch (e) { return null; } };
  const send = (e) => { try { window.%(binding)s(e); } catch (err) {} };
  const h1Text = () => (document.querySelector('h1') || {}).textContent || '';
  const typing = (t) => !!t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable);

  // Reset: report before the site's own handler runs (capture), the state read comes later.
  addEventListener('click', (e) => {
    const c = document.querySelector('#playButtons canvas'); if (!c) return;
    const r = c.getBoundingClientRect();
    if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom)
      send({type: 'reset'});
  }, true);
  addEventListener('keydown', (e) => {
    if (e.key === 'c' && !e.ctrlKey && !e.metaKey && !e.altKey && !typing(e.target))
      send({type: 'reset'});
  }, true);

  // Load: once the board exists. Then watch the h1 for the in-page bonus exit.
  let tries = 0;
  const timer = setInterval(() => {
    const s = state();
    if (!s && ++tries < 150) return;
    clearInterval(timer);
    if (!s) return;
    send({type: 'load', state: s});
    let last = h1Text(), pending = null;
    new MutationObserver(() => {
      const now = h1Text();
      if (now === last) return;
      last = now;
      clearTimeout(pending);
      pending = setTimeout(() => { const t = state(); if (t) send({type: 'level', state: t}); }, 150);
    }).observe(document.body, {childList: true, characterData: true, subtree: true});
  }, 100);
})();""" % {"state": STATE_JS, "binding": BINDING}


@dataclass(frozen=True)
class LevelState:
    """Which level is on the board, as `STATE_JS` reports it."""

    id: str | None
    """The played level's id. None only for a community level's bonus: fetch it by `page_id`."""
    kind: str
    """daily, weekly, bonus or community."""
    page_id: str
    """`window.__LEVEL__.id`: the daily's while a bonus is shown."""
    submitted: bool
    progress_walls: int | None
    submission_walls: int | None
    on_board: int
    """Walls on the board, from the page's counters (the only source on a submitted level)."""

    @classmethod
    def from_json(cls, raw: dict) -> "LevelState":
        return cls(id=raw["id"], kind=raw["kind"], page_id=raw["pageId"],
                   submitted=bool(raw["submitted"]), progress_walls=raw["progressWalls"],
                   submission_walls=raw["submissionWalls"], on_board=int(raw["onBoard"]))

    @property
    def key(self) -> tuple:
        """What identifies the level shown, ignoring walls: used to collapse repeats."""
        return (self.id, self.kind, self.page_id)


@dataclass(frozen=True)
class Event:
    type: str
    """`load` (a page finished loading), `level` (bonus entered or left in place), `reset`."""
    state: LevelState | None = None


def parse_event(payload: Any) -> Event | None:
    """An Event from the page's payload, or None if it is malformed."""
    try:
        kind = payload["type"]
        if kind == "reset":
            return Event("reset")
        if kind in ("load", "level"):
            return Event(kind, LevelState.from_json(payload["state"]))
    except (KeyError, TypeError, ValueError):
        pass
    return None


class EventBridge:
    """Reports loads, level changes and Reset presses of one page.

    Create it before the first navigation: the binding and init script are installed on the
    page (Playwright re-runs both on every load). Events from before it existed are not seen.
    """

    def __init__(self, page: Any):
        self.page = page
        self._queue: queue.Queue[Event] = queue.Queue()
        self._last_key: tuple | None = None
        page.expose_binding(BINDING, self._on_event)
        page.add_init_script(BRIDGE_JS)

    def _on_event(self, source: Any, payload: Any) -> None:
        event = parse_event(payload)
        if event is not None:
            self._queue.put(event)

    def poll(self) -> list[Event]:
        """Events since the last call, oldest first. Never blocks.

        A `level` event for the level already shown (the same key as the last load or level)
        is dropped; loads and resets are always kept.
        """
        events = []
        while True:
            try:
                event = self._queue.get_nowait()
            except queue.Empty:
                return events
            if event.state is not None:
                if event.type == "level" and event.state.key == self._last_key:
                    continue
                self._last_key = event.state.key
            events.append(event)

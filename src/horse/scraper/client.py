"""Client for the enclose.horse API. Calls run as `fetch()` inside a page loaded from the site,
because direct HTTP is refused. The retry, pacing and error logic sits behind `Transport`, so it
can be tested without a browser."""
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

SITE_URL = "https://enclose.horse"
API_URL = "https://api.enclose.horse/api"
PLAYER_ID_KEY = "fencing_player_id"
BLOCKED_TEXT = "not the official site"
BACKOFF_BASE = 1.0
"""Seconds before the first retry. Each later retry waits twice as long."""

_FETCH_JS = """async ([url, opts]) => {
  const r = await fetch(url, opts);
  let body = await r.text();
  try { body = JSON.parse(body) } catch {}
  return {status: r.status, body};
}"""


class ApiError(Exception):
    """A non-2xx response."""

    def __init__(self, status: int, body: Any):
        super().__init__(f"HTTP {status}: {str(body)[:200]}")
        self.status = status
        self.body = body


class NotFound(ApiError):
    """HTTP 404."""


class Blocked(ApiError):
    """HTTP 403, or a body saying the caller is not the official site."""


class Transport(Protocol):
    def request(self, method: str, url: str, headers: dict[str, str],
                body: str | None) -> tuple[int, Any]:
        """Return (status, body). The body is parsed JSON when possible, else text."""
        ...


class PageTransport:
    """Runs requests as `fetch()` inside a Playwright page on the site."""

    def __init__(self, page: Any):
        self.page = page

    def request(self, method: str, url: str, headers: dict[str, str],
                body: str | None) -> tuple[int, Any]:
        opts: dict[str, Any] = {"method": method, "headers": headers}
        if body is not None:
            opts["body"] = body
        res = self.page.evaluate(_FETCH_JS, [url, opts])
        return res["status"], res["body"]


def _raise_for(status: int, body: Any) -> None:
    if status == 404:
        raise NotFound(status, body)
    if status == 403 or BLOCKED_TEXT in str(body).lower():
        raise Blocked(status, body)
    raise ApiError(status, body)


class SiteClient:
    def __init__(self, profile_dir: Path, delay: float = 1.0, retries: int = 3,
                 headed: bool = False, transport: Transport | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.profile_dir = Path(profile_dir)
        self.delay = delay
        self.retries = retries
        self.headed = headed
        self.transport = transport
        self.player_id: str | None = None
        self._clock = clock
        self._sleep = sleep
        self._last_request: float | None = None
        self._playwright: Any = None
        self._context: Any = None
        self._page: Any = None

    @property
    def page(self) -> Any:
        """The Playwright page the client drives, or None when a custom transport is used."""
        return self._page

    def __enter__(self) -> "SiteClient":
        if self.transport is None:
            self._open_browser()
        return self

    def __exit__(self, *exc: object) -> None:
        # Best effort: Ctrl-C in a terminal also reaches the browser, and the user may have
        # closed its window, so the context can already be gone. That is not an error.
        if self._context is not None:
            try:
                self._context.close()
            except Exception:
                pass
            self._context = None
            self._page = None
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:
                pass
            self._playwright = None

    def _open_browser(self) -> None:
        from playwright.sync_api import sync_playwright

        self._playwright = sync_playwright().start()
        try:
            self._context = self._playwright.chromium.launch_persistent_context(
                str(self.profile_dir), headless=not self.headed)
            page = self._context.pages[0] if self._context.pages else self._context.new_page()
            page.goto(SITE_URL, wait_until="domcontentloaded")
            page.wait_for_function(f"() => !!localStorage.getItem('{PLAYER_ID_KEY}')",
                                   timeout=15_000)
            self.player_id = page.evaluate(f"localStorage.getItem('{PLAYER_ID_KEY}')")
            self._page = page
            self.transport = PageTransport(page)
        except BaseException:
            self.__exit__()
            raise

    def _pace(self) -> None:
        if self._last_request is not None:
            wait = self.delay - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _request(self, method: str, path: str, body: Any = None) -> Any:
        if self.transport is None:
            raise RuntimeError("SiteClient must be used as a context manager")
        headers: dict[str, str] = {}
        if self.player_id:
            headers["x-player-id"] = self.player_id
        data = None
        if method == "POST":
            headers["Content-Type"] = "application/json"
            data = json.dumps(body)
        url = API_URL + path
        for attempt in range(self.retries + 1):
            self._pace()
            try:
                status, resp = self.transport.request(method, url, headers, data)
            except Exception:
                if attempt >= self.retries:
                    raise
            else:
                if 200 <= status < 300:
                    return resp
                if status < 500:
                    _raise_for(status, resp)
                if attempt >= self.retries:
                    raise ApiError(status, resp)
            self._sleep(BACKOFF_BASE * 2 ** attempt)
        raise AssertionError("unreachable")

    def get(self, path: str) -> Any:
        return self._request("GET", path)

    def post(self, path: str, body: Any) -> Any:
        return self._request("POST", path, body)

    def boot(self) -> dict:
        return self.get("/boot")

    def archive(self, tab: str, page: int, before: str, limit: int = 24) -> dict:
        return self.get(f"/archive?tab={tab}&page={page}&limit={limit}&before={before}")

    def daily(self, date: str) -> dict:
        return self.get(f"/daily/{date}")

    def weekly(self, date: str) -> dict:
        return self.get(f"/weekly/{date}")

    def bonus(self, daily_id: str) -> dict:
        return self.get(f"/daily/bonus/{daily_id}")

    def level(self, level_id: str) -> dict:
        return self.get(f"/levels/{level_id}")

    def stats(self, level_id: str) -> dict:
        return self.get(f"/levels/{level_id}/stats")

    def submission(self, sub_id: str) -> dict:
        return self.get(f"/levels/submission/{sub_id}")

    def submit(self, level_id: str, walls: list[int]) -> dict:
        """Always anonymous: the name is empty."""
        return self.post(f"/levels/{level_id}/submit", {"walls": walls, "name": ""})

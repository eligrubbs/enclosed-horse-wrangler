"""Record a demo GIF of `horse play --interactive` solving one level. A dev script, not part of
the package.

    uv run --with imageio-ffmpeg python scripts/record_demo.py --community 3FQoFL \
        --profile /path/to/scratch/profile --out docs/media/community.gif

The real interactive session runs headless (min_thinking=0) while Playwright records a video of
the page. Wrapped `SiteBoard` methods stamp wall-clock times for the events; a magenta marker
flashed at a known time maps wall-clock onto video time. ffmpeg then cuts the video: it keeps
`--keep` seconds of the "thinking" dialog, jumps to the moment that dialog starts to fade (the
solve wait is cut out), keeps everything to the end, crops to the board, and writes a looping GIF.

SAFETY: before any navigation, a route guard aborts every non-GET/HEAD/OPTIONS request to an
enclose.horse host and every URL containing "/submit" (aborts are logged and printed at the
end). `--allow-submit` lifts only the "/submit" rule, and only for a POST whose path ends in
"/submit" on api.enclose.horse; all other writes stay blocked. It also lets the session press
Submit; without it the session runs as a dry run. Community levels never submit.
"""
import argparse
import datetime
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

VIEWPORT = {"width": 1280, "height": 720}
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
MARKER_JS = """() => { const d = document.createElement('div'); d.id = 'rec-marker';
  d.style.cssText = 'position:fixed;inset:0;background:#ff00ff;z-index:2147483647'; document.body.appendChild(d); }"""
UNMARK_JS = "() => document.getElementById('rec-marker')?.remove()"
BBOX_JS = """(sels) => sels.map(s => { const e = document.querySelector(s); if (!e) return null;
  const r = e.getBoundingClientRect(); return r.width ? [r.left, r.top, r.right, r.bottom] : null; })"""
OVERLAY_JS = "() => document.querySelector('#resultsOverlay')?.classList.contains('visible') ?? false"
CROP_SELECTORS = ["#game", "#playButtons", "#wallsUsed", "#wallsBudget", ".navbar-subtitle-text"]
CARD_SELECTORS = ["#horse-thinking"]
BANNER_SEL = "#horse-banner"


def make_guard(log: list[str], allow_submit: bool = False):
    """A Playwright route handler that aborts anything that could write to the site."""
    def guard(route) -> None:
        req = route.request
        url = urlparse(req.url)
        host = url.hostname or ""
        is_submit = url.path.endswith("/submit")
        write = "enclose.horse" in host and req.method not in SAFE_METHODS
        if allow_submit and is_submit and req.method == "POST" and host == "api.enclose.horse":
            write = False
        submit_url = "/submit" in req.url and not (
            allow_submit and is_submit and req.method == "POST" and host == "api.enclose.horse")
        if write or submit_url:
            log.append(f"ABORTED {req.method} {req.url} body={(req.post_data or '')[:80]}")
            route.abort()
        else:
            route.continue_()
    return guard


def install_guard(log: list[str], allow_submit: bool = False, video_dir: str | None = None) -> None:
    """Wrap launch_persistent_context so the guard is on the context before anything navigates
    (and, with `video_dir`, so the video is recorded at the viewport size)."""
    from playwright.sync_api import BrowserType
    original = BrowserType.launch_persistent_context

    def guarded(self, user_data_dir, **kw):
        if video_dir:
            kw.update(viewport=VIEWPORT, record_video_dir=video_dir, record_video_size=VIEWPORT)
        ctx = original(self, user_data_dir, **kw)
        ctx.route("**/*", make_guard(log, allow_submit))
        return ctx
    BrowserType.launch_persistent_context = guarded


class Recorder:
    """Wall-clock event stamps and the crop rectangle, filled in by the wrapped SiteBoard."""

    def __init__(self, tail: float):
        self.tail = tail
        self.t: dict[str, float] = {}
        self.cards: list[tuple[float, float, str]] = []
        self.rect: list[float] | None = None
        self.results_at: float | None = None
        self.end: float | None = None

    def grow(self, page, selectors) -> None:
        try:
            boxes = page.evaluate(BBOX_JS, selectors)
        except Exception:
            return
        for b in boxes:
            # Full-viewport backdrops (the Results overlay) would blow the crop up to the whole
            # window, ad strip included: only boxes narrower than the viewport count.
            if b and b[2] - b[0] < 0.9 * VIEWPORT["width"]:
                self.rect = list(b) if self.rect is None else [
                    min(self.rect[0], b[0]), min(self.rect[1], b[1]),
                    max(self.rect[2], b[2]), max(self.rect[3], b[3])]

    def patch(self) -> None:
        from horse.interactive.site_board import SiteBoard
        rec = self
        o_think, o_fade, o_banner = SiteBoard.show_thinking, SiteBoard.fade_thinking, SiteBoard.show_banner
        o_announce, o_press, o_wait = SiteBoard.announce, SiteBoard.press, SiteBoard.wait

        def show_thinking(self, text):
            o_think(self, text)
            if "think_start" not in rec.t:
                rec.t["think_start"] = time.time()
                rec.grow(self.page, CROP_SELECTORS + CARD_SELECTORS)
                print(f"  event think_start: {text}", flush=True)

        def fade_thinking(self, fade=None):
            rec.t.setdefault("fade_start", time.time())
            o_fade(self, fade)
            rec.t["fade_end"] = time.time()
            print("  event fade_thinking", flush=True)

        def show_banner(self, text, kind):
            o_banner(self, text, kind)
            rec.cards.append((time.time(), 0.0, text))
            rec.grow(self.page, [BANNER_SEL, "#horse-target"])

        def announce(self, text, kind, hold=None, fade=None):
            o_announce(self, text, kind, hold, fade)
            now = time.time()
            start = rec.cards[-1][0] if rec.cards else now
            rec.cards[-1:] = [(start, now, text)]
            print(f"  event card: {text[:70]}", flush=True)
            if kind == "optimal" and text.startswith("solver") or kind == "error" or text.startswith("Dry run"):
                rec.end = now + rec.tail
                if rec.end > now:
                    self.page.wait_for_timeout((rec.end - now) * 1000)
                from horse.interactive.site_board import BrowserClosed
                raise BrowserClosed

        def press(self, selector, label=None, duration=1.0, kind="progress"):
            rec.t.setdefault("press_start", time.time())
            ok = o_press(self, selector, label, duration, kind)
            rec.t["press_end"] = time.time()
            return ok

        def wait(self, seconds):
            ok = o_wait(self, seconds)
            if ok and "think_start" in rec.t:
                try:
                    shown = self.page.evaluate(OVERLAY_JS)
                except Exception:
                    shown = False
                if shown and rec.results_at is None:
                    rec.results_at = time.time()
                    rec.grow(self.page, ["#resultsOverlay .wiggly-modal-content"])
                    print("  event results modal", flush=True)
                if rec.results_at and time.time() - rec.results_at >= rec.tail:
                    rec.end = rec.results_at + rec.tail
                    return False
            return ok

        SiteBoard.show_thinking, SiteBoard.fade_thinking, SiteBoard.show_banner = show_thinking, fade_thinking, show_banner
        SiteBoard.announce, SiteBoard.press, SiteBoard.wait = announce, press, wait


def find_marker(ffmpeg: str, video: Path, limit: float = 20.0, rate: int = 50) -> float:
    """Video time (s) of the first magenta frame."""
    cmd = [ffmpeg, "-v", "error", "-t", str(limit), "-i", str(video), "-vf",
           f"fps={rate},scale=8:8", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    data = subprocess.run(cmd, check=True, capture_output=True).stdout
    size = 8 * 8 * 3
    for i in range(len(data) // size):
        r, g, b = data[i * size + 96: i * size + 99]  # a pixel near the middle
        if r > 200 and g < 80 and b > 200:
            return i / rate
    raise RuntimeError("marker not found in the video")


def build_gif(ffmpeg: str, video: Path, out: Path, spans: list[tuple[float, float]],
              crop: tuple[int, int, int, int], width: int, fps: int) -> None:
    x, y, w, h = crop
    parts = [f"[0:v]split={len(spans)}" + "".join(f"[s{i}]" for i in range(len(spans)))]
    for i, (a, b) in enumerate(spans):
        parts.append(f"[s{i}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[t{i}]")
    parts.append("".join(f"[t{i}]" for i in range(len(spans))) + f"concat=n={len(spans)}:v=1[c]")
    parts.append(f"[c]fps={fps},crop={w}:{h}:{x}:{y},scale={width}:-1:flags=lanczos,split[p0][p1]")
    parts.append("[p0]palettegen=stats_mode=diff[pal]")
    parts.append("[p1][pal]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle")
    cmd = [ffmpeg, "-v", "error", "-y", "-i", str(video), "-filter_complex", ";".join(parts),
           "-loop", "0", str(out)]
    subprocess.run(cmd, check=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--date", metavar="YYYY-MM-DD", help="a daily level (default: today)")
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--bonus", action="store_true", help="the bonus of --date (default today)")
    which.add_argument("--community", metavar="ID", help="a community level id")
    ap.add_argument("--profile", required=True, type=Path, help="browser profile dir (no default)")
    ap.add_argument("--out", required=True, type=Path, help="output .gif")
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--keep", type=float, default=0.8, help="seconds of thinking dialog kept")
    ap.add_argument("--tail", type=float, default=3.0,
                    help="seconds kept after the last event (card faded / Results modal shown)")
    ap.add_argument("--max-mb", type=float, default=4.0, help="shrink width/fps until the GIF fits")
    ap.add_argument("--time-limit", type=float, default=60.0)
    ap.add_argument("--allow-submit", action="store_true", help="let the session really submit")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--save-video", type=Path, help="also keep the raw .webm (for debugging)")
    args = ap.parse_args(argv)
    if args.bonus and not args.date:
        args.date = datetime.date.today().isoformat()
    if not args.community and not args.date:
        args.date = datetime.date.today().isoformat()

    import imageio_ffmpeg
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    from horse.interactive.play import play_interactive
    from horse.interactive.session import game_for_level
    from horse.scraper.client import SiteClient
    from horse.scraper.translate import SiteLevel, UnsupportedLevel

    log: list[str] = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    rec = Recorder(args.tail)
    rec.patch()
    with tempfile.TemporaryDirectory() as vdir:
        install_guard(log, args.allow_submit, vdir)
        marker = None
        code = None
        try:
            with SiteClient(args.profile, headed=args.headed) as client:
                if args.community:
                    level = SiteLevel.from_json(client.level(args.community), "community")
                else:
                    level = SiteLevel.from_json(client.daily(args.date), "daily")
                    if args.bonus:
                        level = SiteLevel.from_json(client.bonus(level.id), "bonus", parent=level)
                try:
                    game = game_for_level(level)
                except UnsupportedLevel as exc:
                    print(f"Unsupported level: {exc.reason}")
                    return 1
                print(f"Level {level.kind} {level.id} {level.name!r}, budget {level.budget}")
                page = client.page
                video = page.video
                # Marker: lets us map wall-clock onto video time (accurate to about a frame).
                before = time.time()
                page.evaluate(MARKER_JS)
                marker = (before + time.time()) / 2 + 0.02
                page.wait_for_timeout(600)
                page.evaluate(UNMARK_JS)
                code = play_interactive(client, level, game, args.time_limit,
                                        min_thinking=0.0, submit=args.allow_submit)
                if rec.end is None:
                    rec.end = time.time()
                try:  # clear the board; after `rec.end`, so it is cut from the GIF
                    page.evaluate("() => { const a = document.activeElement; if (a && a.blur) a.blur(); }")
                    page.keyboard.press("c")
                    page.wait_for_timeout(300)
                except Exception:
                    pass
                page.close()
                video_path = Path(video.path())
        finally:
            print("GUARD LOG:", *(log or ["(nothing aborted)"]), sep="\n  ")
        print(f"session exit code {code}")
        if "think_start" not in rec.t or rec.rect is None:
            print("The session never showed the thinking dialog; nothing to record.")
            return 1

        if args.save_video:
            import shutil
            shutil.copy(video_path, args.save_video)
        v_marker = find_marker(ffmpeg, video_path)
        print(f"marker: wall-clock {marker:.3f}, video {v_marker:.3f}s")
        offset = marker - v_marker  # video time = wall time - offset
        vt = lambda wall: max(0.0, wall - offset)
        t0 = vt(rec.t["think_start"])
        fade = vt(rec.t.get("fade_start", rec.t["think_start"]))
        end = vt(rec.end)
        spans = [(t0, min(t0 + args.keep, fade)), (fade, end)] if fade - t0 > args.keep else [(t0, end)]
        print(f"offset {offset:.3f}s; think {t0:.2f}s, fade {fade:.2f}s, end {end:.2f}s; spans {spans}")

        x0, y0, x1, y1 = rec.rect
        m = 24  # margin
        # keep it centred on the viewport (cards are centred there) and even-sized
        half = max(VIEWPORT["width"] / 2 - x0 + m, x1 + m - VIEWPORT["width"] / 2)
        x0, x1 = max(0, VIEWPORT["width"] / 2 - half), min(VIEWPORT["width"], VIEWPORT["width"] / 2 + half)
        y0, y1 = max(0, y0 - 6), min(VIEWPORT["height"], y1 + 12)  # little above the title (below the site logo), grass ends ~15px under the buttons
        crop = (int(x0) // 2 * 2, int(y0) // 2 * 2, int(x1 - x0) // 2 * 2, int(y1 - y0) // 2 * 2)
        print(f"crop x,y,w,h = {crop}")

        width, fps = args.width, args.fps
        while True:
            build_gif(ffmpeg, video_path, args.out, spans, crop, width, fps)
            mb = args.out.stat().st_size / 1e6
            print(f"{args.out}: {mb:.2f} MB at width {width}, {fps} fps")
            if mb <= args.max_mb or width <= 320:
                break
            width, fps = int(width * 0.9) // 2 * 2, max(6, fps - 1)
        print(f"GIF duration about {sum(b - a for a, b in spans):.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())

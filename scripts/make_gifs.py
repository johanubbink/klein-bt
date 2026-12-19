"""Regenerate the README's GIF. Opt-in and dev-only, not part of the test
suite; see docs/testing.md, "README GIF".

    .venv/bin/python scripts/make_gifs.py            # assets/klein-demo.gif
    .venv/bin/python scripts/make_gifs.py --keep     # and keep the screenshots

It films one barista mock (``klein-bt-mock``'s default tree) running live,
recorded for ``--warm`` seconds first so the bar's strips have history: the
Tree view for ``--seconds``, then a click on the rail's Timeline button, then
the Timeline view for ``--seconds``. The Tree view uses the horizontal layout,
which fits the barista's wide, shallow tree far larger than the vertical one.

Needs Playwright (``pip install -e '.[dev]'``) and ``ffmpeg``. Chrome draws
klein inside a plain, made-up browser outline (a wrapper page with a tab and
an address bar, coloured from klein's own Dim tokens, klein in an iframe) and
takes screenshots as fast as it can. Headless screenshots have no cursor, so
the wrapper draws one; the real mouse only goes where the click lands, then
off klein, so nothing stays hovered. Each screenshot keeps the time it was
taken, so ffmpeg lays them out at their real pace, resamples to a steady frame
rate and quantises with one palette for the whole GIF (palettegen, then
paletteuse, no dithering: no flicker). The mission is longer than the GIF, so
it fades in from and out to the page's background to loop.
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tests.harness.probes.browser import BrowserProbe  # noqa: E402
from tests.harness.probes.gateway import GatewayProbe  # noqa: E402
from tests.harness.targets import MockTarget                 # noqa: E402

OUT = REPO_ROOT / "assets" / "klein-demo.gif"
STYLES = REPO_ROOT / "klein" / "static" / "css" / "styles.css"

VIEWPORT = (1280, 800)       # the made-up browser window, outline included
GIF_WIDTH = 1024             # ffmpeg scales the screenshots down to this
FPS = 10
FADE = 0.4                   # s, at each end
MOCK_PORT = 1777             # the README's mock port

# klein's settings, before it loads: the horizontal layout (settings.js). Only
# in klein's frame, not the wrapper's file:// page.
SETTINGS = """if (location.protocol.startsWith("http")) {
  try { localStorage.setItem("klein.layout", "horizontal"); } catch (e) {}
}"""

# The outline: a tab strip and a toolbar above an iframe, in klein's tokens,
# and a drawn pointer over it all.
WRAPPER = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
%(root)s
html, body { margin: 0; height: 100%%; overflow: hidden; background: var(--bg-color);
  font: 13px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  color: var(--text-main); }
body { display: flex; flex-direction: column; }
.tabs { height: 36px; display: flex; align-items: flex-end; gap: 14px; padding: 0 10px;
  background: var(--rule); }
.dots { display: flex; gap: 7px; align-self: center; margin-right: 6px; }
.dots span { width: 11px; height: 11px; border-radius: 50%%; background: var(--border-color); }
.tab { height: 30px; width: 230px; display: flex; align-items: center; gap: 8px;
  padding: 0 12px; box-sizing: border-box; border-radius: 8px 8px 0 0;
  background: var(--panel-bg); color: var(--text-main); }
.tab .icon { width: 10px; height: 10px; border-radius: 3px; background: var(--accent); }
.tab .close { margin-left: auto; color: var(--text-muted); }
.bar { height: 40px; display: flex; align-items: center; gap: 4px; padding: 0 10px;
  background: var(--panel-bg); border-bottom: 1px solid var(--border-color); }
.btn { width: 28px; text-align: center; color: var(--text-muted); font-size: 16px; }
.btn.off { opacity: .45; }
.url { flex: 1; height: 26px; margin-left: 8px; border-radius: 13px; display: flex;
  align-items: center; padding: 0 14px; background: var(--bg-color);
  border: 1px solid var(--border-color); color: var(--text-main); }
.url .scheme { color: var(--text-muted); }
iframe { flex: 1; border: 0; width: 100%%; display: block; }
#pointer { position: fixed; left: 0; top: 0; width: 20px; height: 29px; opacity: 0;
  pointer-events: none; z-index: 9; transition: opacity .25s;
  filter: drop-shadow(0 1px 2px var(--bg-color)); }
</style></head><body>
<div class="tabs"><div class="dots"><span></span><span></span><span></span></div>
  <div class="tab"><span class="icon"></span>klein<span class="close">×</span></div></div>
<div class="bar"><span class="btn">←</span><span class="btn off">→</span>
  <span class="btn">↻</span>
  <div class="url"><span class="scheme">http://</span>localhost:8080</div></div>
<iframe id="app" src="%(url)s"></iframe>
<svg id="pointer" viewBox="0 0 18 26"><path d="M1 1 L1 20 L6 15.5 L9.5 23.5 L12.5 22
  L9 14.5 L15.5 14.5 Z" fill="var(--text-main)" stroke="var(--bg-color)"
  stroke-width="1.4" stroke-linejoin="round"/></svg>
</body></html>
"""


def dim_tokens():
    """The Dim theme's ``:root { color-scheme: dark; … }`` block, verbatim."""
    return re.search(r":root\s*\{\s*color-scheme:\s*dark;.*?\n\}", STYLES.read_text(), re.S).group(0)


def ease(f):
    """Ease in and out, 0..1 -> 0..1."""
    return f * f * (3 - 2 * f)


class Film:
    """The browser on the wrapper page, its drawn pointer, and the screenshots
    taken so far."""

    def __init__(self, url, workdir):
        self.dir = workdir
        self.shots = []                         # (time, path)
        self.pointer = (0, 0)
        self.probe = BrowserProbe(url, viewport=VIEWPORT)

    def open(self):
        """Chrome on the wrapper page, once klein in it has drawn its tree."""
        wrapper = self.dir / "wrapper.html"
        wrapper.write_text(WRAPPER % {"root": dim_tokens(), "url": self.probe.base_url})
        self.page = self.probe.start().page
        self.page.add_init_script(SETTINGS)
        self.page.goto(wrapper.as_uri())
        self.app = self.page.frame_locator("#app")
        self.app.locator("#canvas g.node").first.wait_for()

    def close(self):
        self.probe.stop()                       # also after a failed start

    def shot(self):
        path = self.dir / f"f{len(self.shots):05d}.png"
        self.page.screenshot(path=str(path))
        self.shots.append((time.monotonic(), path))

    def film(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.shot()

    def centre(self, selector):
        """The centre of ``selector`` in klein, in page coordinates."""
        b = self.app.locator(selector).first.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def draw_pointer(self, x, y, opacity=None):
        style = f"p.style.transform = 'translate({x - 1:.1f}px, {y - 1:.1f}px)';"
        if opacity is not None:
            style += f"p.style.opacity = '{opacity}';"
        self.page.evaluate(f"() => {{ const p = document.getElementById('pointer'); {style} }}")
        self.pointer = (x, y)

    def glide(self, x, y, seconds):
        """The drawn pointer to (x, y) over ``seconds``, filmed; the real mouse stays put."""
        (x0, y0), start = self.pointer, time.monotonic()
        while (f := min((time.monotonic() - start) / seconds, 1.0)) < 1.0:
            self.draw_pointer(x0 + (x - x0) * ease(f), y0 + (y - y0) * ease(f))
            self.shot()
        self.draw_pointer(x, y)

    def click(self, selector):
        """The drawn pointer fades in on the canvas, glides to ``selector`` and
        clicks it, then glides on and fades out; the real mouse only visits the
        click, then leaves klein for the wrapper's tab strip."""
        x, y = self.centre(selector)
        self.draw_pointer(VIEWPORT[0] * 0.42, VIEWPORT[1] * 0.78, opacity=1)
        self.film(0.4)
        self.glide(x + 2, y + 2, 1.1)
        self.page.mouse.move(x, y)
        self.page.mouse.down()
        self.page.mouse.up()
        self.page.mouse.move(VIEWPORT[0] / 2, 10)    # the tab strip: no hover in klein
        self.film(0.5)
        self.draw_pointer(*self.pointer, opacity=0)
        self.glide(x + 140, y + 90, 0.6)

    def encode(self, out):
        """The screenshots at their real pace -> a GIF of ``FPS`` frames per second."""
        listing = self.dir / "frames.txt"
        lines = []
        ends = [t for t, _path in self.shots[1:]] + [self.shots[-1][0] + 1 / FPS]
        for (t, path), t_next in zip(self.shots, ends):
            lines += [f"file '{path.name}'", f"duration {t_next - t:.4f}"]
        lines.append(f"file '{self.shots[-1][1].name}'")
        listing.write_text("\n".join(lines) + "\n")
        length = self.shots[-1][0] - self.shots[0][0] + 1 / FPS
        bg = re.search(r"--bg-color:\s*(#[0-9a-fA-F]+)", dim_tokens()).group(1)
        vf = (f"fps={FPS},scale={GIF_WIDTH}:-1:flags=area"   # area: less shimmer, smaller GIFs
              f",fade=t=in:st=0:d={FADE}:color={bg}"
              f",fade=t=out:st={length - FADE:.3f}:d={FADE}:color={bg}")
        source = ["-f", "concat", "-safe", "0", "-i", str(listing)]
        palette_png = self.dir / "palette.png"
        ffmpeg = ["ffmpeg", "-v", "error", "-y"]
        subprocess.run(ffmpeg + source + ["-vf", vf + ",palettegen=max_colors=256:stats_mode=full",
                                          str(palette_png)], check=True)
        subprocess.run(ffmpeg + source + ["-i", str(palette_png), "-lavfi",
                                          f"{vf}[v];[v][1:v]paletteuse=dither=none:diff_mode=rectangle",
                                          "-loop", "0", str(out)], check=True)
        print(f"{out.relative_to(REPO_ROOT)}: {len(self.shots)} screenshots over {length:.1f} s,"
              f" {out.stat().st_size / 1e6:.2f} MB")


def make(gw, seconds, keep):
    workdir = Path(tempfile.mkdtemp(prefix="klein-gif-"))
    film = Film(gw.url, workdir)
    try:
        film.open()
        time.sleep(1.0)                         # the first paint and camera move
        film.film(seconds)
        film.click("#rail-timeline")
        film.film(seconds)
        film.encode(OUT)
    finally:
        film.close()
        if keep:
            print(f"screenshots kept in {workdir}")
        else:
            shutil.rmtree(workdir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seconds", type=float, default=10,
                    help="length of each view's part (default 10)")
    ap.add_argument("--warm", type=float, default=40,
                    help="seconds recorded before filming (default 40)")
    ap.add_argument("--keep", action="store_true", help="keep the screenshots (prints where)")
    args = ap.parse_args()
    if shutil.which("ffmpeg") is None:
        sys.exit("ffmpeg is not installed")
    robot = MockTarget(tree=None)               # the mock's own default: the barista
    robot.port = MOCK_PORT                      # the harness retries on a free port if taken
    robot.start()
    gw = GatewayProbe(robot.port)
    try:
        gw.start()
        print(f"recording the mock for {args.warm:.0f} s first")  # the gateway records unwatched
        time.sleep(args.warm)
        make(gw, args.seconds, args.keep)
    finally:
        gw.stop()
        robot.stop()


if __name__ == "__main__":
    main()

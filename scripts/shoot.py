"""Screenshot named states of the dashboard, in both themes. Opt-in and
dev-only, not part of the test suite; see docs/testing.md, "Screenshots".

    .venv/bin/python scripts/shoot.py --out shots              # every state
    .venv/bin/python scripts/shoot.py --out shots pill solo    # just these
    .venv/bin/python scripts/shoot.py --out shots --url http://localhost:8080/

Without ``--url`` it builds the "Try it" demo (``scripts/make_demo.py``,
the barista mock's recorded session) into a temporary directory and serves
it; with one it opens that page (a running ``klein-bt``, say). Each state is
a row of ``STATES``: a name and a few page actions, run on a fresh page
(nothing stored but the theme and the horizontal layout, which shows the
barista's wide tree larger) once its tree is drawn. Each is written as
``<name>-dim.png`` and ``<name>-crisp.png``, at 1440 x 900.
"""
import argparse
import functools
import http.server
import sys
import tempfile
import threading
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from scripts.make_demo import build  # noqa: E402

VIEWPORT = {"width": 1440, "height": 900}
THEMES = {"dim": "dark", "crisp": "light"}      # file name: settings.js's klein.theme
SETTLE_MS = 400                                 # a relayout's 250 ms, and the camera's
LAYOUT = "horizontal"           # settings.js's klein.layout: the barista's cards read larger

# The barista's nodes, by uid (klein/mock_barista.py).
BREW, MILK, SERVE = 31, 44, 54
PILL = "#canvas g.node.pill"
PILL_ROW = "#tl-rows .tl-row[data-pill] .tl-label"

# Each state: its name and its actions, in turn: ("select", uid), ("key",
# a press), ("click", a selector), ("type", text), ("hover", a selector) or
# ("menu", a card's uid or a selector): a right-click, its menu.
HIDE_TWO = [("select", MILK), ("key", "h"), ("select", SERVE), ("key", "h")]
STATES = [
    ("pill", HIDE_TWO),
    ("pill-hover", HIDE_TWO + [("hover", PILL)]),
    ("solo", [("select", BREW), ("key", "s")]),
    ("all", HIDE_TWO + [("click", "#focus-all")]),
    ("search-in-pill", [("select", MILK), ("key", "h"), ("click", "#find-input"),
                        ("type", "steamwand"), ("key", "ArrowDown")]),
    # The Timeline view: the pill rows, the tree map's pills, the Log's hidden count.
    ("timeline-pill", HIDE_TWO + [("key", "2")]),
    ("timeline-pill-hover", HIDE_TWO + [("key", "2"), ("hover", PILL_ROW)]),
    ("timeline-solo", [("select", BREW), ("key", "s"), ("key", "2")]),
    # The node menu: on a card, on a pill, on a Timeline row.
    ("node-menu", HIDE_TWO + [("menu", BREW)]),
    ("node-menu-pill", HIDE_TWO + [("menu", PILL)]),
    ("timeline-node-menu", HIDE_TWO + [("key", "2"), ("menu", f'#tl-rows .tl-row[data-uid="{BREW}"] .tl-name')]),
]

# The middle of a card, by its node's uid.
CARD_MIDDLE = """(uid) => { const r = [...document.querySelectorAll('#canvas g.node')]
  .find(g => g.__data__.data.uid === uid).getBoundingClientRect();
  return [r.x + r.width / 2, r.y + r.height / 2]; }"""


def act(page, kind, arg):
    """One action of a state, then a wait for what it moves to settle."""
    if kind == "select":
        page.evaluate("(uid) => selectNode(uid)", arg)
    elif kind == "key":
        page.keyboard.press(arg)
    elif kind == "click":
        page.click(arg)
    elif kind == "type":
        page.keyboard.type(arg)
    elif kind == "hover":
        page.hover(arg)
    elif kind == "menu" and isinstance(arg, int):
        page.mouse.click(*page.evaluate(CARD_MIDDLE, arg), button="right")
    elif kind == "menu":
        page.click(arg, button="right")
    else:
        raise SystemExit(f"shoot.py: no action {kind!r}")
    page.wait_for_timeout(SETTLE_MS)


def shoot(browser, url, out, states):
    """Every state in ``states`` in both themes, into ``out``."""
    for name, actions in states:
        for suffix, theme in THEMES.items():
            context = browser.new_context(viewport=VIEWPORT, color_scheme=theme)
            context.add_init_script(f"localStorage.setItem('klein.theme', '{theme}');"
                                    f" localStorage.setItem('klein.layout', '{LAYOUT}');")
            page = context.new_page()
            page.goto(url)
            page.wait_for_function("document.querySelectorAll('#canvas g.node').length > 0")
            page.wait_for_timeout(SETTLE_MS)
            for kind, arg in actions:
                act(page, kind, arg)
            page.screenshot(path=str(out / f"{name}-{suffix}.png"))
            context.close()
            print(f"wrote {out / f'{name}-{suffix}.png'}")


def serve(directory):
    """Serve ``directory`` over HTTP on a free local port, on a thread of
    its own; the server (``server_address`` names the port)."""
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description="Screenshot named states of the dashboard.")
    parser.add_argument("--out", required=True, type=Path, help="the directory to write")
    parser.add_argument("--url", help="a running dashboard to open (default: the demo, built here)")
    parser.add_argument("states", nargs="*", help=f"states to shoot (default: all: "
                        f"{', '.join(name for name, _ in STATES)})")
    args = parser.parse_args()
    states = [s for s in STATES if not args.states or s[0] in args.states]
    args.out.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as site:
        url, server = args.url, None
        if not url:                 # built before Playwright's event loop runs
            build(site, seconds=60, warm=60)
            server = serve(site)
            url = f"http://127.0.0.1:{server.server_address[1]}/"
        with sync_playwright() as pw:
            run(pw, url, args.out, states)
        if server:
            server.shutdown()


def run(pw, url, out, states):
    """Chrome (else Playwright's own Chromium) through ``shoot``."""
    try:
        browser = pw.chromium.launch(channel="chrome")
    except Exception:               # no Google Chrome: Playwright's own Chromium
        browser = pw.chromium.launch()
    try:
        shoot(browser, url, out, states)
    finally:
        browser.close()


if __name__ == "__main__":
    main()

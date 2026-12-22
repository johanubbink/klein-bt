"""``BrowserProbe`` drives the dashboard in a real browser (Playwright); a
test calls its methods, which own the DOM knowledge.
"""
import asyncio
import atexit
import base64
import contextlib
import json
import os
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from tests.harness.probes.page import (BOARDS, CARDS_SETTLED, FLAG, MODE, NEXT_FRAME, OVERVIEW, SCROLLBAR, SETTLED,
                                       STRIPS, UNFOLD_ALL, ZOOM_BUTTONS, _CAPTURE_WS, _CARD_BOX, _FEED, _MARK_STEPS,
                                       _READ_BAR, _READ_CARD_SEARCH, _READ_CONNECTION, _READ_INSPECTOR, _READ_NODES,
                                       _READ_PILLS, _READ_RECORDER, _ROWS_IN_VIEW, _SAME_STEPS, _SUMMARIES,
                                       _TIMELINE_ROWS, _TIMELINE_SHAPES)
from tests.harness.targets import REPO_ROOT

ARTIFACTS_DIR = REPO_ROOT / "tests" / "ui" / "artifacts"      # gitignored
SHOTS = bool(os.environ.get("KLEIN_SHOTS"))     # BrowserProbe.screenshot saves PNGs
# The system colour scheme the browser reports, which the dashboard's Auto
# theme follows: dark (Dim) unless KLEIN_COLOR_SCHEME=light (Crisp).
COLOR_SCHEME = os.environ.get("KLEIN_COLOR_SCHEME", "dark")
# The tree's layout a probe's page starts in while none is stored: the UI
# tests' geometry is written for the vertical one, so a probe stores it before
# each load where the page has no layout stored (``layout=None``: the
# dashboard's own default, horizontal).
LAYOUT = "vertical"
FRAME_MS = 16                   # a frame, on a held clock
HOLD_AHEAD = 0.1                # s: how far on from the time read the clock holds
_STORE_LAYOUT = ("(l) => { try { if (localStorage.getItem('klein.layout') === null)"
                 " localStorage.setItem('klein.layout', l); } catch (e) {} }")


def label_to_state(label):
    """A card cap's words as ``{"status", "from"}``: "Running" is RUNNING,
    "was Success" is IDLE-from-SUCCESS."""
    if label and label.startswith("was "):
        return {"status": "IDLE", "from": label[4:].upper()}
    return {"status": label.upper() if label else label, "from": None}


def card_state(node):
    """A card's state as painted (``nodes()``'s ``status`` and ``from``), or,
    when its cap's words say otherwise, a status naming the disagreement, so
    no oracle can pass it."""
    painted = {"status": node["status"], "from": node["from"]}
    if label_to_state(node["label"]) != painted:
        return {"status": f"cap says {node['label']!r}, painted {painted}", "from": None}
    return painted


# This process's Playwright and browser, shared by every probe it starts: a
# thread can run only one Playwright, and a launch costs a second or two.
_shared = {"playwright": None, "browser": None}


def _hold_loop(held):
    """Mark Playwright's event loop as this thread's running one, or not.
    Playwright's sync API marks it for as long as it lives, and beside it
    ``asyncio.run`` refuses to start, so a later class in the same process
    (a unit test, the demo's build) would fail: it is marked only while a
    probe has a page open."""
    pw = _shared["playwright"]
    asyncio._set_running_loop(pw._loop if held and pw is not None else None)


def _stop_shared():
    """Close this process's browser and Playwright, if started (at exit, or
    before a relaunch)."""
    _hold_loop(True)
    for name, end in (("browser", "close"), ("playwright", "stop")):
        if _shared[name] is not None:
            with contextlib.suppress(Exception):    # already gone with a crash
                getattr(_shared[name], end)()
            _shared[name] = None
    _hold_loop(False)


atexit.register(_stop_shared)


def _shared_browser():
    """This process's browser: launched on first use, and again once it has
    closed or crashed, so one dead browser fails one class, not the rest."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise unittest.SkipTest("Playwright not installed (pip install -e '.[dev]')") from None
    if _shared["browser"] is not None and _shared["browser"].is_connected():
        _hold_loop(True)
        return _shared["browser"]
    _stop_shared()
    _shared["playwright"] = sync_playwright().start()
    errors = []
    for kwargs in ({"channel": "chrome"}, {}):
        try:
            _shared["browser"] = _shared["playwright"].chromium.launch(headless=True, **kwargs)
            return _shared["browser"]
        except Exception as exc:
            errors.append(f"{kwargs or 'bundled chromium'}: {str(exc).splitlines()[0]}")
    _stop_shared()
    raise unittest.SkipTest("no browser Playwright can launch: " + "; ".join(errors))


class CpuProfile:
    """``BrowserProbe.cpu_profile``'s result: ``profile`` (CDP's format) and
    ``summary()``, self time per function, the heaviest first."""

    profile = None

    def summary(self, top=20):
        nodes = {n["id"]: n["callFrame"] for n in self.profile["nodes"]}
        self_us = {}
        for sample, dt in zip(self.profile.get("samples", []), self.profile.get("timeDeltas", [])):
            frame = nodes[sample]
            where = frame["url"].rsplit("/", 1)[-1]
            key = (frame["functionName"] or "(anonymous)") + (
                f"  {where}:{frame['lineNumber'] + 1}" if where else "")
            self_us[key] = self_us.get(key, 0) + dt
        total = sum(self_us.values()) or 1
        rows = sorted(self_us.items(), key=lambda kv: -kv[1])[:top]
        return "\n".join([f"total sampled {total / 1000:.1f} ms"] + [
            f"{us / 1000:9.1f} ms {100 * us / total:5.1f}%  {key}" for key, us in rows])


class BrowserProbe:
    """The dashboard in a real headless browser, via Playwright's sync API.

    Uses the installed Google Chrome (``channel="chrome"``) and falls back to
    Playwright's own Chromium; raises ``unittest.SkipTest`` when Playwright or
    any browser is unavailable, so UI checks skip rather than fail. The
    browser is the process's, launched once and shared by its probes; each
    probe's page has a context of its own (storage, cookies, viewport and
    colour scheme), closed by ``stop()``.
    """

    def __init__(self, base_url, viewport=(1400, 900), layout=LAYOUT, clock=False):
        self.base_url = base_url
        self.viewport = {"width": viewport[0], "height": viewport[1]}
        self.layout = layout
        self.clock = clock                  # the page's time is Playwright's fake clock
        self.held = False
        self.browser = self.page = None
        self.console = []                   # console messages + page errors

    def start(self):
        self.browser = _shared_browser()
        self._new_page(COLOR_SCHEME)
        return self

    def _new_page(self, color_scheme, init_script=None):
        """A page of the browser for this probe, the WebSocket tapped, its
        console and errors kept, its ``layout`` stored before each load
        where none is (``LAYOUT``); ``init_script`` runs before the page's own."""
        self.page = self.browser.new_page(viewport=self.viewport, color_scheme=color_scheme)
        if self.clock:
            self.page.clock.install()       # it runs on until held
        self.page.add_init_script(_CAPTURE_WS)
        if self.layout:
            self.page.add_init_script(f"({_STORE_LAYOUT})({json.dumps(self.layout)})")
        if init_script:
            self.page.add_init_script(init_script)
        self.page.on("console", lambda m: self.console.append(f"{m.type}: {m.text}"))
        self.page.on("pageerror", lambda e: self.console.append(f"pageerror: {e}"))

    def new_page(self, init_script=None, color_scheme=COLOR_SCHEME, layout=LAYOUT):
        """Another page of this browser, as a probe of its own (same base
        URL and viewport, a context of its own), with ``init_script`` run
        before the page's own (storage that throws, say); ``layout=None``
        stores no layout, so the page starts in the dashboard's default.
        End it with ``close()``."""
        other = BrowserProbe(self.base_url, (self.viewport["width"], self.viewport["height"]), layout,
                             self.clock)
        other.browser = self.browser
        other._new_page(color_scheme, init_script)
        return other

    def close(self):
        """Close this probe's page and its context; the browser stays."""
        if self.page is not None:
            with contextlib.suppress(Exception):    # the browser is gone already
                self.page.close()
            self.page = None
        browser = _shared["browser"]
        if browser is None or not any(context.pages for context in browser.contexts):
            _hold_loop(False)

    stop = close        # every probe's and target's start()/stop() pair

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # -- navigation ------------------------------------------------------ #
    def open(self, path="/", wait_nodes=1, timeout=10.0, fresh=False, unfold=False):
        """Load the dashboard and wait for ``wait_nodes`` settled cards (0:
        don't wait). ``fresh`` clears its localStorage first (panel sizes,
        the view, the settings), so it opens as on a first visit (in the
        probe's ``LAYOUT``). A tree opens with
        its SubTree cards folded; ``unfold`` keeps opening every fold while
        it waits (``wait_for_nodes``), so ``wait_nodes`` can count every node."""
        url = self.base_url + path
        if fresh:
            self._clear_storage(url)
        self.page.goto(url)
        if wait_nodes:
            self.wait_for_nodes(wait_nodes, timeout, unfold=unfold)
        return self

    def _clear_storage(self, url):
        """Empty ``url``'s localStorage before it loads, at no load where
        none is needed: a page that has loaded nothing is in a new context,
        with no storage; one on ``url``'s origin clears it there; any other
        loads ``url`` once to clear it."""
        if self.page.url == "about:blank":
            return
        if urlsplit(self.page.url)[:2] != urlsplit(url)[:2]:
            self.page.goto(url)
        self.page.evaluate("() => localStorage.clear()")

    def unfold_all(self):
        """Open every fold on the canvas (``unfoldAll``), and
        wait for the cards to settle."""
        self.wait_for_nodes(1, unfold=True)

    def next_frame(self):
        """Wait until the page has painted its next frame (the clock held: run
        it on by two frames)."""
        if self.held:
            self.advance(2 * FRAME_MS)
        else:
            self.page.evaluate(NEXT_FRAME)

    def hold(self):
        """Stop the page's clock (``clock=True``) up to 0.1 s on from now: no
        timer, frame or playback moves on but by ``advance``, until
        ``resume``. (On from the time read, which runs on until the pause
        arrives: Playwright refuses a time in the past, so a slow machine that
        lets it pass reads the time again.)"""
        from playwright.sync_api import Error as PlaywrightError
        self.held = True
        for _ in range(4):
            try:
                self.page.clock.pause_at(self.page.evaluate("Date.now()") / 1000 + HOLD_AHEAD)
                return
            except PlaywrightError as e:
                if "to the past" not in str(e):
                    raise
        raise AssertionError("the page's clock ran past every hold")

    def advance(self, ms):
        """Run the held clock on by ``ms``, firing every timer and frame due."""
        self.page.clock.run_for(ms)

    def resume(self):
        """Let the page's clock run again."""
        self.page.clock.resume()
        self.held = False

    def run_until(self, js, ms=30_000, step=100):
        """Run the page's clock (``clock=True``) on ``step`` ms at a time, as
        fast as the page keeps up, until ``js`` holds (within ``ms`` of page
        time); then let it run again, unless it was held."""
        held = self.held
        if not held:
            self.hold()
        try:
            for _ in range(ms // step):
                if self.page.evaluate(js):
                    return
                self.advance(step)
            raise AssertionError(f"not within {ms} ms: {js}")
        finally:
            if not held:
                self.resume()

    def _wait(self, js, timeout):
        """Until ``js`` holds: on the page's clock run on fast (``clock=True``:
        transitions end without the wait), else polled."""
        if self.clock:
            self.run_until(js, int(timeout * 1000), 50)
        else:
            self.page.wait_for_function(js, timeout=timeout * 1000)

    def go_live(self):
        """Back to live (what "Go live" and Esc do), unless already live."""
        self.page.evaluate("() => { if (clock.mode !== 'live') KleinBar.goLive(); }")
        self.page.wait_for_function("!document.body.classList.contains('viewing-past')")

    def pause(self):
        """Pause the cursor where it is (what Space does live), unless already
        paused, then wait for the paint: the Timeline's window holds still,
        so what a test reads from it stays where it was read."""
        self.page.evaluate("() => { if (clock.mode === 'live') KleinBar.actions.playPause(); }")
        self.page.wait_for_function("document.body.classList.contains('viewing-past')")
        self.next_frame()

    def feed(self, frames):
        """Hand recording frames (``bytes`` binary, ``str`` JSON, as
        ``klein.streaming`` makes them) straight to the page's store, then
        wait for the render they ask for."""
        self.page.evaluate(_FEED, [{"b64": base64.b64encode(f).decode()} if isinstance(f, bytes)
                                   else {"text": f} for f in frames])
        self.next_frame()

    def page_errors(self):
        """The uncaught page errors since the last call (and clears them)."""
        errors = [m for m in self.console if m.startswith("pageerror")]
        self.console.clear()
        return errors

    def wait_for_nodes(self, count=1, timeout=10.0, unfold=False):
        """Wait until at least ``count`` node cards exist and have settled: no
        card or link has a d3 transition left (d3 deletes ``__transition``
        from an element when its last one ends; the enter ones run 250 ms).
        ``unfold``: and no fold left, opening each one it finds on the way
        (a tree drawn while it waits, a swap say, opens folded)."""
        self._wait((f"({UNFOLD_ALL})() === 0 && " if unfold else "")
                   + f"document.querySelectorAll('#canvas g.node').length >= {int(count)}"
                   f" && {CARDS_SETTLED}", timeout)

    def wait_connected(self, timeout=10.0):
        """Wait until the bar says Live: klein and the robot reachable."""
        self.page.wait_for_function(f"{MODE} === 'live'", timeout=timeout * 1000)

    def wait_for_status_frames(self, count=1, timeout=10.0):
        self.page.wait_for_function(
            f"(window.__kleinProbe.types.status || 0) >= {int(count)}", timeout=timeout * 1000)

    # -- reading --------------------------------------------------------- #
    def nodes(self):
        return self.page.evaluate(_READ_NODES)

    def pills(self):
        """The canvas's pills (``_READ_PILLS``), in tree order: per pill of
        the shown tree its key (``id``), the ``uids`` it hides and its
        ``count``, and ``drawn``, the pill on the canvas with that key
        (``None`` if none): the count it says, its tooltip, whether a
        search's matches are underlined in it, whether it is previewed, and
        its box. Also ``extra``: keys drawn that the shown tree hasn't."""
        read = self.page.evaluate(_READ_PILLS)
        pills = [{**p, "drawn": read["drawn"].pop(p["id"], None)} for p in read["model"]]
        return {"pills": pills, "extra": sorted(read["drawn"])}

    def click_pill(self, uids, button="left"):
        """Click the middle of the pill hiding exactly ``uids`` with the mouse
        (``button`` ``"right"``: its menu)."""
        box = next(p["drawn"]["box"] for p in self.pills()["pills"] if p["uids"] == list(uids))
        self.page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button=button)

    def menu(self):
        """The menu open (``menu.js``): its rows as ``[label, key, enabled,
        tooltip]``, a rule before a row as ``"-"``; ``None`` while closed."""
        return self.page.evaluate("""() => {
          const m = document.getElementById('menu');
          if (m.hidden) return null;
          return [...m.children].map(r => r.classList.contains('menu-sep') ? '-'
            : [r.querySelector('span').textContent, r.querySelector('kbd')?.textContent ?? '',
               !r.disabled, r.title]); }""")

    def click_menu(self, label, button="left"):
        """Click the open menu's row ``label`` (``button`` ``"right"``: its
        own menu), then wait for the next frame."""
        self.page.locator("#menu .menu-row", has_text=label).click(button=button)
        self.next_frame()

    def keeps_browser_menu(self, part):
        """Whether a right-click on ``part`` (``"ruler"``: the Timeline's
        ruler) is left to the browser: its ``contextmenu`` not cancelled."""
        return self.page.evaluate(
            "(id) => document.getElementById(id).dispatchEvent("
            "new MouseEvent('contextmenu', {bubbles: true, cancelable: true}))", {"ruler": "tl-ruler"}[part])

    def focusbar(self):
        """The views strip as shown: ``{"all", "views", "more", "save",
        "field"}``: whether All is pressed (``None`` while it is behind
        +N), the tags shown as ``[name, pressed, edited, cut]``, +N as
        ``[its text, pressed]`` or ``None``, Save as ``[enabled, tooltip]``,
        and the name field's value or ``None``; and ``"fits"``, whether
        every part lies inside the strip."""
        return self.page.evaluate("""() => {
          const strip = document.getElementById('focusbar'), part = (p) => strip.querySelector(`[data-part="${p}"]`);
          const all = part('all'), save = part('save'), more = part('more'), field = part('field');
          const box = strip.getBoundingClientRect();
          return {
            all: all ? all.getAttribute('aria-pressed') === 'true' : null,
            views: [...strip.querySelectorAll('[data-view]')].map(t => [t.dataset.view,
              t.querySelector('[data-part="view"]').getAttribute('aria-pressed') === 'true',
              t.dataset.edited === 'true', t.dataset.cut === 'true']),
            more: more ? [more.textContent, more.getAttribute('aria-pressed') === 'true'] : null,
            save: [!save.disabled, save.title], field: field ? field.value : null,
            fits: [...strip.children].every(c => { const r = c.getBoundingClientRect();
              return r.left >= box.left - 0.5 && r.right <= box.right + 0.5; }),
          }; }""")

    def click_strip(self, part, button="left"):
        """Click a part of the views strip with the mouse, then wait for the
        next frame: ``"all"``, ``"save"``, ``"more"`` (+N), ``"delete"``
        (the chosen view's ✕), or a view's tag by its name (``button``
        ``"right"``: its menu)."""
        parts = ("all", "save", "more", "delete")
        where = (f'#focusbar [data-part="{part}"]' if part in parts
                 else f'#focusbar [data-view="{part}"] [data-part="view"]')
        self.page.click(where, button=button)
        self.next_frame()

    def pulsed_cards(self):
        """The uids of the cards F's pulse is on, in the cards' order."""
        return self.page.evaluate(
            "() => [...document.querySelectorAll('#canvas g.node')]"
            ".filter(g => g.querySelector('.node-rect.focused')).map(g => g.__data__.data.uid)")

    def state(self, nodes=None):
        """``{uid: {"status", "from"}}`` as the cards show it (``card_state``)."""
        return {n["uid"]: card_state(n)
                for n in (nodes if nodes is not None else self.nodes()) if n["uid"] is not None}

    def snapshot(self, before_js=None, painted=False):
        """The cards, the last status frame the page received, and the bar's
        mode (``connection``: ``{"mode", "detail"}``) — read
        in one evaluate, so they are mutually consistent. ``before_js`` (a
        statement) runs first in the same task, e.g. to tamper with the DOM.

        Also ``displayed``/``displaySource`` (what ``window.kleinDebug`` says the
        page last painted, ``None`` without it) and ``statusCount`` (status
        frames received so far; see ``status_frames``).

        The page paints on the next animation frame, so ``displayed`` can be
        several frames older than ``statusCount`` (a 10 ms poll, a loaded
        machine). ``painted=True`` reads at a moment the page has painted
        every frame it received (no render queued), so the two agree."""
        script = ("() => {" + (before_js or "") + "; const d = window.kleinDebug;"
                  " const dbg = typeof d === 'function' ? d() : null;"
                  " return { nodes: (" + _READ_NODES + ")(),"
                  " lastStatus: window.__kleinProbe.lastStatus,"
                  " statusCount: window.__kleinProbe.types.status || 0,"
                  " displayed: dbg && dbg.displayed, displaySource: dbg && dbg.displaySource,"
                  " frames: window.__kleinProbe.types,"
                  " connection: (" + _READ_CONNECTION + ")() }; }")
        if painted:
            snap = self.page.wait_for_function(
                f"() => !renderQueued && ({script})()", polling="raf", timeout=10000).json_value()
        else:
            snap = self.page.evaluate(script)
        snap["state"] = self.state(snap["nodes"])
        last = snap.get("lastStatus") or {}
        snap["lastStatus"] = {int(k): v for k, v in last.items()}
        if snap["displayed"] is not None:
            snap["displayed"] = {int(k): v for k, v in snap["displayed"].items()}
        return snap

    def status_frames(self, first, last):
        """Status frames number ``first..last`` (1-based, as ``statusCount``
        counts them), waiting for ``last`` to arrive; the page keeps the latest 50."""
        self.page.wait_for_function(
            f"(window.__kleinProbe.types.status || 0) >= {int(last)}", timeout=10000)
        frames, count = self.page.evaluate(
            "() => [window.__kleinProbe.statuses, window.__kleinProbe.types.status]")
        frames = frames[len(frames) - (count - first + 1):][:last - first + 1]
        return [{int(k): v for k, v in f.items()} for f in frames]

    def value_summaries(self, boards):
        """``{board: {key: summary}}``: how the blackboard panel prints each
        value of ``boards``, by the dashboard's own renderer."""
        return self.page.evaluate(_SUMMARIES, boards)

    def selection(self):
        """The dashboard's one selection: ``None``, ``{"kind": "node", "uid"}``
        or ``{"kind": "key", "board", "key"}``."""
        return self.page.evaluate("() => selection")

    def select(self, uid):
        """Select the node ``uid`` as the inspector's path does (it is
        revealed: unfolded, brought into view)."""
        self.page.evaluate("(u) => selectNode(u)", uid)

    def clear_selection(self):
        self.page.evaluate("() => clearSelection()")

    def inspector(self):
        """The inspector as shown (``_READ_INSPECTOR``), or ``None`` while closed."""
        return self.page.evaluate(_READ_INSPECTOR)

    def blackboard(self):
        """The Blackboard panel as shown (``BOARDS``)."""
        return self.page.evaluate(BOARDS)

    def board_row(self, board, key):
        """A locator for the Blackboard panel's row of ``key`` on ``board``."""
        return self.page.locator(f'#bb-groups [data-board="{board}"] [data-key="{key}"]')

    def click_log_row(self, seq, seg=None, button="left"):
        """Click the Log's row of record ``seq`` (of segment ``seg``, or
        any), in view, with the mouse (``button`` ``"right"``: its menu)."""
        where = "" if seg is None else f'[data-seg="{seg}"]'
        self.page.click(f'#log-rows [data-seq="{seq}"]{where}:not([hidden])', button=button)

    def click_log_row_of(self, uid, button="left"):
        """Click a Log row of node ``uid``, its newest listed scrolled to the
        middle first, with the mouse (``button`` ``"right"``: its menu)."""
        self.page.evaluate("""(uid) => {
          const d = KleinLog.debugRows(), body = document.getElementById('log-body');
          const uids = d.uids.slice(d.window.first, d.window.first + d.window.count);
          const row = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--row'));
          body.scrollTop = uids.lastIndexOf(uid) * row - body.clientHeight / 2; }""", uid)
        self.next_frame()
        self.page.click(f'#log-rows .log-row[data-uid="{uid}"]:not([hidden])', button=button)

    def click_log_row_in_view(self, nth):
        """Click the ``nth`` Log row shown whole (or the last), found and
        clicked in one task: the rows in view are reused as records arrive,
        so a row found first may be another record when clicked. Returns its
        ``(seg, seq, uid)``."""
        return tuple(self.page.evaluate("""(nth) => {
          const body = document.getElementById('log-body').getBoundingClientRect();
          const head = document.querySelector('.log-head').getBoundingClientRect().bottom;
          const rows = [...document.querySelectorAll('#log-rows [data-seq]:not([hidden])')]
            .filter(r => { const b = r.getBoundingClientRect(); return b.top >= head && b.bottom <= body.bottom; })
            .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
          const pick = rows[Math.min(nth, rows.length - 1)];
          pick.click();
          return [Number(pick.dataset.seg), Number(pick.dataset.seq), Number(pick.dataset.uid)];
        }""", nth))

    def board_row_in_view(self, board, key):
        """Whether the Blackboard panel shows the row of ``key`` on
        ``board`` whole, inside its scrolled list."""
        return self.page.evaluate("""([board, key]) => {
          const row = document.querySelector(`#bb-groups [data-board="${board}"] [data-key="${key}"]`);
          const list = document.getElementById("bb-panel").getBoundingClientRect();
          const b = row && row.getBoundingClientRect();
          return !!row && row.offsetParent !== null && b.top >= list.top - 0.5 && b.bottom <= list.bottom + 0.5;
        }""", [board, key])

    def toggle_board(self, board):
        """Click ``board``'s group header in the Blackboard panel (it folds)."""
        self.page.click(f'#bb-groups [data-board="{board}"] [aria-expanded]')
        self.next_frame()

    def click_key(self, board, key):
        """Click the row of ``key`` on ``board`` with the mouse, its board
        open, and wait for the frame that paints the selection."""
        self.board_row(board, key).click()
        self.next_frame()

    def timeline_rows(self):
        """The Timeline's rows as listed, in order (``_TIMELINE_ROWS``)."""
        return self.page.evaluate(_TIMELINE_ROWS)

    def short_timeline(self, px):
        """The top made tall, so the Timeline is ``px`` high, then the next
        frame; returns a function that puts the top's height back."""
        old = self.page.evaluate(
            "(px) => { const s = document.documentElement.style, old = s.getPropertyValue('--split-top');"
            " s.setProperty('--split-top', (document.getElementById('timeline-view').clientHeight"
            " - px) + 'px'); return old; }", px)
        self.next_frame()
        return lambda: self.page.evaluate(
            "(h) => document.documentElement.style.setProperty('--split-top', h)", old)

    def timeline_row_box(self, uid):
        """``uid``'s Timeline row (or the row with id ``uid``, a string) on
        screen (top, bottom), the axis's bottom (below) and height (head),
        the panel's bottom (end) and how far it is scrolled."""
        return self.page.evaluate("""(uid) => {
          const p = document.getElementById('tl-panel');
          const at = typeof uid === 'string' ? `[data-id="${uid}"]` : `[data-uid="${uid}"]`;
          const r = document.querySelector(`#tl-rows ${at}`).getBoundingClientRect();
          const head = p.querySelector('.tl-head').getBoundingClientRect();
          return { top: r.top, bottom: r.bottom, below: head.bottom, head: head.bottom - p.getBoundingClientRect().top,
                   end: p.getBoundingClientRect().top + p.clientHeight, scrolled: p.scrollTop };
        }""", uid)

    def scroll_timeline(self, by):
        """Scroll the Timeline's rows ``by`` px (``None``: to the end), then
        the next frame."""
        self.page.evaluate("(by) => { const p = document.getElementById('tl-panel');"
                           " p.scrollTop = by === null ? p.scrollHeight : p.scrollTop + by; }", by)
        self.next_frame()

    def timeline_on_top(self, uid):
        """The uid of the row drawn just under the Timeline's axis, at the
        label of ``uid``'s row (a sticky section header covers others)."""
        return self.page.evaluate("""(uid) => {
          const top = document.querySelector('#tl-panel .tl-head').getBoundingClientRect().bottom;
          const left = document.querySelector(`#tl-rows [data-uid="${uid}"]`).getBoundingClientRect().left;
          const row = document.elementFromPoint(left + 120, top + 8)?.closest('[data-id]');
          return row && row.dataset.uid !== undefined ? Number(row.dataset.uid) : null;
        }""", uid)

    def timeline_shapes(self):
        """Every Timeline row's shapes on screen (``_TIMELINE_SHAPES``)."""
        return self.page.evaluate(_TIMELINE_SHAPES)

    def timeline_row(self, row):
        """A locator for the Timeline's row of a node (``row`` its uid), a
        key (``(board, key)``) or a pill (its id, ``"pill:…"``)."""
        if isinstance(row, str):
            return self.page.locator(f'#tl-rows .tl-row[data-id="{row}"]')
        if isinstance(row, tuple):
            return self.page.locator(f'#tl-rows .tl-row[data-board="{row[0]}"][data-key="{row[1]}"]')
        return self.page.locator(f'#tl-rows .tl-row[data-uid="{row}"]')

    def click_row(self, row, part="label", double=False, button="left"):
        """Click a Timeline row (``timeline_row``) with the mouse: its label
        (``"label"``: the name or key), its chevron (``"chevron"``), its
        folded +N (``"fold"``) or a pill row's ⋯ N (``"pill"``); with
        ``button`` ``"right"``, its menu; then wait for the next frame."""
        target = self.timeline_row(row).locator(
            {"label": ".tl-name, .tl-key", "chevron": "[data-part=chevron]", "fold": "[data-part=fold]",
             "pill": "[data-part=pill]"}[part])
        (target.dblclick if double else target.click)(button=button)
        self.next_frame()

    def rows_in_view(self):
        """What the Timeline view shows of its rows (``_ROWS_IN_VIEW``):
        ``{"log": [the Log's rows in view, top to bottom], "timeline": how
        many Timeline rows show whole}``."""
        return self.page.evaluate(_ROWS_IN_VIEW)

    def hover_log_row(self, seg, seq):
        """Put the mouse on the Log's row of record ``(seg, seq)`` (in
        view), then wait for the next frame."""
        self.page.hover(f'#log-rows .log-row[data-seg="{seg}"][data-seq="{seq}"]')
        self.next_frame()

    def treemap(self):
        """The tree map as drawn (``KleinTreemap.debug``): every dot shown
        with its uid, place, status, "was" status, selected, link, hover and
        dim flags, the name shown beside it and its fold's +N (``fold``,
        ``None`` unfolded) and ring (``worst``); every ⋯ N pill (``pills``:
        its id, the uids it hides, the count it says, its middle, ring,
        tooltip, link, hover and dim); the lit edges; its box; and
        the box of the pane it fills (``pane``, the inspector docked at its
        right edge). ``None`` without one."""
        return self.page.evaluate("() => { const d = KleinTreemap.debug(); return d && { ...d,"
                                  " pane: document.getElementById('tl-map-pane').getBoundingClientRect().toJSON() }; }")

    def click_map(self, uid, part="dot", button="left", count=1):
        """Click ``uid``'s dot on the tree map, or its fold's pill (``part``
        ``"fold"``), or the ⋯ N pill with this id (``uid`` ``"pill:…"``),
        with ``button`` (``"right"``: its menu) ``count`` times in a row (2:
        a double-click), then wait for the next frame."""
        if isinstance(uid, str):
            pill = next(p for p in self.treemap()["pills"] if p["id"] == uid)
            self.page.mouse.click(pill["x"], pill["y"], button=button, click_count=count)
        elif part == "fold":
            self.page.click(f'#tl-map .tm-node[data-uid="{uid}"] [data-part="fold"]', button=button,
                            click_count=count)
        else:
            dot = next(n for n in self.treemap()["nodes"] if n["uid"] == uid)
            self.page.mouse.click(dot["x"], dot["y"], button=button, click_count=count)
        self.next_frame()

    def hover_map(self, uid):
        """Put the mouse on ``uid``'s dot on the tree map (or on the ⋯ N pill
        with this id, ``"pill:…"``), then wait for the next frame."""
        if isinstance(uid, str):
            pill = next(p for p in self.treemap()["pills"] if p["id"] == uid)
            self.page.mouse.move(pill["x"], pill["y"])
        else:
            self.page.hover(f'#tl-map .tm-node[data-uid="{uid}"] .tm-hit')
        self.next_frame()

    def on_canvas_background(self, at):
        """Whether the point ``at`` (``(x, y)``) is on the canvas's bare
        background: no card, edge or panel over it."""
        return self.page.evaluate(
            "([x, y]) => document.elementFromPoint(x, y) === document.getElementById('canvas')",
            list(at))

    def card_box(self, uid):
        """The screen box (``getBoundingClientRect``) of ``uid``'s card."""
        return self.page.evaluate(_CARD_BOX, uid)

    def camera(self):
        """The canvas's zoom transform, ``{"x", "y", "k"}``."""
        return self.page.evaluate(
            "() => { const t = d3.zoomTransform(svg.node()); return {x: t.x, y: t.y, k: t.k}; }")

    def klein_debug(self):
        """``window.kleinDebug()`` (the dashboard's read-only debug accessor), or
        ``None`` on a page that does not define it."""
        return self.page.evaluate(
            "() => { const d = window.kleinDebug;"
            " return d === undefined ? null : typeof d === 'function' ? d() : d; }")

    # -- acting ---------------------------------------------------------- #
    def card(self, uid):
        """A locator for the node card bound to ``uid``."""
        index = next((i for i, n in enumerate(self.nodes()) if n["uid"] == uid), None)
        if index is None:
            raise LookupError(f"no card for uid {uid}")
        return self.page.locator("#canvas g.node").nth(index)

    def click(self, selector=None, uid=None, **kwargs):
        target = self.card(uid) if uid is not None else self.page.locator(selector)
        target.click(**kwargs)

    def click_card(self, uid, double=False, button="left"):
        """Click (or double-click) the middle of ``uid``'s card with the mouse
        (``button`` ``"right"``: its menu)."""
        box = self.card_box(uid)
        at = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        (self.page.mouse.dblclick if double else self.page.mouse.click)(*at, button=button)

    def click_inspector_path(self, uid):
        """Click the ancestor ``uid`` in the inspector's path."""
        self.page.click(f'#insp-path button[data-uid="{int(uid)}"]')

    def click_inspector_link(self, uid):
        """Click the writer or reader ``uid`` in a key's inspector, and wait
        for the frame that paints the selection."""
        self.page.click(f'#inspector [data-section=links] button[data-uid="{int(uid)}"]')
        self.next_frame()

    def click_inspector_key(self, port):
        """Click the {key} of a node's port ``port`` in the inspector, and
        wait for the frame that paints the selection."""
        self.page.locator("#inspector [data-section=ports] .insp-port").filter(
            has=self.page.locator(f'[data-port="{port}"]')).locator("button[data-key]").click()
        self.next_frame()

    def click_inspector_open(self):
        """Click the inspector's other-view button (``inspector()["open"]``:
        the view it opens and its tooltip), and wait for the frame that
        paints that view."""
        self.page.click("#insp-open")
        self.next_frame()

    def click_inspector_strip(self, t):
        """Press the inspector's strip where time ``t`` (µs) is on it, by the
        window it spans (``inspector()["strip"]``), and wait for the frame
        that paints the cursor there."""
        strip = self.inspector()["strip"]
        box = strip["box"]
        x = box["x"] + (t - strip["t0"]) * box["width"] / (strip["t1"] - strip["t0"])
        self.page.mouse.click(x, box["y"] + box["height"] / 2)
        self.next_frame()

    def click_inspector_step(self, direction):
        """Click the inspector's ‹ (``direction`` < 0) or ›, and wait for the
        frame that paints the cursor where it went."""
        self.page.click("#insp-prev" if direction < 0 else "#insp-next")
        self.next_frame()

    def inspector_steps_kept(self):
        """Whether the inspector's ‹ › are still the same buttons once its
        strip has been repainted (it waits for a new strip: live, the next
        frame's)."""
        self.page.wait_for_selector("#insp-strip")
        self.page.evaluate(_MARK_STEPS)
        self.page.wait_for_function("document.getElementById('insp-strip') !== window.marked.strip")
        return self.page.evaluate(_SAME_STEPS)

    def wheel(self, at, dx=0, dy=0, modifier=None):
        """Turn the wheel by ``(dx, dy)`` with the pointer at ``at`` (``(x,
        y)``), holding ``modifier`` ("Control", "Shift") if given."""
        self.page.mouse.move(*at)
        if modifier:
            self.page.keyboard.down(modifier)
        try:
            self.page.mouse.wheel(dx, dy)
        finally:
            if modifier:
                self.page.keyboard.up(modifier)

    def drag(self, start, end, steps=2):
        """Mouse-drag from ``(x, y)`` to ``(x, y)`` in viewport pixels, the
        mouse down at the start and moved there in ``steps`` moves (by
        default through the midpoint), as a hand drags; each move costs the
        page a relayout."""
        mouse = self.page.mouse
        mouse.move(*start)
        mouse.down()
        mouse.move(*end, steps=steps)
        mouse.up()

    def key(self, key):
        self.page.keyboard.press(key)

    def key_acted(self, key, shift=False):
        """Press ``key`` (an ``event.key`` value; with Shift held, if
        ``shift``) with the focus on the page and say whether the dashboard
        acted on it: a key with nothing to do is left to the browser, not
        ``preventDefault``-ed."""
        return self.page.evaluate(
            "([key, shiftKey]) => !document.body.dispatchEvent(new KeyboardEvent('keydown',"
            " { key, shiftKey, bubbles: true, cancelable: true }))", [key, shift])

    # The panes' controls that can hold the focus, by what they are: the keys
    # work, or the control keeps them, wherever the focus is. Each is a
    # selector to focus or click as a person does, the popover it is in
    # (opened first), if any, and the view it is in (shown first), if only
    # one. The setting is the theme's chosen segment; the filter is the
    # search field in the Timeline view, the search the same field in the
    # Tree view.
    CONTROLS = {
        "transport button": ("#tr-play", None, None),
        "rail button": ("#rail-bb", None, None),
        "setting": ('#popover [data-setting="theme"] [aria-checked="true"]', "settings", None),
        "board disclosure": ("#bb-groups button[aria-expanded]", None, None),
        "filter": ("#find-input", None, "timeline"),
        "search": ("#find-input", None, "tree"),
    }

    def _reach(self, name):
        """The control ``name``'s locator, its view shown and popover open."""
        selector, popover, view = self.CONTROLS[name]
        if view:
            self.view(view)
        if popover and self.popover() != popover:
            self.toggle_popover(popover)
        return self.page.locator(selector).first

    def focus_control(self, name):
        """Give the keyboard focus to the pane control ``name`` (``CONTROLS``)."""
        self._reach(name).focus()

    def click_control(self, name):
        """Click the pane control ``name`` (``CONTROLS``) with the mouse."""
        self._reach(name).click()

    def waiting_line(self):
        """The canvas's line until a tree is drawn (what it waits for, and
        where), or ``None`` while it is hidden."""
        return self.page.evaluate(
            "() => { const w = document.getElementById('canvas-waiting');"
            " return w.hidden ? null : w.textContent; }")

    # -- the search field --------------------------------------------------- #
    def search(self, text):
        """Type ``text`` into the search field (the view shown's Search or
        Filter), replacing what it held, as a person does, and wait for the
        frame that paints it."""
        self.page.fill("#find-input", text)
        self.next_frame()

    def find(self):
        """The search field as shown (``KleinFind.debug``): the query, the
        list (open, its rows by uid or board and key, the active one), the
        count, whether a search is committed, the key chip, the placeholder,
        whether it has the focus; and its box."""
        return self.page.evaluate(
            "() => ({ ...KleinFind.debug(),"
            " box: document.getElementById('find-field').getBoundingClientRect().toJSON() })")

    def click_find_result(self, uid, button="left"):
        """Click the search list's result for node ``uid`` with the mouse
        (``button`` ``"right"``: its menu)."""
        self.page.click(f'#find-list .find-row[data-uid="{uid}"]', button=button)

    def card_search(self):
        """Per drawn card's uid, the search on it: whether it matches
        (data-match: "yes", "no" or None), its opacity, how many characters
        its name underlines, whether its +N says it hides matches, and
        whether it is the previewed match."""
        return {c["uid"]: c for c in self.page.evaluate(_READ_CARD_SEARCH)}

    # -- views and the rail ------------------------------------------------ #
    def shown_view(self):
        """The view shown, ``"tree"`` or ``"timeline"``."""
        return self.page.evaluate("() => document.body.dataset.view")

    def view(self, name):
        """Show the view ``name`` (``"tree"`` or ``"timeline"``) by its rail
        icon, as a person does, and wait for the frame that paints it."""
        if self.shown_view() != name:
            self.page.click(f'#rail [data-view="{name}"]')
        self.next_frame()

    def toggle_panel(self, panel="sidebar"):
        """Fold or unfold a panel, its view shown first: the Tree view's
        side panel (``"sidebar"``) by the rail's Blackboard icon; the
        Timeline view's top (``"top"``) by a double-click on its splitter."""
        if panel == "top":
            self.view("timeline")
            self.page.dblclick("#split-top")
            self.next_frame()
            return
        self.view("tree")
        self.page.click(self._rail_selector("blackboard"))

    def panel_size(self, panel):
        """A panel's size as shown, px: the side panel's width
        (``"sidebar"``), the Log's width beside the map (``"side"``), the
        Timeline view's top's height (``"top"``)."""
        return self.page.evaluate(
            "(p) => p === 'top' ? document.getElementById('tl-top').offsetHeight"
            " : document.getElementById(p === 'side' ? 'log-panel' : 'sidebar').offsetWidth", panel)

    def tree_layout(self):
        """The tree's layout as the canvas lays it out, ``"vertical"`` or
        ``"horizontal"``."""
        return self.page.evaluate("() => KleinSettings.treeLayout()")

    def popover(self):
        """The rail popover open, ``"keys"`` or ``"settings"``, or ``None``."""
        return self.page.evaluate(
            "() => document.getElementById('popover').dataset.popover || null")

    def toggle_popover(self, name):
        """Open or close the rail popover ``name`` by its rail button."""
        self.page.click(f'#rail [data-popover="{name}"]')

    def popover_boxes(self):
        """The open popover's box and its rail button's, ``{"popover",
        "button"}``, or ``None`` with none open."""
        return self.page.evaluate("""() => {
          const p = document.getElementById('popover');
          if (p.hidden) return null;
          const b = document.querySelector(`#rail [data-popover="${p.dataset.popover}"]`);
          return { popover: p.getBoundingClientRect().toJSON(),
                   button: b.getBoundingClientRect().toJSON() }; }""")

    # -- the bar and the strips -------------------------------------------- #
    def bar(self):
        """The bar as shown (``_READ_BAR``): ``mode``, ``live`` (the live
        box: ``{"state", "word", "title"}``), ``time``, ``timeTip`` (the time
        the cursor flag shows, ``SHOWN_TIME``), ``goLive`` (the live box is a button),
        ``span`` (the window's length), ``failures`` (the transport's
        failure buttons, ``{"prev", "next"}``, each ``{"disabled", "title",
        "red"}``: the tooltip names the failure it goes to, "Previous
        failure, 2 of 3 Shift+←"; ``NO_FAILURES`` without one),
        ``pastEdge`` (the past's frame round the view), and the boxes of the
        bar (``box``) and of its ``parts`` (transport, live, span,
        overview)."""
        return self.page.evaluate(_READ_BAR)

    def flag(self):
        """The cursor flag of the view shown (``FLAG``): ``None`` while it is
        hidden (live, offline), else ``text``, ``title`` (the wall clock),
        ``side`` ("right", or "left" flipped at the end), ``view`` ("tree":
        the zoomed-in strip's tick row; "timeline": the ruler), and the
        boxes of the flag (``box``), its row (``row``) and the ``ticks`` it
        leaves shown."""
        return self.page.evaluate(FLAG)

    def scrollbar(self, shown=False):
        """The long strip's scrollbar as drawn: ``shown`` (opacity 1: the
        pointer is over the strip), ``track`` and ``thumb`` (``None``
        without one) boxes, and the strip's debug (``ov``). With ``shown``,
        once it has faded in."""
        if shown:
            self.page.wait_for_function(f"({SCROLLBAR})().shown", timeout=3000)
        return self.page.evaluate(SCROLLBAR)

    def zoom_buttons(self):
        """The Tree canvas's − ⤢ + as drawn (``ZOOM_BUTTONS``): ``box``,
        ``out``, ``fit`` and ``in`` (``{"title", "disabled"}``), and the
        boxes it stays ``clear`` of (``inspector``, ``zoomed``, ``bar``)."""
        return self.page.evaluate(ZOOM_BUTTONS)

    def click_zoom(self, name):
        """Click the canvas's zoom button ``name`` ("out", "fit", "in")."""
        self.page.click(f'[data-part="zoom-{name}"]')

    def wait_live_title_change(self, title):
        """Until the live box's tooltip is no longer ``title`` (offline it
        counts the seconds since last seen on); the bar then."""
        self.page.wait_for_function(f"(c) => ({_READ_BAR})().live.title !== c", arg=title, timeout=3000)
        return self.bar()

    def type_span(self, text, key="Enter"):
        """Type ``text`` into the bar's window length, as a person does
        (click, type over it), then press ``key``; the bar afterwards."""
        self.page.click("#tr-span-value")
        self.page.keyboard.press("Control+a")
        self.page.keyboard.type(text)
        self.page.keyboard.press(key)
        return self.bar()

    def recorder(self):
        """The rail's recorder as shown (``_READ_RECORDER``): ``state``,
        ``mark``, ``red`` (the mark in the recorder's red), ``title`` (its
        tooltip), ``save`` (``{"shown", "disabled", "hidden", "title"}``),
        the heights of its ``rows`` and the ``boxes`` of the recorder, Save
        and the rail."""
        return self.page.evaluate(_READ_RECORDER)

    def overview(self):
        """Both overview strips as drawn, and the Timeline's debug
        (``OVERVIEW``)."""
        return self.page.evaluate(OVERVIEW)

    def strip_box(self, where):
        """The screen box of the bar's strip (``where="bar"``) or the
        zoomed-in one (``"zoomed"``), and its middle height ``y``."""
        box = self.page.locator(f'#{STRIPS[where]} [data-part="strip"]').bounding_box()
        return {**box, "y_mid": box["y"] + box["height"] / 2}

    def hover_strip(self, where, x):
        """The pointer over a strip at ``x`` (its middle height), until its
        tooltip shows (after its delay)."""
        self.page.mouse.move(x, self.strip_box(where)["y_mid"])
        self.page.wait_for_function(
            f"!document.querySelector('#{STRIPS[where]} [data-part=\"tip\"]').hidden", timeout=3000)

    def strip_tip(self, where, x=None):
        """A strip's tooltip, ``{"text", "ov"}``: its words (``None`` while
        hidden) with the strip's debug, read in one task. With ``x``, the
        pointer moves there first, in the same task (offline the strip moves
        on every second, so the words and the strip they were worded from
        are read together)."""
        return self.page.evaluate("""([id, x, y]) => {
          const el = document.getElementById(id), tip = el.querySelector('[data-part="tip"]');
          if (x !== null) el.dispatchEvent(new PointerEvent('pointermove',
                                           {clientX: x, clientY: y, bubbles: true}));
          return { text: tip.hidden ? null : tip.textContent,
                   ov: strips[id === 'overview' ? 'bar' : 'zoomed'].debug() }; }""",
            [STRIPS[where], x, self.strip_box(where)["y_mid"] if x is not None else 0])

    def strips_bare(self):
        """Whether both strips are empty: ``[[empty, marks drawn]]`` per strip
        (bar, zoomed) and each one's debug (``None`` with nothing shown)."""
        return self.page.evaluate("""() => ['overview', 'zoomed'].map(id => {
          const e = document.getElementById(id);
          return [e.hasAttribute('data-empty'), e.querySelectorAll('[data-mark]').length]; })
          .concat([strips.bar.debug(), strips.zoomed.debug()])""")

    def banners(self):
        """The banners shown, in order: ``[{"key", "text", "fades"}]``,
        ``fades`` whether it will clear itself."""
        return self.page.evaluate(
            "() => [...banners].map(([key, b]) => ({ key, text: b.text.textContent,"
            " fades: b.timers.length > 0 }))")

    def click_banner_action(self, key):
        """Click the action button (the Delete banner's Undo) of the banner ``key``."""
        self.page.click(f'#banner-stack [data-key="{key}"] [data-action]')
        self.next_frame()

    @staticmethod
    def _rail_selector(name):
        return "#rail-bb" if name == "blackboard" else f'#rail [data-view="{name}"]'

    def click_rail_icon(self, name):
        """Click a rail icon (as ``rail_icon`` names it), whatever it does:
        the shown view's icon too, which ``view`` leaves alone."""
        self.page.click(self._rail_selector(name))
        self.next_frame()

    def rail_icon(self, name):
        """A rail icon as shown, a view's (``"tree"``, ``"timeline"``) or
        the Blackboard panel's (``"blackboard"``): ``{"title", "label",
        "pressed", "disabled"}``, its tooltip, its aria-label and whether it
        is pressed and disabled."""
        return self.page.evaluate("""(sel) => {
          const b = document.querySelector(sel);
          return { title: b.title, label: b.getAttribute('aria-label'),
                   pressed: b.getAttribute('aria-pressed') === 'true', disabled: b.disabled }; }""", self._rail_selector(name))

    def setting(self, setting):
        """The value chosen for ``setting`` (``"theme"``, ``"layout"``), as
        the settings popover shows it (opened for the read if it was not).
        """
        was = self.popover()
        if was != "settings":
            self.toggle_popover("settings")
        value = self.page.get_attribute(
            f'#popover [data-setting="{setting}"] [aria-checked="true"]', "data-value")
        if was != "settings":
            self.toggle_popover("settings")
        return value

    def set_setting(self, setting, value):
        """Choose ``value`` for ``setting`` (``"theme"``, ``"layout"``) in the
        settings popover, as a person does, and close it again."""
        if self.popover() != "settings":
            self.toggle_popover("settings")
        self.page.click(f'#popover [data-setting="{setting}"] [data-value="{value}"]')
        self.toggle_popover("settings")

    def set_layout(self, value):
        """The tree's layout, ``"vertical"`` or ``"horizontal"``
        (``set_setting``), the cards settled."""
        self.set_setting("layout", value)
        self.settle()

    def focus_released(self):
        """Whether no element holds the keyboard focus (it is on the page)."""
        return self.page.evaluate("document.activeElement === document.body")

    def settle(self, timeout=5.0):
        """Wait until at least one card is drawn and no card, link or camera
        transition is left (``SETTLED``; cheaper than ``wait_settled``'s two
        reads 150 ms apart)."""
        self._wait(f"document.querySelectorAll('#canvas g.node').length >= 1 && {SETTLED}", timeout)

    def wait_settled(self, timeout=5.0):
        """Wait until the camera stops moving: the canvas group's transform is
        unchanged across two reads 150 ms apart (zoom/pan transitions run 250+ ms)."""
        read = "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')"
        deadline = time.monotonic() + timeout
        last = self.page.evaluate(read)
        while time.monotonic() < deadline:
            self.page.wait_for_timeout(150)
            now = self.page.evaluate(read)
            if now == last:
                return
            last = now
        raise TimeoutError("the canvas never stopped moving")

    @contextlib.contextmanager
    def cpu_profile(self, path=None, interval_us=100):
        """Chrome's sampling JS profiler around the ``with`` block: yields a
        ``CpuProfile`` whose ``profile`` (CDP's) is set on leaving it, and
        written to ``path`` if given (opens in DevTools or speedscope.app).
        Which function made a frame slow, where a trace only says that one
        was. Measurement only, never for an assertion."""
        cdp = self.page.context.new_cdp_session(self.page)
        cdp.send("Profiler.enable")
        cdp.send("Profiler.setSamplingInterval", {"interval": interval_us})
        cdp.send("Profiler.start")
        result = CpuProfile()
        try:
            yield result
        finally:
            result.profile = cdp.send("Profiler.stop")["profile"]
            cdp.detach()
            if path:
                Path(path).write_text(json.dumps(result.profile))

    def heap_used(self, snapshot=None):
        """The page's JS heap in use after a garbage collection, in bytes;
        with ``snapshot`` a path, a heap snapshot written there too."""
        cdp = self.page.context.new_cdp_session(self.page)
        cdp.send("HeapProfiler.enable")
        cdp.send("HeapProfiler.collectGarbage")
        if snapshot:
            chunks = []
            cdp.on("HeapProfiler.addHeapSnapshotChunk", lambda e: chunks.append(e["chunk"]))
            cdp.send("HeapProfiler.takeHeapSnapshot", {"reportProgress": False})
            Path(snapshot).write_text("".join(chunks))
        used = cdp.send("Runtime.getHeapUsage")["usedSize"]
        cdp.detach()
        return used

    def screenshot(self, group, name):
        """With ``KLEIN_SHOTS=1``, save a full-page PNG to
        ``tests/ui/artifacts/<group>/<name>.png`` once the camera has settled and
        return the path (``<name>-light.png`` under ``KLEIN_COLOR_SCHEME=light``);
        otherwise do nothing and return ``None``. The shots are for looking at
        a change (a person or an agent), never for an assertion."""
        if not SHOTS:
            return None
        self.wait_settled()
        suffix = "-light" if COLOR_SCHEME == "light" else ""
        path = ARTIFACTS_DIR / group / f"{name}{suffix}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(path), full_page=True)
        return path

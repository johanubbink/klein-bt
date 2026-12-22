"""The robot or klein going away and coming back: the spinner stops and the
last state stays, the page asks over HTTP while klein is down, a restarted
gateway replaces the recording, and a changed dashboard reloads the tab.
Checked in a real browser (Playwright) against the mock, the caps' tick on a
played session; skipped when Playwright is missing.
"""
import contextlib
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from klein.routes import STATIC_DIR
from klein import mock_robot
from tests.harness.oracles import state_matches
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.probes.page import MODE
from tests.harness.targets import MockTarget
from tests.ui import FOLD_MARKERS, RUNNING_PATH, RenderCase

SHOTS = "render"                    # screenshot group (KLEIN_SHOTS=1)


# The canvas's tick (data-tick, null at rest) and every Running card's arc's
# turn in degrees (a quarter turn a tick, 250 ms apart).
_SPIN = """() => {
  const turn = (arc) => { const m = new DOMMatrix(getComputedStyle(arc).transform);
    return (Math.round(Math.atan2(m.b, m.a) * 180 / Math.PI) + 360) % 360; };
  return { tick: document.getElementById('canvas').dataset.tick ?? null, turns: [...document.querySelectorAll(
    '#canvas g.node[data-status="RUNNING"] .node-cap .mk-arc')].map(turn) };
}"""

# Records how many robot frames had come when the page went online again.
_ONLINE_AFTER_ROBOT_FRAMES = """() => {
  window.__robotFramesBefore = __kleinProbe.types.robot || 0;
  window.__onlineAt = null;
  new MutationObserver(() => {
    if (window.__onlineAt === null && !document.body.classList.contains('telemetry-stale'))
      window.__onlineAt = __kleinProbe.types.robot || 0;
  }).observe(document.body, { attributes: true, attributeFilter: ['class'] });
}"""
_TRANSFORM = "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')"
# Whether each card on the canvas carries the mark a test put on it.
_KEPT_CARDS = "() => [...document.querySelectorAll('#canvas g.node')].map(g => g.__kept === true)"


class _Caps:
    """The Running caps' tick and the lit path, as painted."""

    def assert_running_path(self, what):
        """The lit edges and stubs are the running path (``runningPath``, its
        rule pinned by the canvas vectors) of the state, layout and folds
        painted, read in one task."""
        got = self.browser.page.evaluate(RUNNING_PATH)
        edges, stubs = set(got["path"]["edges"]), set(got["path"]["stubs"])
        self.assertEqual((set(got["edges"]), set(got["stubs"])), (edges, stubs), what)
        return edges, stubs

    def assert_spin(self, ticking, what, caps=False):
        """Every Running arc turns by the canvas's tick, a quarter turn a
        step, in 7 samples 100 ms apart (on the page's clock, held, with
        ``clock=True``); ``ticking``: the tick moves on, else it is unset
        (at rest, 0°), each once a paint has started or stopped it.
        ``caps``: Running caps are shown, so a stop is not just nothing
        running. The last sample."""
        b = self.browser
        b.page.wait_for_function(
            f"{'' if ticking else '!'}document.getElementById('canvas').hasAttribute('data-tick')",
            timeout=5000)
        samples = []
        if b.clock:
            self.addCleanup(b.resume)
            b.hold()
        for i in range(7):
            if i:
                b.advance(100) if b.clock else b.page.wait_for_timeout(100)
            samples.append(b.page.evaluate(_SPIN))
        if b.clock:
            b.resume()
        for s in samples:
            want = {int(s["tick"] or 0) * 90} if s["turns"] else set()
            self.assertEqual(set(s["turns"]), want, what)
        ticks = {s["tick"] for s in samples}
        if ticking:
            self.assertGreater(len(ticks - {None}), 1, what)
        else:
            self.assertEqual(ticks, {None}, what)
        if caps:
            self.assertTrue(samples[-1]["turns"], what)
        return samples[-1]


class RunningCapsTest(_Caps, RenderCase):
    """The Running caps tick only live and shown, on a played session."""

    REPLAY = {"seconds": 120, "warm": 7.6, "tree": mock_robot.CROSSDOOR}
    CLOCK = True

    def test_running_caps_tick_only_live_and_shown(self):
        """Live, a Running card's cap ticks round and the edges into the
        Running cards are lit (and the stub into a fold hiding one); in the
        past, in the Timeline view, under reduced motion (set at any time)
        and with nothing running the caps stand still."""
        b = self._open(self.site, "recording")
        b.page.wait_for_function(
            "document.querySelectorAll('#canvas g.node[data-status=\"RUNNING\"]').length > 1")
        self.assert_spin(True, "live", caps=True)
        self.assertEqual(b.page.evaluate(
            "getComputedStyle(document.querySelector('#canvas .node-rect')).transitionDuration"),
            "0s", "card outlines change at once (rules §8.5)")
        self.assertTrue(self.assert_running_path("live")[0], "nothing lit")
        b.page.wait_for_function("kleinDebug().displayed['11']?.status === 'RUNNING'",
                                 timeout=15000)
        self.fold(7)                        # DoorClosed hides the Running PickLock
        self.assert_running_path("a fold hiding a Running node")
        self.fold(7)
        self.assertFalse(b.page.evaluate(
            "() => document.body.classList.contains('viewing-past')"))

        # The last state with a Running node stays painted (the mock
        # idles between runs), so only each step's own cause stops
        # the caps.
        b.page.evaluate("() => { window.__paint = paintStatus; let held; paintStatus ="
                        " (m, ...rest) => { if (Object.values(m).some(e => e.status ==="
                        " 'RUNNING')) held = m; __paint(held ?? m, ...rest); }; }")
        self.addCleanup(b.page.evaluate, "() => { paintStatus = __paint; }")
        b.pause()
        self.assert_spin(False, "past", caps=True)
        b.go_live()
        self.assert_spin(True, "live again")
        b.view("timeline")
        self.assert_spin(False, "the canvas not shown", caps=True)
        b.view("tree")
        self.assert_spin(True, "the canvas shown again")
        # A changed setting acts at once, not at the next render.
        b.page.evaluate("() => { window.__render = render; render = () => {}; }")
        b.page.emulate_media(reduced_motion="reduce")
        self.assert_spin(False, "reduced motion", caps=True)
        b.page.emulate_media(reduced_motion="no-preference")
        self.assert_spin(True, "reduced motion off")
        b.page.evaluate("() => { render = __render; }")
        # Every node painted Idle: nothing runs, so nothing ticks.
        b.page.evaluate("() => { paintStatus = (m, ...rest) =>"
                        " __paint(Object.fromEntries(Object.keys(m).map(uid =>"
                        " [uid, { status: 'IDLE' }])), ...rest); }")
        self.assert_spin(False, "nothing running")
        b.page.evaluate("() => { paintStatus = __paint; }")
        self.assert_spin(True, "running again")


class OutageTest(_Caps, RenderCase):
    """The robot or klein gone and back: each check starts its own mock and
    gateway, so the class has none."""

    ROBOT = None
    GATEWAY = None

    def test_an_outage_keeps_the_last_state(self):
        """In an outage the caps stand still and the last state stays
        painted, lit path included; the bar says Offline, no time shown,
        the live box's tooltip counting the seconds since the robot was last
        seen, and the recorder shows the slashed ring."""
        with MockTarget() as robot:
            with GatewayProbe(robot.port) as gw:
                b = self._open(gw, "recording")
                b.page.wait_for_function(
                    "document.querySelectorAll('#canvas g.node[data-status=\"RUNNING\"]').length > 1")
                # Record every state painted from here on.
                b.page.evaluate("() => { const paint = paintStatus; window.__painted = [];"
                                " window.paintStatus = (m, ...rest) => {"
                                " __painted.push(JSON.stringify(m)); paint(m, ...rest); }; }")
                robot.stop()
                # The status poll times out (2 s): the robot is marked gone and
                # the segment ends; nothing more arrives after that.
                b.page.wait_for_function(
                    "document.body.classList.contains('telemetry-stale')"
                    " && window.kleinDebug().segments.at(-1).tEnd !== null", timeout=15000)
                mark = b.page.evaluate("() => __painted.length")
                b.page.wait_for_timeout(300)        # a while into the outage
                stale = self.assert_spin(False, "an outage")
                self.assertTrue(b.page.evaluate("document.body.classList.contains('telemetry-stale')"))
                offline, rec = b.bar(), b.recorder()
                self.assertEqual((offline["mode"], offline["goLive"]), ("offline", False))
                self.assertEqual((offline["live"]["state"], offline["live"]["word"]), ("offline", "Offline"))
                self.assertRegex(offline["live"]["title"], r"^Last seen \d+ s ago\n.")
                self.assertEqual((rec["state"], rec["mark"], rec["red"]), ("offline", "slashed", False))
                self.assertEqual((offline["time"], b.flag()), ("", None), "offline: no time shown")
                seen = lambda title: int(title.split()[2])          # noqa: E731
                later = b.wait_live_title_change(offline["live"]["title"])
                self.assertGreater(seen(later["live"]["title"]), seen(offline["live"]["title"]),
                                   "the time since seen counts on")
                # No step back: the last state painted stays painted, and it is
                # the recording's head.
                painted = b.page.evaluate(f"() => __painted.slice({max(mark - 1, 0)})")
                self.assertTrue(painted)
                self.assertEqual(len(set(painted)), 1, "the display changed during the outage")
                snap = b.snapshot()
                self.assertEqual(snap["displaySource"], "recording")
                head = {int(k): v for k, v in b.klein_debug()["stateAtHead"].items()}
                self.assertEqual(snap["displayed"], head)
                same = state_matches(snap["state"], head, allow_was_vs_idle=False)
                self.assertTrue(same, same.detail)
                # The RUNNING cards keep their colour, just not the tick.
                self.assertEqual(len(stale["turns"]),
                                 sum(e["status"] == "RUNNING" for e in head.values()),
                                 "the RUNNING cards lost their colour")
                self.assert_running_path("an outage")
                # Desaturated, an open card's "−" still shows only on hover.
                b.page.mouse.move(5, 5)
                toggles = [c["toggle"] for c in b.page.evaluate(FOLD_MARKERS)["cards"]
                           if c["toggle"] is not None and not c["marker"]]
                self.assertTrue(toggles)
                self.assertEqual(set(toggles), {0}, "stale, the − shows unhovered")
                b.screenshot(SHOTS, "disconnected")

    @contextlib.contextmanager
    def _requests(self, b):
        """The URLs of the page's WebSockets and of its ``/ping`` requests,
        across reloads; a marker on ``window`` tells whether it reloaded."""
        sockets, pings = [], []
        on_socket = lambda ws: sockets.append(ws.url)
        on_request = lambda req: req.url.endswith("/ping") and pings.append(req.url)
        b.page.on("websocket", on_socket)
        b.page.on("request", on_request)
        b.page.evaluate("() => { window.__sameDocument = true; }")
        try:
            yield sockets, pings
        finally:
            b.page.remove_listener("websocket", on_socket)
            b.page.remove_listener("request", on_request)

    def _stop_until_pinged(self, b, gw, pings):
        gw.stop()
        b.page.wait_for_function(f"{MODE} === 'offline'")
        # Two pings, 2 s apart: past the old code's 2 s WebSocket retry.
        deadline = time.monotonic() + 8
        while len(pings) < 2 and time.monotonic() < deadline:
            b.page.wait_for_timeout(50)
        self.assertGreaterEqual(len(pings), 2, "the page stopped retrying")

    def _mark_cards_and_move_camera(self, b):
        """Mark every card and move the camera off its reset position; the
        camera's transform."""
        b.page.evaluate("() => { document.querySelectorAll('#canvas g.node')"
                        ".forEach(el => { el.__kept = true; });"
                        " svg.call(zoomBehavior.transform,"
                        " d3.zoomIdentity.translate(30, 40).scale(0.5)); }")
        return b.page.evaluate(_TRANSFORM)

    def test_while_klein_is_down_the_page_asks_over_http_not_websocket(self):
        # Firefox delays a WebSocket to an endpoint that failed, for up to a
        # minute and for new tabs too; only a success clears it. So while
        # klein is down the page probes /ping, and opens one WebSocket once
        # klein answers, with the same dashboard: no reload.
        # Back with the same tree, the page keeps its folds and camera; back
        # with another tree, it redraws, though the new process's generation
        # restarts at 1 and so the root ids match.
        with MockTarget() as robot, GatewayProbe(robot.port) as gw, \
                MockTarget(tree="patrol") as patrol:
            b = self._open(gw, "recording")         # DoorClosed unfolded: 13 cards
            moved = self._mark_cards_and_move_camera(b)
            statuses = b.page.evaluate("() => __kleinProbe.types.status || 0")
            with self._requests(b) as (sockets, pings):
                self._stop_until_pinged(b, gw, pings)
                self.assertEqual(sockets, [], "a WebSocket while klein is down")
                # With klein gone the robot is unknown: back, the page is
                # online only once klein's robot frame says so.
                b.page.evaluate(_ONLINE_AFTER_ROBOT_FRAMES)
                gw.restart()
                b.wait_connected(timeout=5)
                self.assertGreater(b.page.evaluate("window.__onlineAt"),
                                   b.page.evaluate("window.__robotFramesBefore"),
                                   "online again before klein's robot frame")
                self.assertEqual(len(sockets), 1, sockets)
                self.assertTrue(b.page.evaluate("window.__sameDocument === true"),
                                "the page reloaded for the same dashboard")
            b.wait_for_status_frames(statuses + 1)  # the tree comes before it
            b.next_frame()                          # and a render after both
            self.assertEqual(b.page.evaluate(_KEPT_CARDS), [True] * 13,
                             "a reconnect to the same tree redrew or refolded it")
            self.assertEqual(b.page.evaluate(_TRANSFORM), moved,
                             "a reconnect to the same tree reset the camera")

            gw.stop()
            gw.robot_port = patrol.port
            gw.restart()
            b.wait_connected(timeout=10)
            b.page.wait_for_function(f"!({_KEPT_CARDS})().includes(true)", timeout=10000)
            self.assertEqual(b.page.evaluate("() => rootNodeSnapshot.data.name"),
                             "ReactiveSequence")
            names = b.page.evaluate("() => [...document.querySelectorAll('#canvas g.node')]"
                                    ".map(g => [g.__data__.data.name,"
                                    " g.querySelector('.node-name').textContent])")
            for name, shown in names:               # a long name ends in "…"
                self.assertTrue(name.startswith(shown.rstrip("…")),
                                f"another tree's card shows {shown!r} for {name!r}")
            b.settle()
            self.assertNotEqual(b.page.evaluate(_TRANSFORM), moved,
                                "another tree kept the old tree's camera")

    def test_a_restarted_gateway_replaces_the_recording_and_its_cursor(self):
        # A new gateway process is a new session: its recording replaces the
        # mirror and a paused cursor goes live, since its segment and seq
        # numbers start over and would name other events; one that doesn't
        # record (--record-buffer 0) leaves no recording to show.
        pause = "() => { const r = shownRecording(); seek(KleinCursor.pauseAt(r, r.tMin)); }"
        with MockTarget() as robot, GatewayProbe(robot.port) as gw:
            b = self._open(gw, "recording")
            for args in ([], ["--record-buffer", "0"]):
                with self.subTest(args=args):
                    gw.stop()
                    b.page.wait_for_function(f"{MODE} === 'offline'")
                    # Counted once offline: a status frame after it is the new gateway's.
                    statuses = b.page.evaluate("() => __kleinProbe.types.status || 0")
                    b.page.evaluate(pause)
                    b.next_frame()
                    self.assertEqual(b.page.evaluate("clock.mode"), "paused")
                    origin = b.page.evaluate("() => shownRecording().tOrigin")
                    gw.args += args
                    gw.restart()
                    b.wait_for_status_frames(statuses + 1)
                    if not args:
                        b.page.wait_for_function(f"shownRecording()?.backfillDone"
                                                 f" && shownRecording().tOrigin !== {origin}")
                    b.next_frame()
                    if args:
                        self.assertTrue(b.page.evaluate("shownRecording() === null"))
                        self.assertEqual(b.page.evaluate("kleinDebug().displaySource"), "frames")
                    else:
                        self.assertEqual(b.page.evaluate("clock.mode"), "live")

    def test_a_tab_reloads_when_klein_comes_back_with_a_changed_dashboard(self):
        # Old JS must not talk to a new gateway: klein restarted with changed
        # static files (an editable install) names another build at /ping,
        # and the page reloads instead of reconnecting, then loads the new
        # build's files (each build's URLs are cached for good). A page served
        # just before the restart asks for its old build's files, which 404:
        # it reloads onto the new build rather than stay blank.
        with MockTarget() as robot, GatewayProbe(robot.port) as gw, \
                tempfile.TemporaryDirectory() as tmp:
            changed = Path(tmp) / "static"
            shutil.copytree(STATIC_DIR, changed)
            with open(changed / "css" / "styles.css", "a") as css:
                css.write("/* changed */\n")
            b = self._open(gw, "recording")
            stale = gw.fetch("/")[2]
            with self._requests(b) as (sockets, _pings):
                gw.stop()                   # the reload proves the page asked /ping
                b.page.wait_for_function(f"{MODE} === 'offline'")
                gw.restart(static_dir=changed)
                b.page.wait_for_function("window.__sameDocument === undefined", timeout=10000)
                b.wait_connected(timeout=5)
                self.assertEqual(len(sockets), 1, "the old page opened a WebSocket")
                self.assertIn("/* changed */", b.page.evaluate(
                    "fetch(document.querySelector('link[rel=stylesheet]').href)"
                    ".then(r => r.text())"))
            build = gw.fetch("/ping")[2].decode().split()[1]
            b.page.route(gw.url + "/", lambda route: route.fulfill(
                body=stale, content_type="text/html"), times=1)
            b.page.goto(gw.url)
            b.page.wait_for_function(
                f"document.querySelector('meta[name=klein-build]').content === '{build}'",
                timeout=10000)
            b.wait_connected(timeout=5)


if __name__ == "__main__":
    unittest.main()

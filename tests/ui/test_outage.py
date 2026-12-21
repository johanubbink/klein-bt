"""The robot or klein going away and coming back: the pulse freezes and the
last state stays, the page asks over HTTP while klein is down, a restarted
gateway replaces the recording, and a changed dashboard reloads the tab.
Checked in a real browser (Playwright) against the mock; skipped when
Playwright is missing.
"""
import contextlib
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from klein.routes import STATIC_DIR
from tests.harness.oracles import state_matches
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.probes.page import MODE
from tests.harness.targets import MockTarget
from tests.ui import FOLD_MARKERS, RUNNING_PATH, RenderCase, running_path

SHOTS = "render"                    # screenshot group (KLEIN_SHOTS=1)


# Every Running card's cap animation (its arc spins), and whether the body
# is frozen.
_PULSE = """() => ({
  animations: [...document.querySelectorAll('#canvas g.node[data-status="RUNNING"] .node-cap .mk-arc')]
                .map(el => getComputedStyle(el).animationName),
  stale: document.body.classList.contains('telemetry-stale'),
})"""

_TRANSFORM = "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')"
# Whether each card on the canvas carries the mark a test put on it.
_KEPT_CARDS = "() => [...document.querySelectorAll('#canvas g.node')].map(g => g.__kept === true)"


class OutageTest(RenderCase):
    """The robot or klein gone and back: each check starts its own mock and
    gateway, so the class has none."""

    ROBOT = None
    GATEWAY = None

    # -- pulse, outage --------------------------------------------------- #
    def assert_running_path(self, what):
        """The lit edges and stubs are the running path (``running_path``) of
        the state, layout and folds painted, read in one task."""
        got = self.browser.page.evaluate(RUNNING_PATH)
        edges, stubs = running_path(got["layout"], got["displayed"], set(got["folded"]))
        self.assertEqual((set(got["edges"]), set(got["stubs"])), (edges, stubs), what)
        return edges, stubs

    def test_the_pulse_freezes_and_an_outage_keeps_the_last_state(self):
        """Live, a Running card's cap spins and the edges into the Running
        cards are lit (and the stub into a fold hiding one); in the past and
        in an outage the caps stand still, and the last state stays painted,
        lit path included. In the outage the bar says Offline, no time shown,
        the live box's tooltip counting the seconds since the robot was last
        seen, and the recorder shows the slashed ring."""
        with MockTarget() as robot:
            with GatewayProbe(robot.port) as gw:
                b = self._open(gw, "recording")
                b.page.wait_for_function(
                    "document.querySelectorAll('#canvas g.node[data-status=\"RUNNING\"]').length > 1")
                live = b.page.evaluate(_PULSE)
                self.assertTrue(live["animations"])
                self.assertEqual(set(live["animations"]), {"klein-spin"})
                self.assertTrue(self.assert_running_path("live")[0], "nothing lit")
                b.page.wait_for_function("kleinDebug().displayed['11']?.status === 'RUNNING'",
                                         timeout=15000)
                self.fold(7)                        # DoorClosed hides the Running PickLock
                self.assert_running_path("a fold hiding a Running node")
                self.fold(7)
                self.assertFalse(b.page.evaluate(
                    "() => document.body.classList.contains('viewing-past')"))

                past = b.page.evaluate("() => { document.body.classList.add('viewing-past');"
                                       f" return ({_PULSE})(); }}")
                self.assertEqual(set(past["animations"]), {"none"})
                b.page.evaluate("() => document.body.classList.remove('viewing-past')")

                # Record every state painted from here on.
                b.page.evaluate("() => { const paint = paintStatus; window.__painted = [];"
                                " window.paintStatus = (m) => {"
                                " __painted.push(JSON.stringify(m)); paint(m); }; }")
                robot.stop()
                # The status poll times out (2 s): the robot is marked gone and
                # the segment ends; nothing more arrives after that.
                b.page.wait_for_function(
                    "document.body.classList.contains('telemetry-stale')"
                    " && window.kleinDebug().segments.at(-1).tEnd !== null", timeout=15000)
                mark = b.page.evaluate("() => __painted.length")
                b.page.wait_for_timeout(300)        # a while into the outage
                stale = b.page.evaluate(_PULSE)
                self.assertTrue(stale["stale"])
                self.assertEqual(set(stale["animations"]) - {"none"}, set(), "still pulsing")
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
                # The RUNNING cards keep their colour, just not the spin.
                self.assertEqual(len(stale["animations"]),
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
                gw.restart()
                b.wait_connected(timeout=5)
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

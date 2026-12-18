"""One render path: the dashboard paints what the cursor shows.

While klein records, the cards show the browser's recording mirror at the
cursor (live = the head); without a recording (``--record-buffer 0``, or a
robot that answers ``r`` with an error) they show the latest status frames,
the recorder says why, and Save is greyed out; a tree swap redraws the
canvas and a restart does not. Checked in a real browser (Playwright)
against the mock; skipped when Playwright is missing.
"""
import random
import time
import unittest

from tests.harness.oracles import state_in_frames, state_matches
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.probes.page import NO_FAILURES
from tests.harness.targets import MockTarget, PYTHON, _ready_robot, launch
from tests.ui import WATCH_MARKS, RenderCase

SHOTS = "render"                    # screenshot group (KLEIN_SHOTS=1)


class NoRecordingMock(MockTarget):
    """The mock as a publisher older than BehaviorTree.CPP 4.3.3: ``r`` errors."""

    _CODE = ("import sys; from klein import mock_robot; "
             "mock_robot.toggle_recording = lambda frames, recorder: None; "
             "mock_robot.main()")

    def _start(self, pick_port):
        argv = lambda port: [PYTHON, "-c", self._CODE, "--host", "127.0.0.1",
                             "--port", str(port), "--truth-log", str(self.truth_path),
                             *self.args]
        self.xml = launch(self, argv, pick_port, ready=_ready_robot(self))

# Hand the page a blackboard_changes frame as if klein sent it, just after the
# newest sample.
_CHANGES = """(f) => onGatewayMessage({type: 'blackboard_changes', t: frameTrack.tLast + 1,
                                     changes: [], removed: [], boards: [], ...f})"""


class RenderTest(RenderCase):
    """What the cards paint: the recording's head, the status frames
    without a recording, and a new tree after a swap."""

    def _near_status(self, b, snap):
        """The displayed state is a STATUS frame within one poll either way."""
        n = snap["statusCount"]
        near = state_in_frames(snap["displayed"], b.status_frames(n - 1, n + 1))
        self.assertTrue(near, near.detail)

    def _frames_parity(self, b, samples=3):
        """Without a recording: the cards are the last status frame (read
        once the page has painted every frame it received)."""
        for _ in range(samples):
            snap = b.snapshot(painted=True)
            self.assertEqual(snap["displaySource"], "frames")
            painted = state_matches(snap["state"], snap["displayed"], allow_was_vs_idle=False)
            self.assertTrue(painted, painted.detail)
            n = snap["statusCount"]
            frames = b.status_frames(n, n)
            self.assertTrue(any(state_matches(snap["displayed"], f, allow_was_vs_idle=False)
                                for f in frames), (snap["displayed"], frames))
            time.sleep(random.uniform(0.02, 0.1))

    def _changes_frames_patch_the_panel(self, b):
        """Live values come as a snapshot, then only changes: a changes frame
        sets a key and removes it again; one that reaches the page before
        this tree's snapshot (none yet after a layout) is ignored."""
        row = "() => bbGroupEls.MainTree.rows.probe?.value.textContent"
        b.page.evaluate(_CHANGES, {"changes": [["MainTree", "probe", "set by a change"]]})
        b.page.wait_for_function(f"({row})()?.includes('set by a change')", timeout=5000)
        b.page.evaluate(_CHANGES, {"removed": [["MainTree", "probe"]]})
        b.page.wait_for_function(f"({row})() === undefined", timeout=5000)
        self.assertIsNone(b.page.evaluate(
            "(f) => { frames.boards = null; (" + _CHANGES + ")(f); return frames.boards; }",
            {"changes": [["MainTree", "probe", 1]], "boards": ["MainTree"]}))

    def _v_opens_what_the_cards_showed_running(self, b):
        """Without a recording, V knows what the cards have shown running:
        once PickLock, inside DoorClosed, has, V opens the way to it."""
        b.page.wait_for_function("kleinDebug().displayed['11']?.status === 'RUNNING'",
                                 timeout=15000)
        self.fold(1)
        b.page.evaluate("() => document.activeElement?.blur()")     # keys go to the canvas
        b.page.keyboard.press("v")
        b.wait_for_nodes(1)
        self.assertLessEqual({1, 4, 7, 8, 10, 11}, self.card_uids())

    # -- live parity ---------------------------------------------------- #
    def test_live_parity_with_recording(self):
        """At 20 moments every card equals the displayed state (the recording's
        head), and that equals a STATUS frame within one poll either way."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            # Start in the part of the lap where something runs and a card says
            # "was …" (the 20 samples span about a second of a 3.8 s lap).
            b.page.wait_for_function(
                "Object.values(window.kleinDebug().displayed).some(e => e.status === 'RUNNING')"
                " && Object.values(window.kleinDebug().displayed).some(e => e.from)",
                timeout=10000)
            was_seen = running_seen = 0
            for _ in range(20):
                snap = b.snapshot(painted=True)
                self.assertEqual(snap["displaySource"], "recording")
                painted = state_matches(snap["state"], snap["displayed"],
                                        allow_was_vs_idle=False)
                self.assertTrue(painted, painted.detail)
                self.assertEqual(len(snap["nodes"]), 13)
                # The mock answers S and then steps, so the drain after a reply
                # already holds the next tick: the head is up to one poll ahead.
                self._near_status(b, snap)
                labels = [node["label"] for node in snap["nodes"]]
                was_seen += any(label.startswith("was ") for label in labels)
                running_seen += "Running" in labels
                time.sleep(random.uniform(0, 0.04))
            b.screenshot(SHOTS, "after_live")
        self.assertGreater(was_seen, 0, "no sample showed a 'was …' label")
        self.assertGreater(running_seen, 0, "no sample showed a RUNNING card")

    def test_without_a_recording_the_status_frames_are_painted(self):
        """``--record-buffer 0``, and a robot too old to record: the cards are
        the status frames, the recorder says why, Save is greyed out saying the
        same, the bar says Live and now with its transport off, and there is
        no Go live and no zoom."""
        for name, robot_cls, args, reason in (
                ("record_buffer_0", MockTarget, ["--record-buffer", "0"],
                 "Recording off (--record-buffer 0)"),
                ("cannot_record", NoRecordingMock, [], "Recording needs BehaviorTree.CPP ≥ 4.3.3")):
            with self.subTest(name):
                with robot_cls() as robot, \
                     GatewayProbe(robot.port, extra_args=args, poll_interval=0.05) as gw:
                    b = self._open(gw, "frames")
                    self._frames_parity(b)
                    self.assertEqual(len(b.nodes()), 13)
                    if robot_cls is NoRecordingMock:
                        self.assertEqual(b.klein_debug()["segments"], [])
                    b.page.wait_for_function(
                        "(t) => document.getElementById('rec-info').title === t",
                        arg=reason, timeout=10000)
                    r = b.recorder()
                    self.assertEqual((r["state"], r["title"], r["save"]["disabled"], r["save"]["title"]),
                                     ("off", reason, True, reason))
                    # Both overview strips are bare and ignore presses; no
                    # failures to step through.
                    b.page.click("#overview")
                    self.assertEqual(b.strips_bare(), [[True, 0], [True, 0], None, None])
                    self.assertEqual(b.bar()["failures"], NO_FAILURES)
                    # ...and the transport has nothing to step through:
                    # Live, no time (nothing recorded), no Go live and no zoom.
                    bar = b.bar()
                    self.assertEqual({k: bar[k] for k in ("mode", "time", "goLive", "span")},
                                     {"mode": "live", "time": "", "goLive": False, "span": ""})
                    self.assertEqual(bar["live"]["state"], "live")
                    self.assertEqual(b.page.evaluate(
                        "() => ['tr-oldest', 'tr-prev', 'tr-play', 'tr-next'].map(id =>"
                        " document.getElementById(id).disabled)"), [True] * 4)
                    b.screenshot(SHOTS, name)
                    # Keys changing at every sample settle into the streaming
                    # mark: every row painted > 3 s into the watch is
                    # streaming. Watch until two samples were painted that
                    # late; if the gateway's samples stalled (their own `t`
                    # > 1 s apart), watch once more.
                    for _attempt in range(2):
                        b.page.evaluate(WATCH_MARKS)
                        b.page.wait_for_function(
                            "() => new Set(__bbMarks.filter(m => m[1] === 'tick'"
                            " && m[0] > __bbMarks[0][0] + 3000).map(m => m[0])).size >= 2",
                            timeout=15000)
                        log = b.page.evaluate("() => window.__bbMarks")
                        sampled = sorted({m[7] for m in log} - {None})
                        if max((y - x for x, y in zip(sampled, sampled[1:])), default=0) <= 1e6:
                            break
                    late = [cls for ms, key, _t, cls, *_r in log
                            if key in ("tick", "robot_position") and ms > log[0][0] + 3000]
                    self.assertTrue(late and all("streaming" in cls and "fresh" not in cls
                                                 for cls in late), late)
                    if robot_cls is MockTarget:
                        self._changes_frames_patch_the_panel(b)
                        self._v_opens_what_the_cards_showed_running(b)
                if robot_cls is NoRecordingMock:
                    self.assertIn("cannot record", gw.log())

    # -- layout --------------------------------------------------------- #
    def test_a_tree_swap_redraws_and_a_restart_does_not(self):
        with MockTarget(switch_every=20) as robot, \
             GatewayProbe(robot.port, poll_interval=0.05) as gw:
            b = self._open(gw, "recording")
            # Count redraws: a swap sends both a `segment` and a `layout` frame.
            # The tree shown is read in the same task, so no swap falls between.
            first = b.page.evaluate("() => { const draw = showTree; window.__drawn = [];"
                                    " window.showTree = (tree) => { __drawn.push(tree.id);"
                                    " draw(tree); }; return rootNodeSnapshot.data.id.split(':')[0]; }")
            b.page.wait_for_function(
                "[...document.querySelectorAll('#canvas g.node')].every("
                f"g => !g.__data__.data.id.startsWith('{first}:'))", timeout=10000)
            b.wait_for_nodes(1)                     # the new cards' enter transitions
            b.unfold_all()                          # it opens with its subtree folded
            nodes = b.nodes()
            generations = {n["id"].split(":")[0] for n in nodes}
            debug = b.klein_debug()
            last = debug["segments"][-1]
            self.assertEqual(generations, {str(last["layoutId"])}, "old cards remain")
            drawn = b.page.evaluate("() => __drawn")
            self.assertTrue(drawn)
            self.assertEqual(len(drawn), len(set(drawn)), f"a tree was drawn twice: {drawn}")
            self.assertEqual(sorted(n["uid"] for n in nodes if n["uid"] is not None),
                             sorted(int(u) for u in debug["stateAtHead"]))
            snap = b.snapshot(painted=True)
            painted = state_matches(snap["state"], snap["displayed"], allow_was_vs_idle=False)
            self.assertTrue(painted, painted.detail)
            self._near_status(b, snap)              # the new tree's own status frames
            b.screenshot(SHOTS, "swapped_tree")

        with MockTarget() as robot, GatewayProbe(robot.port, poll_interval=0.05) as gw:
            b = self._open(gw, "recording")
            segments = len(b.klein_debug()["segments"])
            # Mark every card and blackboard group, and move the camera off its
            # reset position: a redraw would replace the cards and the board
            # groups, and reset the camera.
            b.page.evaluate("() => { document.querySelectorAll('#canvas g.node, .bb-group')"
                            ".forEach(el => { el.__kept = true; });"
                            " svg.call(zoomBehavior.transform,"
                            " d3.zoomIdentity.translate(30, 40).scale(0.5)); }")
            self.assertTrue(b.page.evaluate("() => document.querySelectorAll('.bb-group').length"))
            transform = b.page.evaluate(
                "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')")
            robot.restart()
            b.page.wait_for_function(
                f"window.kleinDebug().segments.length > {segments}"
                " && window.kleinDebug().displaySource === 'recording'", timeout=15000)
            b.wait_connected()
            b.page.wait_for_timeout(600)
            kept = b.page.evaluate(
                "() => [...document.querySelectorAll('#canvas g.node')].map(g => g.__kept === true)")
            self.assertEqual(len(kept), 13)
            self.assertTrue(all(kept), "a same-tree restart redrew the cards")
            boards = b.page.evaluate(
                "() => [...document.querySelectorAll('.bb-group')].map(g => g.__kept === true)")
            self.assertTrue(boards and all(boards), "a same-tree restart reset the blackboards")
            self.assertEqual(transform, b.page.evaluate(
                "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')"),
                "a same-tree restart reset the camera")
            snap = b.snapshot()
            painted = state_matches(snap["state"], snap["displayed"], allow_was_vs_idle=False)
            self.assertTrue(painted, painted.detail)


if __name__ == "__main__":
    unittest.main()

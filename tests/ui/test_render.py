"""One render path: the dashboard paints what the cursor shows.

While klein records, the cards show the browser's recording mirror at the
cursor (live = the head); without a recording (``--record-buffer 0``, or a
robot that answers ``r`` with an error) they show the latest status frames,
the recorder says why, and Save is greyed out. Live, the blackboard panel marks
a change softly: a key changing at every sample settles into a steady
streaming mark, others fade in once (or, with reduced motion, hold a static
mark), and no mark fills its row; paused, exactly the Model's fresh keys
are marked. Hovering a key row or a card links exactly what
the layout's bindings name, a folded subtree standing for what it hides;
a selected key stays outlined, and the inspector shows it. Checked in a
real browser (Playwright) against the mock; skipped when Playwright is
missing.
"""
import contextlib
import math
import random
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from klein.routes import STATIC_DIR
from tests.harness.oracles import state_in_frames, state_matches
from tests.harness.model import BB_STREAMING, Model
from tests.harness.probes.browser import SHOTS as SHOTS_ON
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.probes.page import BOARDS, MODE, NO_FAILURES
from tests.harness.targets import PYTHON, MockTarget, _ready_robot, launch
from klein import mock_robot
from tests.harness.model import fuzzy_score
from tests.ui import (CARD_EVENT, FOLD, FOLD_MARKERS, LINKS, RUNNING_PATH, TOGGLE_BOX,
                      DashboardCase, fold_summary, links, opened_folds, running_path,
                      ran_folds, search_ranking)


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


class QuietBoardMock(MockTarget):
    """The mock, whose blackboard holds still from ``quiet()`` on (the tree
    runs on)."""

    def _start(self, pick_port):
        self.quiet_path = self.workdir / "quiet"
        code = ("import os; from klein import mock_robot as m\n"
                "def blackboard(self, frames):\n"
                f"    if os.path.exists({str(self.quiet_path)!r}):\n"
                "        self.held = getattr(self, 'held', self.tick)\n"
                "    return m.build_blackboard_reply(frames, getattr(self, 'held', self.tick),"
                " self.tree)\n"
                "m.ScriptedPublisher.blackboard = blackboard; m.main()")
        argv = lambda port: [PYTHON, "-c", code, "--host", "127.0.0.1", "--port", str(port),
                             "--truth-log", str(self.truth_path), *self.args]
        self.xml = launch(self, argv, pick_port, ready=_ready_robot(self))

    def quiet(self):
        self.quiet_path.touch()


# Every Running card's cap animation (its arc spins), and whether the body
# is frozen.
_PULSE = """() => ({
  animations: [...document.querySelectorAll('#canvas g.node[data-status="RUNNING"] .node-cap .mk-arc')]
                .map(el => getComputedStyle(el).animationName),
  stale: document.body.classList.contains('telemetry-stale'),
})"""

# Log the watched blackboard rows after every change the panel makes, in the
# task that made it (a MutationObserver's callback runs before any animation
# could end): [ms, key, text, marks (its data-mark, "changed" or "streaming",
# and "fresh" while it fades), background, segment, the change time the row
# was painted for].
_WATCH_MARKS = """() => {
  if (window.__bbObserver) window.__bbObserver.disconnect();
  window.__bbMarks = [];
  window.__bbObserver = new MutationObserver(() => {
    const rows = bbGroupEls.MainTree.rows, now = performance.now();
    for (const key of ['tick', 'robot_position', 'mission_phase']) {
      const r = rows[key];
      if (!r) continue;
      const marks = [r.row.dataset.mark, r.row.hasAttribute('data-fresh') && 'fresh'];
      window.__bbMarks.push([now, key, r.value.textContent, marks.filter(Boolean),
                                    getComputedStyle(r.row).backgroundColor,
                                    recordingStore.recording?.segments.at(-1)?.id,
                                    r.tChange, frameTrack.tLast]);
    }
  });
  window.__bbObserver.observe(document.getElementById('bb-groups'), {
    subtree: true, childList: true, characterData: true, attributes: true,
    attributeFilter: ['class', 'data-mark'] });
}"""

# The cursor and the blackboard rows' marks (BOARDS), read in one task.
_PAUSED_MARKS = """() => {
  const p = KleinCursor.cursorPos(clock, performance.now(), recordingStore.recording);
  const { marked, fading } = (""" + BOARDS + """)();
  return { seg: p.seg, t: p.t, mode: clock.mode, marked, fading };
}"""

# Hand the page a blackboard_changes frame as if klein sent it, just after the
# newest sample.
_CHANGES = """(f) => onGatewayMessage({type: 'blackboard_changes', t: frameTrack.tLast + 1,
                                     changes: [], removed: [], boards: [], ...f})"""

_TRANSFORM = "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')"
# Whether each card on the canvas carries the mark a test put on it.
_KEPT_CARDS = "() => [...document.querySelectorAll('#canvas g.node')].map(g => g.__kept === true)"
# Fold or unfold a card (FOLD) and read the cards back in the same task, so
# no status frame or animation frame can repaint in between.
_FOLD = "(" + FOLD + ")({uid})"


def _nodes(layout):
    """Every node of a layout, in tree order."""
    yield layout
    for child in layout["children"]:
        yield from _nodes(child)


def _is_pointer(text):
    """Whether a port's value names one blackboard entry, as BT.CPP reads
    it: ``{key}`` (outer spaces allowed), or ``{=}`` / ``=``."""
    t = text.strip(" ")
    return t == "=" or (len(t) >= 3 and t[0] == "{" and t[-1] == "}")


def _ports(node, summaries):
    """The inspector's ports for ``node``: each as written, a pointer's
    with the value its binding's entry holds in ``summaries`` (as the
    panel prints it)."""
    want = []
    for port, text in node.get("ports", {}).items():
        bound = next((x for x in node["bindings"] if x["port"] == port), None)
        value = summaries.get(bound["board"], {}).get(bound["key"]) if bound and _is_pointer(text) else None
        want.append([port, value, text if value is None else f"{value} {text}"])
    return want


def _find_with_path(layout, uid, path=()):
    """The layout node of ``uid`` and its ancestors, root first."""
    if layout["uid"] == uid:
        return layout, list(path)
    for child in layout["children"]:
        found = _find_with_path(child, uid, (*path, layout))
        if found:
            return found
    return None


class _RenderCase(DashboardCase):
    """The live checks share one recording mock and gateway (``shared()``, fast
    poll); the checks that need another set-up start their own."""

    GATEWAY = {"poll_interval": 0.05, "debug": True}
    VIEWPORT = (1680, 1000)     # the camera's 0.8 scale shows the whole CrossDoor tree
    OPEN = None

    def shared(self):
        return contextlib.nullcontext(self.gw)

    def _open(self, gw, source, unfold=True):
        b = self.browser
        b.base_url = gw.url
        b.open(wait_nodes=1, unfold=unfold)
        b.view("tree")                  # a test before may have left the Timeline view
        b.wait_connected()
        b.wait_for_status_frames(3)
        b.page.wait_for_function(
            f"window.kleinDebug().displaySource === '{source}'", timeout=10000)
        return b

    def _settled(self, b):
        """Painted, with no camera move, card or link transition left."""
        b.next_frame()
        b.settle()

    def card_uids(self):
        return {n["uid"] for n in self.browser.nodes()}


class RenderTest(_RenderCase):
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
                        b.page.evaluate(_WATCH_MARKS)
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


class CanvasTest(_RenderCase):
    """The canvas in the hand: folds and their marks, the search, the
    selection, the wheel and the zoom buttons, and V."""

    def test_a_fold_marks_what_it_hides_and_unfolding_shows_it_at_once(self):
        """A folded card's toggle says +N for every node it hides, ringed in
        the most urgent of their states (``fold_summary``), repainted as that
        state changes; unfolded, the card shows its "−" only while hovered,
        and its revealed cards show the displayed state at once. A click on
        the toggle folds or unfolds exactly once (it never reaches the
        card), with or without Alt. A fold inside a fold
        counts in the outer one and keeps its own toggle. In either layout no
        +N overlaps a card, and each sits beyond its own card."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            root = b.page.evaluate("() => rootNodeSnapshot.data.uid")
            folded = b.snapshot(_FOLD.format(uid=root))     # fold: only the root stays
            hidden = {uid: s for uid, s in folded["displayed"].items() if uid != root}
            self.assert_fold_markers({root: 12}, "root folded")
            # The folded cards leave (their exit transitions end), the root stays.
            b.page.wait_for_function("document.querySelectorAll('#canvas g.node').length <= 1",
                                     timeout=5000)
            self.assertEqual(len(b.nodes()), 1)
            # Wait while folded until something inside it has changed.
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                now = b.klein_debug()["displayed"]
                if any(now[str(uid)] != s for uid, s in hidden.items()):
                    break
                b.page.wait_for_timeout(100)
            else:
                self.fail("nothing changed inside the folded tree")
            self.assert_fold_markers({root: 12}, "a hidden node changed")
            snap = b.snapshot(_FOLD.format(uid=root))       # unfold, read in the same task
            self.assertEqual(len(snap["nodes"]), 13)
            painted = state_matches(snap["state"], snap["displayed"], allow_was_vs_idle=False)
            self.assertTrue(painted, painted.detail)
            self.assertTrue(any(s != {"status": "IDLE", "from": None}
                                for uid, s in snap["state"].items() if uid != root),
                            "every revealed card is plain IDLE: nothing to tell apart")
            b.wait_for_nodes(13)
            self.assert_fold_markers({}, "unfolded")
            self.assert_toggle_clicks(root)
            # A fold inside a fold: the Fallback's 8, then the root's 12.
            self.fold(4)
            self.assert_fold_markers({4: 8}, "the Fallback folded")
            self.fold(root)
            self.assert_fold_markers({root: 12}, "the root folded over the Fallback")
            self.fold(root)
            self.assert_fold_markers({4: 8}, "the root unfolded, the Fallback not")
            self.fold(4)
            # Where they sit: two folds, a cousin's card (8) beyond the Inverter's.
            for uid in (5, 10):
                self.fold(uid)
            for layout in ("horizontal", "vertical"):
                b.set_setting("layout", layout)
                b.wait_for_nodes(1)
                self.assert_fold_markers({5: 1, 10: 1}, layout, placed=layout)
                b.screenshot(SHOTS, f"folded_{layout}")
            for uid in (10, 5):
                self.fold(uid)

    def test_search_previews_commits_and_reveals_without_unfolding_while_typing(self):
        """/ focuses the search field (its / chip gone); typing lists the
        nodes in search.js's ranking, then the keys that match, dims the
        cards that don't match, underlines the matched characters and
        never unfolds: a fold hiding matches underlines its +N. ↓ previews
        a match hidden in a fold (its folded card outlined, nothing
        selected or unfolded); Enter commits it: selected and revealed, and
        the focus leaves the field, so n and N step on and back at once
        (left to the browser before a commit); back in the field, Enter and
        Shift+Enter step too. Enter on a key's result selects the key, and
        on a key in a closed board opens the board, its row in view. Esc
        clears the query from anywhere; in the field it closes the list,
        then clears the query and leaves the field, then clears the
        selection. Ctrl+F focuses the field too. The field never moves:
        typing, selecting, or in the Timeline view."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            try:
                ranking, hidden, box = self._search_types_and_previews(b)
                self._search_commits_and_steps(b, ranking, hidden, box)
                self._search_esc_chain(b)
            finally:
                b.page.evaluate("() => KleinFind.clear()")
                b.clear_selection()
                b.view("tree")
                b.unfold_all()
                b.key("r")

    def _search_types_and_previews(self, b):
        b.page.evaluate("() => document.activeElement?.blur()")
        self.fold(7)                                    # DoorClosed, holding OpenDoor and SmashDoor
        rest = b.find()
        self.assertTrue(rest["chip"] and not rest["focused"], rest)
        self.assertFalse(b.key_acted("n"), "n with no search is the browser's")
        b.key("/")
        self.assertTrue(b.find()["focused"] and not b.find()["chip"], "/ focuses the field")
        cards = {n["uid"] for n in b.nodes()}
        b.page.keyboard.type("door")
        b.next_frame()
        layout = b.page.evaluate("() => rootNodeSnapshot.data")
        ranking = search_ranking(layout, "door")
        self.assertEqual(ranking[:2], [7, 9], "word starts and runs rank first")
        got = b.find()
        nodes = [r["uid"] for r in got["rows"] if "uid" in r]
        keys = [r["key"] for r in got["rows"] if "key" in r]
        self.assertEqual(nodes, ranking)
        self.assertIn("door_open", keys)
        self.assertTrue(all(fuzzy_score("door", k) is not None for k in keys), keys)
        total = len(nodes) + len(keys)
        self.assertEqual((got["count"], got["active"], got["box"]), (f"1/{total}", 0, rest["box"]))
        self.assertEqual({n["uid"] for n in b.nodes()}, cards, "typing never unfolds")
        self.assertIsNone(b.selection())
        on_cards = b.card_search()
        for uid, card in on_cards.items():
            match = uid in ranking
            self.assertEqual(card["match"], "yes" if match or uid == 7 else "no", uid)
            self.assertEqual(card["opacity"], 1 if match or uid == 7 else 0.35, uid)
            self.assertEqual(card["underlined"], 4 if match else 0, uid)
        self.assertTrue(on_cards[7]["hidesMatches"], "the +N hiding OpenDoor and SmashDoor")
        b.screenshot(SHOTS, "search_typed")
        # ↓ to the first match the fold hides: previewed on the folded card.
        hidden = next(i for i, uid in enumerate(ranking) if uid not in cards)
        for _ in range(hidden):
            b.key("ArrowDown")
        b.next_frame()
        self.assertEqual(b.find()["active"], hidden)
        self.assertEqual([u for u, c in b.card_search().items() if c["preview"]], [7])
        self.assertIsNone(b.selection(), "a preview selects nothing")
        self.assertEqual({n["uid"] for n in b.nodes()}, cards, "nor unfolds")
        return ranking, hidden, rest["box"]

    def _search_commits_and_steps(self, b, ranking, i, box):
        b.key("Enter")                                  # commit: select, reveal, leave
        b.settle()
        self.assertEqual(b.selection(), {"kind": "node", "uid": ranking[i]})
        self.assertIn(ranking[i], {n["uid"] for n in b.nodes()}, "committing reveals")
        got = b.find()
        self.assertEqual((got["open"], got["focused"], got["committed"]), (False, False, True),
                         "a commit closes the list and leaves the field")
        b.key("n")
        self.assertEqual(b.selection()["uid"], ranking[i + 1], "n steps on at once")
        b.key("Shift+N")
        self.assertEqual(b.selection()["uid"], ranking[i], "N steps back")
        b.key("/")                                      # back in the field, the query kept
        b.key("Enter")
        self.assertEqual(b.selection()["uid"], ranking[i + 1], "Enter steps on")
        b.key("/")
        b.key("Shift+Enter")
        self.assertEqual(b.selection()["uid"], ranking[i], "Shift+Enter steps back")
        self.assertEqual(b.find()["box"], box, "the inspector open, the field stays")
        b.screenshot(SHOTS, "search_committed")
        b.view("timeline")
        self.assertEqual((b.find()["box"], b.find()["placeholder"]), (box, "Filter"))
        b.view("tree")
        b.key("/")                                      # a key's result: the keyboard's route to it
        b.page.keyboard.type("door_open")
        b.next_frame()
        b.key("Enter")
        sel = b.selection()
        self.assertEqual((sel["kind"], sel.get("key")), ("key", "door_open"), "Enter selects a key")
        # A key in a closed board: committed, its board opens and its row
        # comes into view (a list's reveal, rules §5.3).
        panel = b.blackboard()
        board, key = next((g, k) for g, keys in panel["boards"].items() if not panel["open"][g]
                          for k in sorted(keys))
        b.key("/")
        b.page.keyboard.type(key)
        b.next_frame()
        b.key("Enter")
        try:
            self.assertEqual(b.selection(), {"kind": "key", "board": board, "key": key})
            self.assertTrue(b.blackboard()["open"][board], "its board opens")
            self.assertTrue(b.board_row_in_view(board, key), "its row in view")
        finally:
            b.toggle_board(board)
        b.key("/")
        b.page.keyboard.type("door_open")
        b.next_frame()
        b.key("Enter")

    def _search_esc_chain(self, b):
        sel = b.selection()
        b.key("Escape")
        self.assertEqual((b.find()["query"], b.selection()), ("", sel),
                         "Esc clears the query from anywhere, the selection kept")
        b.key("Control+f")
        b.page.keyboard.type("door")
        b.next_frame()
        self.assertTrue(b.find()["focused"], "Ctrl+F focuses the field")
        self.assertTrue(b.find()["open"], "the list opens with the focus")
        b.key("Escape")
        self.assertEqual((b.find()["open"], b.find()["query"], b.find()["focused"]),
                         (False, "door", True), "Esc closes the list")
        b.key("Escape")
        self.assertEqual((b.find()["query"], b.find()["focused"], b.selection()),
                         ("", False, sel), "Esc clears the query and leaves the field")
        b.next_frame()
        self.assertTrue(all(c["match"] is None and c["opacity"] == 1
                            for c in b.card_search().values()), "nothing dimmed")
        b.key("Escape")
        self.assertIsNone(b.selection(), "then Esc clears the selection")

    def test_click_selects_and_double_click_folds_keeping_the_selection(self):
        """A card's click selects its node and never folds: the card wears
        the selection's ring and shows its −, and the inspector shows its
        name, status, path, type (only when it differs from its name) and
        uid; a path button selects that ancestor. A double-click on a
        container folds or unfolds it and keeps the selection its first
        click replaced; on a leaf it is a click. The fold toggle never
        selects. [ and ] step the cursor to the selected node's previous and
        next change (the Model's). The wheel pans (Shift: sideways) and
        Ctrl+wheel zooms round the pointer; the canvas's − and + zoom one
        such notch round the visible canvas's centre (quick clicks add up),
        stopping (disabled) at the zoom's limits, ⤢ fits as R does, and the group stays clear of
        the inspector, the zoomed strip and the bar. A click on the background clears
        the selection, and Esc clears it before it goes live; an open
        popover (? opens the key sheet) Esc closes first, and a press outside
        it or its rail button closes it too."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            # PickLock has run and finished: changes for [ and ] to find.
            b.page.wait_for_function("kleinDebug().stateAtHead['11']?.from", timeout=15000)
            b.page.mouse.move(5, 5)
            b.key(" ")                                  # paused: the inspector holds still
            b.page.wait_for_function("clock.mode === 'paused'")
            try:
                self._click_and_double_click(b)
                self._step_through_changes(b, gw)
                self._wheel_pans_and_zooms(b)
                self._zoom_buttons(b)
                self._background_and_esc_clear(b)
            finally:
                b.clear_selection()
                b.go_live()
                b.unfold_all()
                b.key("r")

    def assert_selected(self, uid, what):
        """``uid`` is the selection: only its card wears the ring, every
        card is still there (a click never folds), and the inspector shows
        it as the layout says, its cap saying what its card's says."""
        b = self.browser
        self._settled(b)
        self.assertEqual(b.selection(), {"kind": "node", "uid": uid}, what)
        nodes = b.nodes()
        self.assertEqual([n["uid"] for n in nodes if n["selected"]], [uid], what)
        layout = b.page.evaluate("() => rootNodeSnapshot.data")
        node, path = _find_with_path(layout, uid)
        got = b.inspector()
        self.assertIsNotNone(got, what)
        kind = None if node["type"] == node["name"] else node["type"]
        self.assertEqual((got["uid"], got["name"], got["sub"], got["type"], got["path"]),
                         (uid, node["name"], [f"#{uid}", ""], kind, [[a["uid"], a["name"]] for a in path]),
                         what)
        self.assertEqual(got["status"], next(n["label"] for n in nodes if n["uid"] == uid), what)
        return nodes

    def _click_and_double_click(self, b):
        page = b.page
        b.click_card(11)                                # PickLock, a leaf
        self.assert_selected(11, "a leaf clicked")
        b.click_inspector_path(8)                       # tryOpen, in its path
        self.assert_selected(8, "a path button")
        b.screenshot(SHOTS, "selected")
        b.click_card(7)                                 # DoorClosed, a container
        self.assertEqual(len(self.assert_selected(7, "a container clicked")), 13, "it folded")
        page.mouse.move(5, 5)
        page.wait_for_function(
            "(" + FOLD_MARKERS + ")().cards.find(c => c.uid === 7).toggle === 1", timeout=5000)
        camera = b.camera()
        b.click_card(4, double=True)                    # the Fallback: folds, 7 stays selected
        self._settled(b)
        self.assertEqual(b.selection(), {"kind": "node", "uid": 7}, "the double-click's selection")
        self.assertEqual(b.camera(), camera, "a double-click never zooms")
        self.assert_fold_markers({4: 8}, "a double-click folds")
        b.click_card(4, double=True)
        self._settled(b)
        self.assertEqual(len(b.nodes()), 13, "a second double-click unfolds")
        self.assert_selected(7, "the double-clicks kept the selection")
        b.click_card(13, double=True)                   # a leaf: as a click
        self.assert_selected(13, "a leaf double-clicked")
        box = page.evaluate(TOGGLE_BOX, 4)["knob"]
        knob = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        for what in ("the toggle folds", "the +N unfolds"):
            page.mouse.click(*knob)
            self._settled(b)
            self.assertEqual(b.selection(), {"kind": "node", "uid": 13}, what)
        self.assertEqual(len(b.nodes()), 13)

    def _step_through_changes(self, b, gw):
        """[ twice, then ]: each stop is a change of PickLock's in the
        Model, the latest before the cursor, then the first after it."""
        b.click_card(11)
        self.assert_selected(11, "PickLock")
        pos = "() => { const p = KleinCursor.cursorPos(clock, performance.now(), shownRecording());" \
              " return [p.seg, p.seq, clock.mode]; }"
        seg, start, _mode = b.page.evaluate(pos)
        stops = []
        for key in ("[", "[", "]"):
            self.assertTrue(b.key_acted(key), key)
            stops.append(b.page.evaluate(pos))
        changes = Model(gw.require_debug_state()).changes(seg, 11)
        first = max(c for c in changes if c < start)
        second = max(c for c in changes if c < first)
        self.assertEqual(stops, [[seg, first, "paused"], [seg, second, "paused"],
                                 [seg, first, "paused"]])
        self.assert_selected(11, "stepping keeps the selection")

    def _empty_spot(self, b):
        """A point on the canvas's background, left of the tree."""
        at = b.page.evaluate("() => [sidebarWidth() + 40, visibleViewport().top + 20]")
        self.assertTrue(b.on_canvas_background(at), at)
        return at

    def _wheel_pans_and_zooms(self, b):
        at = self._empty_spot(b)
        for what, kwargs, dx, dy in (("the wheel pans", {"dy": 100}, 0, -100),
                                     ("Shift+wheel pans sideways",
                                      {"dy": 100, "modifier": "Shift"}, -100, 0)):
            before = b.camera()
            b.wheel(at, **kwargs)
            after = b.camera()
            self.assertAlmostEqual(after["x"] - before["x"], dx, delta=0.5, msg=what)
            self.assertAlmostEqual(after["y"] - before["y"], dy, delta=0.5, msg=what)
            self.assertEqual(after["k"], before["k"], what)
        before = b.camera()
        b.wheel(at, dy=-100, modifier="Control")
        after = b.camera()
        self.assertGreater(after["k"], before["k"] * 1.05, "Ctrl+wheel zooms in")
        for i in (0, 1):                                # round the pointer
            self.assertAlmostEqual((at[i] - before["xy"[i]]) / before["k"],
                                   (at[i] - after["xy"[i]]) / after["k"], delta=0.5)
        # A touchpad's steps zoom in proportion to their size, with no jump
        # between small and larger ones; a flick zooms no more than a notch.
        factors = {}
        for dy in (-39, -41, -400):
            before = b.camera()["k"]
            b.wheel(at, dy=dy, modifier="Control")
            factors[dy] = math.log(b.camera()["k"] / before)
        self.assertAlmostEqual(factors[-41] / factors[-39], 41 / 39, delta=0.05,
                               msg="Ctrl+wheel zooms smoothly")
        self.assertLessEqual(factors[-400], factors[-41] * 2, "a flick zooms one even step")

    def _zoom_buttons(self, b):
        zoom = b.zoom_buttons()
        self.assertEqual([zoom[n]["title"] for n in ("out", "fit", "in")],
                         ["Zoom out Ctrl+wheel", "Fit R", "Zoom in Ctrl+wheel"])
        self._assert_zoom_clear(zoom, "inspector", "with the inspector open")
        b.screenshot(SHOTS, "zoom-buttons")
        b.key("r")
        self._settled(b)
        fitted = b.camera()
        at = self._empty_spot(b)
        b.wheel(at, dy=-400, modifier="Control")        # one capped notch
        notch = math.log(b.camera()["k"] / fitted["k"])
        centre = "() => { const v = visibleViewport(), t = d3.zoomTransform(svg.node());" \
                 " return t.invert([v.left + v.width / 2, v.top + v.height / 2]); }"
        for name, sign in (("in", 1), ("out", -1)):
            before, point = b.camera()["k"], b.page.evaluate(centre)
            b.click_zoom(name)
            self._settled(b)
            self.assertAlmostEqual(math.log(b.camera()["k"] / before), sign * notch, delta=1e-6,
                                   msg=f"{name}: one notch")
            for i in (0, 1):
                self.assertAlmostEqual(b.page.evaluate(centre)[i], point[i], delta=0.5,
                                       msg=f"{name}: round the centre")
        before = b.camera()["k"]
        b.click_zoom("in")
        b.click_zoom("in")                              # mid-flight: adds up
        self._settled(b)
        self.assertAlmostEqual(math.log(b.camera()["k"] / before), 2 * notch, delta=1e-6,
                               msg="two quick clicks: two notches")
        # Less than a notch from each limit, a step stops at it and its
        # button is disabled; the other one is not.
        lo, hi = b.page.evaluate("() => zoomBehavior.scaleExtent()")
        for name, other, limit, near in (("in", "out", hi, hi / 1.1), ("out", "in", lo, lo * 1.1)):
            b.page.evaluate("(k) => zoomBehavior.scaleTo(svg, k)", near)
            self.assertFalse(b.zoom_buttons()[name]["disabled"], f"{name}: short of the limit")
            b.click_zoom(name)
            self._settled(b)
            self.assertAlmostEqual(b.camera()["k"], limit, delta=1e-9, msg=f"{name}: the limit")
            zoom = b.zoom_buttons()
            self.assertEqual((zoom[name]["disabled"], zoom[other]["disabled"]), (True, False), name)
        b.click_zoom("fit")
        self._settled(b)
        for c in "xyk":
            self.assertAlmostEqual(b.camera()[c], fitted[c], delta=1e-6, msg="⤢ fits as R does")
        b.clear_selection()
        b.next_frame()
        self._assert_zoom_clear(b.zoom_buttons(), None, "with the inspector closed")

    def _assert_zoom_clear(self, zoom, expected, what):
        """The zoom group is drawn inside the window and overlaps none of
        the inspector (when open), the zoomed strip and the bar."""
        self.assertIsNotNone(zoom["box"], what)
        if expected:
            self.assertIsNotNone(zoom["clear"][expected], what)
        g = zoom["box"]
        self.assertLess(g["right"], self.browser.page.evaluate("innerWidth"), what)
        for name, other in zoom["clear"].items():
            if other is None:
                continue
            apart = (g["right"] <= other["left"] or other["right"] <= g["left"]
                     or g["bottom"] <= other["top"] or other["bottom"] <= g["top"])
            self.assertTrue(apart, f"{what}: over the {name}")

    def _background_and_esc_clear(self, b):
        b.click_card(11)
        self.assert_selected(11, "selected again")
        b.page.mouse.click(*self._empty_spot(b))
        self._settled(b)
        self.assertIsNone(b.selection(), "a click on the background clears it")
        self.assertIsNone(b.inspector(), "and closes the inspector")
        self.assertEqual([n["uid"] for n in b.nodes() if n["selected"]], [])
        b.click_card(11)
        self.assert_selected(11, "selected for Esc")
        self.assertTrue(b.key_acted("?"))
        self.assertEqual(b.popover(), "keys", "? opens the key sheet")
        self.assertTrue(b.key_acted("Escape"))
        self.assertIsNone(b.popover(), "Esc closes the popover first")
        self.assertEqual(b.selection(), {"kind": "node", "uid": 11}, "and only the popover")
        for close in ("its button", "a press outside"):
            b.toggle_popover("settings")
            self.assertEqual(b.popover(), "settings", close)
            if close == "its button":               # beside its button, after a resize too
                size = b.page.viewport_size
                b.page.set_viewport_size({"width": size["width"], "height": size["height"] - 120})
                b.next_frame()
                boxes = b.popover_boxes()
                b.page.set_viewport_size(size)
                self.assertAlmostEqual(boxes["popover"]["bottom"], boxes["button"]["bottom"], delta=1)
                self.assertAlmostEqual(boxes["popover"]["left"], boxes["button"]["right"] + 8, delta=1)
                b.toggle_popover("settings")
            else:                                   # (the background: it clears too)
                b.page.mouse.click(*self._empty_spot(b))
            self.assertIsNone(b.popover(), close)
        b.click_card(11)
        self.assert_selected(11, "selected for Esc again")
        self.assertTrue(b.key_acted("Escape"))
        self._settled(b)
        self.assertIsNone(b.selection(), "Esc clears the selection next")
        self.assertIsNone(b.inspector(), "and closes the inspector")
        self.assertEqual(b.page.evaluate("() => clock.mode"), "paused", "and stays paused")
        self.assertTrue(b.key_acted("Escape"))
        b.page.wait_for_function("clock.mode === 'live'", timeout=5000)
        self.assertFalse(b.key_acted("Escape"), "live with nothing selected: Esc has nothing to do")

    def test_subtrees_open_folded_and_v_folds_down_to_what_ran(self):
        """A new tree that fits the canvas with readable names opens
        unfolded. One that doesn't opens with every SubTree card folded,
        nested ones too (in the horizontal layout only the innermost): only
        the cards outside subtrees and the SubTree cards show, each marking
        what it hides and standing for it in the hover links (a key remapped
        through both subtrees included). Unfolding the outer subtree shows
        the inner one still folded. With the root folded, V (live: over the
        zoomed-in strip's last window, 30 s, laps of the fetch) gives cards
        to exactly the nodes that ran and their ancestors, folds every other
        container (open ones too), and refits the camera; a second V changes
        nothing, the camera included. Paused, with a 200 ms window round
        the drive to the shelf, V opens less: what ran in that window
        (Model.ran_in). The recording alone is enough: on a redrawn tree
        with nothing painted, V does the same."""
        with MockTarget(tree="nested") as robot, \
             GatewayProbe(robot.port, poll_interval=0.05, debug=True) as gw:
            b = self._open(gw, "recording", unfold=False)
            b.wait_for_nodes(1)
            layout = b.page.evaluate("() => rootNodeSnapshot.data")
            self.assertEqual(self.card_uids(), set(range(1, 21)), "a fitting tree opens unfolded")
            self.assert_fold_markers({}, "fits")
            try:
                self._too_small_and_v(b, layout, gw)
            finally:
                b.page.set_viewport_size({"width": self.VIEWPORT[0], "height": self.VIEWPORT[1]})

    def _redraw(self, b, layout=None):
        """The tree drawn as new (its first folds), its cards settled."""
        if layout:
            b.set_setting("layout", layout)
        b.page.evaluate("() => showTree(rootNodeSnapshot.data)")
        b.wait_for_nodes(1)

    def _too_small_and_v(self, b, layout, gw):
        """The rest of test_subtrees_open_folded_…, in a window too small for
        the nested tree."""
        b.page.set_viewport_size({"width": 1000, "height": 500})
        self._redraw(b, "horizontal")
        self.assert_fold_markers({8: 6}, "horizontal: the innermost folded")
        self._redraw(b, "vertical")
        cards, folds = opened_folds(layout)
        self.assertEqual(folds, {4: 12})
        self.assertEqual(self.card_uids(), cards)
        self.assert_fold_markers(folds, "on load")
        self.assert_hover_links(layout, opened_folded=tuple(folds))
        self.fold(4)
        self.assertEqual(self.card_uids(), cards | {5, 6, 7, 8, 15, 16})
        self.assert_fold_markers({8: 6}, "the outer subtree unfolded")
        # DeliverItem is the fetch's last step: once it ran, all of it has.
        b.page.wait_for_function("(e => e.status !== 'IDLE' || e.from)"
                                 "(kleinDebug().stateAtHead['20'])", timeout=10000)
        ran = {uid for _d, status, _bb in mock_robot.NESTED.timeline for uid in status}
        self.fold(layout["uid"])
        b.settle()
        camera = self.camera()
        cards, folds = ran_folds(layout, ran)
        self.assertEqual(folds, {13: 1, 15: 1, 17: 2})
        self._v_twice(b, cards, folds, camera, "live")
        # Paused while the robot drives to the shelf (MoveTo running), a
        # 200 ms window round it: less ran there.
        model = Model(gw.require_debug_state())
        seg = max(model.segments)
        start, records = model.segments[seg]
        drives = [(q, t) for q, (t, uid, status) in enumerate(records, start["start_seq"] + 1)
                  if uid == 6 and status == 1]
        seq, t = drives[len(drives) // 2]           # one well inside what is kept
        b.page.evaluate("([seg, seq, t]) => { seek(KleinCursor.pause(seg, seq));"
                        " KleinWindow.set(t + 100000, 200000); }", [seg, seq, t])
        b.settle()
        window = b.page.evaluate("strips.zoomed.range()")
        self.assertEqual(window, [t - 100_000, t + 100_000])
        narrow = model.ran_in(seg, *window)
        self.assertLess(narrow, ran)
        cards, folds = ran_folds(layout, narrow)
        self._v_twice(b, cards, folds, self.camera(), "a 200 ms window")
        b.go_live()
        self.set_span(30_000_000)
        cards, folds = ran_folds(layout, ran)
        self._v_twice(b, cards, folds, self.camera(), "live again, a 30 s window")
        # The recording alone: the tree redrawn (what the cards showed
        # is forgotten) and nothing painted since, V still knows it all.
        b.page.evaluate("() => { window.__paint = paintStatus; paintStatus = () => {};"
                        " showTree(rootNodeSnapshot.data); }")
        b.wait_for_nodes(1)
        b.page.keyboard.press("v")
        b.wait_for_nodes(1)
        self.assertEqual(self.card_uids(), cards, "V from the recording alone")
        b.page.evaluate("() => { paintStatus = __paint; }")

    def _v_twice(self, b, cards, folds, camera, what):
        """V gives cards to ``cards`` and folds ``folds``, refitting the
        camera (from ``camera``); a second V changes nothing."""
        for press in ("V", "V again"):
            b.page.keyboard.press("v")
            b.wait_for_nodes(1)
            b.settle()
            self.assertEqual(self.card_uids(), cards, f"{what}: {press}")
            self.assert_fold_markers(folds, f"{what}: {press}")
            if press == "V":
                self.assertNotEqual(self.camera(), camera, f"{what}: the camera refits")
                camera = self.camera()
            self.assertEqual(self.camera(), camera, f"{what}: {press}")

    def camera(self):
        return self.browser.page.evaluate(
            "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')")

    def assert_fold_markers(self, want, what, placed=None):
        """Exactly the cards of ``want``'s uids show +N, each hiding as many
        nodes as it says and matching ``fold_summary`` for the state painted
        (read in the same task): its count, its ring (the most urgent hidden
        status), its pulse (while a Running node hides in it, live only) and
        its tooltip. ``placed``, the layout ("vertical" or "horizontal") to check
        the +N's places in: none overlaps another card, and each starts at
        its own card's out-edge (below it vertical, right of it horizontal),
        centred on it."""
        got = self.browser.page.evaluate(FOLD_MARKERS)
        live = self.browser.page.evaluate("() => clock.mode === 'live'")
        cards = {c["uid"]: c for c in got["cards"]}
        shown = {uid for uid, c in cards.items() if c["marker"]}
        self.assertEqual(shown, set(want), what)
        for uid, count in want.items():
            with self.subTest(what, card=uid):
                m, card = cards[uid]["marker"], cards[uid]["card"]
                oracle = fold_summary(got["layout"], got["displayed"], uid)
                self.assertEqual(oracle["count"], count)
                self.assertEqual(m["count"], f"+{count}")
                self.assertEqual(m["ring"], oracle["worst"])
                self.assertEqual(m["pulse"] == "klein-pill-pulse",
                                 live and bool(oracle["running"]), m["pulse"])
                self.assertEqual(m["title"], oracle["title"])
                if placed:
                    self.assert_marker_placed(m["box"], card, cards, uid, placed)

    def assert_toggle_clicks(self, uid):
        """On the unfolded tree: ``uid``'s "−" shows only while its card is
        hovered; a mouse click on it folds the card, one on its +N unfolds
        it, each exactly once; Alt changes nothing (no Alt+click gesture)."""
        page = self.browser.page
        box = page.evaluate(TOGGLE_BOX, uid)
        def shown(opacity, what):                   # once its 100 ms fade has run
            page.wait_for_function(
                "([u, o]) => (" + FOLD_MARKERS + ")().cards.find(c => c.uid === u).toggle === o",
                arg=[uid, opacity], timeout=5000)
            got = {c["uid"]: c["toggle"] for c in page.evaluate(FOLD_MARKERS)["cards"]}[uid]
            self.assertEqual(got, opacity, what)

        page.mouse.move(5, 5)
        shown(0, "the − shows only on hover")
        page.mouse.move(box["card"]["x"] + 10, box["card"]["y"] + 10)
        shown(1, "hovered, the card shows its −")
        knob = (box["knob"]["x"] + box["knob"]["width"] / 2,
                box["knob"]["y"] + box["knob"]["height"] / 2)
        page.mouse.click(*knob)
        self.browser.wait_for_nodes(1)
        self.assertEqual(len(self.browser.nodes()), 1, "the toggle folded the tree once")
        page.mouse.click(*knob)                     # the +N, in the same spot
        self.browser.wait_for_nodes(13)
        self.assertEqual(len(self.browser.nodes()), 13, "the +N unfolded it once")
        page.keyboard.down("Alt")
        page.mouse.click(*knob)
        page.keyboard.up("Alt")
        self.browser.wait_for_nodes(1)
        self.assertEqual(len(self.browser.nodes()), 1, "Alt+click folds just this card")
        page.mouse.click(*knob)
        self.browser.wait_for_nodes(13)
        page.mouse.move(5, 5)

    def assert_marker_placed(self, box, card, cards, uid, layout):
        """A marker's ``box`` starts at its ``card``'s out-edge in ``layout``,
        centred on it, and overlaps no other of ``cards``."""
        vertical = layout == "vertical"
        edge, start, across = (("bottom", "top", ("left", "right")) if vertical
                               else ("right", "left", ("top", "bottom")))
        self.assertAlmostEqual(box[start], card[edge], delta=2, msg="starts at the card's edge")
        self.assertAlmostEqual(sum(box[k] for k in across) / 2, sum(card[k] for k in across) / 2,
                               delta=1, msg="centred on the card")
        for other, c in cards.items():
            o = c["card"]
            overlap = (box["left"] < o["right"] and o["left"] < box["right"]
                       and box["top"] < o["bottom"] and o["top"] < box["bottom"])
            self.assertFalse(overlap and other != uid, f"overlaps the card of {other}")


class BlackboardAndInspectorTest(_RenderCase):
    """The Blackboard panel's change marks, the hover links between keys and
    cards, and what the inspector says of a node or a key."""

    # -- blackboard change marks ---------------------------------------- #
    def _watch_marks(self, b, gw, seconds):
        """The watched MainTree rows as each blackboard paint left them, for
        ``seconds`` and until mission_phase has changed at a moment the Model
        says it is not streaming (at a fast poll the mission runs fast, and
        a stretch of its changes can all be streaming):
        ``({key: [(ms, text, classes, background, seg, tChange, frames' tLast)]}, Model)``."""
        b.page.evaluate(_WATCH_MARKS)
        deadline = time.monotonic() + seconds + 20
        while time.monotonic() < deadline:
            b.page.wait_for_timeout(250)
            log = b.page.evaluate("() => window.__bbMarks")
            if not log or log[-1][0] - log[0][0] < seconds * 1000:
                continue
            model = Model(gw.require_debug_state())
            rows = {}
            for ms, key, *rest in log:
                rows.setdefault(key, []).append((ms, *rest))
            if any(recent < BB_STREAMING for *_x, recent in self._phase_changes(rows, model)):
                break
        return rows, model

    @staticmethod
    def _phase_changes(rows, model):
        """mission_phase's painted changes as ``(classes, tChange, recent)``,
        with the Model's count of changes in the 3 s up to it."""
        phase = rows.get("mission_phase", [])
        return [(cls, t, model.bb_change(seg, "MainTree", "mission_phase", t)[1])
                for (_m, a, *_r), (_n, text, cls, _bg, seg, t, _s) in zip(phase, phase[1:])
                if a != text and t is not None]

    def test_blackboard_changes_are_marked_softly_live(self):
        """Live: a key that changes at every sample (tick, robot_position)
        settles into the steady streaming mark within 3 s and never fades
        again; mission_phase fades in on each change the Model says is not
        streaming, and has the streaming mark on the others; no mark fills the
        row. With reduced motion nothing fades: a change is marked statically
        instead."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            b.page.wait_for_function("bbGroupEls.MainTree && bbGroupEls.MainTree.rows.mission_phase")
            for motion, fade in (("no-preference", "fresh"), ("reduce", "changed")):
                with self.subTest(motion=motion):
                    b.page.emulate_media(reduced_motion=motion)
                    rows, model = self._watch_marks(b, gw, 3.5)
                    start = rows["tick"][0][0]
                    for key in ("tick", "robot_position"):
                        after = [cls for ms, _t, cls, *_r in rows[key] if ms > start + 3000]
                        self.assertTrue(after and all("streaming" in cls for cls in after), key)
                        self.assertFalse(any("fresh" in cls or "changed" in cls
                                             for cls in after), key)
                    changes = self._phase_changes(rows, model)
                    self.assertTrue(any(recent < BB_STREAMING for *_x, recent in changes),
                                    changes)
                    for cls, t, recent in changes:
                        if recent < BB_STREAMING:
                            self.assertIn(fade, cls, (t, recent))
                        else:
                            self.assertIn("streaming", cls, (t, recent))
                            self.assertNotIn(fade, cls, (t, recent))
                    if motion == "reduce":
                        self.assertFalse(any("fresh" in r[2] for r in sum(rows.values(), [])))
                    self.assertEqual({r[3] for r in sum(rows.values(), [])},
                                     {"rgba(0, 0, 0, 0)"})
            b.page.emulate_media(reduced_motion="no-preference")
            if SHOTS_ON:
                b.page.wait_for_function("!document.querySelector('#bb-panel [data-fresh]')",
                                         timeout=15000)
                b.screenshot("blackboard", "streaming")
                b.page.wait_for_function(
                    "bbGroupEls.MainTree.rows.mission_phase.row.hasAttribute('data-fresh')",
                    timeout=15000)
                b.screenshot("blackboard", "fresh_live")

    def test_marks_age_out_once_the_blackboard_goes_quiet(self):
        """Recording or not: once the blackboard stops changing, a key that
        streamed loses its streaming mark within BB_RECENT and a sample,
        with no further change to repaint for; then the panel, holding no
        mark, is not repainted at all."""
        for source, args in (("recording", []), ("frames", ["--record-buffer", "0"])):
            with self.subTest(source), QuietBoardMock() as robot, \
                    GatewayProbe(robot.port, extra_args=args, poll_interval=0.05) as gw:
                page = self._open(gw, source).page
                page.wait_for_function(
                    "bbGroupEls.MainTree?.rows.tick?.row.dataset.mark === 'streaming'",
                    timeout=15000)
                robot.quiet()
                page.wait_for_function(
                    "!document.querySelector('#bb-panel [data-mark]')",
                    timeout=6000)
                paints = page.evaluate("() => boardPaints")
                page.wait_for_timeout(1500)
                self.assertEqual(page.evaluate("() => boardPaints"), paints)

    def test_a_change_in_a_closed_board_does_not_fade_on_opening(self):
        """A key that changed while its board was closed is old news by the
        time the board opens (2 s on): nothing fades then."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            page = b.page
            page.wait_for_function("bbGroupEls.MainTree && bbGroupEls.MainTree.rows.mission_phase")
            page.evaluate("() => { const g = bbGroupEls.MainTree;"
                          " if (!g.body.hidden) g.toggle.click();"
                          " window.__closedAt = Object.fromEntries(Object.entries(g.rows)"
                          ".map(([k, r]) => [k, r.tChange])); }")
            page.wait_for_function(
                "Object.entries(bbGroupEls.MainTree.rows).some(([k, r]) =>"
                " r.tChange !== window.__closedAt[k] && r.row.dataset.mark !== 'streaming')",
                timeout=20000)
            page.wait_for_timeout(2000)
            fading = page.evaluate("() => { const g = bbGroupEls.MainTree; g.toggle.click();"
                                   " return [...g.body.querySelectorAll('[data-fresh]')]"
                                   ".map(r => r.firstChild.textContent); }")
            self.assertEqual(fading, [])

    def test_paused_on_the_ruler_the_marks_are_the_models_fresh_keys(self):
        """Paused by the Timeline ruler at 20 moments of a run long enough for
        keys to stream, the static marks are exactly the keys the Model calls
        fresh and nothing fades. Half the moments are just after a change of a
        key with exactly BB_STREAMING changes in the last 3 s: streaming, so
        unmarked."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            page = b.page
            b.view("timeline")
            b.go_live()
            page.wait_for_function("KleinTimeline.debug().t1 - recordingStore.recording"
                                   ".segments.at(-1).bb.tStart > 8e6", timeout=15000)
            model = Model(gw.require_debug_state())
            e = model.state["blackboard"][-1]
            tl = page.evaluate("() => KleinTimeline.debug()")
            lo, hi = max(tl["t0"], e["t_start"]), model.state["head"] - 100_000
            edges = sorted({c[0] + 200_000 for c in e["changes"] if lo < c[0] + 200_000 < hi
                            and model.bb_change(e["seg"], c[1], c[2], c[0] + 200_000)[1]
                            == BB_STREAMING})
            self.assertTrue(edges, "no change with exactly BB_STREAMING recent ones")
            rng = random.Random(5)
            times = rng.sample(edges, min(10, len(edges)))
            times += [rng.uniform(lo, hi) for _ in range(20 - len(times))]
            ruler = page.locator("#tl-ruler").bounding_box()
            for t in times:
                tl = page.evaluate("() => KleinTimeline.debug()")
                page.mouse.click(tl["left"] + (t - tl["t0"]) * tl["width"] / tl["span"],
                                 ruler["y"] + ruler["height"] / 2)
                b.next_frame()
                v = page.evaluate(_PAUSED_MARKS)
                with self.subTest(t=v["t"]):
                    self.assertEqual((v["mode"], v["fading"]), ("paused", 0))
                    fresh = model.bb_fresh(v["seg"], v["t"])
                    self.assertEqual({tuple(m) for m in v["marked"]}, fresh)
            b.go_live()

    # -- hover links ----------------------------------------------------- #
    def test_hovering_links_keys_and_cards(self):
        """Every key row and card; then again with DoorClosed folded inside
        the folded Fallback: PickLock (under both) is outlined on the
        Fallback, the outermost, which also hides a reader (IsDoorClosed)
        and a writer (DoorClosed) of door_open. A hovered card folded by its
        toggle marks the keys it now hides too. Paused, each card with
        ports, selected, lists them in the inspector as written, a
        pointer's with the value its binding's entry holds at that moment
        (the Model's, printed as the panel prints it); then keys are
        selected (``_keys_in_the_inspector``)."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            b.page.wait_for_function("bbGroupEls['DoorClosed::7']"
                                     " && bbGroupEls['DoorClosed::7'].rows.lock_status")
            # door_open has changed twice, for [ to step back over.
            b.page.wait_for_function(
                "(shownRecording().segments.at(-1).bb.keys.get('MainTree\\u0000door_open')"
                "?.ts.length ?? 0) >= 3", timeout=30000)
            layout = b.page.evaluate("() => rootNodeSnapshot.data")
            self.assert_hover_links(layout)
            roles = links(layout, folded=(7, 4))[0]
            self.assertEqual(roles[("DoorClosed::7", "lock_status")], {4: "write"})
            self.assertEqual(roles[("MainTree", "door_open")], {2: "write", 4: "write"})
            self.assert_hover_links(layout, folded=(7, 4))
            page = b.page
            page.evaluate(CARD_EVENT, [4, "mouseenter"])
            self.fold(4)                                    # still hovered
            linked = {tuple(r) for r in page.evaluate(LINKS)["linked"]}
            self.assertEqual(linked, links(layout, folded=(4,))[1][4])
            self.fold(4)
            page.evaluate(CARD_EVENT, [4, "mouseleave"])
            self._ports_in_the_inspector(b, gw, layout)

    def _ports_in_the_inspector(self, b, gw, layout):
        """The rest of test_hovering_links_keys_and_cards: the ports."""
        b.page.mouse.move(5, 5)
        b.key(" ")
        b.page.wait_for_function("clock.mode === 'paused'")
        try:
            seg, t = b.page.evaluate("() => { const p = KleinCursor.cursorPos(clock,"
                                     " performance.now(), shownRecording()); return [p.seg, p.t]; }")
            summaries = b.value_summaries(Model(gw.require_debug_state()).bb_at(seg, t) or {})
            resolved = 0
            for node in _nodes(layout):
                if not node.get("ports"):
                    continue
                with self.subTest(ports=node["name"]):
                    b.click_card(node["uid"])
                    self._settled(b)
                    want = _ports(node, summaries)
                    resolved += sum(value is not None for _port, value, _text in want)
                    self.assertEqual(b.inspector()["ports"], want)
            self.assertGreaterEqual(resolved, 3, "pos, door_open and goal have values")
            self._keys_in_the_inspector(b, gw, layout, seg, t)
        finally:
            b.clear_selection()
            b.go_live()

    def _keys_in_the_inspector(self, b, gw, layout, seg, t):
        """The rest of test_hovering_links_keys_and_cards, paused at (seg,
        t): the panel's one header counts the keys. A key row's click
        selects the key and never expands the row; the inspector shows its
        value as the panel prints it, the value's fields (none for a plain
        one), its board as the panel names it (the full path in the
        tooltip) and its writers and readers, which the canvas outlines
        (solid, dashed) while it is selected. [ and ] step to its changes
        in the Model; a writer's click selects that node; Esc clears a
        key."""
        model = Model(gw.require_debug_state())
        roles = links(layout)[0]
        summaries = b.value_summaries(model.bb_at(seg, t) or {})
        panel = b.blackboard()
        self.assertEqual((panel["title"], panel["count"]),
                         ("Blackboard", str(sum(len(keys) for keys in panel["boards"].values()))))
        for board, key, label, fields in (("MainTree", "target_pose", "MainTree", True),
                                          ("DoorClosed::7", "lock_status", "DoorClosed", False)):
            with self.subTest(key=key):
                b.click_key(board, key)
                self.assertEqual(b.selection(), {"kind": "key", "board": board, "key": key})
                self.assertEqual(b.board_row(board, key).bounding_box()["height"], 22,
                                 "a click never expands the row")
                self.assertEqual(b.blackboard()["selected"], [board, key])
                got, want = b.inspector(), roles.get((board, key), {})
                self.assertEqual((got["kind"], got["name"], got["sub"], got["value"]),
                                 ("key", key, [label, board], summaries[board][key]))
                self.assertEqual(bool(got["detail"]), fields, got["detail"])
                self.assertEqual((sorted(got["writers"]), sorted(got["readers"])),
                                 (sorted(u for u, r in want.items() if r == "write"),
                                  sorted(u for u, r in want.items() if r == "read")))
                b.page.mouse.move(5, 5)     # off the row: the selection outlines, not a hover
                cards = {uid: role for uid, role, _dash in b.page.evaluate(LINKS)["cards"] if role}
                self.assertEqual(cards, want, "the selected key's writers and readers, outlined")
        b.click_key("MainTree", "door_open")
        pos = "() => { const p = KleinCursor.cursorPos(clock, performance.now(), shownRecording());" \
              " return [p.seg, p.t, clock.mode]; }"
        first = model.key_change(seg, "MainTree", "door_open", t, -1)
        second = model.key_change(seg, "MainTree", "door_open", first, -1)
        stops = []
        for key in ("[", "[", "]"):
            self.assertTrue(b.key_acted(key), key)
            stops.append(b.page.evaluate(pos))
        self.assertEqual(stops, [[seg, first, "paused"], [seg, second, "paused"],
                                 [seg, first, "paused"]])
        self.assertTrue(b.inspector()["steps"][0], "◀ steps back to the second")
        self.assertEqual(b.selection(), {"kind": "key", "board": "MainTree", "key": "door_open"})
        b.click_key("DoorClosed::7", "lock_status")
        b.screenshot(SHOTS, "key_selected")
        uid = next(u for u, r in roles[("DoorClosed::7", "lock_status")].items() if r == "write")
        b.click_inspector_link(uid)
        self.assertEqual((b.selection(), b.inspector()["uid"]), ({"kind": "node", "uid": uid}, uid))
        b.click_key("DoorClosed::7", "lock_status")
        self.assertTrue(b.key_acted("Escape"))
        b.next_frame()
        self.assertEqual((b.selection(), b.inspector(), b.blackboard()["selected"]),
                         (None, None, None), "Esc clears a key")

    # -- the inspector's activity ---------------------------------------- #
    def test_the_inspector_shows_activity_and_facts_at_the_cursor(self):
        """Paused, a node's strip is its Timeline row over the window with a
        pin per failure and the cursor line, the facts under it the Model's
        (``node_facts``): running, at a failure (a press on its pin goes
        exactly there, the pin current, the ports what the node saw then)
        and idle; a press elsewhere puts the cursor there; ‹ › step to its
        changes. A key's strip is a sparkline (a number), labelled segments
        (a string) or change ticks (an object), its facts the Model's
        (``key_facts``) and its writers' and readers' marks what their cards
        say. The panel stays a full-height column, and shows all it holds."""
        with self.shared() as gw:
            b = self._open(gw, "recording")
            # A whole lap: the Sequence (1) has finished and gone idle.
            b.page.wait_for_function("kleinDebug().stateAtHead['1']?.from", timeout=30000)
            b.page.mouse.move(5, 5)
            b.key(" ")
            b.page.wait_for_function("clock.mode === 'paused'")
            try:
                model = Model(gw.require_debug_state())
                layout = b.page.evaluate("() => rootNodeSnapshot.data")
                self._node_activity(b, model, layout)
                self._key_activity(b, model)
            finally:
                b.clear_selection()
                b.go_live()

    _CURSOR = ("() => { const p = KleinCursor.cursorPos(clock, performance.now(), shownRecording());"
               " const w = KleinWindow.get(); return [p.seg, p.seq, p.t, w.t0, w.t1]; }")

    @staticmethod
    def _column_end(b):
        """Where the inspector's column ends in the Tree view: on the
        zoomed-in strip, above the bar."""
        return b.zoom_buttons()["clear"]["zoomed"]["y"]

    def _seek(self, b, t):
        b.page.evaluate("(t) => seek(KleinCursor.pauseAt(shownRecording(), t))", t)
        b.next_frame()

    def assert_node_activity(self, b, model, uid, what):
        """The selected node's strip and facts at the cursor, as the Model
        says; returns (seg, seq, t, the inspector)."""
        seg, seq, t, t0, t1 = b.page.evaluate(self._CURSOR)
        got = b.inspector()
        want = model.node_facts(seg, uid, seq, t, t0, t1)
        counts = [want["ok"], want["bad"]] if want["ok"] or want["bad"] else None
        self.assertEqual(got["facts"], {"lead": want["lead"], "counts": counts}, what)
        strip = got["strip"]
        tree = model.segments[seg][0]["layout_id"]        # its row joins the segments of its tree
        fails = [iv[0] for s, _records in model.segments.values() if s["layout_id"] == tree
                 for iv in model.intervals(s["id"], uid, t0, t1)[1:] if iv[2] == 3]
        self.assertEqual((strip["kind"], strip["t0"], strip["t1"]), ("node", t0, t1), what)
        self.assertEqual(sum(1 for shape, _s in strip["shapes"] if shape == "pin"), len(fails), what)
        self.assertEqual(strip["current"], t in fails, what)
        self.assertAlmostEqual(strip["cursor"], (t - t0) * strip["box"]["width"] / (t1 - t0), delta=0.6)
        self.assertTrue(got["fits"], f"{what}: all of it shown")
        self.assertEqual(got["box"]["bottom"], self._column_end(b), f"{what}: down to the bar")
        return seg, seq, t, got

    def _node_activity(self, b, model, layout):
        seg, _seq, t, t0, _t1 = b.page.evaluate(self._CURSOR)
        t0 = max(t0, model.segments[seg][0]["t_begin"])     # the window's recorded part
        ivs = model.intervals(seg, 11, t0, t)
        script = model.intervals(seg, 2, t0, t)
        run = max((iv for iv in ivs if iv[2] == 1), key=lambda iv: iv[1] - iv[0])
        b.select(11)
        with self.subTest("running"):
            self._seek(b, (run[0] + run[1]) // 2)
            got = self.assert_node_activity(b, model, 11, "running")[3]
            self.assertTrue(got["facts"]["lead"].startswith("Running "), got["facts"])
            self.assertEqual(got["sub"], ["#11", ""])
        with self.subTest("a press on a pin: at the failure"):
            fail = next(iv[0] for iv in reversed(ivs) if iv[2] == 3)
            b.click_inspector_strip(fail)
            seg, _seq, t, got = self.assert_node_activity(b, model, 11, "failed")
            self.assertEqual(t, fail, "exactly on the failure")
            self.assertTrue(got["facts"]["lead"].startswith("Failure after "), got["facts"])
            node = _find_with_path(layout, 11)[0]
            summaries = b.value_summaries(model.bb_at(seg, t) or {})
            self.assertEqual(got["ports"], _ports(node, summaries), "what it saw then")
            b.screenshot(SHOTS, "inspector_failed")
        with self.subTest("‹ › step its changes"):
            seg, seq, _t, got = self.assert_node_activity(b, model, 11, "at the failure")
            changes = model.changes(seg, 11)
            self.assertEqual(got["steps"], [any(c < seq for c in changes), any(c > seq for c in changes)])
            b.click_inspector_step(-1)
            self.assertEqual(b.page.evaluate(self._CURSOR)[1], max(c for c in changes if c < seq))
            self.assert_node_activity(b, model, 11, "a change back")
            b.click_inspector_step(1)
            self.assertEqual(b.page.evaluate(self._CURSOR)[1], seq)
        with self.subTest("a press away from the pins puts the cursor there"):
            calm = max(ivs, key=lambda iv: iv[1] - iv[0])       # no failure inside it
            mid = (calm[0] + calm[1]) // 2
            b.click_inspector_strip(mid)
            _seg, _seq, t, w0, w1 = b.page.evaluate(self._CURSOR)
            width = b.inspector()["strip"]["box"]["width"]
            self.assertLessEqual(abs(t - mid), (w1 - w0) / width, "within a pixel's time")
        with self.subTest("idle"):
            idle = next(iv for iv in reversed(script) if iv[2] >= 10 and iv[1] > iv[0])
            b.select(2)
            self._seek(b, (idle[0] + idle[1]) // 2)
            got = self.assert_node_activity(b, model, 2, "idle")[3]
            self.assertTrue(got["facts"]["lead"].startswith("Last run "), got["facts"])

    def _key_activity(self, b, model):
        for key, kind, shape in (("distance_to_goal", "number", "spark"), ("mission_phase", "enum", "seg"),
                                 ("robot_position", "object", "tick")):
            with self.subTest(key=key):
                b.click_key("MainTree", key)
                seg, _seq, t, t0, t1 = b.page.evaluate(self._CURSOR)
                got = b.inspector()
                want = model.key_facts(seg, "MainTree", key, t, t0, t1)
                self.assertEqual(got["facts"], {"lead": want["lead"], "counts": want["count"]})
                self.assertEqual(got["sub"], ["MainTree", "MainTree"])
                self.assertEqual(got["strip"]["kind"], kind)
                shapes = [value for s, value in got["strip"]["shapes"] if s == shape]
                self.assertTrue(shapes, got["strip"]["shapes"])
                if kind == "enum":
                    self.assertIn(got["value"], shapes, "the cursor's value is a segment")
                b.screenshot(SHOTS, f"inspector_{kind}")
                if kind == "object":
                    self.assertEqual(f"{len(shapes)} change{'s' * (len(shapes) != 1)}", want["count"],
                                     "a tick per change")
                labels = {n["uid"]: n["label"] for n in b.nodes()}
                self.assertEqual(got["marks"], [labels[u] for u in got["writers"] + got["readers"]])
                self.assertTrue(got["fits"], "all of it shown")
                self.assertEqual(got["box"]["bottom"], self._column_end(b), "down to the bar")


class OutageTest(_RenderCase):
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
                    statuses = b.page.evaluate("() => __kleinProbe.types.status || 0")
                    gw.stop()
                    b.page.wait_for_function(f"{MODE} === 'offline'")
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
        # and the page reloads instead of reconnecting.
        with MockTarget() as robot, GatewayProbe(robot.port) as gw, \
                tempfile.TemporaryDirectory() as tmp:
            changed = Path(tmp) / "static"
            shutil.copytree(STATIC_DIR, changed)
            with open(changed / "styles.css", "a") as css:
                css.write("/* changed */\n")
            b = self._open(gw, "recording")
            with self._requests(b) as (sockets, pings):
                self._stop_until_pinged(b, gw, pings)
                gw.restart(static_dir=changed)
                b.page.wait_for_function("window.__sameDocument === undefined", timeout=10000)
                b.wait_connected(timeout=5)
                self.assertEqual(len(sockets), 1, "the old page opened a WebSocket")
                self.assertIn("/* changed */", b.page.evaluate(
                    "fetch('/styles.css').then(r => r.text())"))


if __name__ == "__main__":
    unittest.main()

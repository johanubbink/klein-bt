"""The blackboard panel's marks and the inspector.

Live, the blackboard panel marks a change softly: a key changing at every
sample settles into a steady streaming mark, others fade in once (or, with
reduced motion, hold a static mark), and no mark fills its row; paused,
exactly the Model's fresh keys are marked. Hovering a key row or a card links
exactly what the layout's bindings name, a folded subtree standing for what
it hides; a selected key stays outlined, and the inspector shows it, with a
node's or a key's activity and facts at the cursor. Checked in a real browser
(Playwright) against the mock; skipped when Playwright is missing.
"""
import random
import time
import unittest

from tests.harness.model import BB_STREAMING, Model
from tests.harness.probes.browser import SHOTS as SHOTS_ON
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.probes.page import BOARDS
from tests.harness.targets import MockTarget, PYTHON, _ready_robot, launch
from tests.ui import CARD_EVENT, LINKS, WATCH_MARKS, RenderCase, find_with_path, links

SHOTS = "render"                    # screenshot group (KLEIN_SHOTS=1)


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

# The cursor and the blackboard rows' marks (BOARDS), read in one task.
_PAUSED_MARKS = """() => {
  const p = KleinCursor.cursorPos(clock, performance.now(), recordingStore.recording);
  const { marked, fading } = (""" + BOARDS + """)();
  return { seg: p.seg, t: p.t, mode: clock.mode, marked, fading };
}"""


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


class BlackboardAndInspectorTest(RenderCase):
    """The Blackboard panel's change marks, the hover links between keys and
    cards, and what the inspector says of a node or a key."""

    # -- blackboard change marks ---------------------------------------- #
    def _watch_marks(self, b, gw, seconds):
        """The watched MainTree rows as each blackboard paint left them, for
        ``seconds`` and until mission_phase has changed at a moment the Model
        says it is not streaming (at a fast poll the mission runs fast, and
        a stretch of its changes can all be streaming):
        ``({key: [(ms, text, classes, background, seg, tChange, frames' tLast)]}, Model)``."""
        b.page.evaluate(WATCH_MARKS)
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
            node = find_with_path(layout, 11)[0]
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


if __name__ == "__main__":
    unittest.main()

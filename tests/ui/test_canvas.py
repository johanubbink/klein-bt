"""The canvas under the reader's hands: folds and what they hide, the search
field's preview, commit and reveal, click and double-click, the camera (wheel,
zoom buttons, Esc), and V folding down to what ran. Checked in a real browser
(Playwright) on played sessions of the mock; skipped when Playwright is missing.
"""
import math
import unittest

from klein import mock_robot
from tests.make_vectors.reference import Model
from tests.harness.oracles import state_matches
from tests.harness.targets import ReplaySite
from tests.ui import FOLD, FOLD_MARKERS, TOGGLE_BOX, RenderCase, find_with_path, folded_view

SHOTS = "render"                    # screenshot group (KLEIN_SHOTS=1)


# Fold or unfold a card (FOLD) and read the cards back in the same task, so
# no status frame or animation frame can repaint in between.
_FOLD = "(" + FOLD + ")({uid})"


class CanvasTest(RenderCase):
    """The canvas in the hand: folds and their marks, the search, the
    selection, the wheel and the zoom buttons, and V. On played sessions."""

    REPLAY = {"seconds": 120, "warm": 7.6, "tree": mock_robot.CROSSDOOR}
    CLOCK = True

    def test_a_fold_marks_what_it_hides_and_unfolding_shows_it_at_once(self):
        """A folded card's toggle says +N for every node it hides, ringed in
        the most urgent of their states (``foldSummary``), repainted as that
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
            b.page.wait_for_function(
                "(h) => Object.entries(h).some(([uid, s]) =>"
                " JSON.stringify(kleinDebug().displayed[uid]) !== JSON.stringify(s))",
                arg={str(uid): s for uid, s in hidden.items()})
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
        # The ranking is search.js's (the search vectors).
        got = b.find()
        ranking = [r["uid"] for r in got["rows"] if "uid" in r]
        keys = [r["key"] for r in got["rows"] if "key" in r]
        self.assertEqual(ranking[:2], [7, 9], "word starts and runs rank first")
        self.assertIn("door_open", keys)
        total = len(ranking) + len(keys)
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
        node, path = find_with_path(layout, uid)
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
        b.click_card(8, double=True)                    # tryOpen, under 7: folds, 7 stays selected
        self._settled(b)
        self.assertEqual(b.selection(), {"kind": "node", "uid": 7}, "the double-click's selection")
        self.assertEqual(b.camera(), camera, "a double-click never zooms")
        self.assert_fold_markers({8: 4}, "a double-click folds")
        b.click_card(8, double=True)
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
        changes = Model(gw.recording.debug_dump()).changes(seg, 11)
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
        for name, key in (("out", " Ctrl+wheel"), ("fit", " R"), ("in", " Ctrl+wheel")):  # name and key
            self.assertTrue(zoom[name]["title"].endswith(key), zoom[name]["title"])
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
                # The resize event, then the render it asks for: frames apart.
                b.page.wait_for_function(
                    "() => { const p = document.getElementById('popover').getBoundingClientRect();"
                    " const b = document.querySelector('#rail [data-popover=settings]')"
                    ".getBoundingClientRect(); return Math.abs(p.bottom - b.bottom) <= 1; }",
                    timeout=2000)
                boxes = b.popover_boxes()
                b.page.set_viewport_size(size)
                self.assertAlmostEqual(boxes["popover"]["bottom"], boxes["button"]["bottom"], delta=1)
                self.assertGreaterEqual(boxes["popover"]["left"], boxes["button"]["right"], "beside it")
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
        with ReplaySite(seconds=60, warm=5, tree=mock_robot.NESTED) as gw:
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
        """The page opened again (the tree drawn as new: its first folds),
        its cards settled."""
        if layout:
            b.set_setting("layout", layout)
        b.open(wait_nodes=1)

    def _too_small_and_v(self, b, layout, gw):
        """The rest of test_subtrees_open_folded_…, in a window too small for
        the nested tree."""
        b.page.set_viewport_size({"width": 1000, "height": 500})
        self._redraw(b, "horizontal")
        self.assert_fold_markers({8: 6}, "horizontal: the innermost folded")
        self._redraw(b, "vertical")
        cards, folds = folded_view(layout, {4})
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
        cards, folds = self.ran_folds(layout, ran)
        self.assertEqual(folds, {13: 1, 15: 1, 17: 2})
        self._v_twice(b, cards, folds, camera, "live")
        # Paused while the robot drives to the shelf (MoveTo running), a
        # 200 ms window round it: less ran there.
        model = Model(gw.recording.debug_dump())
        seg = max(model.segments)
        start, records = model.segments[seg]
        played = b.page.evaluate("kleinDebug().segments.at(-1).headSeq")    # the session plays on
        drives = [(q, t) for q, (t, uid, status) in enumerate(records, start["start_seq"] + 1)
                  if uid == 6 and status == 1 and q <= played]
        seq, t = drives[len(drives) // 2]           # one well inside what is kept
        # Paused, then the window set: a render applies the seek first.
        b.page.evaluate("([seg, seq]) => seek(KleinCursor.pause(seg, seq))", [seg, seq])
        b.next_frame()
        b.page.evaluate("(t) => KleinWindow.set(t + 100000, 200000)", t)
        b.settle()
        window = b.page.evaluate("strips.zoomed.range()")
        self.assertEqual(window, [t - 100_000, t + 100_000])
        narrow = model.ran_in(seg, *window)
        self.assertLess(narrow, ran)
        cards, folds = self.ran_folds(layout, narrow)
        self._v_twice(b, cards, folds, self.camera(), "a 200 ms window")
        b.go_live()
        self.set_span(30_000_000)
        cards, folds = self.ran_folds(layout, ran)
        self._v_twice(b, cards, folds, self.camera(), "live again, a 30 s window")
        # The recording alone: the tree redrawn (what the cards showed
        # is forgotten) and nothing painted since, folded at its root, V
        # still knows it all.
        b.page.evaluate("() => { window.__paint = paintStatus; paintStatus = () => {};"
                        " showTree(rootNodeSnapshot.data); }")
        b.wait_for_nodes(1)
        self.fold(layout["uid"])
        b.page.keyboard.press("v")
        b.wait_for_nodes(1)
        self.assertEqual(self.card_uids(), cards, "V from the recording alone")
        b.page.evaluate("() => { paintStatus = __paint; }")

    def ran_folds(self, layout, ran):
        """What V leaves for the ``ran`` uids, by ``foldsToRan`` (its rule
        pinned by the canvas vectors)."""
        ids = set(self.browser.page.evaluate(
            "([t, r]) => [...KleinView.foldsToRan(t, r)]", [layout, sorted(ran)]))
        uids = set()

        def walk(node):
            if node["id"] in ids:
                uids.add(node["uid"])
            for child in node["children"]:
                walk(child)
        walk(layout)
        return folded_view(layout, uids)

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
        nodes as it says and showing ``foldSummary`` (its rule pinned by the
        canvas vectors) for the state painted, read in the same task: its
        ring, its 2 px outline (while a Running node hides in it; it never
        moves) and its tooltip. ``placed``, the layout ("vertical" or "horizontal") to check
        the +N's places in: none overlaps another card, and each starts at
        its own card's out-edge (below it vertical, right of it horizontal),
        centred on it."""
        got = self.browser.page.evaluate(FOLD_MARKERS)
        cards = {c["uid"]: c for c in got["cards"]}
        shown = {uid for uid, c in cards.items() if c["marker"]}
        self.assertEqual(shown, set(want), what)
        for uid, count in want.items():
            with self.subTest(what, card=uid):
                m, card = cards[uid]["marker"], cards[uid]["card"]
                summary = m["summary"]
                self.assertEqual(m["count"], f"+{count}")
                self.assertTrue(summary["title"].startswith(f"+{count} hidden"), summary["title"])
                self.assertEqual(m["ring"], summary["worst"])
                self.assertEqual((m["width"] == "2px", m["moves"]),
                                 (summary["running"], "none"), m["width"])
                self.assertEqual(m["title"], summary["title"])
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


if __name__ == "__main__":
    unittest.main()

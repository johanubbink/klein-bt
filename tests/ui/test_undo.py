"""What the tree shows and its undo (docs/ui-rules.md §6, docs/architecture.md
"What the tree shows"): V, a fold on the canvas, a Timeline row or the tree
map, S, H, the inspector's Solo and Hide, a pill's click, All and what a
selection reveals are one step each, and so are the node menu's Solo and
Hide (a right-click on a node or a pill, wherever it is drawn), which act
on its node; R, F, selecting and time record none;
an undo that folds or hides the selection away clears it; in the search
field Ctrl+Z is the field's. The pills drawn say what the shown tree says,
on the canvas, the Timeline's rows and the tree map alike, and the Log
leaves out the hidden nodes' rows; a hidden writer outlines its pill.
And across a robot's changing tree: looking at an older tree keeps the
steps, a new tree drops them, and the Log leaves out a hidden uid in its
own tree's segments only.
"""
from tests.ui import FOLD, FOLD_MARKERS, TOGGLE_BOX, DashboardCase

# The uids of the drawn tree's folded nodes, those under a folded card
# included, in tree order: the shown tree's, which every view draws.
FOLDS = """() => { const out = [];
  KleinRecording.eachNode(rootNodeSnapshot.data, n => { if (n.folded) out.push(n.uid); });
  return out; }"""

# The Log against the shown tree, in one task: how many rows its whole
# list holds and how many it should (every recorded transition but those
# of a node a pill hides, in the segments of the cursor's tree), how many
# of those left out lie in the window, and what its header says.
LOG_HIDDEN = """() => {
  const rec = shownRecording(), pos = KleinTimeline.debug().pos, w = KleinWindow.get();
  const layout = rec.segment(pos.seg).layoutId, hidden = new Set();
  KleinRecording.eachNode(shownTree, n => { if (n.pill) n.uids.forEach(u => hidden.add(u)); });
  const all = KleinRecording.logRows(rec, ''), log = KleinLog.debugRows();
  let listed = 0, left = 0;
  for (let i = 0; i < all.count; i++) {
    const r = all.at(i);
    if (!hidden.has(r.uid) || rec.segment(r.seg).layoutId !== layout) listed++;
    else if (r.t >= w.t0 && r.t <= w.t1) left++;
  }
  return { rows: log.count, listed, left, said: log.hidden };
}"""
UNDO, REDO, REDO_Y = "Control+z", "Control+Shift+z", "Control+y"
# Whether the page acted on a Ctrl+Z (a press with nothing to do is left to
# the browser, not preventDefaulted).
CTRL_Z_ACTED = """() => !document.body.dispatchEvent(new KeyboardEvent('keydown',
  { key: 'z', ctrlKey: true, bubbles: true, cancelable: true }))"""
SEQUENCE, SCRIPT, UPDATE_POSITION, FALLBACK, INVERTER, IS_DOOR_CLOSED = 1, 2, 3, 4, 5, 6
DOOR_CLOSED, TRY_OPEN, OPEN_DOOR, RETRY, PICKLOCK, SMASH_DOOR, PASS_THROUGH = 7, 8, 9, 10, 11, 12, 13


class UndoTest(DashboardCase):
    """CrossDoor; each test starts live in the Tree view, every node shown
    and every fold open (All: a step it never undoes), nothing selected."""

    GATEWAY = {"poll_interval": 0.05}

    def setUp(self):
        self.browser.go_live()
        self.browser.view("tree")
        self.browser.clear_selection()
        self.page.evaluate("() => unfoldAll()")

    def folds(self):
        self.browser.next_frame()
        return self.page.evaluate(FOLDS)

    def fold(self, uid):
        self.page.evaluate(FOLD, uid)
        self.browser.next_frame()

    def press(self, key):
        self.page.keyboard.press(key)
        self.browser.next_frame()

    def pills(self):
        """The pills, in tree order, as (the uids each hides, its count);
        each drawn, saying the shown tree's count, and none drawn besides
        (once the cards have moved: a pill that went leaves over 250 ms)."""
        self.browser.next_frame()
        self.browser.settle()
        read = self.browser.pills()
        self.assertEqual(read["extra"], [], "a pill drawn that the shown tree hasn't")
        for p in read["pills"]:
            self.assertIsNotNone(p["drawn"], f"pill {p['uids']} drawn")
            self.assertEqual(p["drawn"]["count"], str(p["count"]), f"pill {p['uids']}'s count")
        return [(p["uids"], p["count"]) for p in read["pills"]]

    def everywhere(self):
        """The pills as every view draws them, once they agree, in tree
        order as (the uids each hides, its count): the canvas's (pills),
        the Timeline's pill rows and the tree map's, each with the shown
        tree's key and count; and the Log lists no row of a hidden node in
        the drawn tree's segments, its header counting those left out of
        the window. Read in the Timeline view, paused."""
        pills = self.pills()
        model = {p["id"]: (p["uids"], p["count"]) for p in self.browser.pills()["pills"]}
        rows = {r["id"]: r["fold"] for r in self.browser.timeline_rows() if r["pill"]}
        self.assertEqual(rows, {i: str(n) for i, (_u, n) in model.items()}, "the Timeline's pill rows")
        drawn = {p["id"]: (p["uids"], int(p["count"])) for p in self.browser.treemap()["pills"]}
        self.assertEqual(drawn, model, "the tree map's pills")
        log = self.page.evaluate(LOG_HIDDEN)
        self.assertEqual(log["listed"], log["rows"], "the Log leaves out the hidden nodes' rows")
        self.assertEqual(log["said"], f"{log['left']} hidden" if log["left"] else "", "the Log's count")
        return pills

    def pill_id(self, uids):
        return next(p["id"] for p in self.browser.pills()["pills"] if p["uids"] == uids)

    def test_the_timeline_view_draws_the_shape_and_its_pills_click_as_the_canvas(self):
        """In the Timeline view H, S and the inspector's Hide change the
        canvas, the rows, the map and the Log at once; a pill row hovered
        outlines the map's pill and back; a pill row's click and a map
        pill's click show their nodes as the canvas's pill does, one undo
        step each, back to nothing hidden."""
        b = self.browser
        b.wait_for_nodes(1)
        b.key(" ")
        self.page.wait_for_function("clock.mode === 'paused'")
        b.view("timeline")
        b.select(PASS_THROUGH)
        self.press("h")
        hidden = [([PASS_THROUGH], 1)]
        self.assertEqual(self.everywhere(), hidden)
        b.select(PICKLOCK)
        self.page.click("#insp-solo")
        soloed = [([SCRIPT, UPDATE_POSITION], 2), ([INVERTER, IS_DOOR_CLOSED], 2), ([OPEN_DOOR], 1),
                  ([SMASH_DOOR], 1), ([PASS_THROUGH], 1)]
        self.assertEqual(self.everywhere(), soloed)
        door = self.pill_id([OPEN_DOOR])
        b.timeline_row(door).hover()
        b.next_frame()
        self.assertEqual([p["id"] for p in b.treemap()["pills"] if p["hover"]], [door], "a pill row hovered")
        b.hover_map(door)
        self.assertEqual([r["id"] for r in b.timeline_rows() if r["hover"]], [door], "a map pill hovered")
        b.click_row(self.pill_id([SCRIPT, UPDATE_POSITION]), "pill")
        self.assertEqual(self.everywhere(), soloed[1:], "the row's pill: its nodes shown")
        b.click_map(self.pill_id([OPEN_DOOR]))
        self.assertEqual(self.everywhere(), soloed[1:2] + soloed[3:], "the map's pill")
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK}, "a pill selects nothing")
        for want in (soloed[1:], soloed, hidden, []):
            self.press(UNDO)
            self.assertEqual(self.everywhere(), want)

    def test_a_hidden_writer_outlines_its_pill_in_every_view(self):
        """UpdatePosition writes a key: hidden, the key selected outlines
        its pill on the canvas, its pill row and the map's pill, as a
        folded writer outlines its +N card (rules §5.3)."""
        b = self.browser
        b.wait_for_nodes(1)
        board, key = self.page.evaluate(
            f"() => {{ const w = KleinTree.nodeByUid({UPDATE_POSITION}).data.bindings.find(x => x.dir !== 'in');"
            " return [w.board, w.key]; }")
        b.select(UPDATE_POSITION)
        self.press("h")
        b.view("timeline")
        b.click_row((board, key))
        self.assertEqual(b.selection(), {"kind": "key", "board": board, "key": key})
        pill = next(p for p in b.pills()["pills"] if UPDATE_POSITION in p["uids"])
        self.assertEqual(pill["drawn"]["link"], "write", "the canvas's pill")
        row = next(r for r in b.timeline_rows() if r["id"] == pill["id"])
        self.assertEqual(row["link"], "writer", "its row")
        dot = next(p for p in b.treemap()["pills"] if p["id"] == pill["id"])
        self.assertEqual(dot["link"], "writer", "the map's pill")

    def test_s_h_the_inspectors_solo_and_hide_and_a_pills_click_are_one_step_each(self):
        """H and the inspector's Hide hide the selection (and clear it); the
        inspector's Solo and S hide the same nodes; S again records nothing;
        a pill's click shows its nodes. One undo each, back to nothing
        hidden. On the root, Solo and Hide are greyed."""
        b = self.browser
        b.wait_for_nodes(1)
        b.select(SEQUENCE)
        b.next_frame()
        self.assertEqual(b.inspector()["shape"], [[False, "The whole tree"]] * 2)
        self.assertFalse(b.key_acted("h"), "H on the root does nothing")
        b.select(PASS_THROUGH)
        self.press("h")
        self.assertIsNone(b.selection(), "H hid the selection")
        b.select(OPEN_DOOR)
        b.next_frame()
        self.assertEqual(b.inspector()["shape"], [[True, "Solo S"], [True, "Hide H"]])
        self.page.click("#insp-hide")
        hidden = [([OPEN_DOOR], 1), ([PASS_THROUGH], 1)]
        self.assertEqual(self.pills(), hidden)
        b.select(PICKLOCK)
        self.page.click("#insp-solo")
        soloed = [([SCRIPT, UPDATE_POSITION], 2), ([INVERTER, IS_DOOR_CLOSED], 2), ([OPEN_DOOR], 1),
                  ([SMASH_DOOR], 1), ([PASS_THROUGH], 1)]
        self.assertEqual(self.pills(), soloed)
        self.assertFalse(b.key_acted("s"), "S again changes nothing")
        self.press(UNDO)
        self.assertEqual(self.pills(), hidden)
        self.press("s")
        self.assertEqual(self.pills(), soloed, "S as the inspector's Solo")
        b.settle()
        b.click_pill([SCRIPT, UPDATE_POSITION])
        self.assertEqual(self.pills(), soloed[1:], "the pill's nodes shown")
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK}, "a pill selects nothing")
        for want in (soloed, hidden, hidden[1:], []):
            self.press(UNDO)
            self.assertEqual(self.pills(), want)

    def test_the_node_menu_has_the_same_items_wherever_its_node_or_pill_is_right_clicked(self):
        """A card, a Timeline row, a tree-map dot, a Log row and a search
        result open the one menu: Solo S, Hide H, a rule, All; on the root
        Solo and Hide are greyed ("The whole tree"). A pill's, on the
        canvas, its Timeline row and the map, adds its Show N, Solo and
        Hide greyed. A right-click elsewhere keeps the browser's menu."""
        b = self.browser
        b.wait_for_nodes(1)
        b.select(PASS_THROUGH)
        self.press("h")
        pill = self.pill_id([PASS_THROUGH])
        node = [["Solo", "S", True, ""], ["Hide", "H", True, ""], "-", ["All", "", True, ""]]
        root = [["Solo", "S", False, "The whole tree"], ["Hide", "H", False, "The whole tree"], "-",
                ["All", "", True, ""]]
        hidden = [["Solo", "S", False, ""], ["Hide", "H", False, ""], ["Show 1", "", True, ""], "-",
                  ["All", "", True, ""]]
        b.settle()

        def opened(where, right_click):
            right_click()
            b.next_frame()
            self.assertEqual(b.menu(), {"root": root, "pill": hidden}.get(where.split()[0], node), where)
            self.press("Escape")
            self.assertIsNone(b.menu(), f"{where}: Esc closed it")

        opened("card", lambda: b.click_card(OPEN_DOOR, button="right"))
        opened("root card", lambda: b.click_card(SEQUENCE, button="right"))
        opened("pill on the canvas", lambda: b.click_pill([PASS_THROUGH], button="right"))
        b.click_control("search")
        self.page.keyboard.type("picklock")
        b.next_frame()
        opened("search result", lambda: self.page.click(f'#find-list .find-row[data-uid="{PICKLOCK}"]',
                                                        button="right"))
        b.clear_selection()
        self.press("Escape")
        b.key(" ")
        self.page.wait_for_function("clock.mode === 'paused'")
        b.view("timeline")
        opened("Timeline row", lambda: b.click_row(OPEN_DOOR, button="right"))
        opened("pill row", lambda: b.click_row(pill, "pill", button="right"))
        opened("map dot", lambda: b.click_map(OPEN_DOOR, button="right"))
        opened("pill on the map", lambda: b.click_map(pill, button="right"))
        opened("Log row", lambda: self.page.click(
            f'#log-rows .log-row:not([hidden]):not([data-uid="{SEQUENCE}"])', button="right"))
        self.assertFalse(self.page.evaluate(
            "() => !document.getElementById('tl-ruler').dispatchEvent("
            "new MouseEvent('contextmenu', {bubbles: true, cancelable: true}))"), "the browser's menu")

    def test_the_menus_solo_and_hide_act_on_its_node_as_s_and_h_do_one_step_each(self):
        """PickLock selected throughout. The menu on PassThrough, ↓ ↓ Enter:
        Hide; on OpenDoor, H hides OpenDoor, not the selection; its Solo
        on PickLock hides what the inspector's Solo does, and then greys;
        S on it records nothing. Esc closes the menu and nothing else; ?
        closes it and opens the key sheet, a right-click closes that, and
        the rail's ? closes the menu again. Three undos, one a step."""
        b = self.browser
        b.wait_for_nodes(1)
        b.select(PICKLOCK)
        b.settle()
        b.click_card(PASS_THROUGH, button="right")
        for key in ("ArrowDown", "ArrowDown", "Enter"):
            self.press(key)
        hidden = [([PASS_THROUGH], 1)]
        self.assertEqual(self.pills(), hidden, "↓ ↓ Enter: Hide")
        b.click_card(OPEN_DOOR, button="right")
        self.press("h")
        hidden = [([OPEN_DOOR], 1), ([PASS_THROUGH], 1)]
        self.assertEqual((self.pills(), b.menu()), (hidden, None), "H: the menu's node, the menu closed")
        b.click_card(PICKLOCK, button="right")
        b.click_menu("Solo")
        soloed = [([SCRIPT, UPDATE_POSITION], 2), ([INVERTER, IS_DOOR_CLOSED], 2), ([OPEN_DOOR], 1),
                  ([SMASH_DOOR], 1), ([PASS_THROUGH], 1)]
        self.assertEqual(self.pills(), soloed)
        b.click_card(PICKLOCK, button="right")
        b.next_frame()
        self.assertEqual(b.menu()[0], ["Solo", "S", False, ""], "soloed already: Solo would do nothing")
        self.press("s")
        self.assertEqual((self.pills(), b.menu()), (soloed, None))
        b.click_card(PICKLOCK, button="right")
        self.press("Escape")
        self.assertEqual((b.menu(), b.selection()), (None, {"kind": "node", "uid": PICKLOCK}),
                         "Esc closed the menu only")
        b.click_card(PICKLOCK, button="right")
        self.press("?")
        self.assertEqual((b.menu(), b.popover()), (None, "keys"), "another key closes it, then acts")
        b.click_card(PICKLOCK, button="right")
        b.next_frame()
        self.assertEqual((bool(b.menu()), b.popover()), (True, None), "the menu closes the key sheet")
        b.toggle_popover("keys")
        self.assertEqual((b.menu(), b.popover()), (None, "keys"), "the key sheet closes the menu")
        self.press("Escape")
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK})
        for want in (hidden, hidden[1:], []):
            self.press(UNDO)
            self.assertEqual(self.pills(), want)

    def test_pills_say_the_shown_trees_count_as_siblings_hide_top_down(self):
        """tryOpen's children hidden first to last: one pill that grows,
        its count and tooltip what it hides, the same as the shown tree's
        after each hide; the folded parent's +N counts the pill once."""
        b = self.browser
        b.wait_for_nodes(1)
        for uid, count in ((OPEN_DOOR, 1), (RETRY, 3), (SMASH_DOOR, 4)):
            b.select(uid)
            self.press("h")
            pills = self.pills()
            self.assertEqual(pills, [([OPEN_DOOR, RETRY, PICKLOCK, SMASH_DOOR][:count], count)])
        title = b.pills()["pills"][0]["drawn"]["title"]
        self.assertTrue(title.startswith("4 hidden: OpenDoor, RetryUntilSuccessful, SmashDoor"), title)
        self.fold(TRY_OPEN)
        b.settle()
        marker = next(c for c in self.page.evaluate(FOLD_MARKERS)["cards"] if c["uid"] == TRY_OPEN)
        self.assertEqual(marker["marker"]["count"], "+1")
        self.assertTrue(marker["marker"]["title"].startswith("+1 hidden"), marker["marker"]["title"])

    def test_v_shows_every_node_and_undo_hides_them_again(self):
        b = self.browser
        b.select(PASS_THROUGH)
        self.press("h")
        self.press("v")
        self.assertEqual(self.pills(), [], "V always wins: nothing hidden")
        self.press(UNDO)
        self.assertEqual(self.pills(), [([PASS_THROUGH], 1)])

    def test_all_shows_every_node_and_opens_every_fold_and_is_chosen_only_then(self):
        b = self.browser
        b.wait_for_nodes(1)
        self.assertTrue(b.focusbar()["all"], "every node shown, every fold open: All")
        b.select(PASS_THROUGH)
        self.press("h")
        self.assertFalse(b.focusbar()["all"], "a node hidden")
        self.fold(DOOR_CLOSED)
        b.click("#focus-all")
        self.assertEqual((self.folds(), self.pills()), ([], []))
        self.assertTrue(b.focusbar()["all"])
        self.press(UNDO)
        self.assertEqual((self.folds(), self.pills()), ([DOOR_CLOSED], [([PASS_THROUGH], 1)]))
        self.assertFalse(b.focusbar()["all"], "a fold")

    def test_a_search_match_in_a_pill_is_marked_and_committing_it_shows_it_as_one_step(self):
        """PickLock hidden: a search for it underlines its pill's count and
        the list's preview outlines the pill; Enter selects it and shows it,
        one step: Ctrl+Z hides it again and clears the selection."""
        b = self.browser
        b.wait_for_nodes(1)
        b.select(PICKLOCK)
        self.press("h")
        b.click_control("search")
        self.page.keyboard.type("picklock")
        self.press("ArrowDown")
        pill = b.pills()["pills"][0]
        self.assertEqual((pill["uids"], pill["drawn"]["hits"], pill["drawn"]["preview"]),
                         ([PICKLOCK], True, True))
        self.press("Enter")
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK})
        self.assertEqual(self.pills(), [], "shown")
        self.press(UNDO)
        self.assertEqual(self.pills(), [([PICKLOCK], 1)])
        self.assertIsNone(b.selection(), "hidden again: no longer selected")

    def test_v_is_one_step_and_undo_restores_every_fold_in_both_views(self):
        """Folds, then V twice (paused: one window) are one step; Ctrl+Z
        in the Timeline view puts back every fold exactly, tryOpen's
        inside folded DoorClosed too, on the rows and the map, and on the
        canvas once shown; Shift+Ctrl+Z and Ctrl+Y redo V."""
        b = self.browser
        for uid in (TRY_OPEN, DOOR_CLOSED, INVERTER):
            self.fold(uid)
        before = self.folds()
        self.assertEqual(before, [INVERTER, DOOR_CLOSED, TRY_OPEN])
        b.wait_for_nodes(1)
        cards = {n["uid"] for n in b.nodes()}
        self.assertEqual(cards, {1, 2, 3, 4, INVERTER, DOOR_CLOSED, 13})
        b.key(" ")
        self.page.wait_for_function("clock.mode === 'paused'")
        self.press("v")
        after_v = self.folds()
        self.assertNotEqual(after_v, before, "V changed the folds")
        self.press("v")
        self.assertEqual(self.folds(), after_v, "a second V changes nothing")
        b.view("timeline")
        self.press(UNDO)
        self.assertEqual(self.folds(), before, "one undo puts back what V changed")
        rows = {r["uid"] for r in b.timeline_rows() if r["folded"]}
        self.assertEqual(rows, {DOOR_CLOSED, INVERTER}, "the rows")
        dots = {n["uid"] for n in b.treemap()["nodes"] if n["fold"]}
        self.assertEqual(dots, {DOOR_CLOSED, INVERTER}, "the map")
        b.view("tree")
        b.wait_for_nodes(1)
        self.assertEqual({n["uid"] for n in b.nodes()}, cards, "the canvas, back in the Tree view")
        for redo in (REDO, REDO_Y):
            self.press(redo)
            self.assertEqual(self.folds(), after_v, redo)
            self.press(UNDO)
            self.assertEqual(self.folds(), before, f"undo after {redo}")

    def test_a_fold_on_the_canvas_a_row_and_the_map_is_one_step_each(self):
        """The canvas's toggle folds the Inverter, a row's chevron
        DoorClosed, the map's pill opens it again (double-clicked, one
        fold): three undos, one each."""
        b = self.browser
        b.wait_for_nodes(1)
        knob = self.page.evaluate(TOGGLE_BOX, INVERTER)["knob"]
        self.page.mouse.click(knob["x"] + knob["width"] / 2, knob["y"] + knob["height"] / 2)
        b.view("timeline")
        b.click_row(DOOR_CLOSED, "chevron")
        b.click_map(DOOR_CLOSED, "fold", count=2)
        self.assertEqual(self.folds(), [INVERTER], "the map's pill opened it: a double-click is one fold")
        for want in ([INVERTER, DOOR_CLOSED], [INVERTER], []):
            self.press(UNDO)
            self.assertEqual(self.folds(), want)

    def test_selecting_r_and_f_record_nothing_and_an_undo_folding_the_selection_clears_it(self):
        """With DoorClosed folded, then open again (two steps), selecting
        PickLock under it, R and F record nothing: Ctrl+Z folds DoorClosed
        again, and PickLock, folded away, is no longer selected. Selecting
        it then opens the fold, one step: Ctrl+Z folds it away again."""
        b = self.browser
        self.fold(DOOR_CLOSED)
        self.fold(DOOR_CLOSED)
        b.select(PICKLOCK)
        self.press("r")
        self.press("f")
        self.assertEqual(self.folds(), [])
        self.press(UNDO)
        self.assertEqual(self.folds(), [DOOR_CLOSED])
        self.assertIsNone(b.selection(), "folded away: no longer selected")
        b.select(PICKLOCK)
        self.assertEqual(self.folds(), [], "selecting opens the fold")
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK})
        self.press(UNDO)
        self.assertEqual(self.folds(), [DOOR_CLOSED])
        self.assertIsNone(b.selection())
        self.press(UNDO)
        self.assertEqual(self.folds(), [])

    def test_ctrl_z_in_the_search_field_is_the_fields_own(self):
        """In the search field Ctrl+Z undoes its typing, not a fold."""
        self.fold(INVERTER)
        folded = self.folds()
        self.browser.click_control("search")
        self.page.keyboard.type("pick")
        self.press(UNDO)
        self.assertNotEqual(self.browser.find()["query"], "pick", "the field's undo")
        self.assertEqual(self.folds(), folded, "no fold undone")
        self.press("Escape")
        self.press("Escape")
        self.press(UNDO)
        self.assertEqual(self.folds(), [], "outside the field, Ctrl+Z undoes the fold")


class UndoAcrossTreesTest(DashboardCase):
    """The barista's variants (``klein-bt-mock --variants``), swapped by
    the test: looking at an older tree and back keeps the undo steps; a
    different tree arriving live drops them."""

    ROBOT = {"tree": None, "variants": True}
    GATEWAY = {"poll_interval": 0.05}
    OPEN = None

    def generation(self):
        return self.page.evaluate("() => rootNodeSnapshot && rootNodeSnapshot.data.id.split(':')[0]")

    def swap(self):
        """The robot loads its next tree; wait until the canvas draws it."""
        drawn = self.generation()
        self.robot.swap()
        self.page.wait_for_function(
            f"rootNodeSnapshot && rootNodeSnapshot.data.id.split(':')[0] !== '{drawn}'",
            timeout=10000)
        self.browser.wait_for_nodes(1)

    def folds(self):
        self.browser.next_frame()
        return self.page.evaluate(FOLDS)

    def press(self, key):
        self.page.keyboard.press(key)
        self.browser.next_frame()

    def test_an_older_tree_keeps_the_steps_and_a_new_tree_drops_them(self):
        b = self.browser
        b.open(wait_nodes=1)
        b.wait_connected()
        self.swap()                                 # renamed: the base tree's segment is older
        renamed = self.generation()
        start = self.folds()
        self.page.evaluate("() => fold(rootNodeSnapshot.data.id)")    # the root: a step
        folded = self.folds()
        self.assertEqual(set(folded), {*start, 1})
        self.press("Home")                          # the base tree, in the past
        self.page.wait_for_function(f"rootNodeSnapshot.data.id.split(':')[0] !== '{renamed}'")
        self.press("End")
        self.page.wait_for_function(f"rootNodeSnapshot.data.id.split(':')[0] === '{renamed}'")
        self.assertEqual(self.folds(), folded, "back live, the tree as it was")
        self.press(UNDO)
        self.assertEqual(self.folds(), start, "and its step is still there to undo")
        self.press(REDO)
        self.assertEqual(self.folds(), folded)
        self.swap()                                 # removed: a new tree, live
        now = self.folds()
        self.assertFalse(self.page.evaluate(CTRL_Z_ACTED), "a new tree: nothing to undo")
        self.assertEqual(self.folds(), now)

    def test_the_log_leaves_out_a_hidden_uid_in_its_own_trees_segments_only(self):
        """The renumbered barista's uids are not the earlier trees': hiding
        its uid 14 leaves that node's rows out of the Log and keeps uid 14's
        rows of a tree before it."""
        b = self.browser
        b.open(wait_nodes=1)
        b.wait_connected()
        renumbered = "() => KleinTree.nodeByUid(4)?.data.name === 'LidClosed'"
        self.assertFalse(self.page.evaluate(renumbered), "a tree before the renumbered one")
        self.wait_for_rows_of(14)                   # recorded in a tree before it
        for _ in range(8):
            if self.page.evaluate(renumbered):
                break
            self.swap()
        self.assertTrue(self.page.evaluate(renumbered), "the renumbered barista")
        self.wait_for_rows_of(14)
        b.select(14)
        self.press("h")
        log = self.log_rows()
        mine = self.page.evaluate("() => shownRecording().segment(KleinTimeline.debug().pos.seg).layoutId")
        self.assertFalse([s for s, u, lay in log if u == 14 and lay == mine], "its rows left out")
        self.assertTrue([s for s, u, lay in log if u == 14 and lay != mine], "the earlier trees' kept")

    def log_rows(self):
        """The Log's whole list: (segment, uid, the segment's layoutId) per row."""
        self.browser.next_frame()
        return [tuple(r) for r in self.page.evaluate(
            "() => { const d = KleinLog.debugRows(), rec = shownRecording();"
            " return d.keys.map(([s], i) => [s, d.uids[i], rec.segment(s).layoutId]); }")]

    def wait_for_rows_of(self, uid):
        """Until the Log lists a row of ``uid`` in the drawn tree's segments."""
        self.page.wait_for_function(
            "(u) => { const d = KleinLog.debugRows(), rec = shownRecording(),"
            " now = rec.segment(KleinTimeline.debug().pos.seg).layoutId;"
            " return d.uids.some((x, i) => x === u && rec.segment(d.keys[i][0]).layoutId === now); }",
            arg=uid, timeout=10000)

"""Undo and redo of what the tree shows (docs/ui-rules.md §6,
docs/architecture.md "Folds"): V, a fold on the canvas, a Timeline row or
the tree map, and the folds a selection opens are one step each; R, F,
selecting and time record none; an undo that folds the selection away
clears it; in the search field Ctrl+Z is the field's. And across a robot's
changing tree: looking at an older tree keeps the steps, a new tree drops
them.
"""
from tests.ui import TOGGLE_BOX, DashboardCase

# The uids of the drawn tree's folded nodes, those under a folded card
# included, in tree order: the shown tree's, which every view draws.
FOLDS = """() => { const out = [];
  KleinRecording.eachNode(rootNodeSnapshot.data, n => { if (n.folded) out.push(n.uid); });
  return out; }"""

UNDO, REDO, REDO_Y = "Control+z", "Control+Shift+z", "Control+y"
# Whether the page acted on a Ctrl+Z (a press with nothing to do is left to
# the browser, not preventDefaulted).
CTRL_Z_ACTED = """() => !document.body.dispatchEvent(new KeyboardEvent('keydown',
  { key: 'z', ctrlKey: true, bubbles: true, cancelable: true }))"""
INVERTER, DOOR_CLOSED, TRY_OPEN, PICKLOCK = 5, 7, 8, 11


class UndoTest(DashboardCase):
    """CrossDoor; each test starts live in the Tree view, every fold open
    (a step it never undoes), nothing selected."""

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
        self.page.evaluate("(u) => fold(KleinTree.nodeByUid(u).data.id)", uid)
        self.browser.next_frame()

    def press(self, key):
        self.page.keyboard.press(key)
        self.browser.next_frame()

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
        DoorClosed, the map's pill opens it again: three undos, one each."""
        b = self.browser
        b.wait_for_nodes(1)
        knob = self.page.evaluate(TOGGLE_BOX, INVERTER)["knob"]
        self.page.mouse.click(knob["x"] + knob["width"] / 2, knob["y"] + knob["height"] / 2)
        b.view("timeline")
        b.click_row(DOOR_CLOSED, "chevron")
        b.click_map(DOOR_CLOSED, "fold")
        self.assertEqual(self.folds(), [INVERTER], "the map's pill opened it")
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
        self.page.click("#find-input")
        self.page.keyboard.type("pick")
        self.press(UNDO)
        self.assertNotEqual(self.page.input_value("#find-input"), "pick", "the field's undo")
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

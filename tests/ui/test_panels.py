"""The two resizable panels, the Tree view's sidebar (the Blackboard panel)
and the Timeline view's Log, the camera that frames the canvas beside the
sidebar and above the bar, the settings, and the rail's recorder.

Checked in a real browser (Playwright) against the mock robot. Each panel
drags to resize within its clamps, keeps its size and collapsed state across a
reload, folds by double-click or its toggle (the sidebar's is the active Tree
icon in the rail), and falls back to its default when storage throws, as do
the theme, the layout and the view; R and F frame the space the panels leave,
and banners stay over it. The recorder shows the length kept (its tooltip
the whole summary) and its size-limit notes, at one width whatever it says;
the bar stays one row in a narrow window. Skipped when Playwright is missing.
"""
import re
import tempfile
import unittest
from pathlib import Path

from tests.harness.model import fmt_hms, fmt_span
from tests.harness.probes import PARSED_THEME, RECORD_PARSED_THEME, THEME, GatewayProbe
from tests.harness.targets import MockTarget
from tests.helpers import write_large_tree
from tests.ui import FOLD, DashboardCase


SHOTS = "panels"                    # screenshot group (KLEIN_SHOTS=1)
WIDTH, HEIGHT = 1400, 900
BAR = 33                            # the bar: its 32 px row and its top border
LOG_STRIP = 33                      # the collapsed Log: its 32 px header and its top border

# Per panel: its view, default, sizes to drag to, the clamps (and a drag past
# each), a smaller window and the clamp there, its handle, its fold button
# (None: the rail's Tree icon), its collapsed size, whether a drag opens it
# collapsed (the folded sidebar takes nothing, so has no edge to drag).
PANELS = {
    "sidebar": dict(view="tree", default=320, sizes=(450, 250, 600), min=200, under=20,
                    max=WIDTH // 2, over=WIDTH - 20, small=(1000, HEIGHT), small_max=500,
                    handle="#sidebar-handle", button=None, collapsed=0, kept=420, dragged=None),
    "log": dict(view="timeline", default=280, sizes=(200, 450, 600), min=100, under=10,
                max=HEIGHT - BAR - 120, over=HEIGHT - 5, small=(WIDTH, 600),
                small_max=600 - BAR - 120, handle="#log-handle", button="#log-collapse",
                collapsed=LOG_STRIP, kept=350, dragged=250),
}
ELEMENT = {"sidebar": "sidebar", "log": "log-panel"}

# Everything the panels move, read in one task: the bar's box, the top of
# what covers the Tree view's bottom (the zoomed-in strip over the bar), the
# rail's and the sidebar's width (and where it ends), the Log's height, the
# camera's visible viewport, the banner, and every card's box.
_GEOMETRY = """() => {
  const d = document.getElementById('bar').getBoundingClientRect();
  const z = document.getElementById('zoomed').getBoundingClientRect();
  const s = document.getElementById('sidebar').getBoundingClientRect();
  const b = document.querySelector('#banner-stack .banner');
  return {
    barTop: d.top, barHeight: d.height, barLeft: d.left, bottomTop: z.top,
    rail: document.getElementById('rail').getBoundingClientRect().width,
    sidebar: s.width, sidebarBottom: s.bottom,
    log: document.getElementById('log-panel').getBoundingClientRect().height,
    left: sidebarWidth(), view: visibleViewport(), width: innerWidth, height: innerHeight,
    banner: b ? b.getBoundingClientRect().toJSON() : null,
    collapsed: {
      log: document.getElementById('log-panel').classList.contains('collapsed'),
      sidebar: document.getElementById('sidebar').classList.contains('collapsed'),
    },
    k: d3.zoomTransform(svg.node()).k,
    cards: [...document.querySelectorAll('#canvas g.node')].map(g => {
      const r = g.querySelector('[data-part="card"]').getBoundingClientRect();
      return { uid: g.__data__.data.uid, x: r.left, y: r.top, right: r.right, bottom: r.bottom };
    }),
  };
}"""

# F, pressed on the window as the camera keys are, returning the frontier it
# framed (from the displayed state, in the press's own task).
_PRESS_F = ("() => { window.dispatchEvent(new KeyboardEvent('keydown', {key: 'f'}));"
            " return runningFrontier().map(n => n.data.uid); }")
_PRESS_R = "() => window.dispatchEvent(new KeyboardEvent('keydown', {key: 'r'}))"
_TRANSFORM = "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')"
_RUNNING = "Object.values(window.kleinDebug().displayed).some(e => e.status === 'RUNNING')"


class _PanelsCase(DashboardCase):
    """One mock, gateway and browser for the class; every test starts from
    the dashboard as first opened."""

    GATEWAY = {"poll_interval": 0.05}
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # No 300 ms camera flights (reduced motion): where R and F land is
        # checked, not the animation.
        cls.page.emulate_media(reduced_motion="reduce")

    def setUp(self):
        self.fresh()

    # -- helpers ---------------------------------------------------------- #
    def fresh(self):
        """The dashboard as first opened: default panels, connected, still."""
        b = self.browser
        b.base_url = self.gw.url
        b.page.set_viewport_size({"width": WIDTH, "height": HEIGHT})
        b.open(wait_nodes=13, fresh=True, unfold=True)
        b.wait_connected()
        self.settle()

    def settle(self):
        """No card, link or camera transition left (``BrowserProbe.settle``)."""
        self.browser.settle()

    def geometry(self):
        return self.browser.page.evaluate(_GEOMETRY)

    def drag_to(self, panel, size):
        """Drag the Log's top edge to ``size`` px above the bar, or the
        sidebar's right edge to ``size`` px right of the rail."""
        g = self.geometry()
        if panel == "log":
            x = g["rail"] + (g["width"] - g["rail"]) / 2
            top = g["barTop"] - g["log"]
            self.browser.drag((x, top), (x, g["barTop"] - size))
        else:
            edge = g["rail"] + g["sidebar"]
            self.browser.drag((edge, g["height"] / 3), (g["rail"] + size, g["height"] / 3))

    def toggle(self, panel):
        """Fold or unfold a panel by its toggle: the Log's button, the
        sidebar's rail icon."""
        if panel == "log":
            self.browser.page.click(PANELS[panel]["button"])
        else:
            self.browser.toggle_panel()

    def assert_size(self, panel, expected, msg=None):
        """The panel's size; for the sidebar, the camera's left edge agrees
        with it (right of the rail), and it ends on the bar, which runs
        under it from the rail."""
        g = self.geometry()
        if panel == "log":
            self.assertAlmostEqual(g["log"], expected, delta=1, msg=msg)
        else:
            self.assertAlmostEqual(g["sidebar"], expected, delta=1, msg=msg)
            for got in (g["left"], g["view"]["left"]):
                self.assertAlmostEqual(got - g["rail"], expected, delta=1, msg=msg)
            if expected:
                self.assertAlmostEqual(g["sidebarBottom"], g["bottomTop"], delta=1, msg=msg)
            self.assertAlmostEqual(g["barLeft"], g["rail"], delta=1, msg=msg)
        return g

    def assert_visible(self, g, uids, what):
        """Each card lies wholly in the visible viewport: right of the sidebar,
        below the banner strip, above the zoomed-in strip over the bar."""
        cards = {c["uid"]: c for c in g["cards"]}
        for uid in uids:
            c = cards[uid]
            self.assertGreaterEqual(c["x"], g["left"] - 1, f"{what}: uid {uid} under the sidebar")
            self.assertLessEqual(c["right"], g["width"] + 1, f"{what}: uid {uid} off the right")
            self.assertGreaterEqual(c["y"], g["view"]["top"] - 1, f"{what}: uid {uid} off the top")
            self.assertLessEqual(c["bottom"], g["bottomTop"] + 1,
                                 f"{what}: uid {uid} under the strips ({c} vs {g['bottomTop']})")

    def assert_framed(self, what, centred=False):
        """After R the whole tree fits the visible viewport and fills it one
        way, unless it stops at 1:1 (and, with ``centred``, is centred across
        it); after F the running frontier lies in it."""
        b = self.browser
        b.page.evaluate(_PRESS_R)
        self.settle()
        g = self.geometry()
        self.assertEqual(len(g["cards"]), 13, what)
        self.assert_visible(g, [c["uid"] for c in g["cards"]], f"R, {what}")
        xs = [c["x"] for c in g["cards"]] + [c["right"] for c in g["cards"]]
        ys = [c["y"] for c in g["cards"]] + [c["bottom"] for c in g["cards"]]
        fill = max((max(xs) - min(xs)) / (g["width"] - g["left"]),
                   (max(ys) - min(ys)) / g["view"]["height"])
        if g["k"] < 1:
            self.assertGreater(fill, 0.6, f"R, {what}: not fitted")
        if centred:
            self.assertAlmostEqual((min(xs) + max(xs)) / 2, (g["left"] + g["width"]) / 2,
                                   delta=2, msg=f"R, {what}: not centred")
        frontier = self.press_f()
        self.assertTrue(frontier, what)
        self.settle()
        self.assert_visible(self.geometry(), frontier, f"F, {what}")

    def press_f(self):
        """F while something runs; the frontier it framed. A lap can end
        between the wait and the press, so a press that framed nothing is
        tried again."""
        for _ in range(10):
            self.browser.page.wait_for_function(_RUNNING)
            frontier = self.browser.page.evaluate(_PRESS_F)
            if frontier:
                return frontier
        return []



class PanelsTest(_PanelsCase):
    """The sidebar and the Log, each in a subTest of the same checks."""

    def test_dragging_resizes_within_the_clamps(self):
        b = self.browser
        for panel, p in PANELS.items():
            with self.subTest(panel):
                self.fresh()
                b.view(p["view"])
                self.assert_size(panel, p["default"], "the default")
                for size in p["sizes"]:
                    self.drag_to(panel, size)
                    self.assert_size(panel, size)
                self.drag_to(panel, p["under"])             # below the minimum
                self.assert_size(panel, p["min"])
                self.drag_to(panel, p["over"])              # past the maximum
                self.assert_size(panel, p["max"])
                # A smaller window clamps it again, and the window's own size
                # gives the chosen size back.
                w, h = p["small"]
                b.page.set_viewport_size({"width": w, "height": h})
                try:
                    self.browser.page.wait_for_function(
                        "(n) => Math.abs(document.getElementById(n[0]).getBoundingClientRect()"
                        "[n[1]] - n[2]) < 1", arg=[ELEMENT[panel], "height" if panel == "log"
                                                   else "width", p["small_max"]])
                    if panel == "sidebar":
                        g = self.geometry()
                        self.assertAlmostEqual(g["left"] - g["rail"], p["small_max"], delta=1)
                finally:
                    b.page.set_viewport_size({"width": WIDTH, "height": HEIGHT})
                if panel == "sidebar":
                    b.page.wait_for_function(
                        f"document.getElementById('sidebar').offsetWidth === {p['max']}")
                b.page.evaluate(_PRESS_R)
                self.settle()
                b.screenshot(SHOTS, f"{panel}_at_max")

    def test_the_size_survives_a_reload_and_collapse_toggles(self):
        """Each panel's size and fold, the view it is in, and the settings
        survive a reload."""
        b = self.browser
        for panel, p in PANELS.items():
            with self.subTest(panel):
                self.fresh()
                b.view(p["view"])
                self.drag_to(panel, p["kept"])
                b.open(wait_nodes=13, unfold=True)          # the view is kept too
                self.assertEqual(b.shown_view(), p["view"])
                self.assert_size(panel, p["kept"], "after a reload")

                b.page.locator(p["handle"]).dblclick()
                g = self.assert_size(panel, p["collapsed"], "collapsed")
                self.assertTrue(g["collapsed"][panel])
                if panel == "log":                  # its header stays, to unfold it
                    self.assertEqual(b.page.get_attribute(p["button"], "aria-expanded"), "false")
                    self.assertEqual(b.page.get_attribute(p["button"], "aria-label"),
                                     "Expand Log")
                    self.assertFalse(b.page.is_visible("#log-rows"))
                else:                               # nothing left of it, the rail says so
                    self.assertFalse(b.page.is_visible("#bb-panel"))
                    self.assertEqual(b.rail_icon("tree"),
                                     {"title": "Blackboard", "label": "Blackboard", "pressed": True})
                b.open(wait_nodes=13, unfold=True)
                self.assertTrue(self.geometry()["collapsed"][panel], "collapsed after a reload")
                self.assert_size(panel, p["collapsed"])
                self.toggle(panel)
                self.assertFalse(self.geometry()["collapsed"][panel])
                self.assert_size(panel, p["kept"], "expanding restores the size")
                if p["button"]:
                    self.assertEqual(b.page.get_attribute(p["button"], "aria-expanded"), "true")

                self.toggle(panel)                  # the toggle folds it again
                self.assert_size(panel, p["collapsed"])
                self.toggle(panel)
                self.assert_size(panel, p["kept"])
                self.assertTrue(b.focus_released(),
                                "a mouse click lets go of the focus, so R/F work right away")
                b.page.locator(p["handle"]).dblclick()      # and so does its edge
                self.assert_size(panel, p["collapsed"])
                if not p["dragged"]:
                    self.toggle(panel)
                    continue
                self.drag_to(panel, p["dragged"])           # dragging a collapsed panel
                self.assertFalse(self.geometry()["collapsed"][panel])   # opens it at that size
                self.assert_size(panel, p["dragged"])
                b.open(wait_nodes=13, unfold=True)
                self.assert_size(panel, p["dragged"], "the dragged size after a reload")
        with self.subTest("settings"):                  # the theme and the layout too
            self.fresh()
            self.addCleanup(self.fresh)
            b.set_setting("theme", "light")
            b.set_layout("horizontal")
            b.open(wait_nodes=13, unfold=True)
            self.assertEqual((b.setting("theme"), b.setting("layout"), b.page.evaluate(THEME)),
                             ("light", "horizontal", "light"))

    def test_storage_that_throws_leaves_the_default_panels(self):
        """Blocked storage: the panels at their defaults, the Tree view, the
        vertical layout and the theme Auto, so a dark system shows Dim; each
        still changes, unsaved."""
        page = self.browser.browser.new_page(viewport={"width": WIDTH, "height": HEIGHT},
                                             color_scheme="dark")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            page.add_init_script("Object.defineProperty(window, 'localStorage',"
                                 " { get() { throw new Error('storage blocked'); } });")
            page.goto(self.gw.url)
            # CrossDoor as it opens: it fits, so unfolded.
            page.wait_for_function("document.querySelectorAll('#canvas g.node').length === 13")
            self.assertEqual(page.evaluate(THEME), "dark")
            self.assertEqual(page.evaluate("() => [document.body.dataset.view,"
                                           " KleinSettings.treeLayout()]"), ["tree", "vertical"])
            for panel, p in PANELS.items():
                with self.subTest(panel):
                    if p["view"] != "tree":                             # saving throws too
                        page.click(f'#rail [data-view="{p["view"]}"]')
                    self.assertEqual(page.evaluate("() => document.body.dataset.view"), p["view"])
                    size = (f"() => document.getElementById('{ELEMENT[panel]}')"
                            f".{'offsetHeight' if panel == 'log' else 'offsetWidth'}")
                    self.assertEqual(page.evaluate(size), p["default"])
                    page.dblclick(p["handle"])
                    self.assertEqual(page.evaluate(size), p["collapsed"])
            with self.subTest("settings"):
                page.click('#rail [data-popover="settings"]')
                page.click('#popover [data-setting="theme"] [data-value="light"]')
                page.click('#popover [data-setting="layout"] [data-value="horizontal"]')
                self.assertEqual(page.evaluate(THEME), "light")
                self.assertEqual(page.evaluate("() => KleinSettings.treeLayout()"), "horizontal")
        finally:
            page.close()
        self.assertEqual(errors, [])

    def test_a_stored_theme_wins_before_the_first_paint_and_auto_follows_the_system(self):
        """klein.theme light or dark wins over the system and is on <html> as
        soon as the page is parsed, before any module runs, so the other theme
        never flashes; Auto, or anything else, follows the system, also when
        it changes while the page is open."""
        page = self.browser.browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        try:
            page.add_init_script(RECORD_PARSED_THEME)
            page.goto(self.gw.url)
            for stored, system, shown in (("light", "dark", "light"), ("dark", "light", "dark"),
                                          ("auto", "light", "light"), ("sepia", "dark", "dark"),
                                          (None, "light", "light")):
                with self.subTest(stored=stored, system=system):
                    page.emulate_media(color_scheme=system)
                    page.evaluate("(t) => t === null ? localStorage.removeItem('klein.theme')"
                                  " : localStorage.setItem('klein.theme', t)", stored)
                    page.reload()
                    self.assertEqual(page.evaluate(THEME), shown)
                    self.assertEqual(page.evaluate(PARSED_THEME),
                                     stored if stored in ("light", "dark") else None)
            page.emulate_media(color_scheme="dark")         # Auto, the system turns dark
            self.assertEqual(page.evaluate(THEME), "dark")
        finally:
            page.close()

    def test_banners_stay_over_the_visible_canvas(self):
        """At every panel size the banner lies above the bar, centred over
        the view right of the side panel: the sidebar in the Tree view, the
        rail alone in the Timeline view."""
        b = self.browser
        for panel, p in PANELS.items():
            with self.subTest(panel):
                self.fresh()
                b.view(p["view"])
                b.page.evaluate("() => showBanner('test', 'A banner over the canvas')")
                b.page.wait_for_function("document.querySelector('#banner-stack .banner')"
                                         ".getAnimations().length === 0")     # its slide in
                try:
                    for size in (p["min"], *p["sizes"][:2], p["max"], None):
                        if size is None:
                            self.toggle(panel)
                        else:
                            self.drag_to(panel, size)
                        g = self.geometry()
                        where = f"{panel} at {size or 'collapsed'}"
                        box = g["banner"]
                        self.assertIsNotNone(box, where)
                        self.assertGreater(box["height"], 0, where)
                        self.assertGreaterEqual(box["top"], 0, where)
                        self.assertLessEqual(box["bottom"], g["barTop"],
                                             f"banner under the bar, {where}")
                        side = g["left"] if panel == "sidebar" else g["rail"]
                        self.assertAlmostEqual((box["left"] + box["right"]) / 2,
                                               (side + g["width"]) / 2, delta=1, msg=where)
                finally:
                    b.page.evaluate("() => hideBanner('test')")


class CameraTest(_PanelsCase):
    """R and F frame the canvas the panels leave, and selecting brings a
    node into it."""

    def test_r_and_f_frame_the_space_the_panels_leave(self):
        b = self.browser
        with self.subTest("a load fits the tree as R does"):
            b.open(wait_nodes=13)                           # it fits, so it opens unfolded
            self.settle()
            loaded = b.page.evaluate(_TRANSFORM)
            b.key("r")
            self.settle()
            self.assertEqual(b.page.evaluate(_TRANSFORM), loaded)
        # Every card, and R to fit them all.
        b.unfold_all()
        b.key("r")
        self.settle()
        with self.subTest("F focuses the frontier, R goes back"):
            fitted = b.page.evaluate(_TRANSFORM)
            g = self.geometry()
            self.assertEqual(len(g["cards"]), 13)
            self.assert_visible(g, [c["uid"] for c in g["cards"]], "after R")
            frontier = self.press_f()
            self.assertTrue(frontier)
            focused = b.page.evaluate(
                "() => [...document.querySelectorAll('#canvas g.node')]"
                ".filter(g => g.querySelector('.node-rect.focused'))"
                ".map(g => g.__data__.data.uid)")
            self.assertEqual(sorted(focused), sorted(frontier))
            self.settle()
            self.assertNotEqual(b.page.evaluate(_TRANSFORM), fitted)
            self.assert_visible(self.geometry(), frontier, "F")
            b.key("r")
            self.settle()
            self.assertEqual(b.page.evaluate(_TRANSFORM), fitted)

        with self.subTest("both layouts, above the bar"):
            self.fresh()
            for layout in ("vertical", "horizontal"):
                b.set_layout(layout)
                self.assertAlmostEqual(self.geometry()["barHeight"], BAR, delta=1)
                self.assert_framed(layout)
                b.screenshot(SHOTS, f"{layout}_layout")
            b.set_layout("vertical")

        with self.subTest("sidebar"):
            self.fresh()
            p = PANELS["sidebar"]
            for width in (p["min"], 450, p["max"]):
                self.drag_to("sidebar", width)
                self.assert_size("sidebar", width)
                self.assert_framed(f"sidebar {width} px", centred=True)
            # Folding nudges the camera by half the change, so the tree stays
            # centred in the space left.
            b.page.evaluate(_PRESS_R)
            self.settle()
            centre = "() => { const c = [...document.querySelectorAll('#canvas [data-part=card]')]" \
                     ".map(e => e.getBoundingClientRect()); return (Math.min(...c.map(r => r.left))" \
                     " + Math.max(...c.map(r => r.right))) / 2; }"
            before = b.page.evaluate(centre)
            b.toggle_panel()
            self.settle()
            self.assertAlmostEqual(b.page.evaluate(centre) - before, -p["max"] / 2, delta=2)
            self.assert_size("sidebar", 0)
            self.assert_framed("sidebar collapsed", centred=True)
            b.screenshot(SHOTS, "sidebar_collapsed")

        with self.subTest("selecting reveals the node beside the inspector"):
            self.fresh()
            self.assert_selection_revealed()

    def assert_selection_revealed(self):
        """Selecting a node on screen leaves the camera be; one off screen,
        or folded away, is brought into view (unfolded) beside the
        inspector, at the same zoom. At 1280 × 720, R fits the tree beside
        the open inspector, and a click on any card selects it without the
        inspector covering it."""
        b = self.browser
        camera = b.page.evaluate(_TRANSFORM)
        b.click_card(2)                                 # Script, far left: in view
        self.settle()
        self.assert_beside_inspector(2, "selected in view")
        self.assertEqual(b.page.evaluate(_TRANSFORM), camera, "the camera moved")
        before = b.camera()
        b.page.evaluate("() => svg.call(zoomBehavior.translateBy, -2000, 0)")   # 13 off screen
        b.select(13)
        self.settle()
        self.assert_beside_inspector(13, "selected off screen")
        self.assertEqual(b.camera()["k"], before["k"], "revealing zooms")
        g = self.geometry()                 # only as far as it takes: it stops at the left edge
        card = next(c for c in g["cards"] if c["uid"] == 13)
        self.assertLess(card["x"] - g["view"]["left"], card["right"] - card["x"],
                        "revealing moved past the edge")
        b.page.evaluate(FOLD, 7)                        # DoorClosed hides PickLock
        self.settle()
        b.select(11)
        self.settle()
        self.assert_beside_inspector(11, "selected in a fold")
        b.page.set_viewport_size({"width": 1280, "height": 720})
        b.key("r")
        self.settle()
        b.screenshot(SHOTS, "selected_1280")
        for uid in [c["uid"] for c in self.geometry()["cards"]]:
            b.click_card(uid)
            self.settle()
            self.assertEqual(b.selection(), {"kind": "node", "uid": uid})
            self.assert_beside_inspector(uid, "1280 × 720")
        b.clear_selection()

    def assert_beside_inspector(self, uid, what):
        """uid's card is in the visible viewport, wholly left of the open
        inspector, which shows it (once painted)."""
        self.browser.next_frame()
        g, insp = self.geometry(), self.browser.inspector()
        self.assertEqual(insp["uid"], uid, what)
        self.assert_visible(g, [uid], what)
        card = next(c for c in g["cards"] if c["uid"] == uid)
        self.assertLessEqual(card["right"], insp["box"]["left"], f"{what}: under the inspector")

    def test_r_stops_at_one_to_one(self):
        """The small patrol tree, with the sidebar folded, would fit at ~1.4:
        R never zooms in past 1:1."""
        b = self.browser
        with MockTarget(tree="patrol") as robot, GatewayProbe(robot.port) as gw:
            b.base_url = gw.url
            b.open(wait_nodes=1, fresh=True)
            self.settle()
            b.toggle_panel()
            self.settle()
            b.page.evaluate(_PRESS_R)
            self.settle()
            g = self.geometry()
            self.assertAlmostEqual(g["k"], 1.0, places=6)
            self.assert_visible(g, [c["uid"] for c in g["cards"]], "R, patrol")
            b.screenshot(SHOTS, "patrol_r_one_to_one")

    def test_r_fits_a_large_tree(self):
        """409 cards fit only well below the usual 0.1 zoom floor: R lowers the
        floor to the tree. And with that many cards a relayout jumps, unanimated."""
        b = self.browser
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "large.btlog"
            write_large_tree(path)
            with GatewayProbe(1, extra_args=["--open-log", str(path)]) as gw:
                b.base_url = gw.url
                b.open(wait_nodes=1, fresh=True)
                self.settle()
                with self.subTest("unfolding hundreds of cards doesn't animate"):
                    got = b.page.evaluate(
                        "() => ({ opened: KleinTree.unfoldAll(),"
                        " animated: [...document.querySelectorAll('#canvas g.node, #canvas path.link')]"
                        ".filter(el => el.__transition).length })")
                    self.assertEqual(got, {"opened": 2, "animated": 0})
                b.page.evaluate(_PRESS_R)
                self.settle()
                g = self.geometry()
                self.assertEqual(len(g["cards"]), 409)
                self.assert_visible(g, [c["uid"] for c in g["cards"]], "R, 409 cards")
                self.assertLess(g["k"], 0.1)
                self.assertLessEqual(b.page.evaluate("() => zoomBehavior.scaleExtent()[0]"),
                                     g["k"])
                b.screenshot(SHOTS, "large_tree_r")

    def test_camera_keys_work_with_focus_in_any_pane(self):
        """R fits the tree wherever the focus is: the transport, the rail, a
        setting in the settings popover and a board's disclosure. A mouse
        click on a setting or a board lets go of the focus, so Space and the
        arrows reach the dashboard too."""
        b = self.browser
        b.key("r")
        self.settle()
        fitted = b.page.evaluate(_TRANSFORM)
        for where in ("transport button", "rail button", "setting", "board disclosure"):
            with self.subTest(focus=where):
                b.page.evaluate("() => zoomBehavior.translateBy(svg, 120, 80)")
                self.assertNotEqual(b.page.evaluate(_TRANSFORM), fitted)
                b.focus_control(where)
                b.key("r")
                self.settle()
                self.assertEqual(b.page.evaluate(_TRANSFORM), fitted)
        for where in ("setting", "board disclosure"):
            with self.subTest(click=where):
                b.click_control(where)
                self.assertTrue(b.focus_released(), where)


class RecorderTest(_PanelsCase):
    """The rail's recorder (#recorder: its mark, the length kept and Save)."""

    def test_the_recorder_shows_the_kept_recording(self):
        b = self.browser
        b.page.wait_for_function("document.getElementById('rec-info').title"
                                 ".includes('transitions')")
        r, count = b.page.evaluate(
            f"() => [({_RECORDER})(),"
            " window.kleinDebug().segments.reduce((n, s) => n + s.headSeq - s.startSeq, 0)]")
        got = re.match(r"^Recording · (\d+:\d\d) · ([\d.]+)(k?) transitions · \d+ kB$", r["title"])
        self.assertTrue(got, r["title"])
        # The rail: the length kept, as in the tooltip (m:ss below an hour).
        self.assertEqual(r["length"], got.group(1))
        self.assertAlmostEqual(float(got.group(2)) * (1000 if got.group(3) else 1), count,
                               delta=max(30, count * 0.06))     # a few polls apart
        self.assertEqual((r["state"], r["mark"]), ("on", "dot"))
        self.assertEqual((r["save"]["disabled"], r["save"]["hidden"]), (False, False))
        self.assertRegex(r["save"]["title"], r"^Save recording · 1 tree run · \d+ kB$")

    def test_recorder_wording(self):
        """``KleinRecorder.summary`` on hand-made mirrors: lengths, counts,
        sizes, caps; offline, off and an opened file."""
        cases = """() => {
          const seg = (startSeq, headSeq, bbStart) => ({startSeq, headSeq, bb: {tStart: bbStart}});
          const rec = (o) => Object.assign({segments: [seg(0, 4800, 1e6)], head: 601e6,
                                            tMin: 1e6, bytes: [60000, 40000], capped: []}, o);
          const s = (r, support = "on", online = true) => KleinRecorder.summary(r, support, online);
          return [
            s(rec({})),
            s(rec({tMin: 601e6 - 14 * 60e6})),                       // a slow tree keeps more
            s(rec({segments: [seg(0, 1000000, 1e6), seg(0, 2500000, 2e6)],
                   bytes: [180e6, 64e6], capped: ["blackboard"], head: 601e6, tMin: 1e6})),
            s(rec({capped: ["transitions", "blackboard"], tMin: 421e6,
                   segments: [seg(10, 20, 541e6)]})),
            s(rec({head: 3600e6 + 3.9e8, tMin: 0})),
            s(rec({bytes: null})),
            s(rec({bytes: [300, 100]})), s(rec({bytes: [400, 100]})),
            s(rec({}), "off"), s(rec({}), "unsupported"), s(undefined, null),
            s(rec({segments: [], head: null, tMin: null})),
            s(rec({}), "on", false),
            s(rec({source: "file", name: "t11.btlog"}), "file", false),
          ];
        }"""
        on = lambda text, length="10:00", note="": {"state": "on", "text": text, "note": note,
                                                     "length": length}
        off = lambda text: {"state": "off", "text": text, "note": "", "length": ""}
        self.assertEqual(self.browser.page.evaluate(cases), [
            on("Recording · 10:00 · 4800 transitions · 100 kB"),
            on("Recording · 14:00 · 4800 transitions · 100 kB", "14:00"),
            on("Recording · 10:00 · 3.5M transitions · 244 MB",
               note="blackboard history: last 10 min (size limit)"),
            on("Recording · 3:00 · 10 transitions · 100 kB", "3:00",
               note="transitions: last 3 min (size limit) · "
                    "blackboard history: last 1 min (size limit)"),
            on("Recording · 1:06:30 · 4800 transitions · 100 kB", "1.1 h"),
            on("Recording · 10:00 · 4800 transitions"),
            on("Recording · 10:00 · 4800 transitions · <1 kB"),
            on("Recording · 10:00 · 4800 transitions · 1 kB"),
            off("Recording off (--record-buffer 0)"),
            off("Recording needs BehaviorTree.CPP ≥ 4.3.3"),
            on("Recording · waiting for the robot", "0:00"),
            on("Recording · waiting for the robot", "0:00"),
            {"state": "offline", "text": "Not recording · 10:00", "note": "", "length": "10:00"},
            {"state": "file", "text": "t11.btlog · 10:00 · 4800 transitions", "note": "",
             "length": ""},
        ])

    def test_one_width_whatever_it_says_and_the_bar_stays_one_row(self):
        """A 12 h capped recording: the rail's length reads "12 h", uncut, at
        the recorder's one width, which hovering doesn't change either; the
        tooltip holds it all, the size-limit notes on a line of their own. In
        a 700 px window the bar stays one row in both views, live and in the
        past, its mode slot and clock in one place at one width, and the page
        never scrolls sideways."""
        b = self.browser
        try:
            # Every render shows this mirror in the recorder instead of the live one.
            b.page.evaluate("""() => {
              const show = KleinRecorder.show, draw = render;
              const seg = {startSeq: 0, headSeq: 3500000, bb: {tStart: 43021e6}};
              const fake = {segments: [seg], head: 43201e6, tMin: 1e6, bytes: [180e6, 64e6],
                            capped: ["transitions", "blackboard"]};
              render = () => { draw(); show(fake, "on", true); };
              show(fake, "on", true);
            }""")
            rest = b.page.evaluate(_RECORDER)
            hovered = {}
            for part in ("#rec-info", "#rec-save"):
                b.page.hover(part)
                hovered[part] = b.page.evaluate(_RECORDER)
            b.page.set_viewport_size({"width": 700, "height": HEIGHT})
            fits = b.page.evaluate(_FITS)
            b.screenshot(SHOTS, "narrow_700")
        finally:
            b.page.reload()
            b.page.set_viewport_size({"width": WIDTH, "height": HEIGHT})
        self.assertEqual((rest["length"], rest["lengthCut"]), ("12 h", False))
        self.assertEqual(rest["title"], "Recording · 12:00:00 · 3.5M transitions · 244 MB\n"
                                        "transitions: last 12 h (size limit) · "
                                        "blackboard history: last 3 min (size limit)")
        for part, got in hovered.items():
            self.assertEqual(got["boxes"], rest["boxes"], f"hovering {part} moved the recorder")
        # The mode slot and the clock keep their place and width, live or not.
        slots = {tuple((i["left"], i["width"]) for i in items[2:4]) for *_, items, _ in fits}
        self.assertEqual(len(slots), 1, slots)
        self.assertEqual(slots.pop()[0][1], 76, "the mode slot's width")
        for view, past, page_width, window, items, bar in fits:
            with self.subTest(view=view, past=past):
                self.assertLessEqual(page_width, window, "the page scrolls sideways")
                for a, b_ in zip(items, items[1:]):
                    self.assertLessEqual(a["right"], b_["left"] + 0.5, "side by side, no overlap")
                    self.assertAlmostEqual(a["top"] + a["height"] / 2,
                                           b_["top"] + b_["height"] / 2, delta=1, msg="one row")
                self.assertLessEqual(items[-1]["right"], bar["right"] + 0.5)
                self.assertGreaterEqual(items[-1]["width"], 24, "the overview keeps 24 px")


# The recorder as painted: its state and mark, its tooltip, its length (and
# whether it is cut), Save, and the boxes of the recorder and its parts.
_RECORDER = """() => {
  const r = document.getElementById('recorder'), len = document.getElementById('rec-len');
  const save = document.getElementById('rec-save');
  const mark = r.querySelector('#rec-mark [data-mark]');
  return {
    state: r.dataset.state, mark: mark ? mark.dataset.mark : null,
    title: document.getElementById('rec-info').title,
    length: len.textContent, lengthCut: len.scrollWidth > len.clientWidth,
    save: { disabled: save.disabled, hidden: save.hidden, title: save.title },
    boxes: [r, len, save, document.getElementById('rail')].map(e => {
      const b = e.getBoundingClientRect(); return [b.left, b.top, b.width, b.height]; }),
  };
}"""

# Per view, live and paused: the page's scroll width, the window's, each of
# the bar's parts in order (transport, the stepper's slot, the mode, the
# clock, the overview) and the bar's box.
_FITS = """async () => {
  const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const out = [];
  for (const view of ['timeline', 'tree']) {
    document.querySelector(`#rail [data-view="${view}"]`).click();
    for (const past of [false, true]) {
      const s = recordingStore.recording.segments.at(-1);
      seek(past ? KleinCursor.pause(s.id, s.headSeq - 1) : KleinCursor.live());
      await frame();
      const bar = document.getElementById('bar');
      out.push([view, past, document.scrollingElement.scrollWidth, innerWidth,
        ['transport', 'tr-steps', 'tr-mode', 'tr-clock', 'overview'].map(id =>
          document.getElementById(id).getBoundingClientRect().toJSON()),
        bar.getBoundingClientRect().toJSON()]);
    }
  }
  return out;
}"""


# -- size limits ------------------------------------------------------------ #
_CAPPED = """() => {
  const rec = recordingStore.recording;
  const [text, note = ''] = document.getElementById('rec-info').title.split('\\n');
  return {
    text, note,
    head: rec ? rec.head : null, tMin: rec ? rec.tMin : null,
    bbStarts: rec ? rec.segments.map(s => s.bb.tStart) : null,
  };
}"""


class CappedGatewayProbe(GatewayProbe):
    """The gateway with tiny size caps and 64-record chunks, so the caps bind
    within seconds. Only the gateway's Python model is patched."""

    MAX_BYTES = 6_000
    BB_MAX_BYTES = 400
    _CODE = ("import sys, functools; from klein import cli, gateway, recording; "
             "recording.CHUNK_SIZE = 64; "
             "cli.Recording = functools.partial(recording.Recording, "
             "max_bytes={mb}, bb_max_bytes={bb}); "
             "gateway.POLL_INTERVAL = float(sys.argv.pop(1)); cli.main_cli()")

    def __init__(self, robot_port, **kwargs):
        super().__init__(robot_port, poll_interval=0.02, **kwargs)
        self.launcher = ["-c", self._CODE.format(mb=self.MAX_BYTES, bb=self.BB_MAX_BYTES),
                         "0.02"]


class ForcedCapTest(DashboardCase):
    """Tiny caps: both "(size limit)" notes appear, worded from the mirror,
    and each head frame reports the size after that drain's eviction."""

    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = None

    @classmethod
    def make_gateway(cls, robot_port):
        return CappedGatewayProbe(robot_port, debug=True)

    @staticmethod
    def expected_note(capped):
        """Both "(size limit)" notes, worded from the store as ``_CAPPED`` read it."""
        bb_since = min(t for t in capped["bbStarts"] if t is not None)
        return (f"transitions: last {fmt_span(capped['head'] - capped['tMin'])} (size limit) · "
                f"blackboard history: last {fmt_span(capped['head'] - bb_since)} (size limit)")

    def test_caps_show_notes_and_head_bytes_are_post_eviction(self):
        b, gw = self.browser, self.gw
        with gw.watch() as ws:
            b.open(wait_nodes=13, unfold=True)
            b.page.wait_for_function(
                "(() => { const r = recordingStore.recording;"
                " return r && r.capped.includes('transitions') && r.capped.includes('blackboard'); })()",
                timeout=40000)
            # The recorder shows what the last render painted; the store may have
            # moved on since (a head, an eviction). Read again for a few frames
            # until what is painted matches the store read in the same task.
            for _ in range(20):
                capped = b.page.evaluate(_CAPPED)
                if capped["note"] == self.expected_note(capped):
                    break
                b.next_frame()
            b.screenshot(SHOTS, "recorder_capped")
            heads = ws.of_type("head")
            self.assertTrue(heads)
            for frame in heads:
                self.assertIn("bytes", frame)
                self.assertIsInstance(frame["capped"], list)
                self.assertTrue(set(frame["capped"]) <= {"transitions", "blackboard"})
                # After eviction the blackboard is within its sub-cap unless only
                # bases are left, and the total within the cap whenever a sealed
                # chunk could have gone (64-record chunks: < 1 kB each).
                self.assertLessEqual(sum(frame["bytes"]), CappedGatewayProbe.MAX_BYTES,
                                     f"head frame reports pre-eviction size: {frame}")
            self.assertTrue(any("transitions" in f["capped"] for f in heads))
            self.assertTrue(any("blackboard" in f["capped"] for f in heads))

            bb_since = min(t for t in capped["bbStarts"] if t is not None)
            self.assertEqual(capped["note"], self.expected_note(capped))
            self.assertTrue(capped["text"].startswith(
                f"Recording · {fmt_hms(capped['head'] - capped['tMin'])} · "), capped)
            # The browser's blackboard start equals the gateway's.
            state = gw.require_debug_state()
            gw_bb = min(s["t_start"] for s in state["blackboard"] if s["t_start"] is not None)
            self.assertLessEqual(abs(gw_bb - bb_since), 2_000_000)


if __name__ == "__main__":
    unittest.main()

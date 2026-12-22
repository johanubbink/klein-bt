"""The resizable panels, the Tree view's sidebar (the Blackboard panel), the
inspector's left edge and the Timeline view's two splitters (Log | map, top
| Timeline), the camera
that frames the canvas beside the sidebar and above the bar, the settings,
and the rail's recorder.

Checked in a real browser (Playwright) on a played session of the mock. Each panel
drags to resize within its clamps (at 1280×720 too), keeps its size across a
reload, and falls back to its default when storage throws, as do the theme,
the layout and the view. The sidebar folds by double-click, its rail icon or
B; the Log | map splitter's double-click splits the top in half, the top |
Timeline one's folds the top to its 32 px strip,
hiding the map and the docked inspector but keeping the selection, folded
across a reload too. R and F frame the space the panels leave,
and banners stay over it. The recorder shows the length kept (its tooltip
the whole summary) and its size-limit notes, at one width whatever it says;
the bar stays one row in a narrow window. Skipped when Playwright is missing.
"""
import re
import tempfile
import unittest
from pathlib import Path

from klein import mock_robot
from tests.harness.model import fmt_hms, fmt_span
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.probes.page import PARSED_THEME, RECORD_PARSED_THEME, THEME
from tests.harness.targets import ReplaySite
from tests.helpers import css_px, write_large_tree
from tests.ui import FOLD, SAVE_TITLE, DashboardCase


SHOTS = "panels"                    # screenshot group (KLEIN_SHOTS=1)
WIDTH, HEIGHT = 1400, 900
RAIL = css_px("--rail")
BAR = css_px("--bar-row") + 1       # the bar in the Timeline view: its row and its top border
TREE_BAR = BAR - 1 - css_px("--sp-1")   # in the Tree view: 4 px shorter, under the zoomed-in strip
TOP_STRIP = css_px("--bar") + 1     # the folded top: its strip (the Log's header) and its border
INSPECTOR = css_px("--inspector-width")     # its default
PICKLOCK = 11


def panels(splits):
    """Per panel: its view, default, sizes to drag to, the clamps (and a drag
    past each), a smaller window and the clamp there, its handle, and what a
    double-click on it leaves (the sidebar folded to nothing; the Log | map
    splitter halved, its default; the top folded to its strip). The
    sidebar's clamps are splits.js's; the Timeline view's splitters keep
    ``splits`` (view.js SPLITS) of the view right of the rail, WIDTH - RAIL
    wide and HEIGHT - BAR high."""
    side, top = splits["side"], splits["top"]
    wide, high = WIDTH - RAIL, HEIGHT - BAR
    return {
        "sidebar": dict(view="tree", default=css_px("--sidebar-width"), sizes=(450, 250, 600), min=200,
                        under=20, max=WIDTH // 2, over=WIDTH - 20, small=(1000, HEIGHT), small_max=1000 // 2,
                        handle="#sidebar-handle", double=0),
        "side": dict(view="timeline", default=round(side["initial"] * wide), sizes=(500, 800, 400),
                     min=side["min"], under=100, max=wide - side["rest"], over=WIDTH - 20, small=(1280, 720),
                     small_max=1280 - RAIL - side["rest"], handle="#split-side", double=round(wide / 2)),
        "top": dict(view="timeline", default=round(top["initial"] * high), sizes=(200, 500, 300),
                    min=top["min"], under=20, max=high - top["rest"], over=HEIGHT - 5, small=(1280, 720),
                    small_max=720 - BAR - top["rest"], handle="#split-top", double=TOP_STRIP),
    }

ELEMENT = {"sidebar": ["sidebar", "width"], "side": ["log-panel", "width"], "top": ["tl-top", "height"]}

# Everything the panels move, read in one task: the bar's box, the top of
# what covers the Tree view's bottom (the zoomed-in strip over the bar), the
# rail's and the sidebar's width (and where it ends), the Log's width and the
# top's height (and whether it is folded), the camera's visible viewport, the
# banner, and every card's box.
_GEOMETRY = """() => {
  const d = document.getElementById('bar').getBoundingClientRect();
  const z = document.getElementById('zoomed').getBoundingClientRect();
  const s = document.getElementById('sidebar').getBoundingClientRect();
  const b = document.querySelector('#banner-stack .banner');
  return {
    barTop: d.top, barHeight: d.height, barLeft: d.left, bottomTop: z.top,
    rail: document.getElementById('rail').getBoundingClientRect().width,
    sidebar: s.width, sidebarBottom: s.bottom,
    side: document.getElementById('log-panel').getBoundingClientRect().width,
    top: document.getElementById('tl-top').getBoundingClientRect().height,
    left: sidebarWidth(), view: visibleViewport(), width: innerWidth, height: innerHeight,
    banner: b ? b.getBoundingClientRect().toJSON() : null,
    collapsed: {
      top: document.getElementById('tl-top').classList.contains('collapsed'),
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
# The inspector's width as the token says, its box, the zoom buttons' right
# edge, the camera's visible viewport, the strip's width and where its cursor
# line is painted in it (live, at its right end, placed in px: it moves only
# when the strip repaints), and the tree map's edges (Timeline view).
_INSPECTOR = """() => {
  const strip = document.getElementById('insp-strip');
  const cursor = strip?.querySelector('[data-shape=cursor]');
  return {
    token: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--inspector-width')),
    insp: document.getElementById('inspector').getBoundingClientRect().toJSON(),
    zoom: document.getElementById('zoom-buttons').getBoundingClientRect().right,
    view: visibleViewport(),
    strip: strip ? strip.clientWidth : 0,
    painted: cursor ? cursor.getBoundingClientRect().right - strip.getBoundingClientRect().left : 0,
    map: document.getElementById('tl-map').getBoundingClientRect().right,
    mapLeft: document.getElementById('tl-map').getBoundingClientRect().left,
  };
}"""
_RUNNING = "Object.values(window.kleinDebug().displayed).some(e => e.status === 'RUNNING')"


class _PanelsCase(DashboardCase):
    """One played session and browser for the class; every test starts from
    the dashboard as first opened (where the session starts again)."""

    # It opens with PickLock running for about 4 s: F has a frontier at once.
    REPLAY = {"seconds": 60, "warm": 7.6, "tree": mock_robot.CROSSDOOR}
    CLOCK = True
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # No 300 ms camera flights (reduced motion): where R and F land is
        # checked, not the animation.
        cls.page.emulate_media(reduced_motion="reduce")
        cls.url = cls.browser.base_url

    def setUp(self):
        self.fresh()
        self.splits = self.browser.page.evaluate("KleinView.SPLITS")
        self.panels = panels(self.splits)

    # -- helpers ---------------------------------------------------------- #
    def fresh(self):
        """The dashboard as first opened: default panels, connected, still."""
        b = self.browser
        b.base_url = self.url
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
        """Drag the top's bottom edge to ``size`` px below the window's top,
        the Log's right edge or the sidebar's to ``size`` px right of the
        rail."""
        g = self.geometry()
        if panel == "top":
            x = g["rail"] + 100
            self.browser.drag((x, g["top"]), (x, size))
        else:
            edge = g["rail"] + g[panel]
            y = g["top"] / 2 if panel == "side" else g["height"] / 3
            self.browser.drag((edge, y), (g["rail"] + size, y))

    def toggle(self, panel):
        """Fold or unfold a panel by its toggle: the sidebar's rail icon
        (the Blackboard's), the top's splitter."""
        self.browser.toggle_panel(panel)

    def assert_size(self, panel, expected, msg=None):
        """The panel's size; for the sidebar, the camera's left edge agrees
        with it (right of the rail), and it ends on the bar, which runs
        under it from the rail."""
        g = self.geometry()
        if panel != "sidebar":
            self.assertAlmostEqual(g[panel], expected, delta=1, msg=msg)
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
    """The sidebar and the two splitters, each in a subTest of the same
    checks: dragged to every size, and the banner over what they leave."""

    def test_dragging_resizes_within_the_clamps_under_the_banners(self):
        """Each panel drags within its clamps; at every size the banner lies
        above the bar, centred over the view right of the side panel: the
        sidebar in the Tree view, the rail alone in the Timeline view."""
        b = self.browser
        for panel, p in self.panels.items():
            with self.subTest(panel):
                self.fresh()
                b.view(p["view"])
                b.page.evaluate("() => showBanner('test', 'A banner over the canvas')")
                b.page.wait_for_function("document.querySelector('#banner-stack .banner')"
                                         ".getAnimations().length === 0")     # its slide in
                try:
                    self.assert_size(panel, p["default"], "the default")
                    for size in p["sizes"]:
                        self.drag_to(panel, size)
                        self.assert_size(panel, size)
                        self.assert_banner(panel, size)
                    self.drag_to(panel, p["under"])             # below the minimum
                    self.assert_size(panel, p["min"])
                    self.assert_banner(panel, p["min"])
                    self.drag_to(panel, p["over"])              # past the maximum
                    self.assert_size(panel, p["max"])
                    self.assert_banner(panel, p["max"])
                finally:
                    b.page.evaluate("() => hideBanner('test')")
                # A smaller window clamps it again, and the window's own size
                # gives the chosen size back.
                w, h = p["small"]
                b.page.set_viewport_size({"width": w, "height": h})
                try:
                    self.browser.page.wait_for_function(
                        "(n) => Math.abs(document.getElementById(n[0]).getBoundingClientRect()"
                        "[n[1]] - n[2]) < 1", arg=[*ELEMENT[panel], p["small_max"]])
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
                b.page.evaluate("() => showBanner('test', 'A banner over the canvas')")
                try:
                    self.toggle(panel)
                    self.assert_banner(panel, None)
                finally:
                    b.page.evaluate("() => hideBanner('test')")

    def assert_banner(self, panel, size):
        """The banner shown, under the bar, centred over the space left."""
        g = self.geometry()
        where = f"{panel} at {size or 'collapsed'}"
        box = g["banner"]
        self.assertIsNotNone(box, where)
        self.assertGreater(box["height"], 0, where)
        self.assertGreaterEqual(box["top"], 0, where)
        self.assertLessEqual(box["bottom"], g["barTop"], f"banner under the bar, {where}")
        side = g["left"] if panel == "sidebar" else g["rail"]
        self.assertAlmostEqual((box["left"] + box["right"]) / 2,
                               (side + g["width"]) / 2, delta=1, msg=where)


class PanelStorageTest(_PanelsCase):
    """What the browser keeps: the panels' sizes and folds, the view and the
    settings across a reload, and the defaults when storage throws."""

    def test_the_size_survives_a_reload_and_collapse_toggles(self):
        """The sidebar's size and fold, the view it is in, and the settings
        survive a reload. The Blackboard panel folds to 0 px by its rail
        icon (pressed while it is open), B, its edge and its header's
        button; the Tree icon only switches views, and in the Timeline view
        the Blackboard icon is disabled and B does nothing."""
        b = self.browser
        panel, p = "sidebar", self.panels["sidebar"]
        with self.subTest(panel):
            self.fresh()
            b.view(p["view"])
            self.drag_to(panel, 420)
            b.open(wait_nodes=13, unfold=True)          # the view is kept too
            self.assertEqual(b.shown_view(), p["view"])
            self.assert_size(panel, 420, "after a reload")

            b.page.locator(p["handle"]).dblclick()
            g = self.assert_size(panel, 0, "collapsed")
            self.assertTrue(g["collapsed"][panel])
            self.assertFalse(b.page.is_visible("#bb-panel"))       # nothing left of it, the rail says so
            self.assertEqual(b.rail_icon("blackboard"), {"title": "Blackboard B", "label": "Blackboard",
                                                         "pressed": False, "disabled": False})
            b.open(wait_nodes=13, unfold=True)
            self.assertTrue(self.geometry()["collapsed"][panel], "collapsed after a reload")
            self.assert_size(panel, 0)
            self.toggle(panel)
            self.assertFalse(self.geometry()["collapsed"][panel])
            self.assert_size(panel, 420, "expanding restores the size")
            self.assertTrue(b.rail_icon("blackboard")["pressed"], "open: its icon pressed")
            b.click_rail_icon("tree")                           # the shown view's icon: nothing
            self.assert_size(panel, 420, "the Tree icon only switches views")
            self.assertTrue(b.key_acted("b"))
            self.assert_size(panel, 0, "B folds it")
            self.assertFalse(b.rail_icon("blackboard")["pressed"])
            b.view("timeline")
            self.assertTrue(b.rail_icon("blackboard")["disabled"], "the Tree view's panel")
            self.assertFalse(b.key_acted("b"), "B in the Timeline view")
            b.view("tree")
            self.assert_size(panel, 0)
            self.assertTrue(b.key_acted("b"))
            self.assert_size(panel, 420, "B opens it")
            self.toggle(panel)                  # the toggle folds it again
            self.assert_size(panel, 0)
            self.toggle(panel)
            self.assert_size(panel, 420)
            b.page.click("#bb-collapse")        # and so does its header's button
            self.assert_size(panel, 0)
            self.toggle(panel)
            self.assert_size(panel, 420)
            self.assertTrue(b.focus_released(),
                            "a mouse click lets go of the focus, so R/F work right away")
            b.page.locator(p["handle"]).dblclick()      # and so does its edge
            self.assert_size(panel, 0)
            self.toggle(panel)
        with self.subTest("settings"):                  # the theme and the layout too
            self.fresh()
            self.addCleanup(self.fresh)
            b.set_setting("theme", "light")
            b.set_layout("horizontal")
            b.open(wait_nodes=13, unfold=True)
            self.assertEqual((b.setting("theme"), b.setting("layout"), b.page.evaluate(THEME)),
                             ("light", "horizontal", "light"))

    def test_the_splitters_halve_fold_and_survive_a_reload(self):
        """The Timeline view's splitters keep their sizes across a reload. A
        double-click on Log | map splits the top in half; one on top |
        Timeline folds the top to its 32 px strip, the Log's header: the map
        and the docked inspector and the view tags hidden, the selection
        kept; folded across a reload (a node selected there opens no
        inspector), and opened again at its size by another double-click or
        a drag. The inspector docks at the map pane's right edge, under the
        search field and down to the Timeline."""
        b = self.browser
        b.view("timeline")
        self.drag_to("side", 500)
        self.drag_to("top", 400)
        b.open(wait_nodes=13, unfold=True)
        self.assertEqual(b.shown_view(), "timeline")
        self.assert_size("side", 500, "after a reload")
        self.assert_size("top", 400, "after a reload")
        b.page.dblclick("#split-side")
        self.assert_size("side", self.panels["side"]["double"], "halved")
        b.select(PICKLOCK)            # docked (where: OpenFileTest's inspector test)
        b.next_frame()
        b.screenshot(SHOTS, "timeline_docked")
        self.assertTrue(b.page.is_visible("#focusbar"))
        self.toggle("top")
        g = self.assert_size("top", TOP_STRIP, "folded")
        self.assertTrue(g["collapsed"]["top"])
        self.assertFalse(b.page.is_visible("#inspector"), "the inspector hides")
        self.assertFalse(b.page.is_visible("#focusbar"), "the view tags hide")
        self.assertFalse(b.page.is_visible("#tl-map-pane"), "the map hides")
        self.assertTrue(b.page.is_visible("#log-panel .panel-header"), "the Log's header stays")
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK}, "the selection stays")
        b.screenshot(SHOTS, "timeline_top_folded")
        b.open(wait_nodes=13, unfold=True)
        self.assert_size("top", TOP_STRIP, "folded after a reload")
        b.select(PICKLOCK)
        b.next_frame()
        self.assertFalse(b.page.is_visible("#inspector") or b.page.is_visible("#focusbar"),
                         "folded after a reload: no inspector, no view tags")
        self.toggle("top")
        self.assert_size("top", 400, "unfolding restores the size")
        self.toggle("top")
        self.drag_to("top", 250)                    # dragging the folded top
        self.assertFalse(self.geometry()["collapsed"]["top"])   # opens it at that size
        self.assert_size("top", 250)

    def test_the_inspector_resizes_from_its_left_edge(self):
        """Dragging the inspector's left edge left widens it, within 260 px
        and min(560 px, 40 % of the window); the zoom buttons, the camera and
        the strip follow, the Timeline view's docked inspector and the map
        beside it too, which keeps its room however wide the Log; the width
        survives a reload, and a double-click on the edge sets it back to
        its default."""
        b = self.browser
        b.select(PICKLOCK)
        b.page.wait_for_selector("#insp-strip")

        def drag(size):
            g = b.page.evaluate(_INSPECTOR)
            y = (g["insp"]["top"] + g["insp"]["bottom"]) / 2
            b.drag((g["insp"]["left"], y), (WIDTH - size, y))

        def assert_width(expected, msg):
            b.next_frame()
            g = b.page.evaluate(_INSPECTOR)
            for got in (g["token"], g["insp"]["width"], WIDTH - g["insp"]["left"],
                        WIDTH - g["view"]["left"] - g["view"]["width"]):
                self.assertAlmostEqual(got, expected, delta=1, msg=f"{msg}: {g}")
            self.assertLessEqual(g["zoom"], g["insp"]["left"], f"{msg}: the zoom buttons clear of it")
            return g

        before = assert_width(INSPECTOR, "the default")
        drag(450)
        after = assert_width(450, "dragged wider")
        wider = after["insp"]["width"] - before["insp"]["width"]
        self.assertAlmostEqual(after["strip"] - before["strip"], wider, delta=1, msg="the strip widens")
        self.assertAlmostEqual(after["painted"] - before["painted"], wider, delta=2,
                               msg="the strip is repainted at its new width")
        drag(100)
        assert_width(260, "the minimum")
        drag(WIDTH - 50)
        assert_width(560, "the maximum")
        b.page.set_viewport_size({"width": 1000, "height": HEIGHT})
        try:
            b.page.wait_for_function("document.getElementById('inspector').offsetWidth === 400")
        finally:
            b.page.set_viewport_size({"width": WIDTH, "height": HEIGHT})
        b.page.wait_for_function("document.getElementById('inspector').offsetWidth === 560")
        drag(420)
        b.open(wait_nodes=13, unfold=True)
        b.select(PICKLOCK)
        assert_width(420, "after a reload")
        b.view("timeline")
        b.next_frame()
        g = b.page.evaluate(_INSPECTOR)
        self.assertAlmostEqual(g["insp"]["width"], 420, delta=1, msg="one width in both views")
        self.assertAlmostEqual(g["map"], g["insp"]["left"], delta=1, msg="the map beside it")
        map_room = self.splits["side"]["rest"] - INSPECTOR     # beside the inspector, however wide
        self.drag_to("side", WIDTH)         # the Log at its limit
        for width in (None, 450):           # then the inspector wider: the Log gives way
            if width:
                drag(width)
            g = b.page.evaluate(_INSPECTOR)
            self.assertAlmostEqual(g["insp"]["left"] - g["mapLeft"], map_room, delta=1,
                                   msg=f"the map keeps its room: {g}")
        b.view("tree")
        b.page.dblclick("#insp-handle")
        assert_width(INSPECTOR, "a double-click resets it")

    def test_storage_that_throws_leaves_the_default_panels(self):
        """Blocked storage: the panels at their defaults, the Tree view, the
        horizontal layout and the theme Auto, so a dark system shows Dim; each
        still changes, unsaved."""
        b = self.browser.new_page(color_scheme="dark", init_script=(
            "Object.defineProperty(window, 'localStorage',"
            " { get() { throw new Error('storage blocked'); } });"))
        try:
            b.open(wait_nodes=13)                   # CrossDoor as it opens: it fits, so unfolded
            self.assertEqual(b.page.evaluate(THEME), "dark")
            self.assertEqual((b.shown_view(), b.tree_layout()), ("tree", "horizontal"))
            for panel, p in self.panels.items():
                with self.subTest(panel):
                    b.view(p["view"])                           # saving throws too
                    self.assertEqual(b.shown_view(), p["view"])
                    self.assertEqual(b.panel_size(panel), p["default"])
                    b.page.dblclick(p["handle"])
                    self.assertEqual(b.panel_size(panel), p["double"])
            with self.subTest("settings"):
                b.set_setting("theme", "light")
                b.set_setting("layout", "vertical")
                self.assertEqual(b.page.evaluate(THEME), "light")
                self.assertEqual(b.tree_layout(), "vertical")
            errors = b.page_errors()
        finally:
            b.close()
        self.assertEqual(errors, [])

    def test_a_fresh_browser_grows_the_tree_rightward_and_a_stored_layout_wins(self):
        """With no layout stored the tree grows left to right (the root's
        first child right of it, not below) and the settings show
        Horizontal; Vertical, once chosen, wins over the default on a reload."""
        b = self.browser.new_page(layout=None)

        def grows():
            root, child = b.page.evaluate("() => [rootNodeSnapshot.data.uid, rootNodeSnapshot.children[0].data.uid]")
            r, c = b.card_box(root), b.card_box(child)
            return "right" if c["left"] >= r["right"] else "down" if c["top"] >= r["bottom"] else None

        try:
            for stored, layout, way in ((None, "horizontal", "right"), ("vertical", "vertical", "down")):
                with self.subTest(stored=stored):
                    if stored:
                        b.set_layout(stored)
                    b.open()
                    b.settle()
                    self.assertEqual((b.setting("layout"), b.tree_layout(), grows()),
                                     (layout, layout, way))
            errors = b.page_errors()
        finally:
            b.close()
        self.assertEqual(errors, [])

    def test_a_stored_theme_wins_before_the_first_paint_and_auto_follows_the_system(self):
        """klein.theme light or dark wins over the system and is on <html> as
        soon as the page is parsed, before any module runs, so the other theme
        never flashes; Auto, or anything else, follows the system, also when
        it changes while the page is open."""
        page = self.browser.browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        try:
            page.add_init_script(RECORD_PARSED_THEME)
            page.goto(self.url)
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
            self.assertEqual(sorted(b.pulsed_cards()), sorted(frontier))
            self.settle()
            self.assertNotEqual(b.page.evaluate(_TRANSFORM), fitted)
            self.assert_visible(self.geometry(), frontier, "F")
            b.key("r")
            self.settle()
            self.assertEqual(b.page.evaluate(_TRANSFORM), fitted)

        with self.subTest("F opens no fold: the folded card stands for what runs in it"):
            root = b.page.evaluate("() => rootNodeSnapshot.data.uid")
            self.fold(root)
            self.addCleanup(b.unfold_all)
            self.assertTrue(self.press_f())
            self.assertEqual(b.pulsed_cards(), [root])
            self.settle()
            self.assertEqual([n["uid"] for n in b.nodes()], [root])
            b.unfold_all()

        with self.subTest("both layouts, above the bar"):
            self.fresh()
            for layout in ("vertical", "horizontal"):
                b.set_layout(layout)
                self.assertAlmostEqual(self.geometry()["barHeight"], TREE_BAR, delta=1)
                self.assert_framed(layout)
                b.screenshot(SHOTS, f"{layout}_layout")
            b.set_layout("vertical")

        with self.subTest("sidebar"):
            self.fresh()
            p = self.panels["sidebar"]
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
        with ReplaySite(seconds=1, warm=1, tree=mock_robot.PATROL) as site:
            b.base_url = site.url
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
                        "() => ({ opened: unfoldAll(),"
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
    """The rail's recorder (#recorder: its mark and Save, which asks klein
    for the file: on the live mock)."""

    REPLAY = None
    CLOCK = False                   # a live page keeps the real clock
    GATEWAY = {"poll_interval": 0.05}

    def test_the_recorder_shows_the_kept_recording(self):
        b = self.browser
        b.page.wait_for_function("document.getElementById('rec-info').title"
                                 ".includes('transitions')")
        r = b.recorder()
        count = b.page.evaluate(
            "() => window.kleinDebug().segments.reduce((n, s) => n + s.headSeq - s.startSeq, 0)")
        self.assertRegex(r["title"], r"\b\d+:\d\d\b", "the length kept (rules §7.9)")
        got = re.search(r"([\d.]+)(k?) transitions", r["title"])
        self.assertTrue(got, r["title"])
        self.assertAlmostEqual(float(got.group(1)) * (1000 if got.group(2) else 1), count,
                               delta=max(30, count * 0.06))     # a few polls apart
        # Recording: the steady red dot, the one red that isn't Failure.
        self.assertEqual((r["state"], r["mark"], r["red"]), ("on", "dot", True))
        self.assertEqual((r["save"]["disabled"], r["save"]["hidden"]), (False, False))
        # Save's tooltip keeps the length and the size (rules §7.9).
        self.assertRegex(r["save"]["title"], SAVE_TITLE)

    def fits(self):
        """Per view, live and paused: the page's scroll width, the window's,
        the boxes of the bar's parts in order (the transport, the live box, the window's length, the overview) and the
        bar's box."""
        b, out = self.browser, []
        for view in ("timeline", "tree"):
            b.view(view)
            for past in (False, True):
                b.page.evaluate("(past) => { const s = recordingStore.recording.segments.at(-1);"
                                " seek(past ? KleinCursor.pause(s.id, s.headSeq - 1) : KleinCursor.live()); }",
                                past)
                b.next_frame()
                bar = b.bar()
                widths = b.page.evaluate("() => [document.scrollingElement.scrollWidth, innerWidth]")
                out.append([view, past, *widths,
                            [bar["parts"][name] for name in ("transport", "live", "span", "overview")], bar["box"]])
        return out

    def test_one_width_whatever_it_says_and_the_bar_stays_one_row(self):
        """A 12 h capped recording: the recorder keeps its one size, which
        hovering doesn't change either; the tooltip holds it all, the
        size-limit notes on a line of their own. In a 700 px window the bar
        stays one row in both views, live and in the past, its live box and
        window length in one place at one width, and the page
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
            rest = b.recorder()
            hovered = {}
            for part in ("#rec-info", "#rec-save"):
                b.page.hover(part)
                hovered[part] = b.recorder()
            b.page.set_viewport_size({"width": 700, "height": HEIGHT})
            fits = self.fits()
            b.screenshot(SHOTS, "narrow_700")
        finally:
            b.page.reload()
            b.page.set_viewport_size({"width": WIDTH, "height": HEIGHT})
        summary, notes = rest["title"].split("\n")         # the notes on a line of their own
        self.assertIn(fmt_hms(43200e6), summary)
        self.assertTrue(notes)
        for part, got in hovered.items():
            self.assertEqual(got["boxes"], rest["boxes"], f"hovering {part} moved the recorder")
        # The live box and the window's length keep their place and width,
        # live or not.
        slots = {tuple((i["left"], i["width"]) for i in items[1:3]) for *_, items, _ in fits}
        self.assertEqual(len(slots), 1, slots)
        self.assertEqual(slots.pop()[0][1], 94, "the live box's width (rules §7.10)")
        for view, past, page_width, window, items, bar in fits:
            with self.subTest(view=view, past=past):
                self.assertLessEqual(page_width, window, "the page scrolls sideways")
                for a, b_ in zip(items, items[1:]):
                    self.assertLessEqual(a["right"], b_["left"] + 0.5, "side by side, no overlap")
                    self.assertAlmostEqual(a["top"], b_["top"], delta=1, msg="one row")
                self.assertLessEqual(items[-1]["right"], bar["right"] + 0.5)
                self.assertGreater(items[-1]["width"], 0, "the overview keeps a width")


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

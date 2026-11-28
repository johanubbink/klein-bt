"""The dashboard in a real browser. ``DashboardCase`` is the shared set-up."""
import unittest

from tests.harness.probes import BrowserProbe, GatewayProbe
from tests.harness.targets import MockTarget

# The drawer's overview as drawn, in one task: its own debug (the strip's
# place and scale, the scrollbar's span), the Timeline's, the box's, the
# cursor line's, the thumb's and the tick's boxes (null when hidden), and
# every mark's [left, right] on the strip and on the scrollbar.
OVERVIEW = """() => {
  const box = (id) => { const e = document.getElementById(id);
                        return e.hidden ? null : e.getBoundingClientRect().toJSON(); };
  const marks = (sel) => [...document.querySelectorAll(sel)].map(e => {
    const b = e.getBoundingClientRect(); return [b.left, b.right]; });
  return { ov: KleinOverview.debug(), tl: KleinTimeline.debug(), box: box('ov-box'),
           cursor: box('ov-cursor'), thumb: box('ov-thumb'), tick: box('ov-tick'),
           gaps: marks('#ov-strip-marks .ov-gap'), runs: marks('#ov-strip-marks .ov-run'),
           sbGaps: marks('#ov-marks .ov-gap'), sbRuns: marks('#ov-marks .ov-run') };
}"""

# The Timeline's start edge as drawn, in one task, or null while a render is
# queued or the bars are drawn for another window: its debug, the newest
# moment and the oldest, the edge's x (null when not drawn) and title, the
# note's text (null when hidden) and title, and the playhead's middle.
TIMELINE_START = """() => {
  const tl = KleinTimeline.debug(), rec = shownRecording();
  if (renderQueued || tl.barsT1 !== tl.t1) return null;
  const edge = document.querySelector('#tl-bands .tl-dropped');
  const note = document.getElementById('tl-dropped-note');
  const p = document.getElementById('tl-playhead').getBoundingClientRect();
  const body = document.getElementById('tl-panel');
  return { tl, head: KleinCursor.headTime(rec), tMin: rec.tMin,
           edge: edge && edge.getBoundingClientRect().left, title: edge && edge.title,
           note: note.hidden ? null : note.textContent, noteTitle: note.title,
           playhead: (p.left + p.right) / 2, overflow: body.scrollWidth - body.clientWidth };
}"""

# The hover links as drawn, in one task: per card its uid, outline role
# (write/read/null) and the outline's dash; and the rows a card hover marked.
LINKS = """() => ({
  cards: [...document.querySelectorAll('#canvas g.node')].map(g => {
    const o = g.querySelector('.node-link');
    return [g.__data__.data.uid,
            o.classList.contains('write') ? 'write' : o.classList.contains('read') ? 'read' : null,
            getComputedStyle(o).strokeDasharray]; }),
  linked: Object.entries(bbGroupEls).flatMap(([b, g]) => Object.entries(g.rows)
    .filter(([k, r]) => r.row.classList.contains('linked')).map(([k]) => [b, k])),
})"""

# Every card's [uid, what its status cap says] ("Running", "was Success").
CARD_LABELS = """[...document.querySelectorAll('#canvas g.node')].map(g => [
    g.__data__.data.uid, g.querySelector('.node-cap').getAttribute('aria-label')])"""

# Fold or unfold the card of a uid, as its fold toggle and its double-click do.
FOLD = "(u) => KleinTree.toggleFold(KleinTree.nodeByUid(u))"

# A mouse event on the card of a uid, through d3's handler.
CARD_EVENT = """([uid, type]) => [...document.querySelectorAll('#canvas g.node')]
  .find(g => g.__data__.data.uid === uid).dispatchEvent(new MouseEvent(type, {bubbles: true}))"""

# Every key row, then every card, entered and left in one task: per row its
# ref, LINKS' cards while hovered and the uids still outlined or accented
# after; per card its uid, the rows LINKS marks while hovered and after.
_HOVER_SWEEP = """() => {
  const links = """ + LINKS + """, card = """ + CARD_EVENT + """;
  const rows = Object.entries(bbGroupEls).flatMap(([b, g]) => Object.entries(g.rows).map(([k, r]) => {
    r.row.dispatchEvent(new MouseEvent('mouseenter'));
    const on = links().cards;
    r.row.dispatchEvent(new MouseEvent('mouseleave'));
    return [b, k, on, links().cards.filter(c => c[1]).map(c => c[0])]; }));
  const cards = [...document.querySelectorAll('#canvas g.node')].map(g => {
    const uid = g.__data__.data.uid;
    card([uid, 'mouseenter']);
    const on = links().linked;
    card([uid, 'mouseleave']);
    return [uid, on, links().linked]; });
  return { rows, cards };
}"""

# The fold toggles as drawn, with the state and layout they were painted
# from, in one task: per card its uid, its card's box and, for a container,
# its toggle: shown (its opacity), and when folded the +N's box (stub and
# pill), count, ring status (by colour), whether the pill pulses and the
# tooltip.
FOLD_MARKERS = """() => {
  const colour = (v) => { const e = document.createElement('div'); e.style.color = v;
    document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; };
  const ring = {};
  for (const s of ['FAILURE', 'RUNNING', 'SUCCESS', 'SKIPPED', 'IDLE'])
    ring[colour(s === 'IDLE' ? 'var(--border-color)' : `var(--color-${s})`)] = s;
  const box = (e) => e.getBoundingClientRect().toJSON();
  const cards = [...document.querySelectorAll('#canvas g.node')].map(g => {
    const t = g.querySelector('.fold-toggle');
    const pill = t && t.querySelector('.fold-pill');
    const folded = pill && getComputedStyle(pill).display !== 'none';
    return { uid: g.__data__.data.uid, card: box(g.querySelector('[data-part="card"]')),
      toggle: t ? Number(getComputedStyle(t).opacity) : null,
      marker: folded ? { box: box(t), count: t.querySelector('.fold-count').textContent,
        ring: ring[getComputedStyle(pill).stroke] || getComputedStyle(pill).stroke,
        pulse: getComputedStyle(pill).animationName,
        title: t.querySelector('title').textContent } : null };
  });
  return { cards, displayed: kleinDebug().displayed, layout: rootNodeSnapshot.data };
}"""

# The screen boxes of a uid's card and of its open fold toggle's "−" knob.
TOGGLE_BOX = """(u) => {
  const g = [...document.querySelectorAll('#canvas g.node')].find(n => n.__data__.data.uid === u);
  return { card: g.querySelector('[data-part="card"]').getBoundingClientRect().toJSON(),
           knob: g.querySelector('.tog-knob').getBoundingClientRect().toJSON() };
}"""

# The running path as drawn, in one task: the ids of the cards whose edge in
# is lit, of the folds whose stub is lit, and the state, layout and folds
# it was painted from.
RUNNING_PATH = """() => {
  const e = document.createElement('div'); e.style.color = 'var(--color-RUNNING)';
  document.body.append(e); const run = getComputedStyle(e).color; e.remove();
  const lit = (sel) => [...document.querySelectorAll(sel)]
    .filter(p => getComputedStyle(p).display !== 'none' && getComputedStyle(p).stroke === run)
    .map(p => p.__data__.target ? p.__data__.target.data.id : p.__data__.data.id);
  const folded = [];
  (function walk(n) { if (n._children) folded.push(n.data.id);
    for (const c of n.children || n._children || []) walk(c); })(rootNodeSnapshot);
  return { edges: lit('#canvas path.link'), stubs: lit('#canvas .fold-toggle .fold-stub'),
           displayed: kleinDebug().displayed, layout: rootNodeSnapshot.data, folded };
}"""

FOLD_ORDER = ("FAILURE", "RUNNING", "SUCCESS", "SKIPPED")    # a fold's ring: most urgent first


def overview_span(v, where="strip"):
    """The times at the left and right ends of the overview's strip (or of
    its scrollbar, ``where="bar"``, as wide) in ``v`` (``OVERVIEW``'s result)."""
    ov = v["ov"]
    return (ov["m0"], ov["m0"] + ov["S"]) if where == "strip" else (ov["bar"]["t0"], ov["bar"]["t1"])


def overview_x(v, t, where="strip"):
    """The x of time ``t`` on the overview's strip (or scrollbar) in ``v``."""
    t0, t1 = overview_span(v, where)
    return v["ov"]["left"] + (t - t0) * v["ov"]["width"] / (t1 - t0)


def overview_t(v, x, where="strip"):
    """The time at ``x`` on the overview's strip (or scrollbar): ``overview_x`` inverted."""
    t0, t1 = overview_span(v, where)
    return t0 + (x - v["ov"]["left"]) * (t1 - t0) / v["ov"]["width"]


def mid(r):
    """The middle of a box's ``left`` and ``right`` (a ``getBoundingClientRect``)."""
    return (r["left"] + r["right"]) / 2


def links(layout, folded=()):
    """What a layout's ``bindings`` link, with the cards of ``folded`` uids
    folded. ``roles``: ``{(board, key): {uid: "write"|"read"}}`` by the card
    that stands for each node (one hidden by folds: its outermost folded
    ancestor), a writer (out, inout) winning over a reader (in). ``keys``:
    ``{uid: {(board, key)}}`` per card, a folded card's including those it
    hides."""
    roles, keys = {}, {}

    def walk(node, card):
        uid = node["uid"]
        shown = uid if card is None else card
        mine = {}
        for b in node.get("bindings", []):
            ref = (b["board"], b["key"])
            mine[ref] = "write" if b["dir"] != "in" or mine.get(ref) == "write" else "read"
        keys.setdefault(shown, set()).update(mine)
        for ref, role in mine.items():
            if roles.setdefault(ref, {}).get(shown) != "write":
                roles[ref][shown] = role
        inner = card if card is not None else (uid if uid in folded else None)
        for child in node["children"]:
            walk(child, inner)

    walk(layout, None)
    return roles, keys


def fold_summary(layout, displayed, uid):
    """What the fold toggle on ``uid``'s card says when it is folded, from a
    layout (``rootNodeSnapshot.data``) and a displayed state (``kleinDebug``'s
    ``displayed``, keyed by str uid): ``count`` (every node it hides, nested
    folds included), ``worst`` (the most urgent hidden status in
    ``FOLD_ORDER``, else IDLE: a "was X" and a node with no entry are IDLE),
    ``running`` (the running frontier among the hidden nodes, in tree order)
    and the tooltip ``title`` (``+count hidden``, then that frontier and the
    failed nodes, four names then "+k more")."""
    def find(node):
        if node["uid"] == uid:
            return node
        return next(filter(None, map(find, node["children"])), None)

    seen, running, failed = set(), [], []

    def walk(node):                         # whether node or one below it runs
        status = (displayed.get(str(node["uid"])) or {}).get("status", "IDLE")
        seen.add(status)
        if status == "FAILURE":
            failed.append(node["name"])
        below = any([walk(child) for child in node["children"]])
        if status == "RUNNING" and not below:
            running.append(node["name"])
        return below or status == "RUNNING"

    def size(node):
        return sum(1 + size(c) for c in node["children"])

    for child in find(layout)["children"]:
        walk(child)

    def names(xs):
        return ", ".join(xs[:4]) + (f" +{len(xs) - 4} more" if len(xs) > 4 else "")

    count = size(find(layout))
    parts = [f"+{count} hidden"]
    parts += [f"{what}: {names(xs)}" for what, xs in (("running", running), ("failed", failed)) if xs]
    return {"count": count, "running": running, "title": " · ".join(parts),
            "worst": next((s for s in FOLD_ORDER if s in seen), "IDLE")}


def running_path(layout, displayed, folded):
    """The running path as docs/ui-rules.md §3 ("Edge") draws it, from a
    layout, a displayed state (keyed by str uid) and the folded ids:
    ``(edges, stubs)``, the ids of the cards shown whose edge in is lit (the
    node is Running; the root has no edge) and of the folds shown hiding a
    Running node."""
    def running(node):
        return (displayed.get(str(node["uid"])) or {}).get("status") == "RUNNING"

    def runs_below(node):
        return any(running(c) or runs_below(c) for c in node["children"])

    edges, stubs = set(), set()

    def walk(node, root):
        if not root and running(node):
            edges.add(node["id"])
        if node["id"] in folded:
            if runs_below(node):
                stubs.add(node["id"])
            return
        for child in node["children"]:
            walk(child, False)

    walk(layout, True)
    return edges, stubs


def opened_folds(layout):
    """What a new tree shows of ``layout``, every SubTree card folded:
    ``(cards, folds)``, the uids with a card and ``{uid: nodes it hides}``
    of the folded ones (the outermost SubTree cards)."""
    return _cards(layout, lambda node: not node.get("is_subtree_root"))


def visited_folds(layout, visited):
    """What V leaves of ``layout`` for the ``visited`` uids, as
    ``opened_folds``: a node with a visited node below it is open, every
    other node with children folded."""
    def ran_below(node):
        return any(c["uid"] in visited or ran_below(c) for c in node["children"])
    return _cards(layout, ran_below)


def _cards(layout, is_open):
    cards, folds = set(), {}

    def size(node):
        return sum(1 + size(c) for c in node["children"])

    def walk(node):
        cards.add(node["uid"])
        if node["children"] and not is_open(node):
            folds[node["uid"]] = size(node)
            return
        for child in node["children"]:
            walk(child)

    walk(layout)
    return cards, folds


class DashboardCase(unittest.TestCase):
    """A robot, a gateway and a browser for the class, set by class options:

    * ``ROBOT``: ``ROBOT_CLASS(**ROBOT)`` (a ``MockTarget`` by default), or
      ``None`` for no robot;
    * ``GATEWAY``: ``GatewayProbe`` options, against the robot (or a port
      nothing answers on), or ``None`` for no gateway; ``make_gateway`` builds
      it, for a class that needs another one;
    * ``VIEWPORT``, and ``OPEN``: how many cards to wait for on opening the
      dashboard fresh with every fold opened (``BrowserProbe.open(fresh=True,
      unfold=True)``: a tree opens with its SubTree cards folded), or
      ``None`` to leave the page blank.

    Each one stops with the class, even when ``setUpClass`` fails half way.
    Every test fails on an uncaught page error.
    """

    ROBOT = {}
    ROBOT_CLASS = MockTarget
    GATEWAY = {}
    VIEWPORT = (1400, 900)
    OPEN = 13

    @classmethod
    def setUpClass(cls):
        cls.robot = cls.gw = None
        if cls.ROBOT is not None:
            cls.robot = cls.ROBOT_CLASS(**cls.ROBOT)
            cls.addClassCleanup(cls.robot.stop)
            cls.robot.start()
        if cls.GATEWAY is not None:
            cls.gw = cls.make_gateway(cls.robot.port if cls.robot else 1)
            cls.addClassCleanup(cls.gw.stop)
            cls.gw.start()
        cls.browser = BrowserProbe(cls.gw.url if cls.gw else "", viewport=cls.VIEWPORT)
        cls.addClassCleanup(cls.browser.stop)
        cls.browser.start()
        cls.page = cls.browser.page
        if cls.OPEN is not None:
            cls.browser.open(wait_nodes=cls.OPEN, fresh=True, unfold=True)

    @classmethod
    def make_gateway(cls, robot_port):
        """The class's gateway, not yet started."""
        return GatewayProbe(robot_port, **cls.GATEWAY)

    def tearDown(self):
        errors = self.browser.page_errors()
        self.assertFalse(errors, errors)

    def assert_overview(self, model, gaps=(), what=""):
        """The overview as drawn (``OVERVIEW``) against ``model`` (a harness
        ``Model``) and its ``gaps`` (``[t_from, t_to, kind]``), on the strip
        and on the scrollbar: a hatched band per gap and a line where each
        tree run after the first starts, to ±1 px. Returns the view and the
        strip's time -> x."""
        v = self.page.evaluate(OVERVIEW)
        starts = [model.segments[run[0]][0]["t_begin"] for run in model.runs()[1:]]
        for where, least, gaps_got, runs_got in (("strip", 1, v["gaps"], v["runs"]),
                                                 ("bar", 2, v["sbGaps"], v["sbRuns"])):
            msg = f"{what}: the {where}"
            lo, hi = overview_span(v, where)
            want = [(overview_x(v, max(a, lo), where), overview_x(v, min(b, hi), where))
                    for a, b, _k in gaps if b >= lo and a <= hi]
            self.assertEqual(len(gaps_got), len(want), msg)
            for got, w in zip(gaps_got, want):
                self.assertAlmostEqual(got[0], w[0], delta=1, msg=msg)
                self.assertAlmostEqual(got[1], max(w[1], w[0] + least), delta=1, msg=msg)
            want = [overview_x(v, t, where) for t in starts if lo <= t <= hi]
            self.assertEqual(len(runs_got), len(want), msg)
            for (left, right), w in zip(runs_got, want):
                self.assertAlmostEqual((left + right) / 2, w, delta=1, msg=msg)
        return v, lambda t: overview_x(v, t)

    def set_span(self, span):
        """The Timeline's window ``span`` µs long, keeping its right edge."""
        self.page.evaluate("(s) => { const w = KleinWindow.get(); if (w) KleinWindow.set(w.t1, s); }", span)

    def overview(self, what=""):
        """The overview after the next frame (``OVERVIEW``), its box checked
        (``assert_box``). Returns the view."""
        self.frame()
        v = self.page.evaluate(OVERVIEW)
        self.assert_box(v, what)
        return v

    def assert_box(self, v, what=""):
        """The overview in ``v`` (``OVERVIEW``) shows the Timeline's window:
        the box spans it on the strip, an eighth of the strip wide, and while
        the recording is longer than the window the scrollbar's thumb spans
        it too (at least 18 px, centred on it, kept on the track). Live and
        following the head, the box and the cursor's line end at the strip's
        right edge."""
        ov, tl, box = v["ov"], v["tl"], v["box"]
        self.assertIsNotNone(box, what)
        self.assertAlmostEqual(box["width"], ov["width"] / 8, delta=1, msg=what)
        self.assertAlmostEqual(box["left"], overview_x(v, tl["t0"]), delta=1, msg=what)
        self.assertAlmostEqual(box["right"], overview_x(v, tl["t1"]), delta=1, msg=what)
        if tl["pos"]["live"] and tl["follow"]:
            right = ov["left"] + ov["width"]
            self.assertAlmostEqual(box["right"], right, delta=1, msg=f"{what}: live")
            self.assertAlmostEqual(mid(v["cursor"]), right, delta=1, msg=f"{what}: live")
        if ov["tMax"] - ov["tMin"] <= tl["span"]:
            self.assertIsNone(v["thumb"], f"{what}: nothing to scroll")
            return
        left, right = overview_x(v, tl["t0"], "bar"), overview_x(v, tl["t1"], "bar")
        w = max(18, right - left)
        left = min(max((left + right - w) / 2, ov["left"]), ov["left"] + ov["width"] - w)
        self.assertAlmostEqual(v["thumb"]["left"], left, delta=1, msg=what)
        self.assertAlmostEqual(v["thumb"]["width"], w, delta=1, msg=what)

    def assert_timeline_starts(self, note, what="", at_head=True):
        """The Timeline, its window longer than the recording, as drawn
        (``TIMELINE_START``): the window ends at the newest moment (unless
        not ``at_head``: paused, it holds still) and starts before the
        oldest, the start edge sits at the oldest (±1 px) with ``note`` as
        its title and its note's (``⇤ note``), live the playhead is the
        axis's right end (±1 px), and nothing (an axis label, the edge)
        widens the Timeline. Returns the view."""
        v = self.page.wait_for_function(TIMELINE_START, polling="raf", timeout=10000).json_value()
        tl = v["tl"]
        self.assertEqual(v["overflow"], 0, f"the Timeline scrolls sideways: {what}")
        if at_head:
            self.assertEqual(tl["t1"], v["head"], what)
        self.assertLess(tl["t0"], v["tMin"], what)
        self.assertIsNotNone(v["edge"], what)
        self.assertAlmostEqual(v["edge"], tl["left"] + (v["tMin"] - tl["t0"]) * tl["width"] / tl["span"],
                               delta=1, msg=what)
        self.assertEqual((v["note"], v["noteTitle"], v["title"]), (f"⇤ {note}", note, note), what)
        if tl["pos"]["live"]:
            self.assertAlmostEqual(v["playhead"], tl["left"] + tl["width"], delta=1, msg=what)
        return v

    def fold(self, uid):
        """Fold or unfold the card of ``uid`` (``FOLD``), the cards settled."""
        self.page.evaluate(FOLD, uid)
        self.browser.wait_for_nodes(1)

    def assert_hover_links(self, layout, folded=(), opened_folded=()):
        """Hovering every key row outlines exactly the cards ``links`` names
        (writers solid, readers dashed); leaving clears it. Hovering every
        card marks exactly its keys' rows. ``folded``: those uids' cards are
        folded first, in order (and unfolded after, in reverse);
        ``opened_folded``: those were folded as the tree opened. One row is
        hovered by the mouse, the rest by events."""
        for uid in folded:
            self.fold(uid)
        roles, keys = links(layout, (*opened_folded, *folded))
        self.page.evaluate("() => { for (const g of Object.values(bbGroupEls))"
                           " if (g.body.hidden && !g.toggle.disabled) g.toggle.click(); }")

        def check_row(ref, cards, left):
            with self.subTest(key=ref, folded=folded):
                drawn = {uid: role for uid, role, _dash in cards if role}
                self.assertEqual(drawn, roles.get(ref, {}))
                for uid, role, dash in cards:
                    if role:
                        self.assertEqual(dash == "none", role == "write", (uid, dash))
                self.assertEqual(left, [], "unhovered")

        sweep = self.page.evaluate(_HOVER_SWEEP)
        rows = [(b, k) for b, k, *_ in sweep["rows"]]
        self.assertTrue(rows)
        self.page.evaluate_handle("([b, k]) => bbGroupEls[b].rows[k].row",
                                  list(rows[0])).as_element().hover()
        cards = self.page.evaluate(LINKS)["cards"]
        self.page.mouse.move(5, 5)                  # the sidebar's title: no row
        check_row(rows[0], cards, [c[0] for c in self.page.evaluate(LINKS)["cards"] if c[1]])
        for b, k, cards, left in sweep["rows"]:
            check_row((b, k), cards, left)
        for uid, on, off in sweep["cards"]:
            with self.subTest(card=uid, folded=folded):
                self.assertEqual({tuple(r) for r in on}, keys.get(uid, set()) & set(rows))
                self.assertEqual(off, [])
        for uid in reversed(folded):
            self.fold(uid)

    @classmethod
    def frame(cls):
        """Wait until the page has painted its next frame."""
        cls.browser.next_frame()

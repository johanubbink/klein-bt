"""The dashboard in a real browser. ``DashboardCase`` is the shared set-up,
``RenderCase`` the one of the checks on a live mock and a fast-polling gateway
(``test_render``, ``test_canvas``, ``test_blackboard_inspector``,
``test_outage``)."""
import contextlib
import functools
import unittest

from tests.harness.model import fuzzy_score, long_strip
from tests.harness.probes.browser import BrowserProbe
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.targets import MockTarget

# The layouts of the shown recording's segments, {str(id): layout}, as the
# harness Model takes them (for failures).
LAYOUTS = """() => Object.fromEntries(shownRecording().segments.map(s => [String(s.id), s.layout]))"""

# The Timeline's start edge as drawn, in one task, or null while a render is
# queued or the bars are drawn for another window: its debug, the newest
# moment and the oldest, the edge's x (null when not drawn) and title, its
# mark on the ruler's x and title (null when not drawn), and the playhead's
# middle.
TIMELINE_START = """() => {
  const tl = KleinTimeline.debug(), rec = shownRecording();
  if (renderQueued || tl.barsT1 !== tl.t1) return null;
  const edge = document.querySelector('#tl-bands .tl-dropped');
  const mark = document.querySelector('#tl-ruler [data-part="edge"]');
  const p = document.getElementById('tl-playhead').getBoundingClientRect();
  const body = document.getElementById('tl-panel');
  return { tl, head: KleinCursor.headTime(rec), tMin: rec.tMin,
           edge: edge && edge.getBoundingClientRect().left, title: edge && edge.title,
           mark: mark && mark.getBoundingClientRect().left, markTitle: mark && mark.title,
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
FOLD = "(u) => fold(KleinTree.nodeByUid(u).data.id)"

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
# pill), count, ring status (by colour), its outline's width and animation
# and the tooltip.
FOLD_MARKERS = """() => {
  const colour = (v) => { const e = document.createElement('div'); e.style.color = v;
    document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; };
  const ring = {};
  for (const s of ['FAILURE', 'RUNNING', 'SUCCESS', 'SKIPPED', 'IDLE'])
    ring[colour(s === 'IDLE' ? 'var(--border-color)' : `var(--color-${s})`)] = s;
  const box = (e) => e.getBoundingClientRect().toJSON();
  const cards = [...document.querySelectorAll('#canvas g.node:not(.pill)')].map(g => {
    const t = g.querySelector('.fold-toggle');
    const pill = t && t.querySelector('.fold-pill');
    const folded = pill && getComputedStyle(pill).display !== 'none';
    return { uid: g.__data__.data.uid, card: box(g.querySelector('[data-part="card"]')),
      toggle: t ? Number(getComputedStyle(t).opacity) : null,
      marker: folded ? { box: box(t), count: t.querySelector('.fold-count').textContent,
        ring: ring[getComputedStyle(pill).stroke] || getComputedStyle(pill).stroke,
        width: getComputedStyle(pill).strokeWidth, moves: getComputedStyle(pill).animationName,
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


def overview_span(v, where="bar"):
    """The times at the left and right ends of an overview strip, the bar's
    or (``where="zoomed"``) the zoomed-in one, in ``v`` (``BrowserProbe.overview``'s result)."""
    ov = v[where]["ov"]
    return ov["t0"], ov["t1"]


def overview_x(v, t, where="bar"):
    """The x of time ``t`` on an overview strip in ``v``."""
    t0, t1 = overview_span(v, where)
    return v[where]["ov"]["left"] + (t - t0) * v[where]["ov"]["width"] / (t1 - t0)


def overview_t(v, x, where="bar"):
    """The time at ``x`` on an overview strip: ``overview_x`` inverted."""
    t0, t1 = overview_span(v, where)
    return t0 + (x - v[where]["ov"]["left"]) * (t1 - t0) / v[where]["ov"]["width"]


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


def search_ranking(layout, query):
    """The uids the Tree view's search lists for a one-word ``query``, in
    its order (search.js): by score, best first, ties
    in tree order; a node scores by its name, else 0.85 of its type's."""
    found = []

    def walk(node):
        score = fuzzy_score(query, node["name"])
        if score is None and node.get("type") and node["type"] != node["name"]:
            by_type = fuzzy_score(query, node["type"])
            score = None if by_type is None else by_type * 0.85
        if score is not None and node.get("uid") is not None:
            found.append((-score, len(found), node["uid"]))
        for child in node["children"]:
            walk(child)
    walk(layout)
    return [uid for *_, uid in sorted(found)]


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


def ran_folds(layout, ran):
    """What V leaves of ``layout`` for the ``ran`` uids, as ``opened_folds``
    (docs/ui-rules.md §6): a node that ran, or with one below it that ran,
    is open; every other node with children is folded."""
    def opened(node):
        return node["uid"] in ran or any(opened(c) for c in node["children"])
    return _cards(layout, opened)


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
        """Both overview strips as drawn (``BrowserProbe.overview``) against ``model`` (a
        harness ``Model`` given the page's ``LAYOUTS``) and its ``gaps``
        (``[t_from, t_to, kind]``): a hatched band per gap, a tab numbered
        2, 3, … where each tree run after the first starts, and a pin per
        failure (``Model.failures``; at most one per pixel), all to ±1 px.
        Returns the view and the bar's time -> x."""
        v = self.browser.overview()
        starts = [model.segments[run[0]][0]["t_begin"] for run in model.runs()]
        fails = [t for _seg, _seq, t, _uid in model.failures()]
        for where in ("bar", "zoomed"):
            got, msg = v[where], f"{what}: the {where} strip"
            lo, hi = overview_span(v, where)
            x = functools.partial(overview_x, v, where=where)
            want = [(x(max(a, lo)), x(min(b, hi))) for a, b, _k in gaps if b >= lo and a <= hi]
            want = [w for w in want if w[1] - w[0] > 0.01]
            self.assertEqual(len(got["gaps"]), len(want), msg)
            for g, w in zip(got["gaps"], want):
                self.assertAlmostEqual(g[0], w[0], delta=1, msg=msg)
                self.assertAlmostEqual(g[1], w[1], delta=1, msg=msg)
            runs = [(n, x(t)) for n, t in enumerate(starts, 1) if n > 1 and lo <= t <= hi]
            self.assertEqual(got["numbers"], [str(n) for n, _x in runs], msg)
            for (left, right), (_n, w) in zip(got["runs"], runs):
                self.assertAlmostEqual((left + right) / 2, w, delta=1, msg=msg)
            pins = [(left + right) / 2 for left, right in got["pins"]]
            shown = [x(t) for t in fails if lo <= t <= hi]
            near = lambda a, xs: any(abs(a - b) <= 1 for b in xs)    # noqa: E731
            self.assertEqual([p for p in pins if not near(p, shown)], [], f"{msg}: a pin, no failure")
            self.assertEqual([f for f in shown if not near(f, pins)], [], f"{msg}: a failure, no pin")
        return v, lambda t: overview_x(v, t)

    def set_span(self, span):
        """The Timeline's window ``span`` µs long, keeping its right edge:
        live and following, the head now, not the head at the last paint (a
        record since would leave the window behind it, no longer following)."""
        self.page.evaluate("""(s) => {
          const w = KleinWindow.get();
          if (!w) return;
          const live = w.follow && clock.mode === 'live';
          KleinWindow.set(live ? KleinCursor.headTime(shownRecording()) : w.t1, s);
        }""", span)

    def overview(self, what=""):
        """The overview after the next frame (``BrowserProbe.overview``), its
        box checked (``assert_box``). Returns the view."""
        self.frame()
        v = self.browser.overview()
        self.assert_box(v, what)
        return v

    def assert_box(self, v, what=""):
        """The strips in ``v`` (``BrowserProbe.overview``) show the Timeline's window: the
        bar's box spans it (cut to the strip), and the zoomed-in strip is it
        (in the Tree view; offline both shifted on to now). The bar's long
        strip lies where ``long_strip`` says: the whole recording, from the
        oldest kept moment to now, while that is at most 8 windows long (an
        opened file always), else 8 windows of it placed by the window.
        Live and following the head, the box and the zoomed-in strip's
        cursor end at their strips' right edges."""
        bar, tl = v["bar"]["ov"], v["tl"]
        off = bar["end"] - bar["tMax"]
        win = [tl["t0"] + off, tl["t1"] + off]
        self.assertEqual(bar["win"], win, what)
        file = self.page.evaluate("shownRecording().source") == "file"
        want = long_strip(bar["tMin"], bar["end"], win[0], win[1] - win[0], file)
        self.assertEqual(bar["t0"], want[0], what)
        self.assertAlmostEqual(bar["t1"], want[1], delta=1e-6 * want[1], msg=what)
        self.assertEqual(bar["fits"], want[2], what)
        box = v["bar"]["box"]
        self.assertIsNotNone(box, what)
        right = bar["left"] + bar["width"]
        clip = lambda x: min(max(x, bar["left"]), right)        # noqa: E731
        self.assertAlmostEqual(box["left"], clip(overview_x(v, win[0])), delta=1, msg=what)
        self.assertAlmostEqual(box["right"], max(clip(overview_x(v, win[1])), box["left"] + 2),
                               delta=1, msg=what)
        zoomed = v["zoomed"]["ov"]
        if self.page.evaluate("KleinRail.view()") == "tree":
            self.assertEqual((zoomed["t0"], zoomed["t1"]), tuple(win), f"{what}: the zoomed-in strip")
        if tl["pos"]["live"] and tl["follow"] and not off:
            self.assertAlmostEqual(box["right"], bar["left"] + bar["width"], delta=1, msg=f"{what}: live")
            if self.page.evaluate("KleinRail.view()") == "tree":
                self.assertAlmostEqual(mid(v["zoomed"]["cursor"]), zoomed["left"] + zoomed["width"],
                                       delta=1, msg=f"{what}: live")

    def assert_timeline_starts(self, note, what="", at_head=True):
        """The Timeline, its window longer than the recording, as drawn
        (``TIMELINE_START``): the window ends at the newest moment (unless
        not ``at_head``: paused, it holds still) and starts before the
        oldest, the start edge sits at the oldest (±1 px) with ``note`` as
        its title, and so does its mark on the ruler, live the playhead is
        the axis's right end (±1 px), and nothing (an axis label, the edge)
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
        self.assertAlmostEqual(v["mark"], v["edge"], delta=1, msg=what)
        self.assertEqual((v["markTitle"], v["title"]), (note, note), what)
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


# Log the watched blackboard rows after every change the panel makes, in the
# task that made it (a MutationObserver's callback runs before any animation
# could end): [ms, key, text, marks (its data-mark, "changed" or "streaming",
# and "fresh" while it fades), background, segment, the change time the row
# was painted for].
WATCH_MARKS = """() => {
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


def find_with_path(layout, uid, path=()):
    """The layout node of ``uid`` and its ancestors, root first."""
    if layout["uid"] == uid:
        return layout, list(path)
    for child in layout["children"]:
        found = find_with_path(child, uid, (*path, layout))
        if found:
            return found
    return None


class RenderCase(DashboardCase):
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

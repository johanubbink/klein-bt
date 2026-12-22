"""The Timeline view.

``TimelineTest`` runs in a real browser (Playwright) against the mock robot,
with the gateway's own model (``GET /debug/state``, ``--debug``) as the
reference:

* dragging the playhead to 5 times shows, on every card, the model's state
  at each time, and the time shown that moment (its tooltip) with Go live;
* the bar's step buttons visit consecutive seqs (unfiltered, every record is
  a row);
* the folds are one set: a card's double-click, a row's chevron, +N and
  double-click and the map's pill fold or unfold the canvas, the rows and
  the map alike, in both layouts; a folded row shows its ringed +N, the
  map its pill; selecting a node a fold hides unfolds its ancestors;
* the tree map shows every node's status at the cursor, the running path
  lit, and shares the selection with the rows, the Log and the inspector
  both ways; a selected key's writers and readers are outlined on both,
  and a Log row hovered outlines its node on both, a dot hovered its row;
* the Log lists the window's rows and counts them, live marks the newest
  row as the cursor's, and ←/→ walk the whole list, the window following
  across its edge;
* at 1280×720 at least 12 rows and 6 Log rows show;
* a Log row click selects its node and moves the playhead, and dragging the
  playhead scrolls the Log to its row;
* F scrolls a short Timeline to the running rows (the hidden canvas's
  camera stays where it was), and opening the view on
  a selection (the inspector's button, 2) keeps it and the cursor and
  scrolls its row into view;
* the search field's filter (its fuzzy matcher, smart case) keeps the rows the Log keeps;
* zoomed out past the recording, live or paused, the window ends at the
  head, the time before the oldest record empty and its start edge marked
  "Recording starts" (live, the playhead is the axis's right end);
* zooming keeps the playhead in place, a paused window rebuilds nothing,
  and a drag on the lanes pans; R makes the window the oldest record to
  the head, paused or live, and R in the Tree view fits the tree, not the
  window;
* the overview's box is the window, an eighth of its strip, however the
  window moves, and live it ends at the strip's right edge with the cursor's
  line; the wheel over the overview pans, and a scrub on its strip holds the
  window, which then shows the cursor.

The robot keeps running: windows are read well behind the head (1 s), where
the browser's mirror and the gateway's dump read after it agree.

``TimelineAcrossASwapTest``: across a tree swap the other tree's stretch is a
band, the playhead dragged into it shows that tree's rows, and playing from
the past reaches the head and goes live, where pause pauses at the head.

``TimelineReplayTest``: on real t11 timing (the mock replaying the t11
FileLogger2 fixture), every row's bars, outcome caps and single marks sit
where ``intervals()`` puts them, section headers carry their FAILURE marks
and tint, a folded row marks the changes it hides, and a nested section's
header sticks only inside its section.

Skipped when Playwright is missing.
"""
import math
import signal
import time
import unittest
from pathlib import Path

from tests.harness.model import Model, children, fmt_abs, fmt_elapsed, name_filter, names
from tests.harness.probes.page import (BACK_TO_LIVE, GO_SHOWN, LONGER, MODE, NEXT_FRAME, SHORTER, SHOWN_TIME,
                                       SHOWN_TIME_TIP)
from tests.harness.targets import ReplayTarget
from tests.ui import CARD_LABELS, LAYOUTS, DashboardCase, links, mid, overview_t, overview_x, running_path

SHOTS = "timeline"
FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "t11_filelogger2.btlog"
WIDTH, HEIGHT = 1400, 900
ROW = 22                        # px: a Timeline row, a Log row (docs/ui-rules.md §2)
PICKLOCK = 11
DOOR_CLOSED = 7
KEPT = 13                       # PassThroughDoor, a leaf right under the root
SETTLED_US = 1_000_000          # how far behind the head the browser surely has everything
RUNNING, OUTCOMES = 1, (2, 3, 4)
MARK_SETTLED_US = 300_000       # on t11: how long until a single mark is surely drawn

# The cards, the time shown (SHOWN_TIME) and its tooltip, the bar's mode
# and whether Go live shows, and the Timeline's cursor, read in one task.
_READ = """() => ({
  cards: """ + CARD_LABELS + """,
  past: document.body.classList.contains('viewing-past'),
  time: """ + SHOWN_TIME + """,
  timeTip: """ + SHOWN_TIME_TIP + """,
  state: [""" + MODE + """, """ + GO_SHOWN + """],
  tl: KleinTimeline.debug(),
})"""
# Live, or the robot frozen for the play to the head (SIGSTOP) long enough
# to count as gone: either way at the head, with no Go live.
AT_HEAD = (["live", False], ["offline", False])

def shot(browser, name):
    """A screenshot with the whole tree in view (R) and every card settled."""
    browser.page.evaluate("() => document.activeElement && document.activeElement.blur()")
    browser.page.keyboard.press("r")
    browser.wait_for_nodes(1)
    browser.screenshot(SHOTS, name)
    browser.wait_for_nodes(1)


def expected_shapes(ivs):
    """What a row draws for intervals ``ivs``: RUNNING bars, outcome caps
    ending a RUNNING bar, single marks (an outcome not after RUNNING), and
    the FAILURE starts its section header marks."""
    caps, marks, failures = [], [], []
    for i, (a, b, v) in enumerate(ivs):
        after = ivs[i + 1][2] if i + 1 < len(ivs) else None
        if v == RUNNING and after in OUTCOMES:
            caps.append((b, after))
        if i and v in OUTCOMES and ivs[i - 1][2] != RUNNING:
            marks.append((a, v))
        if i and v == 3:
            failures.append(a)
    bars = [(a, b) for a, b, v in ivs if v == RUNNING]
    return bars, caps, marks, failures


class TimelineTest(DashboardCase):
    GATEWAY = {"debug": True, "poll_interval": 0.05}
    VIEWPORT = (WIDTH, HEIGHT)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with cls.gw.watch() as ws:
            cls.layout = ws.wait_for(lambda w: w.of_type("layout"))[0]["data"]
        b = cls.browser
        b.wait_connected()
        b.view("timeline")
        # A whole run of PickLock's five attempts, settled behind the head.
        deadline = time.monotonic() + 30
        while cls.attempts() is None:
            assert time.monotonic() < deadline, "no full PickLock run recorded"
            b.page.wait_for_timeout(200)
        shot(b, "live")

    @classmethod
    def attempts(cls):
        """(model, [5 PickLock RUNNING intervals]) of its last run fully in the
        live window and settled, else None."""
        tl = cls.page.evaluate("() => KleinTimeline.debug()")
        model = Model(cls.gw.require_debug_state())
        seg = max(model.segments)
        t1 = min(tl["t1"], model.state["head"] - SETTLED_US)
        ivs = model.intervals(seg, PICKLOCK, tl["t0"], t1)
        runs = [i for i, iv in enumerate(ivs) if iv[2] == 1 and i + 1 < len(ivs)]
        for k in range(len(runs) - 5, -1, -1):
            group = runs[k:k + 5]
            ends = [ivs[i + 1][2] for i in group]
            if group[0] > 0 and ends == [3, 3, 3, 3, 2]:
                return model, [ivs[i] for i in group]
        return None

    def setUp(self):
        self.browser.go_live()
        self.browser.clear_selection()
        self.browser.view("timeline")
        self.browser.search("")
        self.frame()

    # -- helpers ---------------------------------------------------------- #
    def read(self):
        self.frame()
        return self.page.evaluate(_READ)

    def x_of(self, t, tl=None):
        tl = tl or self.page.evaluate("() => KleinTimeline.debug()")
        return tl["left"] + (t - tl["t0"]) * tl["width"] / tl["span"]

    def ruler_y(self):
        box = self.page.locator("#tl-ruler").bounding_box()
        return box["y"] + box["height"] / 2

    def click_time(self, t):
        """Press the ruler at robot time t (pausing there). Paused first: a
        live window moves on between reading its place and the click."""
        self.browser.pause()
        self.page.mouse.click(self.x_of(t), self.ruler_y())
        self.frame()

    def zoom_while(self, button, js):
        """Click the zoom ``button`` while ``js`` (on the window's span ``s``
        and the recording's length ``r``) holds, at most the ladder's length."""
        check = ("() => { const s = KleinTimeline.debug().span,"
                 f" r = kleinDebug().head - kleinDebug().tMin; return {js}; }}")
        for _ in range(24):
            if not self.page.evaluate(check):
                return
            self.page.click(button)
        self.fail(f"the zoom never left {js}")

    def rows(self):
        return self.browser.timeline_rows()

    def row_uids(self):
        return {r["uid"] for r in self.rows() if r["uid"] is not None}

    def card_uids(self):
        self.browser.wait_for_nodes(1)
        return sorted(n["uid"] for n in self.browser.nodes())

    def assert_cards(self, view, expected, what):
        cards = dict(view["cards"])
        self.assertEqual(cards, {uid: expected[uid] for uid in cards}, what)

    # ------------------------------------------------------------------ #
    def test_dragging_the_playhead_shows_state_at_t(self):
        # Pressed on the ruler, or on the playhead's line in the lanes, the
        # window holds still while the playhead is dragged and after the
        # release: one longer than the recording, which live ends at the head.
        for start in ("ruler", "lanes"):
            with self.subTest(start=start):
                self.drag_the_playhead_from(start)

    def drag_the_playhead_from(self, start):
        mouse = self.page.mouse
        self.browser.go_live()
        self.page.evaluate("() => { const d = kleinDebug();"
                           " KleinWindow.set(d.head, d.head - d.tMin + 10e6); }")
        self.addCleanup(self.set_span, 30_000_000)
        tl = self.page.evaluate("() => KleinTimeline.debug()")
        y = self.ruler_y()
        if start == "lanes":
            # Put the playhead mid-axis, then grab its line in the lanes.
            self.click_time(tl["t1"] - tl["span"] / 2)
            ph = self.page.locator("#tl-playhead").bounding_box()
            lanes = self.page.locator("#tl-lanes").bounding_box()
            below = self.page.locator("#tl-panel .tl-head").bounding_box()      # the lanes in view start here
            top = max(lanes["y"], below["y"] + below["height"])
            x, y = ph["x"] + ph["width"] / 2 + 2, top + min(60, lanes["height"] / 2)
            self.assertEqual(self.page.evaluate("([x, y]) => document.elementFromPoint(x, y).id",
                                                [x, y]), "tl-playhead", "pressed on the line")
            mouse.move(x, y)
        else:
            mouse.move(tl["left"] + tl["width"] / 2, y)
        mouse.down()
        tl = self.read()["tl"]
        self.assertLess(tl["t0"], self.page.evaluate("() => kleinDebug().tMin"),
                        "a window longer than the recording")
        head = self.page.evaluate("() => kleinDebug().head")
        t_end = min(tl["t1"], head) - SETTLED_US
        # Five moments, oldest first: each midway between two records at
        # least 4 px apart, spread over the records (the mock's mission has
        # 1 s with none, so times spread evenly can share a moment).
        model = Model(self.gw.require_debug_state())
        times = sorted({r[0] for r in model.records(max(model.segments))
                        if tl["t0"] < r[0] < t_end})
        px = tl["span"] / tl["width"]
        mids = [(a + b) / 2 for a, b in zip(times, times[1:]) if b - a >= 4 * px]
        targets = [mids[round(f * (len(mids) - 1))] for f in (0.1, 0.3, 0.5, 0.7, 0.9)]
        seen = []
        for t in targets:
            x = self.x_of(t, tl)
            mouse.move(x, y, steps=4)
            view = self.read()
            seen.append((x, view))
        mouse.up()
        # ...and after the release, as the head moves on: paused, it holds.
        released = self.page.evaluate("() => KleinCursor.headTime(shownRecording())")
        self.page.wait_for_function("(h) => KleinCursor.headTime(shownRecording()) > h", arg=released)
        for _x, view in seen + [(None, self.read())]:
            self.assertEqual((view["tl"]["t0"], view["tl"]["span"]), (tl["t0"], tl["span"]),
                             "the window holds still")
        model = Model(self.gw.require_debug_state())
        for x, view in seen:
            t = view["tl"]["pos"]["t"]
            self.assertAlmostEqual(self.x_of(t, tl), x, delta=1, msg="the playhead follows the pointer")
            self.assertTrue(view["past"])
            self.assertEqual(view["timeTip"], fmt_abs(t))
            self.assertEqual(view["state"], ["past", True])
            self.assert_cards(view, model.labels(*model.seq_at(t), dict(view["cards"])), f"at {t}")
        self.assertEqual(len({v["tl"]["pos"]["seq"] for _x, v in seen}), 5, "five moments")

    def test_stepping_visits_consecutive_seqs(self):
        self.click_time(self.page.evaluate("() => kleinDebug().head") - 2 * SETTLED_US)
        start = self.read()["tl"]["pos"]
        model = Model(self.gw.require_debug_state())
        seqs = [start["seq"]]
        for button, n in (("#tr-next", 4), ("#tr-prev", 6)):
            for _ in range(n):
                self.page.click(button)
                view = self.read()
                seqs.append(view["tl"]["pos"]["seq"])
                cards = dict(view["cards"])
                self.assert_cards(view, model.labels(view["tl"]["pos"]["seg"], seqs[-1], cards),
                                  f"step to {seqs[-1]}")
        s = start["seq"]
        self.assertEqual(seqs, [s, s + 1, s + 2, s + 3, s + 4, s + 3, s + 2, s + 1, s, s - 1, s - 2])
        self.assertTrue(view["past"])

    def test_folds_are_shared_by_the_canvas_the_rows_and_the_map(self):
        """One fold set: a fold made on the canvas, on a row (its chevron,
        +N or a label's double-click) or on the map's pill shows on all
        three, in both layouts; selecting a node a fold hides unfolds its
        ancestors everywhere."""
        b = self.browser
        inside = {8, 9, 10, 11, 12}

        def shown():
            """The uids each of the three shows: the cards, the rows, the dots."""
            b.settle()
            return {"cards": set(self.card_uids()), "rows": self.row_uids(),
                    "map": {n["uid"] for n in b.treemap()["nodes"]}}

        def assert_folded(folded, what):
            for where, uids in shown().items():
                self.assertEqual(bool(inside & uids), not folded, f"{what}: {where}")
                self.assertEqual(inside <= uids, not folded, f"{what}: {where}")
        try:
            # A card's double-click folds the rows and the map too: the
            # folded row shows its ringed +N, the map its pill.
            b.view("tree")
            b.click_card(DOOR_CLOSED, double=True)
            b.view("timeline")
            assert_folded(True, "a card's double-click")
            door = next(r for r in self.rows() if r["uid"] == DOOR_CLOSED)
            self.assertEqual((door["folded"], door["fold"]), (True, "+5"))
            self.assertIn(door["worst"], ("IDLE", "RUNNING", "SUCCESS", "FAILURE"))
            dot = next(n for n in b.treemap()["nodes"] if n["uid"] == DOOR_CLOSED)
            self.assertEqual(dot["fold"], "+5")
            self.assertIn(dot["worst"], ("IDLE", "RUNNING", "SUCCESS", "FAILURE"))
            shot(b, "folded_section")
            # The row's +N unfolds all three; its chevron folds them, and the
            # map's pill unfolds them again, in either layout.
            b.click_row(DOOR_CLOSED, "fold")
            assert_folded(False, "the row's +N")
            for layout in ("horizontal", "vertical"):
                b.set_layout(layout)
                b.click_row(DOOR_CLOSED, "chevron")
                assert_folded(True, f"{layout}: the row's chevron")
                b.click_map(DOOR_CLOSED, "fold")
                assert_folded(False, f"{layout}: the map's pill")
            # A double-click on a label folds its row everywhere and keeps
            # the selection its first click made (rules §4).
            b.select(PICKLOCK)
            b.click_row(5, double=True)
            self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK})
            self.assertTrue(all(6 not in uids for uids in shown().values()))
            b.click_row(5, "fold")
            # A bar's click selects its node; a bar's double-click (away
            # from the playhead the click left) puts back the selection its
            # first click replaced and, on a container's row, folds it, as a
            # label's does; the first click's seek stays.
            # Live, the bars to click are whatever ran in the last window:
            # wait (5 s at most) for two wide enough and 20 px apart, the
            # second a container's other than the root's: a fold that hides
            # the selection clears it, and only the root's hides KEPT.
            expandable = {r["uid"] for r in self.rows() if r["expandable"]} - {1}

            def wide_bars():
                found = [(r["uid"], (bar[0] + bar[1]) / 2, r["y"]) for r in b.timeline_shapes()
                         if r["uid"] not in (None, PICKLOCK) for bar in r["bars"] if bar[1] - bar[0] >= 8]
                return found if any(f[0] in expandable and abs(f[1] - found[0][1]) > 20 for f in found) else []
            # Each read paused, so the bars stay where they were read.
            deadline = time.monotonic() + 5
            while True:
                b.pause()
                if (bars := wide_bars()) or time.monotonic() > deadline:
                    break
                b.go_live()
                self.page.wait_for_timeout(100)
            self.assertTrue(bars, f"no two bars of 8 px or more: {b.timeline_shapes()}")
            uid, x, y = bars[0]
            b.select(PICKLOCK)
            self.page.mouse.click(x, y)
            self.frame()
            self.assertEqual(b.selection(), {"kind": "node", "uid": uid}, "a bar's click selects")
            uid, x, y = next(bar for bar in bars if bar[0] in expandable and abs(bar[1] - x) > 20)
            b.select(KEPT)
            self.page.mouse.dblclick(x, y)
            self.frame()
            self.assertEqual(b.selection(), {"kind": "node", "uid": KEPT}, "its double-click restores")
            self.assertTrue(next(r for r in self.rows() if r["uid"] == uid)["folded"], "and folds its row")
            tl = self.page.evaluate("() => KleinTimeline.debug()")
            self.assertFalse(tl["pos"]["live"])
            self.assertLessEqual(abs(tl["pos"]["t"] - (tl["t0"] + (x - tl["left"]) * tl["span"] / tl["width"])),
                                 tl["span"] / tl["width"], "the cursor at the bar's time")
            b.click_row(uid, "fold")
            # Selecting a node a fold hides unfolds its ancestors, once, on
            # the rows, the map and the canvas alike.
            b.click_row(DOOR_CLOSED, "chevron")
            self.assertNotIn(PICKLOCK, self.row_uids())
            b.clear_selection()
            b.select(PICKLOCK)
            self.frame()
            assert_folded(False, "selecting PickLock")
            self.assertTrue(next(r for r in self.rows() if r["uid"] == PICKLOCK)["selected"])
        finally:                        # leave every fold open for the other tests
            b.clear_selection()
            b.set_layout("vertical")
            b.unfold_all()
            self.frame()

    def test_the_tree_map_shares_selection_and_cursor(self):
        """The tree map: a dot per node in its status at the cursor (the
        Model's), the running path lit (``running_path``), and the one
        selection both ways with the rows, the Log and the inspector; a
        selected key's writers and readers outlined on the map and on the
        rows alike (``links``); a Log row hovered outlines its node on both;
        a dot hovered outlines its row, a row hovered its dot."""
        b = self.browser
        _model, runs = self.attempts()
        self.click_time((runs[2][0] + runs[2][1]) / 2)          # PickLock running
        pos = self.read()["tl"]["pos"]
        table = names(self.layout)
        state = Model(self.gw.require_debug_state()).decoded(pos["seg"], pos["seq"], list(table))
        m = b.treemap()
        dots = {n["uid"]: n for n in m["nodes"]}
        self.assertEqual(set(dots), set(table))
        self.assertEqual({u: (d["status"], d["from"]) for u, d in dots.items()},
                         {u: (st["status"], st["from"]) for u, st in state.items()})
        edges, _stubs = running_path(self.layout, {str(u): st for u, st in state.items()}, ())
        self.assertTrue(edges, "PickLock runs")
        self.assertEqual(set(m["lit"]), edges)
        # Every leaf is named, the one at the pane's edge too.
        leaves = {u for u, kids in children(self.layout).items() if not kids}
        self.assertEqual({u: d["label"] for u, d in dots.items() if u in leaves},
                         {u: table[u][0] for u in leaves})
        # A dot's click selects its node: ringed and named on the map, its
        # row and its Log rows filled, the inspector on it.
        b.click_map(PICKLOCK)
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK})
        dot = next(n for n in b.treemap()["nodes"] if n["uid"] == PICKLOCK)
        self.assertEqual((dot["selected"], dot["label"]), (True, "PickLock"))
        self.assertEqual([r["uid"] for r in self.rows() if r["selected"]], [PICKLOCK])
        self.assertEqual(b.inspector()["uid"], PICKLOCK)
        log = b.rows_in_view()["log"]
        self.assertTrue(log and all(r["selected"] == (r["uid"] == PICKLOCK) for r in log), log)
        # A Log row hovered outlines its node on the map and on its row
        # (rules §4, "Hover"), and nothing once the pointer leaves.
        other = next(r for r in log if r["whole"] and r["uid"] != PICKLOCK)
        b.hover_log_row(other["seg"], other["seq"])
        self.assertEqual([n["uid"] for n in b.treemap()["nodes"] if n["hover"]], [other["uid"]])
        self.assertEqual([r["uid"] for r in self.rows() if r["hover"]], [other["uid"]])
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK}, "a hover selects nothing")
        self.page.mouse.move(1, 1)
        self.frame()
        self.assertFalse(any(n["hover"] for n in b.treemap()["nodes"]))
        self.assertFalse(any(r["hover"] for r in self.rows()))
        # A map dot hovered outlines its Timeline row; a Timeline row
        # hovered, its dot.
        b.hover_map(DOOR_CLOSED)
        self.assertEqual([r["uid"] for r in self.rows() if r["hover"]], [DOOR_CLOSED])
        b.timeline_row(PICKLOCK).locator(".tl-name").hover()
        self.frame()
        self.assertEqual([n["uid"] for n in b.treemap()["nodes"] if n["hover"]], [PICKLOCK])
        self.page.mouse.move(1, 1)
        self.frame()
        self.assertFalse(any(r["hover"] for r in self.rows()))
        self.assertFalse(any(n["hover"] for n in b.treemap()["nodes"]))
        # A row's label selects too, and the map follows.
        b.click_row(DOOR_CLOSED)
        self.assertEqual([n["uid"] for n in b.treemap()["nodes"] if n["selected"]], [DOOR_CLOSED])
        self.assertEqual(b.inspector()["uid"], DOOR_CLOSED)
        # A key's row selects the key: its writers and readers outlined on
        # the map and on their rows, no dot selected.
        roles, _keys = links(self.layout)
        board, key = next(ref for ref, who in sorted(roles.items())
                          if "write" in who.values() and "read" in who.values())
        b.click_row((board, key))
        self.assertEqual(b.selection(), {"kind": "key", "board": board, "key": key})
        want = {uid: {"write": "writer", "read": "reader"}[role] for uid, role in roles[(board, key)].items()}
        m = b.treemap()
        self.assertEqual({n["uid"]: n["link"] for n in m["nodes"] if n["link"]}, want)
        self.assertFalse(any(n["selected"] for n in m["nodes"]))
        self.assertEqual({r["uid"]: r["link"] for r in self.rows() if r["link"]}, want)
        self.assertEqual([r["key"] for r in self.rows() if r["selected"]], [key])
        b.screenshot(SHOTS, "key_selected")

    def test_the_log_lists_the_window(self):
        """The Log lists the rows in the Timeline's window, its header
        counting them; live it marks the newest row as the cursor's; ←/→
        walk the whole list, and a step past the window's edge brings the
        window along, the cursor two thirds in, its row listed and marked."""
        b = self.browser
        self.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        read = """() => {
          const d = KleinLog.debugRows(), w = d.window;
          const cursor = document.querySelector('#log-rows .log-row[data-cursor]:not([hidden])');
          return { keys: d.keys.slice(w.first, w.first + w.count), first: w.first, newest: d.keys.at(-1),
                   count: document.getElementById('log-count').textContent,
                   cursor: cursor && [Number(cursor.dataset.seg), Number(cursor.dataset.seq)],
                   tl: KleinTimeline.debug(), clock };
        }"""
        b.go_live()
        self.set_span(2_000_000)
        self.addCleanup(self.set_span, 30_000_000)
        self.frame()
        # A record can arrive between a paint and the read (newer than the
        # row marked, or past the window's end): read until a paint caught up.
        deadline = time.monotonic() + 5
        while (live := self.page.evaluate(read))["cursor"] != live["newest"] and time.monotonic() < deadline:
            self.frame()
        self.assertEqual(live["clock"]["mode"], "live")
        self.assertEqual(live["cursor"], live["newest"], "live: the newest row is the cursor's")
        self.assertEqual(live["keys"][-1], live["newest"])
        # Paused (← from live: the newest row), the window holds still: it
        # lists exactly the Model's rows inside it.
        self.page.keyboard.press("ArrowLeft")
        self.frame()
        paused = self.page.evaluate(read)
        tl = paused["tl"]
        model = Model(self.gw.require_debug_state(), self.page.evaluate(LAYOUTS))
        rows = [(list(k), t) for k, _c, t, _u in model.rows()]
        inside = [k for k, t in rows if tl["t0"] <= t <= tl["t1"]]
        self.assertTrue(inside)
        self.assertEqual(paused["keys"], inside)
        self.assertEqual(paused["count"], str(len(inside)), "the count is the window's")
        self.assertGreater(paused["first"], 0, "older rows lie before the window")
        # On the window's first row, ← steps to the row before it, outside
        # the window: the window follows, the cursor two thirds in.
        seg, seq = paused["keys"][0]
        self.page.evaluate("([seg, seq]) => KleinBar.goTo(seg, seq)", [seg, seq])
        self.frame()
        self.page.keyboard.press("ArrowLeft")
        self.frame()
        stepped = self.page.evaluate(read)
        key, t = rows[[k for k, _t in rows].index([seg, seq]) - 1]
        self.assertEqual(stepped["cursor"], key, "its row listed and marked")
        self.assertIn(key, stepped["keys"])
        w = stepped["tl"]
        self.assertLess(w["t0"], t)
        self.assertAlmostEqual(w["t1"] - t, w["span"] / 3, delta=1)
        # → walks back to the row it came from, whichever the window.
        self.page.keyboard.press("ArrowRight")
        self.frame()
        self.assertEqual(self.page.evaluate(read)["cursor"], [seg, seq])

    def test_a_small_window_shows_twelve_rows_and_six_log_rows(self):
        """At 1280×720 the rows and the Log share the height so that at
        least 12 rows and 6 Log rows show whole."""
        self.page.set_viewport_size({"width": 1280, "height": 720})
        self.addCleanup(self.page.set_viewport_size, {"width": WIDTH, "height": HEIGHT})
        self.frame()
        seen = self.browser.rows_in_view()
        self.assertGreaterEqual(seen["timeline"], 12, seen)
        self.assertGreaterEqual(sum(r["whole"] for r in seen["log"]), 6, seen)
        self.browser.screenshot(SHOTS, "live_1280")

    def test_log_click_moves_the_playhead_and_dragging_scrolls_the_log(self):
        # A Log row click...
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 100; }")
        self.frame()
        seg, seq, uid = self.browser.click_log_row_in_view(8)
        model = Model(self.gw.require_debug_state())
        t = model.record(seg, seq)[0]
        # ...selects its node, and puts the playhead on its time.
        view = self.read()
        self.assertEqual(self.browser.selection(), {"kind": "node", "uid": uid})
        self.assertEqual(view["tl"]["pos"]["t"], t)
        self.assertEqual(view["tl"]["pos"]["seq"], seq + 1)
        self.assertFalse(self.page.locator("#tl-playhead").is_hidden())
        # The playhead and the window, read in one task.
        mid, tl = self.page.evaluate("""() => {
          const b = document.getElementById('tl-playhead').getBoundingClientRect();
          return [b.x + b.width / 2, KleinTimeline.debug()];
        }""")
        self.assertAlmostEqual(mid, self.x_of(t, tl), delta=1)
        # Dragging the playhead 1 s on scrolls the Log to that moment's row.
        mouse = self.page.mouse
        mouse.move(self.x_of(t), self.ruler_y())
        mouse.down()
        mouse.move(self.x_of(t + 1_000_000), self.ruler_y(), steps=6)
        mouse.up()
        pos = self.read()["tl"]["pos"]
        sel = self.page.evaluate("""(row) => {
          const r = document.querySelector('#log-rows .log-row[data-cursor]:not([hidden])');
          if (!r) return null;
          const b = r.getBoundingClientRect(), body = document.getElementById('log-body')
            .getBoundingClientRect();
          return [Number(r.dataset.seg), Number(r.dataset.seq), b.top >= body.top + row,
                  b.bottom <= body.bottom];
        }""", ROW)
        self.assertEqual(sel, [pos["seg"], pos["seq"] - 1, True, True])

    def test_f_scrolls_the_timeline_to_the_running_rows(self):
        _model, runs = self.attempts()
        self.click_time((runs[2][0] + runs[2][1]) / 2)          # PickLock running
        self.assertEqual(self.page.evaluate(f"kleinDebug().displayed['{PICKLOCK}']?.status"), "RUNNING")
        self.addCleanup(self.browser.short_timeline(120))               # its row out of view
        body = "document.getElementById('tl-panel')"
        self.page.evaluate(f"() => {{ {body}.scrollTop = 0; document.activeElement.blur(); }}")
        self.frame()
        box = self.browser.timeline_row_box(PICKLOCK)
        self.assertGreater(box["bottom"], box["end"])
        self.page.evaluate("() => zoomBehavior.translateBy(svg, 3000, 0)")  # the cards off-screen
        self.addCleanup(self.page.evaluate, "() => zoomBehavior.translateBy(svg, -3000, 0)")
        camera = self.browser.camera()
        self.page.keyboard.press("f")
        self.frame()
        self.browser.settle()
        self.assertEqual(self.browser.camera(), camera, "the hidden canvas's camera stays")
        box = self.browser.timeline_row_box(PICKLOCK)
        self.assertGreater(box["scrolled"], 0)
        self.assertGreaterEqual(box["top"], box["below"] + ROW - 1, "under the sticky header")
        self.assertLessEqual(box["bottom"], box["end"] + 1)      # sub-pixel rounding, as at the top
        # In view already, though not at the top, a second F scrolls nothing
        # (rules §5.3).
        self.page.evaluate(f"() => {{ {body}.scrollTop -= 12; }}")
        self.frame()
        box = self.browser.timeline_row_box(PICKLOCK)
        self.assertLessEqual(box["bottom"], box["end"] + 1)
        self.page.keyboard.press("f")
        self.frame()
        self.assertEqual(self.browser.timeline_row_box(PICKLOCK)["scrolled"], box["scrolled"])
        # Under a fold, F opens nothing: the folded row stands for it.
        above = self.page.evaluate("(u) => KleinTree.nodeByUid(u).parent.data.uid", PICKLOCK)
        self.fold(above)
        self.addCleanup(self.browser.unfold_all)
        self.page.evaluate(f"() => {{ {body}.scrollTop = 0; }}")
        self.frame()
        box = self.browser.timeline_row_box(above)
        self.assertGreater(box["bottom"], box["end"])
        self.page.keyboard.press("f")
        self.frame()
        rows = {r["uid"]: r["folded"] for r in self.browser.timeline_rows()}
        self.assertTrue(rows[above], "the fold stays")
        self.assertNotIn(PICKLOCK, rows)
        box = self.browser.timeline_row_box(above)
        self.assertGreater(box["scrolled"], 0)
        self.assertLessEqual(box["bottom"], box["end"] + 1)
        self.assertEqual(self.browser.camera(), camera, "the hidden canvas's camera stays")
        # Hidden, F shows nothing: its pill's row stands for it, and the
        # map lights the edge into its pill.
        self.fold(above)
        self.browser.select(above)
        self.page.keyboard.press("h")
        self.frame()
        pill = next(r["id"] for r in self.browser.timeline_rows() if r["pill"])
        self.page.evaluate(f"() => {{ {body}.scrollTop = 0; }}")
        self.frame()
        self.assertGreater(self.browser.timeline_row_box(pill)["bottom"], box["end"])
        self.page.keyboard.press("f")
        self.frame()
        box = self.browser.timeline_row_box(pill)
        self.assertGreater(box["scrolled"], 0)
        self.assertLessEqual(box["bottom"], box["end"] + 1)
        self.assertIn(pill, self.browser.treemap()["lit"], "the running path into the pill")

    def test_open_in_timeline_keeps_selection_and_cursor(self):
        """The inspector's other-view button and the keys 1 and 2 switch views
        keeping the selection and the paused cursor, and bring the selected
        node's row into a short Timeline; the button names the other view.
        Nothing selected, the canvas comes back from the Timeline view as it
        was, camera and cards; a camera flight begun there (a new layout)
        flies through real places, so shown midway the tree is on screen."""
        b = self.browser
        _model, runs = self.attempts()
        self.click_time(runs[1][0])
        cursor = self.page.evaluate("clock")
        self.addCleanup(self.browser.short_timeline(120))
        b.view("tree")
        shown = (b.camera(), b.card_box(PICKLOCK))
        b.view("timeline")
        b.view("tree")
        self.assertEqual((b.camera(), b.card_box(PICKLOCK)), shown, "the canvas back as it was")
        slow = "(t) => document.documentElement.style.setProperty('--t-camera', t)"
        self.page.evaluate(slow, "60000ms")                 # a flight that lasts the test
        b.view("timeline")
        b.set_setting("layout", "horizontal")
        b.view("tree")
        self.assertTrue(all(map(math.isfinite, b.camera().values())), "midway, a real camera")
        self.page.evaluate(slow, "")
        b.set_layout("vertical")
        self.assertEqual((b.camera(), b.card_box(PICKLOCK)), shown, "the vertical fit again")
        b.select(PICKLOCK)
        self.page.evaluate("() => { document.getElementById('tl-panel').scrollTop = 0; }")
        self.frame()
        self.assertEqual(b.inspector()["open"], ["timeline", "Open in Timeline 2"])
        b.click_inspector_open()
        self.assertEqual(b.shown_view(), "timeline")
        self.assertEqual(b.inspector()["open"], ["tree", "Open in Tree 1"])
        self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK})
        self.assertEqual(self.page.evaluate("clock"), cursor)
        box = self.browser.timeline_row_box(PICKLOCK)
        self.assertGreaterEqual(box["top"], box["below"] - 1, "the row under the axis")
        self.assertLessEqual(box["bottom"], box["end"] + 1, "the row in view")
        b.screenshot(SHOTS, "opened_on_a_selection")
        b.click_inspector_open()                    # and back, by the same button
        self.assertEqual(b.shown_view(), "tree")
        self.assertEqual(b.inspector()["uid"], PICKLOCK)
        self.page.evaluate("() => { document.getElementById('tl-panel').scrollTop = 0; }")
        self.assertTrue(b.key_acted("2"))           # 2, then 1: the same
        self.assertEqual((b.shown_view(), b.selection()["uid"]), ("timeline", PICKLOCK))
        box = self.browser.timeline_row_box(PICKLOCK)
        self.assertLessEqual(box["bottom"], box["end"] + 1)
        self.assertFalse(b.key_acted("2"), "2 in the Timeline view: nothing to do")
        self.assertTrue(b.key_acted("1"))
        self.assertEqual((b.shown_view(), self.page.evaluate("clock")), ("tree", cursor))

    def test_the_filter_keeps_the_logs_rows(self):
        """The filter keeps the nodes the Log keeps (by node or subtree
        name) and the keys by their name, under context rows for the
        sections they sit in."""
        table = names(self.layout)
        recorded = {tuple(k) for k in self.page.evaluate(
            "() => [...shownRecording().segments.at(-1).bb.keys.values()].map(e => [e.board, e.key])")}
        # The search field's matcher: "dc" a subsequence, "Door" smart case.
        for needle in ("pick", "DoorClosed", "door", "dc", "Door", "zzz"):
            self.browser.search(needle)
            self.frame()
            rows = self.rows()
            keep = name_filter(needle)
            kept = {r["uid"] for r in rows if r["uid"] is not None and not r["context"]}
            self.assertEqual(kept, {uid for uid, (name, subtree) in table.items() if keep(name, subtree)},
                             needle)
            keys = {(r["board"], r["key"]) for r in rows if r["key"] is not None}
            self.assertEqual(keys, {(board, key) for board, key in recorded if keep(key, "")}, needle)
            if needle == "pick":
                self.assertEqual([(r["uid"], r["key"], r["context"]) for r in rows],
                                 [(1, None, True), (DOOR_CLOSED, None, True), (None, "pick_attempts", False),
                                  (PICKLOCK, None, False)])
                shot(self.browser, "filtered")
        self.assertTrue(self.page.is_visible("#tl-empty"))
        self.assertEqual(self.page.text_content("#tl-empty"), "No matches")

    def test_zoom_keeps_the_playhead_and_pans(self):
        # − shortens the window, + lengthens it.
        shorter, longer = SHORTER, LONGER
        # A recording of 6 s at least, run alone too: the first window a
        # second shorter than it (below) is then longer than 2 s.
        self.page.wait_for_function(
            "() => kleinDebug().head - kleinDebug().tMin >= 6e6", timeout=15000)
        # Zoomed out past the recording, live the window ends at the head:
        # the time before the oldest record is empty, its start edge marked,
        # and the playhead is the axis's right end. Paused, it holds still
        # as the recording grows past its right end.
        self.zoom_while(longer, "s < 2 * r")
        v = self.assert_timeline_starts("Recording starts", "zoomed out, live")
        self.click_time((v["tMin"] + v["head"]) / 2)
        t1 = self.read()["tl"]["t1"]
        self.page.wait_for_function("(h) => KleinCursor.headTime(shownRecording()) > h", arg=t1)
        paused = self.assert_timeline_starts("Recording starts", "zoomed out, paused", at_head=False)
        self.assertFalse(paused["tl"]["pos"]["live"])
        self.assertEqual(paused["tl"]["t1"], t1, "paused, the window holds still")
        self.assertLess(t1, paused["head"])
        self.set_span(30_000_000)
        self.browser.go_live()

        _model, runs = self.attempts()
        self.click_time(runs[2][0])
        # 30 s → 2 s. A window longer than the recording (the mock's is about
        # 10 s here) ends at the head, so the playhead keeps its place on
        # screen from the first window a second shorter than the recording.
        self.zoom_while(shorter, f"s > r - {SETTLED_US}")
        before = self.page.evaluate("() => KleinTimeline.debug()")
        self.zoom_while(shorter, "s > 2e6")
        tl = self.page.evaluate("() => KleinTimeline.debug()")
        self.assertEqual(tl["span"], 2_000_000)
        self.assertEqual(self.browser.bar()["span"], "2 s")
        # The playhead keeps its place on screen.
        self.assertGreater(before["span"], tl["span"])
        x = lambda d: d["left"] + (d["pos"]["t"] - d["t0"]) * d["width"] / d["span"]
        self.assertAlmostEqual(x(tl), x(before), delta=1)
        # Paused on a still window behind the head, the robot's new records
        # (past the window's right edge) rebuild no track.
        self.assertLess(tl["t1"], self.page.evaluate("() => kleinDebug().head"))
        rebuilt = self.page.evaluate("""() => new Promise(done => {
          let n = 0;
          const obs = new MutationObserver(ms => { n += ms.length; });
          obs.observe(document.getElementById('tl-rows'), { childList: true, subtree: true });
          setTimeout(() => { obs.disconnect(); done(n); }, 800);
        })""")
        self.assertEqual(rebuilt, 0, "track rebuilds over 0.8 s while paused")
        # Pan with a drag on the lanes: the window moves, the cursor does not.
        lanes = self.page.locator("#tl-lanes").bounding_box()
        y = lanes["y"] + 40
        self.browser.drag((lanes["x"] + 700, y), (lanes["x"] + 600, y))
        panned = self.page.evaluate("() => KleinTimeline.debug()")
        self.assertAlmostEqual(panned["t0"] - tl["t0"], 100 * tl["span"] / tl["width"],
                               delta=tl["span"] / tl["width"])
        self.assertEqual(panned["pos"], tl["pos"])
        self.browser.drag((lanes["x"] + 600, y), (lanes["x"] + 700, y))
        for _ in range(4):
            self.page.click(longer)
        self.assertEqual(self.page.evaluate("() => KleinTimeline.debug().span"), 30_000_000)

        # R (Alt+R or Shift+R does nothing) zooms to fit: the window is the
        # oldest record to the head, paused or live (then following the
        # head on). A mouse click on a zoom button or a rail icon lets go of
        # the focus, so the keys work. In the Tree view R fits the tree, not
        # the window. A cursor moved there (Home) is in the window as soon as
        # the Timeline's icon is clicked, its bars drawn for that window in
        # the same task.
        # The newest moment kept, from the mirror's own data: the head or
        # the newest segment's newest blackboard sample, whichever is later.
        head = """() => { const r = shownRecording(), b = r.segments.at(-1).bb;
          return Math.max(r.head, b.tStart ?? -Infinity, ...b.boards.values(),
                          ...[...b.keys.values()].map((e) => e.ts.at(-1) ?? -Infinity)); }"""
        span = "() => KleinTimeline.debug().span"
        try:
            for live in (False, True):
                with self.subTest(live=live):
                    if live:
                        self.browser.go_live()
                    self.set_span(2_000_000)
                    self.page.click(shorter)
                    self.assertNotEqual(self.page.evaluate("document.activeElement.id"), "tr-shorter")
                    self.set_span(2_000_000)
                    for other in ("Alt+r", "Shift+R"):
                        self.page.keyboard.press(other)
                        self.assertEqual(self.page.evaluate(span), 2e6, other)
                    h0 = self.page.evaluate(head)
                    self.page.keyboard.press("r")
                    tl = self.page.evaluate("() => KleinTimeline.debug()")
                    h1, t_min = self.page.evaluate(head), self.page.evaluate("() => kleinDebug().tMin")
                    self.assertEqual(tl["pos"]["live"], live)
                    self.assertTrue(h0 <= tl["t1"] <= h1, (h0, tl["t1"], h1))
                    self.assertTrue(200 <= tl["span"] <= 3.6e9)
                    if live:
                        self.assertTrue(tl["follow"])
                        self.assertTrue(h0 - t_min <= tl["span"] <= h1 - t_min)
                    else:
                        self.assertEqual(tl["t0"], t_min)
            self.browser.view("tree")
            self.assertTrue(self.browser.focus_released())
            self.set_span(2_000_000)
            self.page.keyboard.press("r")
            self.assertEqual(self.page.evaluate(span), 2e6, "the Tree view has no window to fit")
            self.page.keyboard.press("Home")
            self.frame()
            tl = self.page.evaluate("() => { document.querySelector('#rail [data-view=timeline]')"
                                    ".click(); return KleinTimeline.debug(); }")
            self.assertFalse(tl["pos"]["live"])
            self.assertTrue(tl["t0"] <= tl["pos"]["t"] <= tl["t1"], tl)
            self.assertEqual((tl["span"], tl["barsT1"]), (2e6, tl["t1"]))
            self.assertEqual({b: self.page.get_attribute(b, "title") for b in ("#tr-prev", "#tr-next")},
                             {"#tr-prev": "Previous transition ←", "#tr-next": "Next transition →"})
        finally:
            self.set_span(30_000_000)

    def test_a_click_while_the_bars_wait_lands_where_they_were_drawn(self):
        # Following a busy tree, the bars and the axis rebuild only so often
        # (tracks.js rebuildNow) while the window moves on with the head: a
        # click is read against the axis as painted. The wait is made long
        # by putting performance.now 30 s back after a paint: long enough to
        # click in, short enough that the rebuild timer it sets runs out
        # and clears soon after the clock is restored.
        self.page.evaluate("() => { const real = performance.now.bind(performance);"
                           " window.realNow = real; performance.now = () => real() - 3e4; }")
        self.addCleanup(self.page.evaluate, "() => { performance.now = window.realNow; }")
        drift = ("() => { const tl = KleinTimeline.debug();"
                 " return tl.t1 - tl.barsT1 > 20 * tl.span / tl.width; }")
        self.page.wait_for_function(drift)
        tl = self.page.evaluate("() => KleinTimeline.debug()")
        lanes = self.page.locator("#tl-lanes").bounding_box()
        below = self.page.locator("#tl-panel .tl-head").bounding_box()
        top = max(lanes["y"], below["y"] + below["height"])
        x = tl["left"] + tl["width"] / 2
        self.page.mouse.click(x, top + min(60, lanes["height"] / 2))
        self.frame()
        t = self.page.evaluate("() => KleinTimeline.debug().pos.t")
        painted = {**tl, "t0": tl["barsT1"] - tl["span"]}
        self.assertAlmostEqual(self.x_of(t, painted), x, delta=1)

    def test_a_typed_window_length_applies_on_enter_and_esc_cancels_it(self):
        """The bar's window length can be typed, in either view: Enter
        applies it (held to the ladder's 200 µs … 1 h), text naming no length
        puts the old one back, and Esc cancels it without starting the Esc
        chain, so the selection stays. Each leaves the field, so the keys
        work at once."""
        b = self.browser
        self.addCleanup(self.set_span, 30_000_000)
        span = lambda: self.page.evaluate("KleinTimeline.debug().span")     # noqa: E731
        for view in ("tree", "timeline"):
            with self.subTest(view=view):
                b.view(view)
                self.set_span(30_000_000)
                self.frame()
                for typed, shown, us in (("45", "45 s", 45e6), ("500ms", "500 ms", 5e5),
                                         ("2 parsecs", "500 ms", 5e5), ("2h", "60 min", 3.6e9),
                                         ("1:30", "1.5 min", 9e7)):
                    self.assertEqual(b.type_span(typed)["span"], shown, typed)
                    self.assertEqual(span(), us, typed)
                    self.assertTrue(b.focus_released(), typed)
                b.select(PICKLOCK)
                self.assertEqual(b.type_span("2m", key="Escape")["span"], "1.5 min")
                self.assertEqual(span(), 9e7)
                self.assertTrue(b.focus_released())
                self.assertEqual(b.selection(), {"kind": "node", "uid": PICKLOCK},
                                 "Esc in the field is the field's")
                b.clear_selection()

    def test_the_cursor_flag_says_the_time_in_the_past_and_flips_at_the_edges(self):
        """Live there is no time shown. Paused, the cursor flag at the cursor
        says its time from the session's start (the wall clock its tooltip):
        in the Tree view in the zoomed-in strip's tick row, in the Timeline
        view in the ruler. It runs right of the cursor, flipped to end on it
        at the right edge, never past either edge, and hides the tick labels
        under it."""
        b, page = self.browser, self.page
        self.addCleanup(self.set_span, 30_000_000)
        self.set_span(2_000_000)
        self.frame()
        self.assertEqual((b.bar()["time"], b.flag()), ("", None), "live: no time")
        page.wait_for_function("kleinDebug().head - kleinDebug().tMin > 6e6", timeout=15000)
        head = page.evaluate("KleinCursor.headTime(shownRecording())")
        t = head - 3_000_000
        page.evaluate("(t) => seek(KleinCursor.pauseAt(shownRecording(), t))", t)
        t = page.evaluate("KleinCursor.cursorPos(clock, 0, shownRecording()).t")
        origin = self.gw.require_debug_state()["t_origin"]
        for view in ("tree", "timeline"):
            b.view(view)
            for where, right, side in (("mid", t + 1_000_000, "right"), ("left edge", t + 2_000_000, "right"),
                                       ("right edge", t, "left")):
                with self.subTest(view=view, where=where):
                    page.evaluate("(r) => KleinWindow.set(r)", right)
                    self.frame()
                    flag = b.flag()
                    self.assertIsNotNone(flag)
                    self.assertEqual((flag["text"], flag["title"], flag["view"], flag["side"]),
                                     (fmt_elapsed(t - origin), fmt_abs(t), view, side))
                    box, row = flag["box"], flag["row"]
                    x = row["left"] + (t - (right - 2_000_000)) * row["width"] / 2_000_000
                    self.assertAlmostEqual(box["left"] if side == "right" else box["right"],
                                           max(row["left"], min(x - 1, row["right"] - box["width"]))
                                           if side == "right" else min(x + 1, row["right"]), delta=1)
                    self.assertGreaterEqual(box["left"], row["left"] - 0.5, "never past the left edge")
                    self.assertLessEqual(box["right"], row["right"] + 0.5, "never past the right edge")
                    self.assertFalse([tick for tick in flag["ticks"]
                                      if tick["left"] < box["right"] and tick["right"] > box["left"]],
                                     "a tick label under the flag")
                    self.assertEqual(b.bar()["time"], flag["text"])
        b.go_live()
        self.frame()
        self.assertIsNone(b.flag(), "live again: none")

    def test_the_overview_box_is_the_window(self):
        """In the Timeline view the bar's box is the brush: the Timeline's
        window. Live, it ends at the strip's right edge, and it follows the
        window however it moves: −/+, R, Ctrl+wheel, a lane drag, and the
        wheel over the strip, which pans (Ctrl+wheel there zooms). A press
        on the strip pauses there without taking the focus, and a drag
        scrubs with the window held still; after the release the window
        shows the cursor. A click on the box puts the cursor there."""
        page, mouse, overview = self.page, self.page.mouse, self.overview
        y = self.browser.strip_box("bar")["y_mid"]
        lanes = page.locator("#tl-lanes").bounding_box()

        def ctrl_wheel(x, y, dy):
            mouse.move(x, y)
            page.keyboard.down("Control")
            mouse.wheel(0, dy)
            page.keyboard.up("Control")

        try:
            v = overview("live")            # its box at the strip's right edge
            self.browser.screenshot("overview", "live")
            self.assertTrue(v["tl"]["pos"]["live"] and v["tl"]["follow"])
            for button in [SHORTER] * 4 + [LONGER, "r", SHORTER]:
                if button == "r":
                    page.keyboard.press(button)
                else:
                    page.click(button)
                overview(button)
            self.set_span(2_000_000)
            ctrl_wheel(lanes["x"] + 700, lanes["y"] + 40, 200)
            overview("Ctrl+wheel on the lanes")
            self.browser.drag((lanes["x"] + 700, lanes["y"] + 40), (lanes["x"] + 640, lanes["y"] + 40))
            v = overview("a lane drag")
            # The wheel over the strip pans the window as the Timeline's
            # sideways wheel does (the first turn stops it following live);
            # Ctrl+wheel there zooms.
            mouse.move(v["bar"]["box"]["left"] - 20, y)
            mouse.wheel(0, -100)
            before = overview("the wheel over the strip, off the head")
            mouse.wheel(0, -100)
            v = overview("the wheel over the strip")
            tl, was, width = v["tl"], before["tl"], before["bar"]["ov"]["width"]
            self.assertEqual(tl["span"], was["span"])
            self.assertAlmostEqual(tl["t1"] - was["t1"], -100 * was["span"] / width,
                                   delta=was["span"] / width)
            # On the lanes a sideways wheel, or Shift+wheel, pans as far as it turns.
            for dx, dy, modifier in ((0, -100, "Shift"), (100, 0, None)):
                was = overview("before a sideways wheel")["tl"]
                self.browser.wheel((lanes["x"] + 700, lanes["y"] + 40), dx, dy, modifier)
                now = overview(f"a sideways wheel on the lanes ({modifier})")["tl"]
                self.assertAlmostEqual(now["t1"] - was["t1"], (dx + dy) * was["span"] / was["width"],
                                       delta=was["span"] / was["width"], msg=modifier)
            ctrl_wheel(v["bar"]["box"]["left"] + 5, y, 200)
            v = overview("Ctrl+wheel over the strip")
            self.assertGreater(v["tl"]["span"], tl["span"])
            # A press on the strip left of the box pauses there, and a drag
            # scrubs: the window holds still, the cursor's line under the
            # pointer (the strip runs on with the head: to a pixel).
            ov = v["bar"]["ov"]
            at = round((max(ov["left"], overview_x(v, ov["tMin"])) + v["bar"]["box"]["left"]) / 2)
            self.assertGreater(v["bar"]["box"]["left"] - at, 4, "room left of the box")
            mouse.move(at, y)
            mouse.down()
            still = set()
            try:
                for x in (at + 3, at - 6):
                    was = self.browser.overview()
                    mouse.move(x, y)
                    self.frame()
                    held = self.browser.overview()
                    t = held["tl"]["pos"]["t"]
                    self.assertFalse(held["tl"]["pos"]["live"])
                    self.assertGreaterEqual(t, overview_t(was, x - 1))
                    self.assertLessEqual(t, overview_t(held, x + 1))
                    self.assertAlmostEqual(mid(held["bar"]["cursor"]), overview_x(held, t), delta=1)
                    self.assertLess(held["tl"]["pos"]["t"], held["tl"]["t0"], "left of the window")
                    still.add((held["tl"]["t0"], held["tl"]["t1"]))
            finally:
                mouse.up()
            self.assertEqual(len(still), 1, "the window holds still")
            self.assertFalse(page.evaluate("!!document.activeElement.closest('#bar')"),
                             "a press doesn't focus the bar: R and F keep working")
            v = overview("after a scrub")
            self.assertLessEqual(v["tl"]["t0"], v["tl"]["pos"]["t"])
            self.assertLessEqual(v["tl"]["pos"]["t"], v["tl"]["t1"])
            self.browser.screenshot("overview", "past")
            # A click on the box without a drag puts the cursor there (the
            # strip runs on with the head: between the reads around it).
            x = round(v["bar"]["box"]["left"] + v["bar"]["box"]["width"] / 4)
            mouse.click(x, y)
            after = overview("a click on the box")
            self.assertGreaterEqual(after["tl"]["pos"]["t"], overview_t(v, x - 1))
            self.assertLessEqual(after["tl"]["pos"]["t"], overview_t(after, x + 1))
        finally:
            self.set_span(30_000_000)


class TimelineAcrossASwapTest(DashboardCase):
    """After a tree swap (mock ``--switch-every``): the earlier tree's stretch
    is a band naming it, and the playhead dragged into it switches the rows
    (and the canvas) to that tree; back to live shows the new tree again.
    Then playing reaches the head (here, so the frozen robot's outage can't
    disturb TimelineTest)."""

    POLL = 0.05
    ROBOT = {"switch_every": 40}
    GATEWAY = {"debug": True, "poll_interval": POLL}
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = 5

    def test_rows_follow_the_tree_at_the_playhead(self):
        b, page = self.browser, self.page
        b.view("timeline")
        page.wait_for_function("kleinDebug().segments && kleinDebug().segments.length >= 2"
                               " && kleinDebug().head - kleinDebug().segments.at(-1).tBegin"
                               " > 1000000", timeout=20000)
        self.frame()
        bands = page.evaluate("() => [...document.querySelectorAll('#tl-bands .tl-band')]"
                              ".map(b => b.textContent)")
        self.assertTrue(any(text.startswith("tree: ") for text in bands), bands)
        shot(b, "after_tree_swap")
        # The overview marks where each tree run starts.
        model = Model(self.gw.require_debug_state(), page.evaluate(LAYOUTS))
        self.assertTrue(self.assert_overview(model, model.state["gaps"], "a swap")[0]["bar"]["runs"])
        b.screenshot("overview", "tree_swap")
        # Drag into the previous tree's stretch: its rows (and cards) show.
        dbg = page.evaluate("() => kleinDebug()")
        prev, after = dbg["segments"][-2], dbg["segments"][-1]
        # The top row is named after the root node, not the tree's ID.
        roots, ids = page.evaluate(
            "(ids) => ['name', 'root_tree_id'].map(f => ids.map(id => recordingStore.recording.segment(id)"
            ".layout[f]))", [prev["id"], after["id"]])
        self.assertNotEqual(roots[0], roots[1])
        self.assertNotEqual(roots[0], ids[0])
        tl = page.evaluate("() => KleinTimeline.debug()")
        target = max(prev["tStart"], tl["t0"]) + 200_000
        ruler = page.locator("#tl-ruler").bounding_box()
        x = tl["left"] + (target - tl["t0"]) * tl["width"] / tl["span"]
        page.mouse.click(x, ruler["y"] + 10)
        page.wait_for_function(f"KleinTimeline.debug().pos.seg === {prev['id']}")
        b.wait_for_nodes(1)
        self.frame()
        self.assertEqual(page.text_content("#tl-rows .tl-name"), roots[0])
        cards = page.evaluate("() => document.querySelectorAll('#canvas g.node').length")
        self.assertGreater(cards, 0)
        shot(b, "paused_in_the_previous_tree")
        page.click(BACK_TO_LIVE)
        page.wait_for_function("!document.body.classList.contains('viewing-past')")
        # Live again: the rows are the head segment's tree (which may have
        # swapped again meanwhile).
        page.wait_for_function("document.querySelector('#tl-rows .tl-name').textContent"
                               " === recordingStore.recording.segments.at(-1)"
                               ".layout.name")
        self.play_to_the_head()

    def play_to_the_head(self):
        """Playing from 0.6 s back reaches the head and goes live. At 1x it
        keeps its distance from a head that moves at 1x too, so the robot is
        frozen (SIGSTOP) first: the head stops, as when the robot goes away."""
        page, robot = self.page, self.robot
        robot.proc.send_signal(signal.SIGSTOP)
        try:
            self.wait_for_the_last_drain()
            tl = page.evaluate("() => KleinTimeline.debug()")
            head = page.evaluate("() => kleinDebug().head")
            ruler = page.locator("#tl-ruler").bounding_box()
            x = tl["left"] + (head - 600_000 - tl["t0"]) * tl["width"] / tl["span"]
            page.mouse.click(x, ruler["y"] + 10)
            self.frame()
            self.assertTrue(page.evaluate("() => document.body.classList.contains('viewing-past')"))
            started = time.monotonic()
            # ▶ pressed and the page read in one task, on the frame painted
            # after it: a read a few round trips later can be at the head.
            label, state, past = page.evaluate("""async () => {
              const play = document.getElementById('tr-play');
              play.click();
              await (""" + NEXT_FRAME + """)();
              return [play.getAttribute('aria-label'), (""" + _READ + """)().state[0],
                      document.body.classList.contains('viewing-past')]; }""")
            self.assertEqual([label, state], ["Pause", "past"])
            self.assertTrue(past, "playing is still the past")
            page.wait_for_function("!document.body.classList.contains('viewing-past')",
                                   timeout=3000)
            took = time.monotonic() - started
            self.frame()
            self.assertTrue(page.evaluate("() => KleinTimeline.debug().pos.live"))
            # Settled: a swap played through just before the head leaves the
            # old tree's cards fading out beside the new tree's for 250 ms.
            self.browser.wait_for_nodes(1)
            view = page.evaluate(_READ)
            self.assertIn(view["state"], AT_HEAD)
            shown = Model(self.gw.require_debug_state()).head_time()
            self.assertEqual((view["time"], view["timeTip"]), ("", ""), "at the head no time is shown")
            self.assertEqual(page.evaluate("KleinCursor.shownTime(KleinTimeline.debug().pos, shownRecording())"),
                             shown, "the head's time (or its sample's)")
            self.assertGreater(took, 0.4, "played at 1x, not jumped")
            # Live, pause pauses at the moment shown: the head's state, the same
            # moment; play from there is at the head, so live again at once.
            self.assertFalse(page.is_disabled("#tr-play"))
            self.assertEqual([page.get_attribute("#tr-play", "aria-label"),
                              page.get_attribute("#tr-play", "title")],
                             ["Pause", "Pause Space"])
            page.click("#tr-play")
            self.frame()
            paused = page.evaluate(_READ)
            pos = paused["tl"]["pos"]
            last = paused["tl"]["pos"]["seg"]
            head_seq = page.evaluate("() => kleinDebug().segments.at(-1).headSeq")
            self.assertEqual((pos["seq"], pos["t"], pos["live"]), (head_seq, shown, False))
            self.assertEqual(paused["state"], ["past", True])
            origin = self.gw.require_debug_state()["t_origin"]
            self.assertEqual((paused["time"], paused["timeTip"]), (fmt_elapsed(shown - origin), fmt_abs(shown)))
            cards = dict(paused["cards"])
            self.assertEqual(cards, dict(view["cards"]))
            self.assertEqual(cards, Model(self.gw.require_debug_state()).labels(last, head_seq, cards))
            self.assertEqual(page.get_attribute("#tr-play", "aria-label"), "Play")
            # The Log scrolled off its newest row: back to live by ▶ (not
            # Go live), it follows the newest row again.
            at_end = ("() => { const b = document.getElementById('log-body');"
                      " return b.scrollTop + b.clientHeight >= b.scrollHeight - 1; }")
            page.evaluate("document.getElementById('log-body').scrollTop = 0")
            self.frame()
            self.assertFalse(page.evaluate(at_end), "scrolled off the newest row")
            page.click("#tr-play")
            page.wait_for_function("!document.body.classList.contains('viewing-past')")
            self.assertIn(page.evaluate(_READ)["state"], AT_HEAD)
            self.frame()
            self.assertTrue(page.evaluate(at_end), "live again, the Log follows the newest row")
        finally:
            robot.proc.send_signal(signal.SIGCONT)

    def wait_for_the_last_drain(self):
        """Once the robot is frozen: until the gateway's head stays put and
        the browser holds it (a reply in flight still lands)."""
        head = None
        while True:
            now = self.gw.require_debug_state()["head"]
            self.page.wait_for_function("(h) => kleinDebug().head === h", arg=now, timeout=5000)
            if now == head:
                return
            head = now
            time.sleep(self.POLL)


class TimelineReplayTest(DashboardCase):
    """t11's real timing: µs bursts, retries inside one poll, and nodes that
    finish in the tick they start (IsDoorClosed: single marks; the plain mock
    has none). One gateway, one browser, paused near the head."""

    ROBOT_CLASS = ReplayTarget
    ROBOT = {"btlog_path": FIXTURE}
    GATEWAY = {"debug": True, "poll_interval": 0.05}
    VIEWPORT = (WIDTH, HEIGHT)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        page = cls.page
        cls.browser.view("timeline")
        # PickLock's caps (its last is ~3.2 s into a mission) and a single
        # mark recorded: arming can land after the first mission's opening
        # marks, and the next mission starts ~5.7 s in.
        # And four FAILURE marks on the door's section header, which its
        # test needs (a late arm can miss the first mission's first ones).
        page.wait_for_function("kleinDebug().head - kleinDebug().segments[0].tBegin > 3600000"
                               " && document.querySelector('#tl-rows [data-shape=mark]')"
                               " && document.querySelectorAll("
                               "'#tl-rows [data-header][data-uid=\"7\"] [data-shape=fail]').length >= 4",
                               timeout=15000, polling=100)
        # That mark settled: the head well past it.
        page.wait_for_function("(h) => kleinDebug().head >= h",
                               arg=page.evaluate("kleinDebug().head") + 2 * MARK_SETTLED_US,
                               timeout=10000, polling=50)
        # Pause near the head, then zoom to fit: the window holds still from
        # here on (one longer than the recording would move on with the head).
        tl = page.evaluate("() => KleinTimeline.debug()")
        ruler = page.locator("#tl-ruler").bounding_box()
        page.mouse.click(tl["left"] + tl["width"] - 3, ruler["y"] + 10)
        cls.frame()
        page.evaluate("() => KleinWindow.fit()")
        cls.frame()
        cls.tl = page.evaluate("() => KleinTimeline.debug()")
        cls.rows = cls.browser.timeline_shapes()
        cls.dump = cls.gw.require_debug_state()
        cls.model = Model(cls.dump)

    def settled_head(self):
        """The newest moment the shapes were drawn from: the browser's head
        when the window was fitted (its t1), not the gateway's, which the
        dump read later may have moved on from on a loaded machine."""
        return min(self.dump["head"], self.tl["t1"])

    def x(self, t):
        tl = self.tl
        return tl["left"] + (t - tl["t0"]) * tl["width"] / tl["span"]

    def intervals(self, uid):
        seg = self.dump["segments"][0]
        self.assertEqual(len(self.dump["segments"]), 1)
        return self.model.intervals(seg["id"], uid, max(self.tl["t0"], seg["t_begin"]),
                                    self.tl["t1"])

    def test_every_rows_bars_caps_and_single_marks_match_intervals(self):
        settled = self.x(self.settled_head() - MARK_SETTLED_US)
        edge = self.x(max(self.tl["t0"], self.dump["segments"][0]["t_begin"]))
        left = edge + 1                 # a bar starting there may be cut by the window
        counts = {"bar": 0, "cap": 0, "mark": 0}
        for row in self.rows:
            if row["uid"] is None:
                continue
            bars, caps, marks, _ = expected_shapes(self.intervals(row["uid"]))
            for t0, _t1 in bars:
                if left < self.x(t0) < settled:
                    counts["bar"] += 1
                    self.assertTrue(any(abs(l - self.x(t0)) <= 1 for l, _r, _c in row["bars"]),
                                    f"{row['name']}: bar at {t0}")
            for t, status in caps:
                if edge < self.x(t) < settled:
                    counts["cap"] += 1
                    self.assertTrue(any(abs(r - self.x(t)) <= 1 and s == status
                                        for _l, r, s in row["caps"]), f"{row['name']}: cap at {t}")
            want = [(self.x(t), s) for t, s in marks if self.x(t) < settled]
            got = [((l + r) / 2, s) for l, r, s in row["marks"] if (l + r) / 2 < settled]
            counts["mark"] += len(want)
            for x, status in want:
                self.assertTrue(any(abs(gx - x) <= 1 and s == status for gx, s in got),
                                f"{row['name']}: single mark at x={x:.1f}, got {got}")
            for gx, _c in got:              # and no mark intervals() doesn't have
                self.assertTrue(any(abs(gx - x) <= 1 for x, _s in want), f"{row['name']}: extra mark")
        self.assertGreaterEqual(counts["mark"], 1, counts)     # IsDoorClosed's, at least
        self.assertGreaterEqual(counts["cap"], 5, counts)

    def test_section_header_failure_marks_and_tint(self):
        door = next(r for r in self.rows if r["header"] and r["uid"] == 7)
        inside = [r["uid"] for r in self.rows[self.rows.index(door) + 1:]
                  if r["uid"] is not None][:6]               # tryOpen .. SmashDoor
        settled = self.x(self.settled_head() - MARK_SETTLED_US)
        want = sorted({round(self.x(t)) for uid in inside
                       for t in expected_shapes(self.intervals(uid))[3] if self.x(t) < settled})
        # A sub mark is drawn from 1 px left of its time, 3 px wide: its
        # time is at left + 1 (its centre, half a px later, can fall on the
        # other side of `settled` than the time).
        got = sorted({round(l + 1) for l, _r, _s in door["fails"] if l + 1 < settled})
        self.assertGreaterEqual(len(want), 4)
        self.assertEqual(len(got), len(want), (got, want))
        for g, w in zip(got, want):
            self.assertLessEqual(abs(g - w), 1)
        inner = next(r for r in self.rows[self.rows.index(door) + 1:] if not r["header"])
        main = next(r for r in self.rows if not r["header"] and r["uid"] is not None)
        self.assertTrue(door["tint"], "the header is tinted")
        self.assertEqual(door["tint"], inner["tint"], "like its subtree region")
        self.assertNotEqual(door["tint"], main["tint"], "and unlike the main tree")

    def test_a_folded_row_marks_each_change_below_it(self):
        """Inverter folded: its row marks every change of IsDoorClosed (uid 6)."""
        chevron = '#tl-rows .tl-row[data-uid="5"] button.tl-chevron'
        self.page.click(chevron)
        try:
            self.page.wait_for_selector('#tl-rows .tl-row[data-uid="6"]', state="detached")
            got = sorted(round(l + 1) for l, _r, _s in next(        # its time, as above
                row for row in self.browser.timeline_shapes() if row["uid"] == 5)["kids"])
        finally:
            self.page.click(chevron)
        settled = self.x(self.settled_head() - MARK_SETTLED_US)
        want = sorted({round(self.x(a)) for a, _b, _v in self.intervals(6)[1:]})
        got = [g for g in got if g < settled]
        want = [w for w in want if w < settled]
        self.assertGreaterEqual(len(want), 1)
        self.assertEqual(len(got), len(want), (got, want))
        for g, w in zip(got, want):
            self.assertLessEqual(abs(g - w), 1)

    def test_nested_header_sticks_only_inside_its_section(self):
        b = self.browser
        restore = b.short_timeline(b.timeline_row_box(1)["head"] + 2.5 * ROW)   # the axis and 2.5 rows
        try:
            # Inside DoorClosed (PickLock's row at the panel's bottom): its header is the stuck one.
            box = b.timeline_row_box(PICKLOCK)
            b.scroll_timeline(box["top"] - box["below"] - 2 * ROW)
            self.assertAlmostEqual(b.timeline_row_box(7)["top"], box["below"], delta=1)
            self.assertEqual(b.timeline_on_top(1), 7)
            # The rows scroll whole rows: no part of one shows under the header.
            b.scroll_timeline(ROW // 2 - 2)
            self.assertEqual(b.timeline_row_box(PICKLOCK)["scrolled"] % ROW, 0, "scrolled by whole rows")
            # Scrolled past DoorClosed (back in the main tree): the main header again.
            b.scroll_timeline(None)
            door, passing, main = (b.timeline_row_box(u) for u in (7, 13, 1))
            self.assertGreater(main["scrolled"], 0, main)
            self.assertLess(passing["top"] - main["below"], 2 * ROW, f"scrolled past DoorClosed: {passing}")
            self.assertAlmostEqual(main["top"], main["below"], delta=1, msg=f"main header stuck: {main}")
            self.assertEqual(main["scrolled"] % ROW, 0, "at the end too")
            self.assertLessEqual(passing["bottom"], passing["end"], "the last row in full")
            self.assertLessEqual(door["top"] + ROW, passing["top"] + 1, f"DoorClosed's header let go: {door}")
        finally:
            restore()


if __name__ == "__main__":
    unittest.main()

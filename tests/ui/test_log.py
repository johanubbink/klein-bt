"""The Log (in the Timeline view) and the shared cursor.

Checked in a real browser (Playwright) against the gateway's own model
(``GET /debug/state``, ``--debug``), re-derived by ``tests.harness.model``.
``LogTest`` runs one mock mission through tree swaps (``--switch-every``), a
same-tree resume after an outage and eviction of the oldest records
(``--record-buffer``), then freezes the robot (SIGSTOP) so browser and
gateway hold exactly the same records:

* every Log row's text across those segments (its time from now, node,
  change in sentence case, and "new tree" / "resumed" on a segment's
  first row after another);
* the overview's strip and scrollbar mark the Model's gaps and tree-run
  starts; a click on either shows the Model's state there, in the Tree view
  too, and
  with no window the strip follows the cursor;
* random row clicks: the row's node selected, cards = ``state_at_seq``,
  blackboard panel = ``BlackboardTrack.at(t)``, the row's "to" on its
  card, nothing fading
  and the static change mark on exactly the keys the Model calls fresh; the
  time shown, elapsed since the session's start (its tooltip the moment),
  and Go live in the mode's place, and the canvas's accent edge;
* the filter across both trees (every cell), and its empty state;
* playing from a row before a blackboard change fades the key in as the
  change passes, and nothing at the start; a jump to
  it from a paused moment does not fade either;
* ↑/↓ across a segment boundary, filtered ↓ to the next match, ↑ from live
  to the newest row, and the keyboard guards (rail, filter input); the
  transport's |◀ ▶| and Go live, and their keys ←/→ and End, step the
  same filtered rows from either view and the keys don't scroll the Log;
  Space plays and pauses, live too (a focused button keeps it), Home pauses at the
  model's state at the oldest kept moment, and no key acts with a modifier,
  in the filter, on a rail button (Space) or a setting (arrows).

``BackToLiveTest``: back to live by Go live and by Esc, the robot running:
cards = the gateway's head, the Log follows the newest row, the bar says
Live and the time since the start; and from live, pause and Space pause at the moment shown
(cards, blackboard and the shown time's moment unchanged, = the model there) and
stay there as the head moves on.
``AfterATreeSwapTest``: a row older than its segment's first blackboard
sample shows no values, and the swap's notice centres over the canvas.
``TreeSwapSelectionTest``: on a fixed recording of two trees sharing a uid,
the selected node's rows are filled in its own tree only, either side of the
swap.
``HundredThousandRowsTraceTest``: 100k rows scroll without freezing the page.

Skipped when Playwright is missing.
"""
import json
import math
import random
import signal
import time
import unittest

from klein import mock_robot
from klein.layout import parse_layout
from klein.recording import Recording
from klein.streaming import backfill_frames
from tests.harness.model import (STATUS, Model, card_label, fmt_abs, fmt_elapsed, fmt_range, names, transitions)
from tests.harness.probes.page import (BACK_TO_LIVE, BOARDS, GO_SHOWN, MODE, NEXT_FRAME, NO_FAILURES, SETTLED,
                                       SHORTER, SHOWN_TIME, SHOWN_TIME_TIP)
from tests.helpers import layout
from tests.ui import CARD_LABELS, DashboardCase, mid, overview_span, overview_t, overview_x

SHOTS = "log"
WIDTH, HEIGHT = 1400, 900
ROW = 22
TIMEOUT = 0.5                   # s: the gateway's REQUEST_TIMEOUT here (2 s in klein)
OUTAGE = 1.0                    # s: each robot pause, twice TIMEOUT

# Every row as drawn, by scrolling the whole list one view at a time:
# [time, node, change, note] (the note after the change words, if any).
_ALL_ROW_TEXT = """async () => {
  const body = document.getElementById('log-body');
  const next = () => new Promise(r => requestAnimationFrame(r));
  const out = {};
  for (let y = 0; ; y += body.clientHeight - 2 * 22) {
    body.scrollTop = y; await next(); await next();
    for (const r of body.querySelectorAll('.log-row:not([hidden])')) {
      const c = r.querySelectorAll(':scope > span');
      const note = c[3].querySelector('span');
      out[r.dataset.seg + ':' + r.dataset.seq] = [c[0].textContent, c[2].textContent,
        c[3].firstChild.textContent, note ? note.textContent : ''];
    }
    if (y >= body.scrollHeight - body.clientHeight) break;
  }
  return out;
}"""

# The cursor as the page shows it, read in one task: the cursor's row (live,
# the newest), the newest row listed, the time shown (SHOWN_TIME) and its
# tooltip, the Live / Go live button, the cards and the blackboard panel
# (BOARDS: each row's text by board/key).
_VIEW = """() => {
  const sel = document.querySelector('#log-rows .log-row[data-cursor]:not([hidden])');
  const { boards, marked, fading } = (""" + BOARDS + """)();
  const body = document.getElementById('log-body');
  return {
    selected: sel ? [Number(sel.dataset.seg), Number(sel.dataset.seq)] : null,
    past: document.body.classList.contains('viewing-past'),
    time: """ + SHOWN_TIME + """,
    timeTip: """ + SHOWN_TIME_TIP + """,
    state: [""" + MODE + """, """ + GO_SHOWN + """],
    edge: getComputedStyle(document.getElementById('past-edge')).display !== 'none',
    newest: KleinLog.debugRows().keys.at(-1) ?? null,
    fading, marked,
    atEnd: body.scrollTop + body.clientHeight >= body.scrollHeight - 1,
    cards: """ + CARD_LABELS + """,
    boards, segments: kleinDebug().segments,
  };
}"""

# Open a board (a closed one's rows never fade), now or once it is listed.
_OPEN_BOARD = """(board) => {
  const g = bbGroupEls[board];
  if (!g) bbGroupOpen[board] = true;
  else if (g.body.hidden) g.toggle.click();
}"""

# Paint the panel at t0 in mode `before` (null: no paint, the rows built
# afresh), then live at t1, with the key's board open: does the key fade?
_JUMP = """([seg, t0, t1, before, board, key]) => {
  const s = recordingStore.recording.segment(seg);
  if (before === null) resetBlackboards();
  else renderBlackboards(KleinRecording.bbAt(s, t0), { track: s.bb, t: t0, mode: before });
  (""" + _OPEN_BOARD + """)(board);
  renderBlackboards(KleinRecording.bbAt(s, t1), { track: s.bb, t: t1, mode: 'live' });
  return bbGroupEls[board].rows[key].row.hasAttribute('data-fresh');
}"""

class LogView:
    """Reading and driving the Log, for a ``DashboardCase``."""

    def open_log(self):
        """The Log (in the Timeline view), live, unfiltered, nothing focused."""
        self.browser.view("timeline")
        self.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        self.browser.go_live()
        self.browser.search("")
        self.frame()

    def view(self, painted=False):
        self.frame()
        self.browser.wait_for_nodes(1)          # a tree swap's exiting cards are gone
        if not painted:
            return self.page.evaluate(_VIEW)
        # Read once no render is queued and no card is moving: the cards are
        # then painted from every recording frame received, a new tree's too.
        return self.page.wait_for_function(
            f"() => !renderQueued && {SETTLED} && ({_VIEW})()",
            polling=1, timeout=10000).json_value()

    def listed(self):
        return [tuple(k) for k in self.page.evaluate("() => KleinLog.debugRows().keys")]

    def scroll_to(self, index):
        self.page.evaluate(f"() => {{ document.getElementById('log-body').scrollTop = "
                           f"{index * ROW}; }}")
        self.frame()

    def click(self, key):
        """Scroll row ``key`` (seg, seq) to the middle of the view and click it.

        The rows are a pooled list of the window's rows, so nothing may
        scroll between Playwright finding the row and clicking it. The index is looked up in the same
        task that scrolls (eviction shifts rows), and the view stays a row
        short of the bottom, where the Log would follow the newest row."""
        self.frame()
        self.page.evaluate("""([seg, seq, row]) => {
          const d = KleinLog.debugRows(), keys = d.keys.slice(d.window.first, d.window.first + d.window.count);
          const i = keys.findIndex(([a, b]) => a === seg && b === seq);
          const body = document.getElementById('log-body');
          const short = body.scrollHeight - body.clientHeight - row;
          const middle = i * row - (body.clientHeight - row) / 2;
          body.scrollTop = i === keys.length - 1 ? i * row : Math.min(middle, short); }""",
                           [*key, ROW])
        self.frame()
        self.browser.click_log_row(key[1], seg=key[0])


class LogTest(LogView, DashboardCase):
    """One run: tree swaps, an outage and eviction, then frozen for every test."""

    ROBOT = {"switch_every": 30}
    GATEWAY = {"debug": True, "poll_interval": 0.05, "extra_args": ("--record-buffer", "5s")}
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = 5

    @classmethod
    def make_gateway(cls, robot_port):
        gw = super().make_gateway(robot_port)
        # The same launcher with a 0.5 s request timeout, so a 1 s pause is an outage.
        gw.launcher[1] = (f"from klein import gateway; gateway.REQUEST_TIMEOUT = {TIMEOUT}; "
                          + gw.launcher[1])
        return gw

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.addClassCleanup(cls.resume_robot)       # before it is stopped
        cls.browser.wait_connected()
        cls.page.wait_for_function("KleinLog.debugRows().count > 10", timeout=20000)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:          # two trees seen, oldest evicted
            st = cls.gw.require_debug_state()
            if len({s["layout_id"] for s in st["segments"]}) >= 2 and st["segments"][0]["id"] > 0:
                break
            time.sleep(0.2)
        # An outage (the same tree resumes), then frozen once the kept window
        # holds everything the tests need. On a loaded machine the 5 s window
        # can drop the resumed pair before the freeze: then try another outage.
        deadline = time.monotonic() + 45
        while True:
            cls.after_a_swap()
            cls.pause_robot(OUTAGE)
            cls.resume_robot()
            wait = time.monotonic() + 15
            while time.monotonic() < wait and not cls.ready(cls.gw.require_debug_state()):
                time.sleep(0.1)
            cls.state = cls.pause_robot(OUTAGE)     # frozen from here on
            if cls.ready(cls.state) or time.monotonic() > deadline:
                break
            cls.resume_robot()
        layouts = cls.page.evaluate(
            "() => Object.fromEntries(recordingStore.recording.segments"
            ".map(s => [s.id, s.layout]))")
        cls.layouts = layouts
        cls.model = Model(cls.state, layouts)

    @classmethod
    def after_a_swap(cls):
        """Return just after the robot swapped trees and recorded a row of
        the new one. An outage started then resumes with most of that tree's
        run, rows to check, where one started a poll before a swap resumes
        with none."""
        first = cls.gw.require_debug_state()["segments"][-1]["id"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            segs = cls.gw.require_debug_state()["segments"]
            if (segs[-1]["id"] != first and len(segs) > 1
                    and segs[-1]["layout_id"] != segs[-2]["layout_id"]
                    and segs[-1]["head_seq"] > segs[-1]["start_seq"]):
                return
            time.sleep(0.02)

    @staticmethod
    def ready(state):
        """The kept window holds a tree swap, a same-tree resume with rows
        on both sides, two blackboard samples, and an evicted oldest segment."""
        segs = state["segments"]
        pairs = list(zip(segs, segs[1:]))
        return (segs[0]["id"] > 0
                and sum(b["t_start"] is not None for b in state["blackboard"]) >= 2
                and any(a["layout_id"] != b["layout_id"] for a, b in pairs)
                and any(a["layout_id"] == b["layout_id"] and a["head_seq"] > a["start_seq"]
                        and b["head_seq"] - b["start_seq"] > 3 for a, b in pairs))

    @classmethod
    def pause_robot(cls, seconds):
        """SIGSTOP the robot for longer than the request timeout (an outage),
        then wait until the browser holds the gateway's segments exactly."""
        cls.robot.proc.send_signal(signal.SIGSTOP)
        time.sleep(seconds)
        state = cls.gw.require_debug_state()
        want = [[s["id"], s["start_seq"], s["head_seq"]] for s in state["segments"]]
        cls.page.wait_for_function(
            "(want) => JSON.stringify(kleinDebug().segments.map(s => [s.id, s.startSeq, s.headSeq]))"
            " === JSON.stringify(want)", arg=want, timeout=10000)
        return state

    @classmethod
    def resume_robot(cls):
        if cls.robot.proc is not None:
            cls.robot.proc.send_signal(signal.SIGCONT)

    def setUp(self):
        self.open_log()

    def assert_at(self, row, log=True):
        """The page shows the moment just after Log row ``row`` (a Model.rows
        item); its row the cursor's, unless ``log`` is false (the Timeline shown)."""
        key, cells, t, uid = row
        to = cells[2].split(" \u2192 ")[1].upper()
        v = self.view()
        seg, seq = key
        if log:
            self.assertEqual(v["selected"], list(key))
        self.assertTrue(v["past"], "paused")
        self.assertEqual(v["fading"], 0, "nothing fades in the past")
        # The time shown: elapsed since the session's start; its tooltip
        # the moment itself.
        self.assertEqual(v["time"], fmt_elapsed(t - self.state["t_origin"]))
        self.assertEqual(v["timeTip"], fmt_abs(t))
        self.assertEqual(v["state"], ["past", True], "Go live in the mode's place")
        self.assertTrue(v["edge"], "the past's accent edge")
        st = self.model.state_at_seq(seg, seq + 1)
        cards = dict(v["cards"])
        self.assertEqual(cards, {u: card_label(st[u]) for u in cards}, key)
        # Off by one: the card of the row's node shows the row's "to".
        if uid in cards:
            self.assertIn(cards[uid], [to.capitalize()] +
                          ([f"was {s.capitalize()}" for s in STATUS] if to == "IDLE" else []))
        boards = self.model.bb_at(seg, t)
        if boards is None:
            return v
        self.assertEqual(v["boards"], self.browser.value_summaries(boards), key)
        fresh = self.model.bb_fresh(seg, t)
        self.assertEqual({tuple(m) for m in v["marked"]}, fresh, key)
        return v

    # ------------------------------------------------------------------ #
    def test_rows_across_segments_and_eviction(self):
        segs = self.state["segments"]
        self.assertGreater(segs[0]["id"], 0, "a segment was evicted")
        layouts = [s["layout_id"] for s in segs]
        self.assertTrue(any(a != b for a, b in zip(layouts, layouts[1:])), "a tree swap")
        self.assertTrue(any(a == b for a, b in zip(layouts, layouts[1:])),
                        f"a same-tree resume: {segs} {self.state['gaps']}")
        expected = self.model.rows()
        self.assertEqual(self.listed(), [k for k, *_ in expected])
        drawn = self.page.evaluate(_ALL_ROW_TEXT)
        self.assertEqual(len(drawn), len(expected))
        for key, cells, _t, _u in expected:
            self.assertEqual(drawn[f"{key[0]}:{key[1]}"], cells, key)
        boundaries = [c[3] for _k, c, _t, _u in expected if c[3]]
        self.assertIn("new tree", boundaries)
        self.assertIn("resumed", boundaries)
        i = next(i for i, (_k, c, *_r) in enumerate(expected) if c[3] == "resumed")
        self.scroll_to(i - 4)
        self.browser.screenshot(SHOTS, "segments_boundary")

    def test_the_overview_marks_the_kept_recording(self):
        """In the Tree view, the robot frozen (offline): the bar's strip
        spans what is kept (eviction moved its oldest moment) on to now, the
        zoomed-in strip is the window and the bar's box its range; both show
        the Model's outage gaps, tree-run tabs numbered without "#" and
        failures (the mock's root never fails: no pins, both failure buttons off),
        with the time since the robot was last seen hatched. The tooltip
        shows after 500 ms and states the stretch under the pointer and its
        transitions, then the recording's length. A click on either strip pauses there (the Model's state
        shows), and |◀ still steps the Log's rows."""
        page = self.page
        self.browser.view("tree")
        self.addCleanup(self.browser.view, "timeline")

        def y(where):
            return self.browser.strip_box(where)["y_mid"]

        # 10 s: the whole recording on to now is under 8 windows long, so
        # the bar's strip shows all of it.
        self.addCleanup(self.set_span, 30_000_000)
        self.set_span(10_000_000)
        self.frame()
        v, x = self.assert_overview(self.model, self.state["gaps"], "what is kept")
        self.assert_box(v, "offline")
        bar = v["bar"]["ov"]
        t_min, head = self.state["t_min"], self.model.head_time()
        self.assertEqual((bar["tMin"], bar["tMax"], bar["t0"]), (t_min, head, t_min))
        self.assertGreater(bar["end"], head, "offline, the strips run on to now")
        self.assertGreater(self.state["segments"][0]["id"], 0, "eviction dropped the oldest")
        self.assertTrue(v["bar"]["gaps"] and v["bar"]["runs"], v)
        self.assertEqual(self.model.failures(), [])
        self.assertEqual(self.browser.bar()["failures"], NO_FAILURES)
        [(left, right)] = v["bar"]["offline"]
        self.assertAlmostEqual(left, x(head), delta=1)
        self.assertAlmostEqual(right, bar["left"] + bar["width"], delta=1)
        self.browser.screenshot("overview", "outage")
        # The tooltip, after its delay: the stretch (a 50th of the strip)
        # under the pointer and its transitions, read with the strip it was
        # worded from (offline, the strip moves on every second); away from
        # the run tabs, which have tooltips of their own.
        at = next(px for px in (round(x(t_min + f * (head - t_min))) for f in (0.37, 0.3, 0.45, 0.22))
                  if all(px < left - 8 or px > right + 8 for left, right in v["bar"]["runs"]))
        self.browser.hover_strip("bar", at)
        tip = self.browser.strip_tip("bar", at)
        text, ov = tip["text"], tip["ov"]
        w = (ov["t1"] - ov["t0"]) / 50
        a = ov["t0"] + math.floor((ov["t0"] + (at - ov["left"]) * (ov["t1"] - ov["t0"]) / ov["width"]
                                   - ov["t0"]) / w) * w
        n = self.model.count_in(a, a + w)
        self.assertEqual(text, f"{fmt_range(a, a + w, self.state['t_origin'])} · {transitions(n)}"
                               f" · {fmt_elapsed(head - self.state['t_origin'])} recorded")
        page.mouse.move(bar["left"] - 40, y("bar"))           # and gone off the strip
        self.assertIsNone(self.browser.strip_tip("bar")["text"])

        def click(where, f, what):
            """Click the bar's or the zoomed-in strip at f of its kept part:
            paused there, the Model's state shown, its cursor line there.
            Offline the strips run on to now once a second: the click may
            meet them a second further on."""
            before = self.browser.overview()
            t0, t1 = overview_span(before, where)
            lo, hi = max(t0, t_min), min(t1, head)
            at = round(overview_x(before, lo + f * (hi - lo), where))
            ov = before[where]["ov"]
            later = 0
            if ov["end"] > ov["tMax"]:              # offline: a second on, at x
                later = 1_100_000 * ((at + 1 - ov["left"]) / ov["width"] if where == "bar" else 1)
            page.mouse.click(at, y(where))
            view = self.view()
            after = self.browser.overview()
            pos = page.evaluate("() => KleinCursor.cursorPos(clock, performance.now(), "
                                "shownRecording())")
            self.assertTrue(view["past"], what)
            self.assertGreaterEqual(pos["t"], math.floor(overview_t(before, at - 1, where)), what)
            self.assertLessEqual(pos["t"], math.ceil(overview_t(before, at + 1, where) + later), what)
            st = self.model.state_at_seq(*self.model.seq_at(pos["t"]))
            cards = dict(view["cards"])
            self.assertEqual(cards, {u: card_label(st[u]) for u in cards}, what)
            self.assertAlmostEqual(mid(after[where]["cursor"]), overview_x(after, pos["t"], where),
                                   delta=1, msg=what)
            return pos

        click("bar", 0.37, "a click on the bar's strip")
        click("zoomed", 0.52, "a click on the zoomed-in strip")
        pos = click("bar", 0.61, "a second click on the bar's strip")
        # |◀ steps to the row before the cursor's record (or before where it
        # would be), the Log hidden.
        rows = self.model.rows()
        here = next(i for i, (k, *_r) in enumerate(rows)
                    if k >= (pos["seg"], pos["seq"] - 1))
        self.page.click("#tr-prev")
        self.assert_at(rows[here - 1], log=False)
        self.browser.screenshot(SHOTS, "tree_view_past")

    def test_a_row_click_shows_its_moment(self):
        rows = self.model.rows()
        cands = [r for r in rows if self.model.bb_at(r[0][0], r[2]) is not None]
        rng = random.Random(3)
        # One per segment with a sample, the rest anywhere.
        picks = [rng.choice([r for r in cands if r[0][0] == seg])
                 for seg in sorted({r[0][0] for r in cands})]
        picks += rng.sample([r for r in cands if r not in picks], 10 - len(picks))
        # And both sides of where a mark comes or goes: consecutive rows whose
        # fresh keys differ.
        fresh = [self.model.bb_fresh(r[0][0], r[2]) for r in cands]
        edges = [i for i in range(len(cands) - 1) if fresh[i] != fresh[i + 1]
                 and (fresh[i] or fresh[i + 1])]
        self.assertTrue(edges, "no Log row just after a blackboard change")
        for i in rng.sample(edges, min(3, len(edges))):
            picks += [cands[i], cands[i + 1]]
        for row in picks:
            self.click(row[0])
            self.assert_at(row)
            self.assertEqual(self.browser.selection(), {"kind": "node", "uid": row[3]})
        marked = next(cands[k] for i in edges for k in (i, i + 1) if fresh[k])
        self.click(marked[0])
        self.assert_at(marked)
        self.browser.screenshot("blackboard", "paused_after_a_change")
        # Nothing fades stepping between two rows of one tree whose boards differ.
        tree = lambda r: self.model.segments[r[0][0]][0]["layout_id"]
        pair = next(((a, b) for a in cands for b in cands if tree(a) == tree(b)
                     and self.model.bb_at(a[0][0], a[2]) != self.model.bb_at(b[0][0], b[2])), None)
        if pair is not None:
            a, b = pair
            self.click(a[0])
            self.click(b[0])
            self.assertEqual(self.assert_at(b)["fading"], 0)
        self.browser.screenshot(SHOTS, "paused")

    def test_the_filter_across_trees(self):
        subs = sorted({sub for table in self.model.names.values() for _n, sub in table.values()})
        # The search field's matcher: case ignored in lower case, matched
        # with an upper-case letter (smart case); "dr" a subsequence.
        for needle in ["door", "dr", subs[-1], subs[0][:4].lower(), "zzz"]:
            self.browser.search(needle)
            self.frame()
            rows = self.model.rows(needle)
            exp = [k for k, *_ in rows]
            self.assertEqual(self.listed(), exp, needle)
            if exp:             # every cell, the note where the listed rows change segment
                self.assertFalse(self.page.is_visible("#log-empty"), needle)
                drawn = self.page.evaluate(_ALL_ROW_TEXT)
                self.assertEqual(drawn, {f"{k[0]}:{k[1]}": c for k, c, *_ in rows}, needle)
                if needle == "door":
                    self.browser.screenshot(SHOTS, "filtered")
            else:
                self.assertTrue(self.page.is_visible("#log-empty"), needle)
                self.assertEqual(self.page.text_content("#log-empty"), "No matches")

    def test_a_change_fades_only_as_it_passes(self):
        """Played from a row before a (not streaming) change, the key fades
        in when the change time passes, and nothing fades at the start. A
        jump to the change from a paused moment does not fade it; moving onto
        it while live does."""
        rows, bb = self.model.rows(), self.state["blackboard"]
        # A change of a key already shown 0.6 s before, with a row before
        # that.
        found = []
        for e in bb:
            seg = e["seg"]
            for t, board, key, text in e["changes"]:
                t0 = max(t - 600_000, e["t_start"])
                start = [r for r in rows if r[0][0] == seg and t - 1.5e6 < r[2] < t0]
                if (text is not None and start and (board, key) in self.model.bb_fresh(seg, t)
                        and key in (self.model.bb_at(seg, t0) or {}).get(board, {})):
                    found.append((start[0], board, key, t, t0))
        if not found:
            self.skipTest("no row shortly before a change that is not streaming")
        row, board, key, t, t0 = found[0]
        self.click(row[0])
        self.frame()                # its tree drawn (its boards' open state reset)
        self.page.evaluate(_OPEN_BOARD, board)
        # ▶ pressed and the page read in one task, on the frame painted after
        # it: at 1x, a read a few round trips later can be past the change.
        started = self.page.evaluate("""async () => {
          document.getElementById('tr-play').click();             // from the Timeline view
          await (""" + NEXT_FRAME + """)();
          return { mode: clock.mode, state: """ + MODE + """,
                   play: document.getElementById('tr-play').getAttribute('aria-label'),
                   fading: document.querySelectorAll('#bb-panel [data-fresh]').length,
                   t: KleinCursor.cursorPos(clock, performance.now(), shownRecording()).t };
        }""")
        self.assertEqual([started["mode"], started["state"], started["play"]],
                         ["playing", "past", "Pause"], "playing is the past too")
        self.assertLess(started["t"], t, "read before the change")
        self.assertEqual(started["fading"], 0, "starting to play is not a change")
        self.page.wait_for_function(
            "([b, k]) => bbGroupEls[b] && bbGroupEls[b].rows[k]"
            " && bbGroupEls[b].rows[k].row.hasAttribute('data-fresh')",
            arg=[board, key], timeout=5000)
        # The panel painted at t0, then live at the change, in one task
        # (nothing repaints in between).
        for before, fades in (("paused", False), ("live", True), (None, False)):
            with self.subTest(before=before):
                fading = self.page.evaluate(_JUMP, [row[0][0], t0, t, before, board, key])
                self.assertEqual(fading, fades)

    def test_keys_across_a_boundary_and_guards(self):
        rows = self.model.rows()
        b = next(i for i in range(1, len(rows)) if rows[i][0][0] != rows[i - 1][0][0])
        self.click(rows[b - 1][0])
        self.page.keyboard.press("ArrowDown")
        self.assert_at(rows[b])
        self.page.keyboard.press("ArrowUp")
        self.assert_at(rows[b - 1])
        # The keys work with a rail button focused; the filter keeps them
        # (Esc leaves it first).
        self.browser.focus_control("rail button")
        self.page.keyboard.press("ArrowDown")
        self.assert_at(rows[b])
        self.page.keyboard.press("ArrowUp")
        self.assert_at(rows[b - 1])
        self.browser.focus_control("filter")
        self.page.keyboard.press("ArrowUp")
        self.page.keyboard.press("Escape")
        self.assertEqual(self.view()["selected"], list(rows[b - 1][0]))
        self.page.evaluate("() => document.activeElement.blur()")
        self.browser.clear_selection()              # a row's click selects: Esc would clear that first
        self.page.keyboard.press("Escape")
        self.assertFalse(self.view()["past"])
        # From live, ↑ takes the newest row.
        self.page.keyboard.press("ArrowUp")
        self.assert_at(rows[-1])
        self.page.keyboard.press("Escape")
        # Filtered, ↓ goes to the next matching record, not the next seq.
        for needle in sorted({c[1] for _k, c, *_ in rows}):      # a node with a gap
            picks = self.model.rows(needle)
            i = next((i for i in range(len(picks) - 1)
                      if picks[i + 1][0] != (picks[i][0][0], picks[i][0][1] + 1)), None)
            if i is not None:
                break
        self.browser.search(needle)
        self.frame()
        self.assertEqual(self.listed(), [k for k, *_ in picks], needle)
        self.click(picks[i][0])
        self.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        self.page.keyboard.press("ArrowDown")
        self.assert_at(picks[i + 1])
        # The transport's |◀ ▶| and Go live, and their keys ←/→ and
        # End, step the same filtered rows from either view; from live, ◀
        # takes the newest one and ▶ is off. A key that acts doesn't scroll
        # the Log (a listener added after the page's sees it prevented).
        self.page.evaluate("""() => { window.__keys = [];
            window.addEventListener('keydown', e => __keys.push([e.key, e.defaultPrevented])); }""")
        for tab in ("tree", "timeline"):
            for how in ("button", "key"):
                with self.subTest(view=tab, how=how):
                    press = (self.page.click if how == "button"
                             else lambda b: self.page.keyboard.press(
                                 {"#tr-prev": "ArrowLeft", "#tr-next": "ArrowRight",
                                  "#tr-live": "End"}[b]))
                    self.browser.view("timeline")
                    self.click(picks[i + 1][0])
                    self.browser.view(tab)
                    self.assertTrue(self.browser.bar()["span"], "the window's length, in either view")
                    press("#tr-prev")
                    self.assert_at(picks[i], log=tab == "timeline")
                    press("#tr-next")
                    self.assert_at(picks[i + 1], log=tab == "timeline")
                    press("#tr-live")
                    v = self.view()
                    self.assertFalse(v["past"] or v["edge"])
                    # The robot is frozen for this class: live is Offline.
                    self.assertEqual(v["state"], ["offline", False])
                    self.assertTrue(self.page.is_disabled("#tr-next"))
                    press("#tr-prev")
                    self.assert_at(picks[-1], log=tab == "timeline")
        self.assertEqual(self.page.evaluate("__keys"),
                         [[k, True] for k in ["ArrowLeft", "ArrowRight", "End", "ArrowLeft"] * 2])
        # Paused on a record the filter then hides (between two matches):
        # ▶| takes the next match, |◀ the one before, nothing skipped.
        keys = [k for k, *_ in rows]
        j, mid = next((j, k) for j in range(len(picks) - 1) for k in keys
                      if picks[j][0] < k < picks[j + 1][0])
        for button, want in (("#tr-next", picks[j + 1]), ("#tr-prev", picks[j])):
            self.browser.search("")
            self.frame()
            self.click(mid)
            self.browser.search(needle)
            self.frame()
            self.page.click(button)
            self.assert_at(want)
        self.assertNotEqual(self.page.evaluate("() => document.activeElement.id"), "tr-prev",
                            "a mouse click lets go of the focus, so the keys work right away")

        # Space plays and pauses as ▶ does, twice in a row too. A focused
        # button keeps it: ▶ toggles once, not twice; |◀ steps, not plays.
        # Live it pauses at the head.
        self.browser.search("")
        self.frame()
        mode = lambda: self.page.evaluate("clock.mode")
        for on in ("body", "#tr-play", "#tr-prev"):
            with self.subTest(space_on=on):
                self.click(rows[b - 1][0])
                self.page.evaluate("() => document.activeElement.blur()")
                if on != "body":
                    self.page.focus(on)
                self.page.keyboard.press(" ")
                if on == "#tr-prev":
                    self.assert_at(rows[b - 2])
                    self.assertEqual(mode(), "paused")
                    continue
                self.assertEqual(mode(), "playing")
                self.page.keyboard.press(" ")
                self.assertEqual(mode(), "paused")
        self.page.evaluate("() => document.activeElement.blur()")
        self.browser.clear_selection()              # so Esc goes live
        head = lambda: self.page.evaluate("() => { const s = kleinDebug().segments.at(-1);"
                                          " return [s.id, s.headSeq]; }")
        at = lambda: self.page.evaluate("() => { const p = KleinCursor.cursorPos(clock, 0,"
                                        " shownRecording()); return [p.seg, p.seq, p.live]; }")
        self.browser.go_live()
        self.page.keyboard.press(" ")
        self.assertEqual(mode(), "paused")
        self.assertEqual(at(), [*head(), False])
        self.page.keyboard.press("Escape")
        # Back to back, in one task (no frame between): End then Space
        # pauses at the head; on the newest row, Esc then ← takes it again,
        # not the one before it.
        keys = """(keys) => { for (const key of keys) document.body.dispatchEvent(
            new KeyboardEvent('keydown', { key, bubbles: true })); }"""
        self.page.keyboard.press("ArrowUp")
        self.page.evaluate(keys, ["End", " "])
        self.assertEqual(mode(), "paused")
        self.assertEqual(at(), [*head(), False])
        self.page.keyboard.press("ArrowUp")
        self.page.evaluate(keys, ["Escape", "ArrowLeft"])
        self.assert_at(rows[-1])
        # Space twice from live, in one task: pauses, then plays (by the clock,
        # the position still being the live one painted).
        self.browser.go_live()
        self.assertEqual(self.page.evaluate(f"(keys) => {{ ({keys})(keys); return clock.mode; }}",
                                            [" ", " "]), "playing")
        # Home: paused at the oldest kept moment, state_at(t_min); ▶| from
        # there is the first kept row after it.
        self.page.keyboard.press("Home")
        t_min = self.state["t_min"]
        seg, seq = self.model.seq_at(t_min)
        pos = self.page.evaluate("KleinCursor.cursorPos(clock, 0, shownRecording())")
        self.assertEqual((pos["seg"], pos["seq"], pos["t"], pos["live"]), (seg, seq, t_min, False))
        v = self.view()
        self.assertEqual(v["timeTip"], fmt_abs(t_min))
        cards = dict(v["cards"])
        self.assertEqual(cards, self.model.labels(seg, seq, cards))
        self.page.keyboard.press("ArrowRight")
        self.assert_at(rows[seq - self.state["segments"][0]["start_seq"]])
        # Guards: with a modifier or in the filter no key moves the cursor
        # or plays; a focused rail button keeps Space (the Tree icon folds the
        # Blackboard panel), and a focused setting its arrows.
        self.browser.view("tree")
        at = self.page.evaluate("clock")
        folded = "document.getElementById('sidebar').classList.contains('collapsed')"
        was_folded = self.page.evaluate(folded)
        keys = ["ArrowLeft", "ArrowRight", "Home", "End", " ", "r", "Escape"]
        kept = {"filter": keys, "rail button": [" "],
                "setting": ["ArrowDown"] * 3}   # three themes: round trip
        for where in ("modifier", *kept):
            with self.subTest(guard=where):
                self.browser.view("tree")
                self.page.evaluate("() => document.activeElement && document.activeElement.blur()")
                if where == "modifier":
                    for k in keys:
                        for m in ("Shift", "Control", "Alt"):
                            if (m, k) not in (("Alt", "Home"), ("Alt", "ArrowLeft"),
                                              ("Alt", "ArrowRight"),      # browser history
                                              ("Control", "r")):          # reload
                                self.page.keyboard.press(f"{m}+{'Space' if k == ' ' else k}")
                else:
                    self.browser.focus_control(where)
                    for k in kept[where]:
                        self.page.keyboard.press(k)
                self.frame()
                self.assertEqual(self.page.evaluate("clock"), at)
        self.assertEqual(self.page.evaluate(folded), not was_folded,
                         "Space on a rail button is the button's")
        self.browser.toggle_panel()
        self.browser.toggle_popover("settings")
        self.browser.view("timeline")
        self.browser.search("")



class BackToLiveTest(LogView, DashboardCase):
    """Paused on a Log row while the robot runs, swaps trees and older
    segments are evicted, then back to live."""

    ROBOT = {"switch_every": 30}
    GATEWAY = {"debug": True, "poll_interval": 0.05, "extra_args": ("--record-buffer", "5s")}
    VIEWPORT = (WIDTH, HEIGHT)

    def setUp(self):
        self.open_log()

    def test_back_to_live_by_button_and_esc(self):
        # The first segment evicted, and the newest one with rows to click.
        self.page.wait_for_function(
            "() => { const s = kleinDebug().segments;"
            " return s[0].id > 0 && s.at(-1).headSeq - s.at(-1).startSeq > 3; }",
            timeout=30000)
        # Esc goes live once nothing else is open (no popover, search or
        # selection), with the focus in the rail too; in the filter it first
        # clears it and leaves it, and live it is left to the browser.
        for how in ("button", "Escape", "Escape in the rail"):
            self.click(self.listed()[-4])
            self.assertTrue(self.view()["past"])
            self.browser.clear_selection()          # the row's click selected its node
            if how == "button":
                self.page.click(BACK_TO_LIVE)
            elif how == "Escape":
                self.browser.focus_control("filter")
                self.page.keyboard.press("Escape")
                self.assertTrue(self.view()["past"], "Esc in the filter leaves it first")
                self.page.evaluate("() => document.activeElement.blur()")
                self.assertTrue(self.browser.key_acted("Escape"), "Esc acted: prevented")
            else:
                self.browser.focus_control("rail button")
                self.page.keyboard.press("Escape")
            # Cards = the gateway's state at the browser's head, read painted:
            # a records frame (a new tree's segment, say) lands between paint
            # and read otherwise. Every card: a swapped-in tree opens folded.
            self.browser.unfold_all()
            v = self.view(painted=True)
            gw = self.gw.require_debug_state()
            last = v["segments"][-1]
            g = next(s for s in gw["segments"] if s["id"] == last["id"])
            lag = g["head_seq"] - last["headSeq"]
            st = Model(gw).state_at_seq(last["id"], last["headSeq"])
            cards = dict(v["cards"])
            self.assertEqual(cards, {u: card_label(st[u]) for u in cards},
                             f"{how}: cards vs gateway at browser head (lag {lag})")
            self.assertLessEqual(lag, 20, how)
            self.assertTrue(v["atEnd"], f"{how}: the Log follows the newest row while live")
            self.assertFalse(v["past"], how)
            self.assertFalse(v["edge"], how)
            self.assertEqual(v["state"], ["live", False], how)
            live = self.browser.bar()["live"]
            self.assertEqual((live["state"], live["word"]), ("live", "Live"), how)
            self.assertEqual((v["time"], self.browser.flag()), ("", None), f"{how}: live shows no time")
            self.assertEqual(v["selected"], v["newest"], f"{how}: live, the newest row is the cursor's")
            self.assertFalse(self.browser.key_acted("Escape"), f"{how}: live, Esc has nothing to do")
        # From live, ❚❚ and Space pause at the moment shown, read and pressed
        # in one task: the cards, the blackboard (its newest sample too) and
        # the time shown stay, and are the model's there; a second later, with
        # the head moved on, they still are (the time's moment, its
        # tooltip). On the Timeline zoomed to 1 s, following the head, the playhead stays on the track (the window
        # ends at the newest moment shown, not the head's own time), and ▶ is
        # as wide as ❚❚ (nothing beside it moves).
        while self.page.evaluate("KleinTimeline.debug().span") > 1e6:
            self.page.click(SHORTER)
        self.assertEqual(self.page.evaluate("KleinTimeline.debug().span"), 1e6)
        press = {"button": "document.getElementById('tr-play').click()",
                 "Space": "document.body.dispatchEvent("
                          "new KeyboardEvent('keydown', { key: ' ', bubbles: true }))"}
        for how, action in press.items():
            with self.subTest(pause=how):
                self.page.wait_for_function(
                    "Object.keys(bbGroupEls).length > 0 && !document.body.classList"
                    ".contains('viewing-past') && shownRecording().segments.at(-1).bb.tStart !== null")
                self.view()                     # painted live (Esc's repaint too)
                # Pressed on a frame whose clock shows a blackboard sample newer
                # than the head, so pausing at the head's own time would jump.
                # Compared in µs (the tooltip's tenths often agree) with no
                # render queued, so the bar painted what the mirror holds.
                live = self.page.evaluate(f"""async () => {{
                  for (let i = 0; i < 900; i++) {{
                    await new Promise((r) => requestAnimationFrame(() => setTimeout(r, 0)));
                    const at = KleinTimeline.debug().pos;
                    if (!at || !at.live || renderQueued || KleinCursor.shownTime(at, shownRecording())
                        <= at.t || !({SETTLED}))
                        continue;           // (and no swap's cards still leaving)
                    const v = ({_VIEW})(); {action};
                    return {{ ...v, at, shown: KleinCursor.shownTime(at, shownRecording()),
                             playWidth: document.getElementById('tr-play').offsetWidth }};
                  }}
                  return null; }}""")
                self.assertIsNotNone(live, "the clock never showed a sample newer than the head")
                pos = self.page.evaluate("() => ({ ...KleinCursor.cursorPos(clock, 0,"
                                         " shownRecording()), head: kleinDebug().head })")
                at = live["at"]                 # the head's position, as painted
                self.assertTrue(at["live"])
                self.assertEqual((pos["seg"], pos["seq"], pos["live"]),
                                 (at["seg"], at["seq"], False))
                self.assertTrue(0 < pos["t"] - at["t"] < 500_000, "the newest sample's time")
                self.assertEqual(pos["t"], live["shown"], "the moment shown")
                self.frame()                    # the bar paints the pause at the next render
                past = self.browser.bar()["live"]
                self.assertEqual((past["state"], past["word"], past["title"]),
                                 ("go-live", "Go live", "Paused · End"))
                for when in ("now", "a second later"):
                    v = self.view()
                    self.assertEqual(v["state"], ["past", True], when)
                    self.assertEqual([v["cards"], v["boards"]], [live["cards"], live["boards"]], when)
                    model = Model(self.gw.require_debug_state())
                    self.assertEqual(v["timeTip"], fmt_abs(pos["t"]), when)
                    self.assertEqual(self.page.evaluate(_PLAYHEAD), [True, True], when)
                    self.assertEqual(self.page.evaluate(
                        "document.getElementById('tr-play').offsetWidth"), live["playWidth"])
                    cards = dict(v["cards"])
                    self.assertEqual(cards, model.labels(pos["seg"], pos["seq"], cards), when)
                    boards = model.bb_at(pos["seg"], pos["t"])
                    if boards is None:          # a new tree's first moments: none yet
                        self.assertFalse(any(v["boards"].values()), when)
                    else:
                        self.assertEqual(v["boards"], self.browser.value_summaries(boards), when)
                    if when == "now":
                        self.page.wait_for_function(f"kleinDebug().head > {pos['head']}",
                                                    timeout=10000)
                self.assertGreater(self.page.evaluate("kleinDebug().head"), pos["head"],
                                   "the head moved on meanwhile")
                self.page.keyboard.press("Escape")


class AfterATreeSwapTest(LogView, DashboardCase):
    """Paused just after a tree swap: a row older than the new segment's first
    blackboard sample shows no values (not the panel's values from another
    moment), and the swap's notice heads the banner stack, centred over the
    canvas with the sidebar open or not."""

    ROBOT = {"switch_every": 40}
    GATEWAY = {"debug": True, "poll_interval": 0.05}
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = 5

    _STACK = """() => {
      const r = document.getElementById('banner-stack').getBoundingClientRect();
      return { keys: [...document.querySelectorAll('#banner-stack .banner')]
                 .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)
                 .map(e => e.dataset.key),
               centre: (r.left + r.right) / 2, top: r.top, left: sidebarWidth(),
               width: innerWidth };
    }"""

    # The swap's notice goes after 4 s; once a swap is caught, hold it up (no
    # timeout) so the stack's layout is checked with it there, at any speed.
    _HOLD_NOTICE = """() => { const n = banners.get('notice');
      if (!n || n.el.classList.contains('leaving')) return false;
      showBanner('notice', n.text.textContent, { kind: 'info' }); return true; }"""

    def assert_centred(self, stack):
        canvas = (stack["left"] + stack["width"]) / 2
        self.assertAlmostEqual(stack["centre"], canvas, delta=1, msg=stack)
        self.assertAlmostEqual(stack["top"], 12, delta=1)

    def test_paused_after_a_swap(self):
        b, gw = self.browser, self.gw
        b.view("timeline")                      # the Log
        deadline = time.monotonic() + 30
        while True:
            # A swap's new segment with a row before its first sample and
            # a later one after it, and the swap's notice still up.
            rows = self.listed()
            model = Model(gw.require_debug_state())
            last = max(model.segments)
            start = next(e["t_start"] for e in model.state["blackboard"] if e["seg"] == last)
            ok = [(key, model.record(*key)[0] >= start) for key in rows
                  if key[0] == last and start is not None]
            pair = next(((a, b_) for (a, a_ok), (b_, b_ok) in zip(ok, ok[1:])
                         if not a_ok and b_ok and b_ != rows[-1]), None)    # see click()
            if pair and last > 0 and self.page.evaluate(self._HOLD_NOTICE):
                break
            self.assertLess(time.monotonic(), deadline, "no swap with a row before a sample")
            time.sleep(0.1)
        early, later = pair
        self.click(later)                       # a moment with values
        self.assertTrue(self.view()["boards"])
        self.click(early)
        b.view("tree")                          # the Blackboard panel, beside the canvas
        view = self.view()
        self.assertTrue(view["past"])
        self.assertEqual(view["boards"], {})
        self.assertEqual(self.page.text_content("#bb-empty"),
                         "No blackboard sample yet")
        self.assertTrue(self.page.is_visible("#bb-empty"))
        stack = self.page.evaluate(self._STACK)
        self.assertEqual(stack["keys"][:1], ["notice"])
        self.assert_centred(stack)
        b.screenshot(SHOTS, "paused_after_swap_with_notice")
        b.toggle_panel()
        stack = self.page.evaluate(self._STACK)
        self.assertEqual(stack["left"], 40)     # the rail alone
        self.assert_centred(stack)
        b.screenshot(SHOTS, "paused_sidebar_collapsed")
        b.toggle_panel()                        # the same icon unfolds it
        self.page.click(BACK_TO_LIVE)
        self.page.wait_for_function("Object.keys(bbGroupEls).length > 0")


# The Timeline's playhead and the overview's cursor line: each shown and on
# its axis or strip.
_PLAYHEAD = """() => {
  const tl = KleinTimeline.debug(), p = document.getElementById('tl-playhead');
  const x = p.getBoundingClientRect().left;
  const line = document.querySelector('#overview [data-part="cursor"]'), c = line.getBoundingClientRect();
  const strip = document.querySelector('#overview [data-part="strip"]').getBoundingClientRect();
  const k = (c.left + c.right) / 2;
  return [!p.hidden && x >= tl.left - 1 && x <= tl.left + tl.width + 1,
          !line.hidden && k >= strip.left - 1 && k <= strip.right + 1];
}"""


class TreeSwapSelectionTest(LogView, DashboardCase):
    """A fixed recording of two trees, CrossDoor then Patrol, whose rows on
    either side of the swap share uid 1 (each tree's own root)."""

    GATEWAY = {"extra_args": ("--record-buffer", "0")}     # the rows come from the test
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = 5

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        rec = Recording(keep_us=10 ** 15)
        t = 1_759_300_000_000_000
        for generation, xml in enumerate((mock_robot.CROSSDOOR_XML, mock_robot.PATROL_XML), 1):
            tree = parse_layout(xml, generation)
            rec.begin_segment(tree, t, bytes(tree.size))
            records = []
            for i in range(40):             # uids in turn: CrossDoor's 40th row is uid 1
                t += 1000
                records.append((t, tree.uids[i % len(tree.uids)], 1 + i % 3))
            rec.append(records)
        rec.advance_head(t)
        cls.browser.wait_connected()
        cls.browser.feed(backfill_frames("robot", "synthetic", rec))
        cls.state = rec.debug_dump()
        cls.model = Model(cls.state, {str(seg.id): seg.layout.tree for seg in rec.segments})

    def setUp(self):
        self.open_log()

    def test_the_selected_nodes_rows_are_filled_in_its_own_tree_only(self):
        """A row click selects its node: its rows of that tree are filled,
        another tree's rows with the same uid (another node) are not, on
        either side of the tree swap."""
        rows = self.model.rows()
        tree = {s["id"]: s["layout_id"] for s in self.state["segments"]}
        near = 8                            # rows either side, all in view
        pick = None
        for i in range(near, len(rows) - near):
            a, b = rows[i][0][0], rows[i + 1][0][0]
            if tree[a] == tree[b]:
                continue
            before = {r[3]: r for r in rows[i - near + 1:i + 1] if tree[r[0][0]] == tree[a]}
            after = {r[3]: r for r in rows[i + 1:i + 1 + near] if tree[r[0][0]] == tree[b]}
            shared = sorted(set(before) & set(after))
            if shared:
                pick = before[shared[0]], after[shared[0]]
                break
        self.assertIsNotNone(pick, "no uid on both sides of a tree swap")
        for row in reversed(pick):          # the new tree's row, then the old one's
            self.click(row[0])
            self.frame()
            shown = [(r["seg"], r["seq"], r["uid"], r["selected"])
                     for r in self.browser.rows_in_view()["log"]]
            uid, mine = row[3], tree[row[0][0]]
            want = [(seg, seq, u == uid and tree[seg] == mine) for seg, seq, u, _f in shown]
            self.assertEqual([(seg, seq, f) for seg, seq, _u, f in shown], want, row[0])
            self.assertTrue(any(u == uid and tree[seg] != mine for seg, _q, u, _f in shown),
                            "the other tree's rows with that uid are in view")


class HundredThousandRowsTraceTest(DashboardCase):
    """100k rows scrolled by real wheel input and scrollbar-style jumps under a
    Chrome performance trace (CDP Tracing): the page never freezes, i.e. no
    main-thread task over 100 ms and no requestAnimationFrame gap over 200 ms.
    Whole frames, paint included, not only the scroll handler. A stall the
    page's thread mostly didn't run through (a loaded machine) is traced
    again."""

    ROWS = 100_000
    GATEWAY = {"extra_args": ("--record-buffer", "0")}     # the rows come from the test
    VIEWPORT = (WIDTH, HEIGHT)

    @classmethod
    def synthetic(cls, tree):
        """The backfill of a seeded 100k-record recording of ``tree``, as the page's frames."""
        tree_layout = layout(tree=tree, uids=names(tree))
        rec = Recording(keep_us=10 ** 15)
        t = 1_759_300_000_000_000
        rec.begin_segment(tree_layout, t, bytes(tree_layout.size))
        rng = random.Random(1)
        for _ in range(cls.ROWS // 1000):
            records = []
            for _ in range(1000):
                t += rng.choice((0, 5, 40, 2000))
                records.append((t, rng.choice(tree_layout.uids), rng.choice((1, 2, 3))))
            rec.append(records)
        rec.advance_head(t)
        return backfill_frames("robot", "synthetic", rec)

    def test_scrolling_100k_rows_never_freezes(self):
        with self.gw.watch() as ws:
            tree = ws.wait_for(lambda w: w.of_type("layout"))[0]["data"]
        page = self.page
        self.browser.view("timeline")           # the Log is the Timeline view's
        self.browser.feed(self.synthetic(tree))
        page.wait_for_function(f"KleinLog.debugRows().count === {self.ROWS}")
        box = page.locator("#log-body").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.evaluate("() => { const loop = () => requestAnimationFrame(loop); loop(); }")
        # A freeze is the page's own work. If its thread ran for under half of
        # a long task or frame gap, the machine stalled Chrome: trace again.
        for _attempt in range(2):
            frames, tasks, wheeled = self.traced_scroll()
            a, b = max(zip(frames, frames[1:]), key=lambda g: g[1] - g[0])
            ran = sum(cpu * max(0, min(t + d, b) - max(t, a)) / d for t, d, cpu in tasks if d)
            _t, d, cpu = max(tasks, key=lambda task: task[1])
            if (b - a <= 200_000 or ran >= (b - a) / 2) and (d <= 100_000 or cpu >= d / 2):
                break
            print(f"\n[log] 100k trace: a {(b - a) / 1000:.1f} ms frame gap with the page"
                  f" running {ran / 1000:.1f} ms of it, the longest task {d / 1000:.1f} ms"
                  f" with {cpu / 1000:.1f} ms of CPU: traced again")
        gap = (b - a) / 1000
        longest = max(d for _t, d, _cpu in tasks) / 1000
        print(f"\n[log] 100k trace: {len(frames)} frames, max rAF gap {gap:.1f} ms, "
              f"{len(tasks)} main-thread tasks, max {longest:.2f} ms; wheel moved {wheeled}px")
        self.assertGreater(wheeled, 2000)
        self.assertGreater(len(tasks), 100)
        self.assertLess(longest, 100.0, "a main-thread task froze the page")
        self.assertLess(gap, 200.0, "a frame gap froze the page")

    def traced_scroll(self):
        """Scroll from the top under a trace: the renderer main thread's
        animation frames and tasks ((start, wall duration, thread CPU time)),
        in µs on the trace's clock, and how far the wheel moved."""
        page = self.page
        page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        cdp = page.context.new_cdp_session(page)
        cdp.send("Tracing.start", {"traceConfig": {"includedCategories": [
            "toplevel", "devtools.timeline", "disabled-by-default-devtools.timeline"]},
            "transferMode": "ReturnAsStream"})
        # 40 notches of 300 px: the same 12000 px as 100 of 120 px, in under half the time.
        for _ in range(40):
            page.mouse.wheel(0, 300)
            page.wait_for_timeout(16)
        wheeled = page.evaluate("document.getElementById('log-body').scrollTop")
        for i in range(12):
            page.evaluate(f"() => {{ const b = document.getElementById('log-body');"
                          f" b.scrollTop = {(i * 7919) % 97 / 97} * b.scrollHeight; }}")
            page.wait_for_timeout(16)
        done = {}
        cdp.on("Tracing.tracingComplete", lambda e: done.setdefault("stream", e["stream"]))
        cdp.send("Tracing.end")
        while "stream" not in done:
            page.wait_for_timeout(20)
        chunks = []
        while True:
            r = cdp.send("IO.read", {"handle": done["stream"]})
            chunks.append(r["data"])
            if r.get("eof"):
                break
        cdp.detach()
        trace = json.loads("".join(chunks))
        events = trace["traceEvents"] if isinstance(trace, dict) else trace
        main = {(e["pid"], e["tid"]) for e in events if e.get("name") == "thread_name"
                and e.get("args", {}).get("name") == "CrRendererMain"}
        on_main = [e for e in events if (e.get("pid"), e.get("tid")) in main]
        tasks = [(e["ts"], e["dur"], e.get("tdur", e["dur"])) for e in on_main
                 if e.get("ph") == "X" and e.get("name") == "ThreadControllerImpl::RunTask"]
        frames = sorted(e["ts"] for e in on_main if e.get("name") == "FireAnimationFrame")
        return frames, tasks, wheeled


if __name__ == "__main__":
    unittest.main()

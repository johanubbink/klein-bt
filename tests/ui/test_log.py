"""The Log (in the Timeline view) and the shared cursor.

Checked in a real browser (Playwright) against the recording the page plays
(``ReplaySite``: a session of the mock captured in-process, with no robot
or klein), re-derived by ``tests.harness.model``. ``LogTest``'s session goes
through tree swaps, a same-tree resume after an outage and eviction of the
oldest records, and the page gets it as a backfill alone, so it holds
exactly the gateway's records:

* the overview's strip and scrollbar mark the Model's gaps and tree-run
  starts; a click on either shows the Model's state there, in the Tree view
  too, and
  with no window the strip follows the cursor;
* row clicks, one per segment and either side of a change mark: the row's node selected, cards = ``state_at_seq``,
  blackboard panel = ``BlackboardTrack.at(t)``, the row's "to" on its
  card, nothing fading
  and the static change mark on exactly the keys the Model calls fresh; the
  time shown, elapsed since the session's start (its tooltip the moment),
  and Go live in the mode's place, and the canvas's accent edge;
* playing from a row before a blackboard change fades the key in as the
  change passes, and nothing at the start; a jump to it from a paused
  moment does not fade either;
* the rows either side of a segment boundary as drawn (their note too), the
  filter's empty state, ↑/↓ across the boundary, filtered ↓ to the next match, ↑ from live
  to the newest row, and the keyboard guards (rail, filter input); the
  transport's |◀ ▶| and Go live, and their keys ←/→ and End, step the
  same filtered rows from either view and the keys don't scroll the Log;
  Space plays and pauses, live too (a focused button keeps it), Home pauses at the
  model's state at the oldest kept moment, and no key acts with a modifier,
  in the filter, on a rail button (Space) or a setting (arrows).

``BackfillTest``, over klein's WebSocket: a page opened later, from the
backfill alone, holds the live page's recording.
``BackToLiveTest``: back to live by Go live and by Esc, the session playing:
cards = the session's head, the Log follows the newest row, the bar says
Live and the time since the start; and from live, pause and Space pause at the moment shown
(cards, blackboard and the shown time's moment unchanged, = the model there) and
stay there as the head moves on.
``AfterATreeSwapTest``: a row older than its segment's first blackboard
sample shows no values, and the swap's notice centres over the canvas.
``TreeSwapSelectionTest``: on a fixed recording of two trees sharing a uid,
the selected node's rows are filled in its own tree only, either side of the
swap.

Skipped when Playwright is missing.
"""
import math
import signal
import unittest

from klein import mock_robot
from klein.layout import parse_layout
from klein.recording import Recording
from klein.streaming import backfill_frames
from tests.harness.probes.browser import FRAME_MS
from tests.harness.model import (STATUS, Model, card_label, fmt_abs, fmt_elapsed, fmt_range, transitions)
from tests.harness.probes.page import (BACK_TO_LIVE, BOARDS, GO_SHOWN, MODE, NEXT_FRAME, NO_FAILURES, SETTLED,
                                       SHORTER, SHOWN_TIME, SHOWN_TIME_TIP)
from tests.helpers import css_px
from tests.make_vectors.frames import EARLY_TEXT
from tests.ui import CARD_LABELS, DashboardCase, mid, overview_span, overview_t, overview_x

SHOTS = "log"
WIDTH, HEIGHT = 1400, 900
ROW = css_px("--row")
TIMEOUT = 0.5                   # s: the gateway's REQUEST_TIMEOUT here (2 s in klein)
OUTAGE = 1.0                    # s: each robot pause, twice TIMEOUT
# LogTest's session of the mock, as a page that connects at its end gets it:
# CrossDoor and Patrol swapped every 2.5 s, 6 s kept (the oldest evicted),
# an outage just after a swap the same tree resumes from, and the robot gone
# at the end (offline).
SESSION = {"warm": 12, "keep_us": 6_000_000, "tree": mock_robot.CROSSDOOR, "switch_every": 25,
           "outages": [(7.6, 8.6), (11.5, math.inf)]}

# The text of the rows in view, as read left to right, by seg:seq.
_ROW_TEXT = """() => Object.fromEntries([...document.querySelectorAll('#log-body .log-row:not([hidden])')]
  .map(r => [r.dataset.seg + ':' + r.dataset.seq, r.textContent]))"""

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

# Paint the panel at t0 in mode `before`, then live at t1, with the key's
# board open: does the key fade?
_JUMP = """([seg, t0, t1, before, board, key]) => {
  const s = recordingStore.recording.segment(seg);
  KleinBlackboard.render(KleinRecording.bbAt(s, t0), { track: s.bb, t: t0, mode: before });
  (""" + _OPEN_BOARD + """)(board);
  KleinBlackboard.render(KleinRecording.bbAt(s, t1), { track: s.bb, t: t1, mode: 'live' });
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
    """One session of the mock, swaps, an outage and eviction, played as a
    backfill alone: the page holds exactly the gateway's recording."""

    REPLAY = SESSION
    CLOCK = True
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = 5

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        rec = cls.site.recording
        cls.state = rec.debug_dump()
        cls.model = Model(cls.state, {str(s.id): s.layout.tree for s in rec.segments})
        segs = cls.state["segments"]
        pairs = list(zip(segs, segs[1:]))
        assert (segs[0]["id"] > 0 and sum(b["t_start"] is not None for b in cls.state["blackboard"]) >= 2
                and any(a["layout_id"] != b["layout_id"] for a, b in pairs)
                and any(a["layout_id"] == b["layout_id"] and a["head_seq"] > a["start_seq"]
                        and b["head_seq"] - b["start_seq"] > 3 for a, b in pairs)), \
            "the session keeps a tree swap, a same-tree resume with rows on both sides, " \
            "two blackboard samples, and an evicted oldest segment"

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
        """A row's click in each segment, and on both sides of where a change
        mark comes (the moments' contents are the store's and rowMarks'
        vectors'); then between two rows of one tree whose boards differ,
        nothing fades."""
        rows = self.model.rows()
        cands = [r for r in rows if self.model.bb_at(r[0][0], r[2]) is not None]
        picks = [next(r for r in cands if r[0][0] == seg) for seg in sorted({r[0][0] for r in cands})]
        fresh = [self.model.bb_fresh(r[0][0], r[2]) for r in cands]
        edge = next((i for i in range(len(cands) - 1) if not fresh[i] and fresh[i + 1]), None)
        self.assertIsNotNone(edge, "no Log row just after a blackboard change")
        picks += [cands[edge], cands[edge + 1]]
        for row in picks:
            self.click(row[0])
            self.assert_at(row)
            self.assertEqual(self.browser.selection(), {"kind": "node", "uid": row[3]})
        self.browser.screenshot("blackboard", "paused_after_a_change")
        tree = lambda r: self.model.segments[r[0][0]][0]["layout_id"]       # noqa: E731
        a, b = next((a, b) for a in cands for b in cands if tree(a) == tree(b)
                    and self.model.bb_at(a[0][0], a[2]) != self.model.bb_at(b[0][0], b[2]))
        self.click(a[0])
        self.click(b[0])
        self.assertEqual(self.assert_at(b)["fading"], 0)
        self.browser.screenshot(SHOTS, "paused")

    def test_a_change_fades_only_as_it_passes(self):
        """Played from a row before a (not streaming) change, the key fades
        in when the change time passes, and nothing fades at the start. A
        jump to the change from a paused moment does not fade it; moving onto
        it while live does (the rest of which paints fade: ``rowMarks`` in
        the blackboard vectors)."""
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
        self.assertTrue(found, "no row shortly before a change that is not streaming")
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
        self.addCleanup(self.browser.resume)
        self.browser.hold()
        now = self.page.evaluate("KleinCursor.cursorPos(clock, performance.now(), shownRecording()).t")
        self.assertLess(now, t - 2 * FRAME_MS * 1000, "held before the change")
        fresh = "([b, k]) => !!bbGroupEls[b]?.rows[k]?.row.hasAttribute('data-fresh')"
        self.browser.advance((t - now) // 1000 - FRAME_MS)
        self.assertFalse(self.page.evaluate(fresh, [board, key]), "not before the change")
        self.browser.advance(2 * FRAME_MS)
        self.assertTrue(self.page.evaluate(fresh, [board, key]), "as the change passes")
        # The panel painted at t0, then live at the change, in one task
        # (nothing repaints in between): a mode switch only primes the rows.
        for before, fades in (("paused", False), ("live", True)):
            with self.subTest(before=before):
                fading = self.page.evaluate(_JUMP, [row[0][0], t0, t, before, board, key])
                self.assertEqual(fading, fades)

    def test_keys_across_a_boundary_and_guards(self):
        rows = self.model.rows()
        b = next(i for i in range(1, len(rows)) if rows[i][0][0] != rows[i - 1][0][0])
        self.click(rows[b - 1][0])
        # The rows drawn across the boundary, its note included (the words are
        # the vectors' in tests/make_vectors/rows.py and words.py).
        drawn = self.page.evaluate(_ROW_TEXT)
        for key, cells, _t, _u in rows[b - 1:b + 1]:            # time, node, change, note
            self.assertEqual(drawn[f"{key[0]}:{key[1]}"], "".join(cells), key)
        self.assertTrue(rows[b][1][3], "a boundary note")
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
        self.browser.search("zzz")
        self.frame()
        self.assertEqual(self.page.text_content("#log-empty"), "No matches")
        self.browser.search(needle)
        self.frame()
        self.assertEqual(self.listed(), [k for k, *_ in picks], needle)
        self.assertFalse(self.page.is_visible("#log-empty"))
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
        # (The buttons in one view and the keys in the other: each view and
        # each way in, once.)
        for tab, how in (("tree", "button"), ("timeline", "key")):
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
                         [[k, True] for k in ["ArrowLeft", "ArrowRight", "End", "ArrowLeft"]])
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
        # or plays; a focused rail button keeps Space (the Blackboard icon
        # folds its panel), and a focused setting its arrows.
        self.browser.view("tree")
        at = self.page.evaluate("clock")
        folded = "document.getElementById('sidebar').classList.contains('collapsed')"
        was_folded = self.page.evaluate(folded)
        keys = ["ArrowLeft", "ArrowRight", "Home", "End", " ", "r", "Escape"]
        kept = {"filter": keys, "rail button": [" "],
                "setting": ["ArrowDown", "ArrowUp"]}    # a theme and back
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



class BackfillTest(DashboardCase):
    """Over klein's WebSocket: a page opened on a frozen gateway, from its
    backfill alone (swapped, evicted, resumed after an outage), holds the
    same recording as the page that streamed it live, and the gateway's."""

    ROBOT = {"switch_every": 30}
    GATEWAY = {"debug": True, "poll_interval": 0.05, "extra_args": ("--record-buffer", "2s")}
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = 5

    @classmethod
    def make_gateway(cls, robot_port):
        gw = super().make_gateway(robot_port)
        # The same launcher with a 0.5 s request timeout, so a 1 s pause is an outage.
        gw.launcher[1] = (f"from klein import gateway; gateway.REQUEST_TIMEOUT = {TIMEOUT}; "
                          + gw.launcher[1])
        return gw

    def freeze(self):
        """SIGSTOP the robot until the gateway has ended its segment (an
        outage), then wait until the browser holds the gateway's segments
        exactly."""
        self.robot.proc.send_signal(signal.SIGSTOP)
        self.addCleanup(self.robot.proc.send_signal, signal.SIGCONT)
        self.page.wait_for_function("kleinDebug().segments.at(-1).tEnd !== null", timeout=10000)
        state = self.gw.require_debug_state()
        want = [[s["id"], s["start_seq"], s["head_seq"]] for s in state["segments"]]
        self.page.wait_for_function(
            "(want) => JSON.stringify(kleinDebug().segments.map(s => [s.id, s.startSeq, s.headSeq]))"
            " === JSON.stringify(want)", arg=want, timeout=10000)
        return state

    def test_a_page_opened_now_holds_what_the_live_page_holds(self):
        # Two trees seen and the oldest evicted, then an outage the robot comes back from.
        self.page.wait_for_function("kleinDebug().segments[0].id > 0", timeout=20000)
        self.freeze()
        self.robot.proc.send_signal(signal.SIGCONT)
        self.page.wait_for_function("() => { const d = kleinDebug(), s = d.segments.at(-1);"
                                    " return d.gaps.length > 0 && s.headSeq - s.startSeq > 3; }",
                                    timeout=10000)
        state = self.freeze()
        live = self.browser.klein_debug()
        page = self.browser.browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        try:
            page.goto(self.gw.url)
            page.wait_for_function("window.kleinDebug && kleinDebug().backfillDone", timeout=10000)
            opened = page.evaluate("kleinDebug()")
        finally:
            page.close()
        self.assertTrue(opened["gaps"], "an outage kept")
        keep = ("segments", "gaps", "head", "tMin", "tOrigin", "stateAtHead")
        self.assertEqual({k: opened[k] for k in keep}, {k: live[k] for k in keep})
        self.assertEqual([[s["id"], s["startSeq"], s["headSeq"]] for s in opened["segments"]],
                         [[s["id"], s["start_seq"], s["head_seq"]] for s in state["segments"]])


class BackToLiveTest(LogView, DashboardCase):
    """Paused on a Log row while a session of the mock plays on, swapping
    trees, then back to live; and from live, paused again."""

    REPLAY = {"seconds": 30, "warm": 6, "tree": mock_robot.CROSSDOOR, "switch_every": 25}
    CLOCK = True
    VIEWPORT = (WIDTH, HEIGHT)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.model = Model(cls.site.recording.debug_dump())     # all of it: nothing evicted

    def setUp(self):
        self.open_log()

    def test_back_to_live_by_button_and_esc(self):
        # The newest segment with rows to click.
        self.page.wait_for_function(
            "() => { const s = kleinDebug().segments.at(-1); return s.headSeq - s.startSeq > 3; }",
            timeout=10000)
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
            # Cards = the session's state at the browser's head, read painted:
            # a records frame (a new tree's segment, say) lands between paint
            # and read otherwise. Every card: a swapped-in tree opens folded.
            self.browser.unfold_all()
            v = self.view(painted=True)
            last = v["segments"][-1]
            st = self.model.state_at_seq(last["id"], last["headSeq"])
            cards = dict(v["cards"])
            self.assertEqual(cards, {u: card_label(st[u]) for u in cards}, f"{how}: cards at the head")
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
        self.addCleanup(self.browser.resume)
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
                self.browser.hold()
                for _frame in range(600):           # 10 s of the session at most
                    self.browser.advance(FRAME_MS)
                    live = self.page.evaluate(f"""() => {{
                      const at = KleinTimeline.debug().pos;
                      if (!at || !at.live || renderQueued || KleinCursor.shownTime(at, shownRecording())
                          <= at.t || !({SETTLED}))
                        return null;            // (and no swap's cards still leaving)
                      const v = ({_VIEW})(); {action};
                      return {{ ...v, at, shown: KleinCursor.shownTime(at, shownRecording()),
                               playWidth: document.getElementById('tr-play').offsetWidth }};
                    }}""")
                    if live:
                        break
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
                    self.assertEqual(v["timeTip"], fmt_abs(pos["t"]), when)
                    self.assertEqual(self.page.evaluate(_PLAYHEAD), [True, True], when)
                    self.assertEqual(self.page.evaluate(
                        "document.getElementById('tr-play').offsetWidth"), live["playWidth"])
                    cards = dict(v["cards"])
                    self.assertEqual(cards, self.model.labels(pos["seg"], pos["seq"], cards), when)
                    boards = self.model.bb_at(pos["seg"], pos["t"])
                    if boards is None:          # a new tree's first moments: none yet
                        self.assertFalse(any(v["boards"].values()), when)
                    else:
                        self.assertEqual(v["boards"], self.browser.value_summaries(boards), when)
                    if when == "now":
                        self.browser.advance(1000)
                self.assertGreater(self.page.evaluate("kleinDebug().head"), pos["head"],
                                   "the head moved on meanwhile")
                self.browser.resume()
                self.page.keyboard.press("Escape")


class AfterATreeSwapTest(LogView, DashboardCase):
    """Paused just after a tree swap: a row older than the new segment's first
    blackboard sample shows no values (not the panel's values from another
    moment), and the swap's notice heads the banner stack, centred over the
    canvas with the sidebar open or not, below the views strip."""

    REPLAY = {"seconds": 12, "warm": 1, "tree": mock_robot.CROSSDOOR, "switch_every": 40}
    CLOCK = True
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = 5

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.model = Model(cls.site.recording.debug_dump())     # all of it: nothing evicted

    _STACK = """() => {
      const r = document.getElementById('banner-stack').getBoundingClientRect();
      return { keys: [...document.querySelectorAll('#banner-stack .banner')]
                 .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)
                 .map(e => e.dataset.key),
               centre: (r.left + r.right) / 2, top: r.top, left: sidebarWidth(),
               width: innerWidth, rail: document.getElementById('rail').getBoundingClientRect().right,
               band: document.getElementById('focusbar').getBoundingClientRect().bottom };
    }"""

    # The swap's notice goes after 4 s; once a swap is caught, hold it up (no
    # timeout) so the stack's layout is checked with it there, at any speed.
    _HOLD_NOTICE = """() => { const n = banners.get('notice');
      if (!n || n.el.classList.contains('leaving')) return false;
      showBanner('notice', n.text.textContent, { kind: 'info' }); return true; }"""

    def assert_centred(self, stack):
        canvas = (stack["left"] + stack["width"]) / 2
        self.assertAlmostEqual(stack["centre"], canvas, delta=1, msg=stack)
        self.assertGreaterEqual(stack["top"], stack["band"], "below the views strip's band")

    def test_paused_after_a_swap(self):
        b, model = self.browser, self.model
        b.view("timeline")                      # the Log
        self.addCleanup(b.resume)
        b.hold()
        for _step in range(120):                # 12 s of the session at most
            # A swap's new segment with a row before its first sample and
            # a later one after it, and the swap's notice still up.
            b.advance(100)
            rows = self.listed()
            last = rows[-1][0]
            start = next(e["t_start"] for e in model.state["blackboard"] if e["seg"] == last)
            ok = [(key, model.record(*key)[0] >= start) for key in rows
                  if key[0] == last and start is not None]
            pair = next(((a, b_) for (a, a_ok), (b_, b_ok) in zip(ok, ok[1:])
                         if not a_ok and b_ok and b_ != rows[-1]), None)    # see click()
            if pair and last > 0 and self.page.evaluate(self._HOLD_NOTICE):
                break
        self.assertIsNotNone(pair, "no swap with a row before a sample")
        b.resume()
        early, later = pair
        self.click(later)                       # a moment with values
        self.assertTrue(self.view()["boards"])
        self.click(early)
        b.view("tree")                          # the Blackboard panel, beside the canvas
        view = self.view()
        self.assertTrue(view["past"])
        self.assertEqual(view["boards"], {})
        self.assertEqual(self.page.text_content("#bb-empty"), EARLY_TEXT)
        self.assertTrue(self.page.is_visible("#bb-empty"))
        stack = self.page.evaluate(self._STACK)
        self.assertEqual(stack["keys"][:1], ["notice"])
        self.assert_centred(stack)
        b.screenshot(SHOTS, "paused_after_swap_with_notice")
        b.toggle_panel()
        stack = self.page.evaluate(self._STACK)
        self.assertEqual(stack["left"], stack["rail"], "the rail alone")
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


def _two_trees():
    """A recording of two trees, CrossDoor then Patrol, kept whole: 40 rows
    each, uids in turn (CrossDoor's 40th row is uid 1)."""
    rec = Recording(keep_us=10 ** 15)
    t = 1_759_300_000_000_000
    for generation, xml in enumerate((mock_robot.CROSSDOOR_XML, mock_robot.PATROL_XML), 1):
        tree = parse_layout(xml, generation)
        rec.begin_segment(tree, t, bytes(tree.size))
        records = []
        for i in range(40):
            t += 1000
            records.append((t, tree.uids[i % len(tree.uids)], 1 + i % 3))
        rec.append(records)
    rec.advance_head(t)
    return rec


class TreeSwapSelectionTest(LogView, DashboardCase):
    """A fixed recording of two trees, CrossDoor then Patrol, whose rows on
    either side of the swap share uid 1 (each tree's own root)."""

    RECORDING = _two_trees()
    REPLAY = {"frames": backfill_frames("robot", "synthetic", RECORDING)}
    VIEWPORT = (WIDTH, HEIGHT)
    OPEN = 5

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.state = cls.RECORDING.debug_dump()
        cls.model = Model(cls.state, {str(seg.id): seg.layout.tree for seg in cls.RECORDING.segments})

    def setUp(self):
        self.open_log()

    def test_the_selected_nodes_rows_are_filled_in_its_own_tree_only(self):
        """A row click selects its node: its rows of that tree are filled,
        another tree's rows with the same uid (another node) are not, on
        either side of the tree swap."""
        rows = self.model.rows()
        tree = {s["id"]: s["layout_id"] for s in self.state["segments"]}
        near = len(self.browser.rows_in_view()["log"]) // 4    # rows either side: both in view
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


if __name__ == "__main__":
    unittest.main()

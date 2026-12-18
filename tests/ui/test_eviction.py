"""Eviction as the dashboard shows it.

A Python ``Recording`` with a short window is streamed through
``klein.streaming`` straight into a real browser's store (the gateway runs
with ``--record-buffer 0``, so nothing else feeds it), then grown until
eviction drops its oldest chunk:

* the Log's first line and the Timeline's start edge say that history older
  than the kept span was dropped, with the span the recording really keeps
  (head back to the oldest record, as the recorder; before that, the
  edge says where the recording starts); zoom to fit (\\) shows
  exactly that span, and Home pauses at its oldest moment;
* the Log's times and the time shown count from the session's start, and
  hold still when eviction drops older rows and after a reconnect;
* a paused cursor on a dropped record moves to the oldest kept record (its
  Log row selected) with a pill in the banner stack;
* scrolled up in the Log, the rows in view stay in view when older rows go;
* two million rows (more than a browser lets one element be tall at 20 px a
  row) still scroll end to end, and a row far down is revealed and selected;
* the bar's overview strip shows all that is kept at any length of
  recording and after eviction, its box the zoomed-in strip's range (the
  Timeline's window), and a drag of the box pans the window;
* Shift+arrows step through the root's failures (the synthetic tree fails
  often), the failure buttons say which, a pin's click on either strip goes there
  and its tooltip names them, a step out of a short window brings the
  cursor two thirds along it, and one into an earlier tree run selects the
  node once that tree is drawn.

Skipped when Playwright is missing.
"""
import math
import random
import unittest

from klein.recording import Recording
from klein.streaming import Streamer, backfill_frames
from tests.harness.model import Model, fmt_elapsed, fmt_log, fmt_range, fmt_span, names, transitions
from tests.harness.probes.page import LONGER, NEXT_FAILURE, PREV_FAILURE, SHORTER
from tests.helpers import layout
from tests.ui import LAYOUTS, DashboardCase, mid, overview_x

SHOTS = "eviction"
ROW = 22
T0 = 1_759_300_000_000_000
KEEP_US = 4_000_000                 # a 4 s window: 1 record per ms seals a chunk per ~1 s

# The Log as shown: the dropped line (if any) and every row element in view
# (`selected`: the cursor's row),
# top to bottom, with where each sits on screen.
_LOG_VIEW = """() => {
  const body = document.getElementById('log-body').getBoundingClientRect();
  const head = document.querySelector('.log-head').getBoundingClientRect().bottom;
  const visible = (r) => r.bottom > head + 1 && r.top < body.bottom - 1;
  const dropped = document.getElementById('log-dropped');
  const d = dropped.getBoundingClientRect();
  const rows = [...document.querySelectorAll('#log-rows .log-row:not([hidden])')]
    .map(el => ({ key: [Number(el.dataset.seg), Number(el.dataset.seq)],
                  top: el.getBoundingClientRect().top, bottom: el.getBoundingClientRect().bottom,
                  selected: el.hasAttribute('data-cursor') }))
    .filter(visible).sort((a, b) => a.top - b.top);
  return { dropped: dropped.hidden ? null : dropped.textContent,
           droppedTop: dropped.hidden ? null : d.top - head, headBottom: head, rows };
}"""

# Two million rows built in the page itself (the records frame of
# klein/streaming.py, one chunk start per 1024 records), so the test doesn't
# ship 18 MB through Playwright.
_SYNTH_JS = """([n, uids]) => {
  const T0 = 1759300000000000;
  recordingStore.ingest({ type: 'rec', source: 'robot', name: 'synthetic',
                          keep_us: 6e8, t_origin: T0 });
  const tree = window.__synthTree;
  const size = Math.max(...uids) + 1;
  recordingStore.ingest({ type: 'segment', seg: 0, layout_id: 1, t_begin: T0,
                          max_uid: size - 1, uids, start_seq: 0, state: new Array(size).fill(0),
                          layout: tree });
  for (let seq0 = 0; seq0 < n; seq0 += 1024) {
    const count = Math.min(1024, n - seq0);
    const buf = new ArrayBuffer(23 + size + 4 + 9 * count);
    const v = new DataView(buf);
    v.setUint8(0, 1); v.setUint32(1, 0, true);
    v.setUint32(5, seq0, true); v.setUint32(9, seq0, true);
    v.setBigInt64(13, BigInt(T0 + seq0 * 100), true); v.setUint16(21, size, true);
    v.setUint32(23 + size, count, true);
    for (let i = 0; i < count; i++) {
      const at = 23 + size + 4 + 9 * i;
      v.setUint32(at, i * 100, true);
      v.setUint16(at + 6, uids[(seq0 + i) % uids.length], true);
      v.setUint8(at + 8, 1 + (seq0 + i) % 3);
    }
    recordingStore.ingest(buf);
  }
  recordingStore.ingest({ type: 'head', seg: 0, t: T0 + (n - 1) * 100,
                          bytes: [n * 11, 0], capped: [] });
  recordingStore.ingest({ type: 'backfill_done' });
  requestRender({ boards: true });
}"""


# How far the page and the bar could scroll sideways.
_OVERFLOW = """() => [document.documentElement, document.getElementById('bar')]
      .map(e => e.scrollWidth - e.clientWidth)"""


class Synthetic:
    """A seeded recording of the mock's tree, streamed as the gateway would."""

    def __init__(self, tree, keep_us=KEEP_US):
        self.layout = layout(tree=tree, uids=names(tree))
        self.rec = Recording(keep_us=keep_us)
        self.frames = []
        self.streamer = Streamer(self.rec, lambda clients, f: self.frames.append(f),
                                 name="synthetic")
        self.rng = random.Random(12)
        self.t = T0
        self.rec.begin_segment(self.layout, T0, bytes(self.layout.size))
        self.rec.add_blackboard(T0, {"MainTree": {"n": 0}})
        self.bb_t = T0                      # the newest blackboard sample
        self.grow(3000)
        self.streamer.subscribe(object())   # the backfill, then every change

    def grow(self, n):
        """n more records, 1 ms apart, then a drain's eviction and head."""
        records = []
        for _ in range(n):
            self.t += 1000
            records.append((self.t, self.rng.choice(self.layout.uids), self.rng.choice((1, 2, 3))))
        self.rec.append(records)
        self.rec.add_blackboard(self.t, {"MainTree": {"n": self.t}})
        self.bb_t = self.t
        self.rec.evict(self.t)
        self.rec.advance_head(self.t)

    def restart(self):
        """The same tree armed again: a new segment."""
        self.rec.begin_segment(self.layout, self.t, bytes(self.layout.size))

    def idle(self, us):
        """Time passes with no transitions: drains find nothing."""
        self.t += us
        self.rec.evict(self.t)
        self.rec.advance_head(self.t)

    def take(self):
        out, self.frames = self.frames, []
        return out


class _EvictionCase(DashboardCase):
    """A browser whose store only the test feeds, in the Timeline view."""

    GATEWAY = {"extra_args": ("--record-buffer", "0")}     # the frames come from the test

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with cls.gw.watch() as ws:
            cls.tree = ws.wait_for(lambda w: w.of_type("layout"))[0]["data"]
        # The recorder as with a recording robot.
        cls.page.evaluate("() => { recordingSupport = 'on'; }")

    def setUp(self):
        self.browser.view("timeline")
        self.browser.go_live()
        self.set_span(30_000_000)       # the default window: longer than anything kept here
        self.frame()

    def feed(self, synth):
        self.browser.feed(synth.take())
        self.frame()

    def zoom_to(self, span):
        """The Timeline's window at ``span`` µs (a step of its ladder), by its buttons."""
        for _ in range(30):
            now = self.page.evaluate("KleinTimeline.debug().span")
            if now == span:
                return
            self.page.click(SHORTER if now > span else LONGER)
        self.fail(f"the window never reached {span} µs")

    def log_view(self):
        self.frame()
        return self.page.evaluate(_LOG_VIEW)


class EvictionTest(_EvictionCase):
    """A streamed ``Synthetic`` recording, grown until its oldest chunk goes."""

    def start(self):
        """A fresh recording in the page: 3 s kept of a 4 s window, nothing dropped."""
        synth = Synthetic(self.tree)
        self.feed(synth)
        self.assertEqual(self.page.evaluate("KleinLog.debugRows().count"), 3000)
        return synth

    def assert_log_times(self, synth, what):
        """The Log's rows in view say their time from the session's start
        (T0, the first segment's begin), whatever eviction dropped."""
        shown = self.browser.rows_in_view()["log"]
        self.assertTrue(shown, what)
        ts = {(s.id, seq): t for s in synth.rec.segments
              for seq, t, _uid, _status in s.iter_records(s.start_seq, s.head_seq)}
        self.assertEqual([r["time"] for r in shown],
                         [fmt_log(ts[r["seg"], r["seq"]] - T0) for r in shown], what)

    def expected_note(self, synth):
        return (f"Transitions older than the kept {fmt_span(synth.rec.head - synth.rec.t_min)}"
                " were dropped")

    # ------------------------------------------------------------------ #
    def test_markers_and_the_rows_in_view_stay(self):
        synth = self.start()
        self.assertIsNone(self.log_view()["dropped"], "nothing dropped yet: no marker")
        overview = "() => [strips.bar.debug().tMin, strips.bar.debug().tMax]"
        self.assertEqual(self.page.evaluate(overview), [T0, synth.rec.head])
        # The Timeline at a 5 s window, longer than the 3 s recorded: it ends
        # at the head, and its start edge says where the recording starts.
        self.zoom_to(5_000_000)
        self.assertEqual(self.assert_timeline_starts("Recording starts", "nothing dropped")["tMin"], T0)
        # Scrolled up: row 1500 at the top.
        self.page.evaluate(f"() => {{ document.getElementById('log-body').scrollTop = {1500 * ROW}; }}")
        before = self.log_view()["rows"]
        top_key = before[0]["key"]
        self.assertEqual(top_key, [0, 1500])
        self.assert_log_times(synth, "nothing dropped")

        synth.grow(3000)                        # the window passes chunk 0's last record
        self.assertGreater(synth.rec.segments[0].start_seq, 0, "a chunk was evicted")
        self.assertLessEqual(synth.rec.segments[0].start_seq, 1500)
        self.feed(synth)
        after = self.log_view()
        self.assertEqual(after["rows"][0]["key"], top_key, "the same rows stay in view")
        self.assertEqual(self.page.evaluate(overview), [synth.rec.t_min, synth.rec.head],
                         "the overview's left edge is the oldest kept moment")
        self.assertGreater(synth.rec.t_min, T0)
        self.assertAlmostEqual(after["rows"][0]["top"], before[0]["top"], delta=1)
        self.assert_log_times(synth, "after eviction: the same times")

        # The Log's first line says what was dropped, with the real kept span.
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        top = self.log_view()
        note = self.expected_note(synth)
        self.assertEqual(top["dropped"], note)
        self.assertAlmostEqual(top["droppedTop"], 0, delta=1)
        start = synth.rec.segments[0].start_seq
        self.assertEqual(top["rows"][0]["key"], [0, start], "the oldest kept row follows it")
        self.assertAlmostEqual(top["rows"][0]["top"] - top["headBottom"], ROW, delta=1)
        self.browser.screenshot(SHOTS, "log_dropped_marker")

        # The Timeline at a 5 s window, longer than the 4 s kept: the window
        # ends at the head, and the start edge at the oldest kept record says
        # what was dropped, and so does its mark on the ruler.
        self.zoom_to(5_000_000)
        self.assertEqual(self.assert_timeline_starts(note, "dropped")["tMin"], synth.rec.t_min)
        self.browser.screenshot(SHOTS, "timeline_dropped_marker")
        # The overview's box is still the window.
        self.overview("after eviction")
        # Zoomed in to 1 s while live, the oldest record is off screen: no mark.
        self.zoom_to(1_000_000)
        self.frame()
        self.assertEqual(self.page.evaluate("document.querySelectorAll('#tl-bands .tl-dropped').length"), 0)
        self.assertEqual(self.page.evaluate("document.querySelectorAll('#tl-ruler [data-part=edge]').length"), 0)
        # Zoom to fit (R): the window is exactly what is kept.
        self.page.keyboard.press("r")
        debug = self.page.evaluate("KleinTimeline.debug()")
        self.assertEqual((debug["t0"], debug["t1"]),
                         (synth.rec.t_min, max(synth.rec.head, synth.bb_t)))
        # Home: paused at the oldest kept moment, its own µs's records applied;
        # End: live again.
        self.page.keyboard.press("Home")
        seg = synth.rec.segments[0]
        self.assertEqual(self.page.evaluate("clock"),
                         {"mode": "paused", "seg": seg.id, "seq": seg.seq_at_time(seg.t_start),
                          "t": seg.t_start})
        self.assertEqual(seg.t_start, synth.rec.t_min)
        shown = fmt_elapsed(seg.t_start - T0)
        self.frame()                # the clock moves at once, the bar at the next render
        self.assertEqual(self.browser.bar()["time"], shown, "from the session's start, not the oldest kept")
        self.page.keyboard.press("End")
        self.assertEqual(self.page.evaluate("clock"), {"mode": "live"})

    def test_the_overview_box_is_the_zoomed_in_strips_range(self):
        """The bar's long strip shows the whole recording while it is at most
        8 windows long, else 8 windows of it, placed by the window as a
        minimap's box is; its box is the zoomed-in strip's range, the
        Timeline's window: in the Tree view, and as the brush in the
        Timeline view. Live, the box ends at the strip's right edge. A drag
        of the box pans the window, the box under the pointer (at the
        strip's scale while it fits, the minimap's once it scrolls), the
        cursor left live, and one drag from end to end crosses the whole
        recording. Scrolling, the scrollbar under the strip shows on hover:
        its thumb is the strip's stretch, a drag of it moves the strip with
        the pointer, a press beside it brings the strip there (centred),
        and its tick is the cursor. A recording growing past 8 windows goes
        from showing it all to scrolling. The tooltip at the strip's end
        widens nothing."""
        page, drag, view = self.page, self.browser.drag, self.overview
        follow = "() => KleinWindow.set(KleinCursor.headTime(shownRecording()))"
        self.addCleanup(page.evaluate, follow)
        self.addCleanup(self.zoom_to, 30_000_000)
        y = self.browser.strip_box("bar")["y_mid"]

        for seconds, span in ((5, 30_000_000), (40, 30_000_000), (180, 30_000_000),
                              (40, 2_000_000)):
            with self.subTest(seconds=seconds, span=span):
                synth = Synthetic(self.tree, keep_us=10 ** 9)
                synth.idle(T0 + seconds * 1_000_000 - synth.t)
                self.feed(synth)
                self.zoom_to(span)
                page.evaluate(follow)
                self.browser.view("tree")
                view("live, in the Tree view")
                self.browser.view("timeline")
                v = view("live, in the Timeline view")
                bar, head = v["bar"]["ov"], T0 + seconds * 1_000_000
                self.assertEqual((bar["tMin"], bar["tMax"], bar["t1"], bar["fits"]),
                                 (T0, head, head, head - T0 <= 8 * span))
                self.assertTrue(v["tl"]["follow"])
                if head - T0 <= span:
                    continue            # the window holds the whole recording: nothing to move
                k = bar["width"] / (bar["t1"] - bar["t0"])
                per_px = 1 / k if bar["fits"] else (head - T0 - span) / (bar["width"] - span * k)
                at = mid(v["bar"]["box"])
                drag((at, y), (at - 100, y))
                after = view("dragged 100 px back")
                self.assertAlmostEqual(after["tl"]["t1"], head - 100 * per_px, delta=per_px)
                self.assertEqual(page.evaluate("clock"), {"mode": "live"})
                # One drag to the oldest crosses it all, and back.
                page.evaluate(follow)
                drag((at, y), (bar["left"] - 50, y))
                self.assertEqual(view("dragged to the oldest")["tl"]["t0"], T0)
                at = mid(self.browser.overview()["bar"]["box"])
                drag((at, y), (bar["left"] + bar["width"] + 50, y))
                self.assertEqual(view("dragged back to the head")["tl"]["t1"], head)
                if not bar["fits"]:
                    self.assert_scrollbar(head, span)
                # The tooltip at the strip's end: no sideways scroll.
                self.browser.hover_strip("bar", bar["left"] + bar["width"] - 1)
                self.assertEqual(page.evaluate(_OVERFLOW), [0, 0])
                page.mouse.move(100, 100)
                page.keyboard.press("r")
                view("zoomed to fit")

        with self.subTest("a recording growing past 8 windows"):
            synth = Synthetic(self.tree, keep_us=10 ** 9)
            synth.idle(T0 + 15_000_000 - synth.t)
            self.feed(synth)
            self.zoom_to(2_000_000)
            page.evaluate(follow)
            bar = view("7.5 windows long")["bar"]["ov"]
            self.assertEqual((bar["t0"], bar["t1"], bar["fits"]), (T0, T0 + 15_000_000, True))
            synth.idle(2_000_000)
            self.feed(synth)
            bar = view("8.5 windows long")["bar"]["ov"]
            self.assertEqual((bar["t0"], bar["t1"], bar["fits"]),
                             (T0 + 1_000_000, T0 + 17_000_000, False), "it scrolls, ending at the head")

    def assert_scrollbar(self, head, span):
        """Live at ``head``, the window ``span`` long and the strip
        scrolling: the scrollbar (shown on hover) covers the whole
        recording, its thumb the strip's stretch and its tick the cursor; a
        drag of the thumb moves the strip with the pointer, and a press
        beside it centres the strip there."""
        page, b = self.page, self.browser
        page.evaluate("() => KleinWindow.set(KleinCursor.headTime(shownRecording()))")
        self.frame()
        b.hover_strip("bar", b.strip_box("bar")["x"] + 20)
        sb = b.scrollbar(shown=True)
        ov = sb["ov"]
        kb = ov["width"] / (head - T0)
        self.assertEqual((ov["sb"]["t0"], ov["sb"]["t1"]), (T0, head))
        thumb, track = sb["thumb"], sb["track"]
        self.assertIsNotNone(thumb, "a thumb while the strip scrolls")
        self.assertAlmostEqual(thumb["left"], ov["left"] + (ov["t0"] - T0) * kb, delta=1)
        self.assertAlmostEqual(thumb["right"], ov["left"] + (ov["t1"] - T0) * kb, delta=1)
        self.assertAlmostEqual(ov["sb"]["tick"], ov["width"] - 1, delta=1, msg="the tick: the live cursor")
        ty = (track["top"] + track["bottom"]) / 2
        b.drag((mid(thumb), ty), (mid(thumb) - 100, ty))
        self.frame()
        after = b.scrollbar()["ov"]
        self.assertAlmostEqual(after["t0"], ov["t0"] - 100 / kb, delta=1.5 / kb, msg="the thumb's drag")
        self.assertEqual(page.evaluate("clock"), {"mode": "live"}, "a pan, the cursor left live")
        x = track["left"] + 10                                  # beside the thumb, near the start
        page.mouse.click(x, ty)
        self.frame()
        after = b.scrollbar()["ov"]
        self.assertEqual(after["t0"], T0, "centred at the press, held at the start")
        page.evaluate("() => KleinWindow.set(KleinCursor.headTime(shownRecording()))")
        page.mouse.move(100, 100)

    def test_shift_arrows_step_failures_and_a_pin_click_selects_it(self):
        """The synthetic tree's root fails often: a pin per failure
        (Model.failures) on both strips; the transport's failure buttons,
        failure-red, name in their tooltips the failure each goes to ("n of
        N"), and one with none that way is off. From live, Shift+← pauses on
        the last failure, its node selected and its pin emphasised on both
        strips; Shift+← and Shift+→ step on, → (a transition) leaves the
        failure, and the buttons step as the keys do. A pin's click goes to its failure, on either strip
        (on the bar's, inside its box), and the zoomed-in strip's tooltip
        names the failures in the stretch under the pointer. Shift+→ at the
        last failure does nothing. A step out of a short window brings the
        cursor two thirds along it. Nothing moves the bar. A step
        back into an earlier tree run draws its tree, then selects the
        failing node."""
        page, b = self.page, self.browser
        b.view("tree")
        self.addCleanup(b.view, "timeline")
        self.addCleanup(self.set_span, 30_000_000)
        mode_left = lambda: b.bar()["parts"]["live"]["left"]        # noqa: E731
        before = mode_left()
        synth = self.start()
        self.set_span(2_000_000)
        self.frame()
        model = Model(synth.rec.debug_dump(), page.evaluate(LAYOUTS))
        fails = model.failures()
        self.assertGreater(len(fails), 10)
        v, _x = self.assert_overview(model, synth.rec.debug_dump()["gaps"], "failures")
        self.assertEqual(mode_left(), before, "the failure buttons take no room of their own")
        n = len(fails)

        def assert_buttons(prev, nxt, what):
            """The failure buttons go to failures prev and nxt (counted from
            1), or are off with None."""
            def read(word, key, k):
                if k is None:
                    return {"disabled": True, "title": f"{word} failure {key}", "red": False}
                return {"disabled": False, "title": f"{word} failure, {k} of {len(fails)} {key}", "red": True}
            self.assertEqual(b.bar()["failures"], {"prev": read("Previous", "Shift+←", prev),
                                                   "next": read("Next", "Shift+→", nxt)}, what)

        assert_buttons(n, None, "live")
        self.assertEqual((v["bar"]["current"], v["zoomed"]["current"]), ([], []))

        def assert_on(i, what):
            """Paused on failure i: its node selected, both strips' current
            pins say so, and the buttons go to its neighbours."""
            seg, seq, t, uid = fails[i]
            self.frame()
            self.assertEqual(page.evaluate("clock"), {"mode": "paused", "seg": seg, "seq": seq}, what)
            self.assertEqual(b.selection(), {"kind": "node", "uid": uid}, what)
            assert_buttons(i if i > 0 else None, i + 2 if i + 1 < len(fails) else None, what)
            v = b.overview()
            for where in ("bar", "zoomed"):
                [(left, right)] = v[where]["current"]
                self.assertAlmostEqual((left + right) / 2, overview_x(v, t, where), delta=1, msg=what)
            return v

        self.assertTrue(b.key_acted("ArrowLeft", shift=True))
        assert_on(len(fails) - 1, "Shift+← from live")
        self.assertFalse(b.key_acted("ArrowRight", shift=True), "nothing after the last")
        self.assertTrue(b.key_acted("ArrowLeft", shift=True))
        assert_on(len(fails) - 2, "Shift+←")
        b.screenshot(SHOTS, "failure_stepped")
        self.assertTrue(b.key_acted("ArrowRight", shift=True))
        assert_on(len(fails) - 1, "Shift+→")
        self.assertTrue(b.key_acted("ArrowLeft"))
        self.frame()
        assert_buttons(n - 1, n, "off the failure")
        self.assertEqual(b.overview()["bar"]["current"], [])
        page.click(NEXT_FAILURE)
        assert_on(n - 1, "the next failure's button")
        page.click(PREV_FAILURE)
        assert_on(n - 2, "the previous failure's button")
        # A pin's click, on the bar's strip (inside its box: a click on the box).
        v = b.overview()
        i = len(fails) // 2
        page.mouse.click(round(overview_x(v, fails[i][2])), b.strip_box("bar")["y_mid"])
        assert_on(i, "a pin's click")
        # On the zoomed-in strip, a pin clear of the others: its tooltip
        # names the failures in its stretch, and a click goes there.
        v = b.overview()
        zx = [overview_x(v, t, "zoomed") for _seg, _seq, t, _uid in fails]
        zoomed = v["zoomed"]["ov"]
        j = next(k for k, x in enumerate(zx) if k != i and zoomed["left"] + 10 < x
                 < zoomed["left"] + zoomed["width"] - 10 and all(abs(x - o) > 6 for o in zx[:k] + zx[k + 1:]))
        at, y = round(zx[j]), b.strip_box("zoomed")["y_mid"]
        b.hover_strip("zoomed", at)
        tip = b.strip_tip("zoomed")["text"]
        w = (zoomed["t1"] - zoomed["t0"]) / 25
        a = zoomed["t0"] + math.floor((zoomed["t0"] + (at - zoomed["left"]) * 25 * w / zoomed["width"]
                                       - zoomed["t0"]) / w) * w
        named = [model.names[seg][uid][0] for seg, _seq, t, uid in fails if a < t <= a + w]
        words = f"{len(named)} failure{'' if len(named) == 1 else 's'}: " + ", ".join(dict.fromkeys(named))
        self.assertEqual(tip, f"{fmt_range(a, a + w, T0)}"
                              f" · {transitions(model.count_in(a, a + w))} · {words}")
        page.mouse.click(at, y)
        assert_on(j, "a pin's click on the zoomed-in strip")
        # Paused on its failure, the cursor is on the pin: the flag, in the
        # tick row under the band, says the time and covers no pin.
        flag, v = b.flag(), b.overview()
        self.assertEqual((flag["text"], flag["view"]), (fmt_elapsed(fails[j][2] - T0), "tree"))
        for pin in v["zoomed"]["pinBoxes"]:
            self.assertFalse(pin["bottom"] > flag["box"]["top"] + 0.5 and pin["left"] < flag["box"]["right"]
                             and pin["right"] > flag["box"]["left"], f"the flag covers a pin: {pin}")
        page.mouse.move(100, 100)
        i = j
        # A 200 ms window ending well after the cursor: a step out of it
        # brings the cursor two thirds along it.
        page.evaluate("() => KleinWindow.set(KleinWindow.get().t1, 200000)")
        self.frame()
        self.assertLess(fails[i][2], page.evaluate("KleinWindow.get().t0"))
        self.assertTrue(b.key_acted("ArrowLeft", shift=True))
        assert_on(i - 1, "stepped out of the window")
        self.assertEqual(page.evaluate("KleinWindow.get()")["t1"], round(fails[i - 1][2] + 200_000 / 3))
        self.assertEqual(mode_left(), before, "nothing moves the bar")
        # A new tree run (the tree loaded again: new node ids): from live,
        # Shift+← steps back across it to the earlier run's last failure,
        # whose tree is drawn first, then its node selected.
        def reloaded(node):
            return {**node, "id": f"{node['id']}-2", "children": [reloaded(c) for c in node["children"]]}
        synth.rec.begin_segment(layout(tree=reloaded(self.tree), uids=names(self.tree), generation=2),
                                synth.t, bytes(synth.layout.size))
        synth.grow(300)
        self.feed(synth)
        b.go_live()
        model = Model(synth.rec.debug_dump(), page.evaluate(LAYOUTS))
        fails = model.failures()
        first_run = synth.rec.segments[0].id
        last = max(k for k, f in enumerate(fails) if f[0] == first_run)
        self.assertLess(last, len(fails) - 1, "the new run fails too")
        for _ in range(len(fails) - last):
            self.assertTrue(b.key_acted("ArrowLeft", shift=True))
        assert_on(last, "back across a tree run")
        b.go_live()

    def test_a_whole_dropped_segment_is_marked_too(self):
        """Eviction dropping an ended segment, and nothing of the next one;
        the times still count from the dropped segment's begin, also after
        a reconnect (its fresh backfill says where the session started)."""
        synth = self.start()
        synth.restart()
        synth.grow(10)
        synth.idle(KEEP_US)                     # the first segment ends before the cutoff
        self.assertEqual([s.id for s in synth.rec.segments], [1])
        self.assertEqual(synth.rec.segments[0].t_start, synth.rec.segments[0].t_begin)
        self.feed(synth)
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        self.assertEqual(self.log_view()["dropped"], self.expected_note(synth))
        self.assert_log_times(synth, "the first segment dropped")
        self.browser.feed(backfill_frames("robot", "synthetic", synth.rec))
        self.frame()
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        self.assert_log_times(synth, "after a reconnect")

    def test_a_paused_cursor_on_a_dropped_record_is_clamped(self):
        synth = self.start()
        self.page.evaluate("() => seek(KleinCursor.pause(0, 101))")     # just after record 100
        view = self.log_view()
        self.assertIn([0, 100], [r["key"] for r in view["rows"] if r["selected"]])
        self.assertFalse(self.page.is_visible("#bb-empty"), "a kept blackboard sample shows")
        self.assertEqual(self.page.evaluate("document.querySelectorAll('#banner-stack [data-key=\"evicted\"]').length"), 0)

        synth.grow(3000)
        start = synth.rec.segments[0].start_seq
        self.assertGreater(start, 101, "record 100 was evicted")
        self.feed(synth)
        clock = self.page.evaluate("clock")
        self.assertEqual(clock, {"mode": "paused", "seg": 0, "seq": start + 1},
                         "paused just after the oldest kept record")
        view = self.log_view()
        self.assertEqual([r["key"] for r in view["rows"] if r["selected"]], [[0, start]],
                         "its Log row is selected and in view")
        self.assertAlmostEqual(view["droppedTop"], 0, delta=1, msg="under the dropped line")
        pill = self.page.evaluate("""() => { const b = document.querySelector('#banner-stack [data-key="evicted"]');
            return b && b.querySelector('.banner-text').textContent; }""")
        self.assertEqual(pill, f"Older than the kept {fmt_span(synth.rec.head - synth.rec.t_min)}: "
                               "moved to the oldest kept transition")
        # Its blackboard was cut at the exact cutoff, after that record: dropped.
        self.assertEqual(self.page.text_content("#bb-empty"),
                         "Blackboard history dropped")
        bar = self.browser.bar()
        self.assertEqual((bar["mode"], bar["pastEdge"]), ("past", True))
        self.browser.screenshot(SHOTS, "clamped_cursor_pill")
        # Once clamped, the cursor stays put: no second notice as more is dropped
        # while it is still kept.
        self.page.evaluate("() => hideBanner('evicted')")
        synth.grow(10)
        self.feed(synth)
        self.assertEqual(self.page.evaluate("clock"), clock)
        self.assertEqual(self.page.evaluate("document.querySelectorAll('#banner-stack [data-key=\"evicted\"]').length"), 0)


class ManyRecordsTest(_EvictionCase):
    """Recordings built in the page (``_SYNTH_JS``), too big to draw or list
    whole. Its busy Timeline check is timed, so the class runs alone
    (``ALONE`` in tests/run.py)."""

    def test_a_busy_live_timeline_still_reaches_the_head(self):
        """Following live, a window of 20k records (the most bars are drawn
        for) is rebuilt only as often as it can afford; a head that moves
        while a rebuild waits is still drawn (the wait's timer), with no
        further frame to ask for it."""
        uids = sorted(names(self.tree))
        self.page.evaluate("(tree) => { window.__synthTree = tree; }", self.tree)
        self.page.evaluate(_SYNTH_JS, [40_000, uids])       # 4 s at 10k/s
        self.frame()                            # rendered: the window is there to zoom
        self.zoom_to(2_000_000)                 # 20k records in the window
        self.frame()
        head = 1_759_300_000_000_000 + 3_000_000           # 3 s in: the window full
        # Nothing else renders from here on (the mock's status frames would).
        self.page.evaluate("() => { window.__requestRender = requestRender; requestRender = () => {}; }")
        self.addCleanup(self.page.evaluate, "() => { requestRender = window.__requestRender; }")
        # Two head moves in one task: the second lands inside the first's wait.
        drawn = self.page.evaluate("""(head) => {
            for (const dt of [0, 5e5]) {
                recordingStore.ingest({ type: 'head', seg: 0, t: head + dt,
                                        bytes: [0, 0], capped: [] });
                render();
            }
            const d = KleinTimeline.debug();
            return [d.t1, d.barsT1]; }""", head)
        self.assertEqual(drawn[0], head + 500_000, "the window follows the head")
        self.assertNotEqual(drawn[1], head + 500_000, "the bars wait their turn")
        # Generous: the wait is 8x a rebuild, which a loaded machine slows.
        self.page.wait_for_function(f"KleinTimeline.debug().barsT1 === {head + 500_000}",
                                    timeout=20000)

    def test_a_window_with_too_many_records_asks_to_zoom_in(self):
        """300k records in the default 30 s window: no bars, a note instead,
        while the axis and the playhead work; at 2 s (20k) the bars return."""
        uids = sorted(names(self.tree))
        self.page.evaluate("(tree) => { window.__synthTree = tree; }", self.tree)
        self.page.evaluate(_SYNTH_JS, [300_000, uids])      # 30 s at 10k/s
        self.page.evaluate("() => seek(KleinCursor.pause(0, 150001))")
        self.zoom_to(30_000_000)
        self.frame()
        read = """() => ({ note: document.getElementById('tl-too-many').hidden ? null
                                : document.getElementById('tl-too-many').textContent,
                         shapes: document.querySelectorAll('#tl-rows i').length,
                         ticks: document.querySelectorAll('#tl-ruler-track .tl-tick').length,
                         playhead: !document.getElementById('tl-playhead').hidden,
                         span: KleinTimeline.debug().span })"""
        wide = self.page.evaluate(read)
        self.assertEqual(wide["span"], 30_000_000)
        self.assertTrue(wide["note"].startswith("Zoom in to see bars: "), wide["note"])
        self.assertEqual(wide["shapes"], 0)
        self.assertGreater(wide["ticks"], 3)
        self.assertTrue(wide["playhead"])
        self.browser.screenshot(SHOTS, "timeline_zoom_in_to_see_bars")
        self.zoom_to(2_000_000)
        self.frame()
        narrow = self.page.evaluate(read)
        self.assertEqual(narrow["span"], 2_000_000)
        self.assertIsNone(narrow["note"])
        self.assertGreater(narrow["shapes"], 100)
        self.assertTrue(narrow["playhead"])

    def test_two_million_rows_scroll_end_to_end(self):
        n = 2_000_000
        uids = sorted(names(self.tree))
        self.page.evaluate("(tree) => { window.__synthTree = tree; }", self.tree)
        self.page.evaluate(_SYNTH_JS, [n, uids])
        self.page.wait_for_function("document.querySelectorAll('#log-rows .log-row:not([hidden])').length > 0")
        self.page.evaluate("() => KleinWindow.fit()")       # the Log lists the window: make it everything
        self.frame()
        spacer = self.page.evaluate("document.getElementById('log-rows').offsetHeight")
        self.assertLessEqual(spacer, 10_000_000, "the spacer stays under browser limits")
        self.assertLess(spacer, n * ROW)
        # Bottom: the newest row is the last one in view, flush with the bottom.
        self.page.evaluate("() => { const b = document.getElementById('log-body'); b.scrollTop = b.scrollHeight; }")
        view = self.log_view()
        self.assertEqual(view["rows"][-1]["key"], [0, n - 1])
        body_bottom = self.page.evaluate("document.getElementById('log-body').getBoundingClientRect().bottom")
        self.assertAlmostEqual(view["rows"][-1]["bottom"], body_bottom, delta=2)
        # Consecutive rows in view, 20 px apart.
        seqs = [r["key"][1] for r in view["rows"]]
        self.assertEqual(seqs, list(range(seqs[0], seqs[0] + len(seqs))))
        # Halfway down the scrollbar: about halfway down the rows.
        self.page.evaluate("() => { const b = document.getElementById('log-body');"
                           " b.scrollTop = (b.scrollHeight - b.clientHeight) / 2; }")
        middle = self.log_view()["rows"][0]["key"][1]
        self.assertAlmostEqual(middle, n / 2, delta=50)
        # Top: the first row under the head.
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        self.assertEqual(self.log_view()["rows"][0]["key"], [0, 0])
        # A cursor far down (a Timeline seek, say) reveals and selects its row.
        self.page.evaluate("() => seek(KleinCursor.pause(0, 1500001))")
        view = self.log_view()
        self.assertIn([0, 1500000], [r["key"] for r in view["rows"] if r["selected"]])
        # ↑ steps to the row above, still in view.
        self.page.keyboard.press("ArrowUp")
        view = self.log_view()
        self.assertIn([0, 1499999], [r["key"] for r in view["rows"] if r["selected"]])
        # From the top to a row near the end: the overscan rows below it must
        # not grow the scroll range (that would change the scale).
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        height = self.page.evaluate("document.getElementById('log-body').scrollHeight")
        self.page.evaluate(f"() => seek(KleinCursor.pause(0, {n - 5 + 1}))")
        view = self.log_view()
        self.assertIn([0, n - 5], [r["key"] for r in view["rows"] if r["selected"]])
        seqs = [r["key"][1] for r in view["rows"]]
        self.assertEqual(seqs, list(range(seqs[0], seqs[0] + len(seqs))))
        self.assertEqual(self.page.evaluate("document.getElementById('log-body').scrollHeight"),
                         height)


if __name__ == "__main__":
    unittest.main()

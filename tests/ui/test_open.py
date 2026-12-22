"""Opening a file: ``klein-bt --open-log FILE.btlog``.

The gateway runs with no robot on the t11 FileLogger2 fixture, copied next to
a ``.bb.jsonl`` sidecar (``tests.helpers.t11_sidecar``), and the dashboard is
checked in a real browser against the file itself, read by the harness's
independent reader, and against Python's ``state_at`` on the same file:

* the bar's mode says File and the rail's recorder shows a file icon, the
  file's name in its tooltip, with no warning;
* the Log lists exactly the file's records (time, node, from → to), their
  times in seconds from the file's start;
* every position a stepped cursor reaches shows Python's state on the cards,
  the sidecar's values on the blackboard panel, and the static change mark
  on exactly the keys changed within a sample; the board with no lines
  (DoorClosed::7) shows "—"; the cursor flag reads the position from the
  file's start; the file opens paused at its first moment, ▶ ready; Home goes to the file's first moment (Python's state there), and
  Esc and End return to the file's last state, where ▶ is off (nothing to
  pause); the mode stays File throughout and nothing in the bar moves;
* the Timeline's window, longer than the file, ends at the file's end, its
  start edge marked; the inspector opens in the right
  column under the tree map and leaves the Timeline as it was.

A file opened without its sidecar is checked in ``test_save_ui``. Skipped when
Playwright is missing.
"""
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from klein.recording import decode_state
from tests.harness import btlog_ref
from tests.make_vectors.reference import BB_SAMPLE, Model, fmt_elapsed, fmt_log, fmt_range, transitions
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.probes.page import BACK_TO_LIVE, BOARDS, NO_FAILURES
from tests.helpers import T11_BOARDS, T11_SIDECAR, css_px, opened, sidecar_at, t11_sidecar
from tests.ui import LAYOUTS, DashboardCase, mid, overview_span, overview_t

SHOTS = "open"                      # screenshot group (KLEIN_SHOTS=1)
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
T11 = FIXTURES / "t11_filelogger2.btlog"
PICKLOCK = 11

# The cursor and the blackboard panel at it (BOARDS), in one task.
_READ_VIEW = """() => {
  const pos = KleinCursor.cursorPos(clock, performance.now(), shownRecording());
  return { pos, ...(""" + BOARDS + """)() };
}"""

# Every Log row, as the Log computes it (the DOM holds only the rows in view).
_ALL_ROWS = """() => { const rows = KleinRecording.logRows(shownRecording());
  return Array.from({length: rows.count}, (_, i) => { const r = rows.at(i);
    return [r.seg, r.seq, r.t, r.uid, r.from, r.to]; }); }"""

STATUS = {0: "IDLE", 1: "RUNNING", 2: "SUCCESS", 3: "FAILURE", 4: "SKIPPED"}


class OpenFileTest(DashboardCase):
    ROBOT = None

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="klein-open-"))
        cls.addClassCleanup(shutil.rmtree, cls.dir, ignore_errors=True)
        cls.path = cls.dir / T11.name
        shutil.copyfile(T11, cls.path)
        cls.ref = btlog_ref.read(T11)
        cls.records = btlog_ref.absolute(cls.ref)
        cls.first = cls.ref.first_timestamp_us
        cls.end = max(cls.records[-1][0], cls.first + max(line["t"] for line in T11_SIDECAR))
        (cls.dir / "t11_filelogger2.bb.jsonl").write_text(t11_sidecar(cls.first))
        cls.segment = opened(cls.path).recording.segments[0]       # as Python loads it
        cls.uids = cls.segment.layout.uids
        super().setUpClass()
        cls.browser.view("timeline")            # the Log is the Timeline view's
        cls.page.wait_for_function("KleinLog.debugRows().count > 0")
        cls.frame()
        cls.opened = cls.read_view()                         # before any test moves it
        cls.opened_play = [cls.page.get_attribute("#tr-play", "aria-label"),
                           cls.page.is_disabled("#tr-play")]
        cls.browser.screenshot(SHOTS, "opened_log")

    def setUp(self):
        self.browser.view("timeline")

    @classmethod
    def make_gateway(cls, robot_port):
        # --robot-port names nothing: with --open-log klein never talks to a robot.
        return GatewayProbe(robot_port, extra_args=["--open-log", str(cls.path)])

    @classmethod
    def read_view(cls):
        """The cursor, the blackboard panel at it (``_READ_VIEW``) and the
        bar's ``state``: its mode, the time shown, the live box's state and
        whether the past's edge shows."""
        view = cls.page.evaluate(_READ_VIEW)
        bar = cls.browser.bar()
        return {**view, "state": [bar["mode"], bar["time"], bar["live"]["state"], bar["pastEdge"]]}

    def view(self):
        self.frame()
        return self.read_view()

    def bar_lefts(self):
        """Where the bar's live box, window length and overview start:
        nothing moves while the file plays."""
        parts = self.browser.bar()["parts"]
        return [parts[name]["left"] for name in ("live", "span", "overview")]

    def clock(self, view):
        """The time shown at the cursor (the cursor flag's): the position
        from the file's first timestamp (the session's start)."""
        return fmt_elapsed(view['pos']['t'] - self.first)

    def assert_view_at(self, view):
        """Cards = Python's state at the cursor; panel = the sidecar's values."""
        pos = view["pos"]
        seq, t = pos["seq"], pos["t"]
        want = decode_state(self.segment.state_at_seq(seq), self.uids)
        self.assertEqual(self.browser.state(), want, f"cards at seq {seq}")
        if self.segment.seq_at_time(t) == seq:      # not inside a burst sharing one µs
            self.assertEqual(self.segment.state_at(t), self.segment.state_at_seq(seq))
        boards = sidecar_at(T11_SIDECAR, t - self.first, T11_BOARDS)
        self.assertEqual(view["boards"], self.browser.value_summaries(boards),
                         f"panel at +{t - self.first} us")
        self.assertEqual(view["counts"]["DoorClosed::7"], "—")
        # Paused, every key changed within a sample (the first sample is
        # no change; none streams) holds the static mark.
        at = t - self.first
        fresh = set() if pos["live"] else {
            ("MainTree", line["key"]) for line in T11_SIDECAR
            if 0 < line["t"] <= at and at - line["t"] < BB_SAMPLE
            and line["key"] in boards["MainTree"]}
        self.assertEqual({tuple(m) for m in view["marked"]}, fresh, f"marks at +{at} us")

    # -- the mode and the recorder ---------------------------------------- #
    def test_the_mode_says_file_and_the_recorder_names_it_and_nothing_warns(self):
        r, bar = self.browser.recorder(), self.browser.bar()
        span = (self.end - self.first) // 1_000_000
        for named in (T11.name, f"0:{span:02d}", str(len(self.records))):      # the file, its length
            self.assertIn(named, r["title"])                                    # and its transitions
        self.assertEqual((r["state"], r["mark"], r["red"], r["save"]["shown"]),
                         ("file", "icon", False, False))
        self.assertEqual(r["rows"][1], css_px("--ctl"), "the Save row blank but kept")
        at_end = self.view()["pos"]["live"]
        self.assertEqual((bar["mode"], bar["live"]["state"], bar["live"]["word"]),
                         ("file", *(("end", "End") if at_end else ("go-end", "Go to end"))))
        self.assertEqual(self.browser.banners(), [])

    def test_the_overview_spans_the_file(self):
        """The bar's strip runs from the file's first timestamp to its last
        record (or its sidecar's last line, if later), the whole file
        whatever the window (it is never longer than 8 windows), nothing
        marked on it
        (one tree run, no gaps; the file's root never fails: no pins, and
        both failure buttons are off); at the file's end, its box (the
        window) and the zoomed-in strip end there with the cursor's line.
        The zoomed-in strip's ticks count from the file's start, and the
        tooltip states the stretch from the file's start too, then the
        file's length."""
        self.browser.go_live()
        model = Model({"segments": [{"id": 0, "t_begin": self.first, "start_seq": 0,
                                     "head_seq": len(self.records), "layout_id": 1}],
                       "records": [list(r) for r in self.records]}, self.page.evaluate(LAYOUTS))
        self.frame()
        v, x = self.assert_overview(model, [], "the file")
        self.assert_box(v, "the file")
        bar, zoomed = v["bar"]["ov"], v["zoomed"]["ov"]
        end = max(self.records[-1][0], self.first + max(line["t"] for line in T11_SIDECAR))
        self.assertEqual((bar["tMin"], bar["tMax"], bar["end"]), (self.first, end, end))
        self.assertEqual((bar["t0"], bar["t1"], bar["fits"]), (self.first, end, True), "the whole file")
        self.assertEqual((v["bar"]["gaps"], v["bar"]["runs"], v["bar"]["pins"]), ([], [], []))
        self.assertEqual(model.failures(), [])
        self.assertEqual(self.browser.bar()["failures"], NO_FAILURES)
        self.assertAlmostEqual(mid(v["zoomed"]["cursor"]), zoomed["left"] + zoomed["width"], delta=1)
        ticks = v["zoomed"]["ticks"]
        self.assertTrue(ticks)
        self.assertEqual(len(set(ticks)), len(ticks), "none before the file starts (each would read 0:00)")
        z0, z1 = ((t - self.first) / 1e6 for t in overview_span(v, "zoomed"))
        for tick in ticks:                  # m:ss(.s) from the file's start, inside the strip (rules §7.6)
            s = sum(float(part) * 60 ** i for i, part in enumerate(reversed(tick.split(":"))))
            self.assertTrue(z0 - 0.05 <= s <= z1 + 0.05, (tick, z0, z1))
        at = round(x((self.first + end) / 2))
        self.browser.hover_strip("bar", at)
        t0, t1 = overview_span(v)
        w = (t1 - t0) / 50
        a = t0 + math.floor((overview_t(v, at) - t0) / w) * w
        self.assertEqual(self.browser.strip_tip("bar")["text"],
                         f"{fmt_range(a, a + w, self.first)} · {transitions(model.count_in(a, a + w))}"
                         f" · {fmt_elapsed(end - self.first)} recorded")
        # A window much shorter than the file: the strip still shows it all.
        self.set_span(200_000)
        self.addCleanup(self.set_span, 30_000_000)
        v = self.overview("a 200 ms window")
        self.assertGreater(end - self.first, 8 * 200_000)
        self.assertEqual((v["bar"]["ov"]["t0"], v["bar"]["ov"]["t1"], v["bar"]["ov"]["fits"]),
                         (self.first, end, True), "an opened file always fills the strip")

    # -- the Log --------------------------------------------------------- #
    def test_the_log_lists_exactly_the_files_records(self):
        rows = self.page.evaluate(_ALL_ROWS)
        self.assertEqual(len(rows), len(self.records))
        state = btlog_ref.replay([], btlog_ref.tree_uids(self.ref.xml))
        for i, ((seg, seq, t, uid, frm, to), (ft, fuid, fst)) in enumerate(
                zip(rows, self.records)):
            before = btlog_ref.decode(state)[fuid]["status"]
            self.assertEqual((seg, seq, t, uid, frm, to),
                             (0, i, ft, fuid, before, STATUS[fst]), f"row {i}")
            btlog_ref.apply(state, fuid, fst)
        # The rows in view say their time from the file's start (rules §7.5).
        self.browser.view("timeline")
        self.addCleanup(self.browser.view, "tree")
        shown = self.browser.rows_in_view()["log"]
        self.assertTrue(shown)
        for row in shown:
            self.assertEqual(row["time"], fmt_log(self.records[row["seq"]][0] - self.first), row)
        # A window the reader moves (no frame arrives from a file) lists
        # its rows at once, its count the rows inside it.
        t0, t1 = self.first + 2_000_000, self.first + 3_000_000
        self.page.evaluate("([t1, span]) => KleinWindow.set(t1, span)", [t1, t1 - t0])
        self.addCleanup(self.page.evaluate, "() => KleinWindow.fit()")
        self.frame()
        inside = sum(t0 <= t <= t1 for t, _uid, _st in self.records)
        self.assertEqual(self.page.text_content("#log-count"), str(inside))

    # -- a stepped cursor ------------------------------------------------ #
    def test_a_stepped_cursor_shows_python_state_at_every_position(self):
        # Opened: paused at the file's first moment, ▶ ready.
        view = self.opened
        self.assertEqual((view["pos"]["t"], view["pos"]["live"], view["pos"]["mode"]),
                         (self.segment.t_start, False, "paused"))
        self.assertEqual(view["state"], ["file", self.clock(view), "go-end", False])
        self.assertEqual(self.opened_play, ["Play", False])
        self.browser.go_live()
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        self.frame()
        self.browser.click_log_row(0)
        self.browser.clear_selection()              # the row's node: so Esc goes live, below
        view = self.view()
        self.assertEqual(view["pos"]["seq"], 1)
        self.assertEqual(view["state"], ["file", self.clock(view), "go-end", False],
                         "a file has no live and no past: Go to end, no edge")
        bar = self.bar_lefts()
        seen = []
        while not seen or view["pos"]["seq"] != seen[-1]:   # the last row: it stays put
            seen.append(view["pos"]["seq"])
            self.assert_view_at(view)
            self.assertEqual(view["state"], ["file", self.clock(view), "go-end", False])
            self.browser.key("ArrowDown")
            view = self.view()
        self.assertEqual(seen, list(range(1, len(self.records) + 1)))
        self.assertEqual(self.bar_lefts(), bar, "nothing in the bar moved")
        # Home: the file's first moment, Python's state_at there.
        self.browser.key("Home")
        view = self.view()
        self.assertEqual((view["pos"]["seq"], view["pos"]["t"], view["pos"]["live"]),
                         (self.segment.seq_at_time(self.segment.t_start), self.segment.t_start,
                          False))
        self.assert_view_at(view)
        # A switch of views or a filter edit keeps the paused cursor playable:
        # a file sends no frames, so nothing else would tell the transport it
        # isn't live.
        for edit in ("views", "filter"):
            if edit == "views":
                self.browser.view("tree")
                self.browser.view("timeline")
            else:
                self.browser.search("x")
                self.browser.search("")
            self.page.click("#tr-play")
            self.page.wait_for_function(
                "document.getElementById('tr-play').getAttribute('aria-label') === 'Pause'",
                timeout=3000)
            self.page.click("#tr-play")
        # Back to the end (Esc, End, Go to end): "live" is the file's last
        # state, where the live box reads End and does nothing.
        for how in ("Escape", "End", "Go to end"):
            if how != "Escape":                     # (Esc: from Home)
                self.page.click("#tr-prev")         # from the end: the last row
                self.assertEqual(self.view()["pos"]["seq"], len(self.records))
                self.assertFalse(self.view()["pos"]["live"])
            if how == "Go to end":
                self.page.click(BACK_TO_LIVE)
            else:
                self.browser.key(how)
            view = self.view()
            self.assertTrue(view["pos"]["live"], how)
            self.assertEqual(view["pos"]["seq"], len(self.records), how)
            self.assertEqual(view["state"], ["file", self.clock(view), "end", False], how)
            live = self.browser.bar()["live"]
            self.assertEqual((live["word"], live["title"]), ("End", f"No robot — viewing {T11.name}"))
            self.assert_view_at(view)
        self.assertEqual(self.bar_lefts(), bar, "nothing in the bar moved")
        # At the end nothing advances, so nothing pauses: ▶ is off, Space does
        # nothing and is left to the browser.
        self.assertTrue(self.page.is_disabled("#tr-play"))
        self.assertFalse(self.browser.key_acted(" "), "Space at the end: nothing to do")
        self.assertTrue(self.view()["pos"]["live"])

    def test_opening_the_inspector_keeps_the_timeline(self):
        # The inspector docks at the map pane's right edge, under the search
        # field and down to the Timeline, the map beside it: the Timeline
        # keeps its width and its ticks their places.
        ticks = """() => { const t = document.getElementById('tl-ruler-track').getBoundingClientRect();
          return [...document.querySelectorAll('.tl-tick')]
            .map(e => (e.getBoundingClientRect().left - t.left) / t.width); }"""
        width = "() => document.getElementById('tl-ruler-track').offsetWidth"
        before = None
        for _ in range(50):                 # until two frames agree: laid out
            if before == (before := self.page.evaluate(ticks)):
                break
            self.frame()
        self.assertTrue(before, "no ticks")
        start = self.page.evaluate(width)
        try:
            self.browser.select(PICKLOCK)
            self.frame()
            inspector, tm = self.browser.inspector()["box"], self.browser.treemap()
            pane, search = tm["pane"], self.page.locator("#find").bounding_box()
            self.assertAlmostEqual(inspector["right"], pane["right"], delta=1, msg="at the pane's right edge")
            self.assertAlmostEqual(inspector["bottom"], pane["bottom"], delta=1, msg="down to the Timeline")
            self.assertGreaterEqual(inspector["top"], search["y"] + search["height"], "under the search")
            self.assertLessEqual(tm["box"]["left"] + tm["box"]["width"], inspector["left"] + 1,
                                 "the map beside it")
            self.assertEqual(self.page.evaluate(width), start)
            self.assertEqual(self.page.evaluate(ticks), before)
            # The 9 s file opens with the window fitted to it, the whole file.
            fitted = self.page.evaluate("() => KleinWindow.get()")
            head = self.page.evaluate("() => KleinCursor.headTime(shownRecording())")
            self.assertEqual((fitted["t0"], fitted["t1"]), (self.first, head), "fitted to the file")
            self.addCleanup(self.set_span, fitted["span"])
            # In a 30 s window: it ends at the file's end, its start marked.
            self.set_span(30_000_000)
            self.assertEqual(self.assert_timeline_starts(what="an opened file")["tMin"], self.first)
            # A window the reader moves (no frame comes from a file): the
            # strip and its facts follow at once.
            self.set_span(200_000)
            self.frame()
            w = self.page.evaluate("() => KleinWindow.get()")
            strip = self.browser.inspector()["strip"]
            self.assertEqual((strip["t0"], strip["t1"]), (w["t0"], w["t1"]), "the strip is the window")
        finally:
            self.browser.clear_selection()
            self.frame()


if __name__ == "__main__":
    unittest.main()

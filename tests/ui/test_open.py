"""Opening a file: ``klein-bt --open-log FILE.btlog``.

The gateway runs with no robot on the t11 FileLogger2 fixture, copied next to
a ``.bb.jsonl`` sidecar (``tests.helpers.t11_sidecar``), and the dashboard is
checked in a real browser against the file itself, read by the harness's
independent reader, and against Python's ``state_at`` on the same file:

* the bar's mode says File and the rail's recorder shows a file icon, the
  file's name in its tooltip, with no warning;
* the Log lists exactly the file's records (time, node, from → to);
* every position a stepped cursor reaches shows Python's state on the cards,
  the sidecar's values on the blackboard panel, and the static change mark
  on exactly the keys changed within a sample; the board with no lines
  (DoorClosed::7) shows "—"; the clock reads the position over the file's
  length; the file opens paused at its first moment, ▶ ready; Home goes to the file's first moment (Python's state there), and
  Esc and End return to the file's last state, where ▶ is off (nothing to
  pause); the mode stays File throughout and nothing in the bar moves;
* the Timeline's window, longer than the file, ends at the file's end, its
  start edge marked "Recording starts"; the inspector narrowing it redraws
  it, though a file sends nothing more;
* hovering every key row and card links exactly what the layout's bindings
  name.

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
from tests.harness.model import BB_SAMPLE, Model, fmt_file, transitions
from tests.harness.probes import GatewayProbe
from tests.helpers import T11_BOARDS, T11_SIDECAR, opened, sidecar_at, t11_sidecar
from tests.ui import LAYOUTS, DashboardCase, mid, overview_span, overview_t

SHOTS = "open"                      # screenshot group (KLEIN_SHOTS=1)
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
T11 = FIXTURES / "t11_filelogger2.btlog"
PICKLOCK = 11

# The cursor and what the page shows for it, in one task.
_READ_VIEW = """() => {
  const rec = shownRecording();
  const pos = KleinCursor.cursorPos(clock, performance.now(), rec);
  const boards = {}, counts = {}, marked = [];
  for (const [name, g] of Object.entries(bbGroupEls)) {
    boards[name] = {};
    for (const [key, row] of Object.entries(g.rows)) {
      boards[name][key] = row.value.textContent;
      if (row.row.classList.contains('bb-mark')) marked.push([name, key]);
    }
    counts[name] = g.count.textContent;
  }
  const empty = document.getElementById('bb-empty');
  return { pos, boards, counts, empty: empty.hidden ? null : empty.textContent, marked,
           state: [document.getElementById('tr-mode').dataset.mode,
                   document.getElementById('tr-clock').textContent,
                   document.getElementById('tr-jump').getClientRects().length > 0,
                   getComputedStyle(document.getElementById('past-edge')).display !== 'none'] };
}"""

# Where each part of the bar starts: nothing moves while the file plays.
_BAR = """() => ['tr-mode', 'tr-clock', 'overview'].map(id =>
  document.getElementById(id).getBoundingClientRect().left)"""

# Every Log row, as the Log computes it (the DOM holds only the rows in view).
_ALL_ROWS = """() => { const rows = KleinRecording.logRows(shownRecording());
  return Array.from({length: rows.count}, (_, i) => { const r = rows.at(i);
    return [r.seg, r.seq, r.t, r.uid, r.from, r.to]; }); }"""

_RECORDER = """() => ({ text: document.getElementById('rec-info').title,
  state: document.getElementById('recorder').dataset.state,
  icon: !!document.querySelector('#rec-mark svg.icon'),
  length: document.getElementById('rec-len').textContent,
  save: document.getElementById('rec-save').getClientRects().length > 0,
  rows: ['rec-mark', 'rec-len', 'rec-save-slot'].map(id =>
    document.getElementById(id).getBoundingClientRect().height),
  mode: document.getElementById('tr-mode').dataset.mode,
  word: document.getElementById('tr-mode-word').textContent,
  detail: document.getElementById('tr-mode-word').title,
  banners: [...document.querySelectorAll('#banner-stack [data-key]')].map(b => b.dataset.key) })"""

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
        cls.opened = cls.page.evaluate(_READ_VIEW)          # before any test moves it
        cls.opened_play = [cls.page.get_attribute("#tr-play", "aria-label"),
                           cls.page.is_disabled("#tr-play")]
        cls.browser.screenshot(SHOTS, "opened_log")

    def setUp(self):
        self.browser.view("timeline")

    @classmethod
    def make_gateway(cls, robot_port):
        # --robot-port names nothing: with --open-log klein never talks to a robot.
        return GatewayProbe(robot_port, extra_args=["--open-log", str(cls.path)])

    def view(self):
        self.frame()
        return self.page.evaluate(_READ_VIEW)

    def clock(self, view):
        """The bar's clock at the cursor: the position over the file's
        length, from its first timestamp to its last moment (the last record
        or the sidecar's last line)."""
        return f"{fmt_file(view['pos']['t'] - self.first)} / {fmt_file(self.end - self.first)}"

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
        r = self.page.evaluate(_RECORDER)
        span = (self.end - self.first) // 1_000_000
        self.assertEqual(r["text"], f"{T11.name} · 0:{span:02d} · {len(self.records)} transitions")
        self.assertEqual((r["state"], r["icon"], r["length"], r["save"]), ("file", True, "", False))
        self.assertEqual(r["rows"], [16, 16, 24], "the length and Save rows blank but kept")
        self.assertEqual((r["mode"], r["word"]), ("file", "File"))
        self.assertEqual(r["detail"], f"No robot — viewing {T11.name}")
        self.assertEqual(r["banners"], [])

    def test_the_overview_spans_the_file(self):
        """The bar's strip runs from the file's first timestamp to its last
        record (or its sidecar's last line, if later), nothing marked on it
        (one tree run, no gaps; the file's root never fails: no pins, and
        the stepper counts no failure); at the file's end, its box (the
        window) and the zoomed-in strip end there with the cursor's line.
        The zoomed-in strip's ticks count from the file's start, and the
        tooltip states the stretch from the file's start too."""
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
        self.assertEqual((v["bar"]["gaps"], v["bar"]["runs"], v["bar"]["pins"]), ([], [], []))
        self.assertEqual(model.failures(), [])
        self.assertTrue(self.page.evaluate("document.getElementById('tr-steps').classList.contains('none')"))
        self.assertAlmostEqual(mid(v["zoomed"]["cursor"]), zoomed["left"] + zoomed["width"], delta=1)
        ticks = v["zoomed"]["ticks"]
        self.assertTrue(ticks and ticks[0] in ("0:00", "0:01", "0:02", "0:05"), ticks)
        self.assertEqual(len(set(ticks)), len(ticks), "none before the file starts")
        strip = self.page.locator("#overview .ov-strip").bounding_box()
        at = round(x((self.first + end) / 2))
        self.page.mouse.move(at, strip["y"] + strip["height"] / 2)
        self.page.wait_for_function("!document.querySelector('#overview .ov-tip').hidden", timeout=3000)
        t0, t1 = overview_span(v)
        w = (t1 - t0) / 50
        a = t0 + math.floor((overview_t(v, at) - t0) / w) * w
        self.assertEqual(self.page.text_content("#overview .ov-tip"),
                         f"{fmt_file(a - self.first)} – {fmt_file(a + w - self.first)}"
                         f" · {transitions(model.count_in(a, a + w))}")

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

    # -- a stepped cursor ------------------------------------------------ #
    def test_a_stepped_cursor_shows_python_state_at_every_position(self):
        # Opened: paused at the file's first moment, ▶ ready.
        view = self.opened
        self.assertEqual((view["pos"]["t"], view["pos"]["live"], view["pos"]["mode"]),
                         (self.segment.t_start, False, "paused"))
        self.assertEqual(view["state"], ["file", self.clock(view), False, False])
        self.assertEqual(self.opened_play, ["Play", False])
        self.browser.go_live()
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        self.frame()
        self.page.click('#log-rows .log-row[data-seq="0"]:not([hidden])')
        view = self.view()
        self.assertEqual(view["pos"]["seq"], 1)
        self.assertEqual(view["state"], ["file", self.clock(view), False, False],
                         "a file has no live and no past: File, no Go live, no edge")
        bar = self.page.evaluate(_BAR)
        seen = []
        while not seen or view["pos"]["seq"] != seen[-1]:   # the last row: it stays put
            seen.append(view["pos"]["seq"])
            self.assert_view_at(view)
            self.assertEqual(view["state"], ["file", self.clock(view), False, False])
            self.browser.key("ArrowDown")
            view = self.view()
        self.assertEqual(seen, list(range(1, len(self.records) + 1)))
        self.assertEqual(self.page.evaluate(_BAR), bar, "nothing in the bar moved")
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
                self.page.fill("#tl-filter", "x")
                self.page.fill("#tl-filter", "")
            self.page.click("#tr-play")
            self.page.wait_for_function(
                "document.getElementById('tr-play').getAttribute('aria-label') === 'Pause'",
                timeout=3000)
            self.page.click("#tr-play")
        # Back to the end (Esc, End): "live" is the file's last state.
        for how in ("Escape", "End"):
            if how != "Escape":                     # (Esc: from Home)
                self.page.click("#tr-prev")         # from the end: the last row
                self.assertEqual(self.view()["pos"]["seq"], len(self.records))
                self.assertFalse(self.view()["pos"]["live"])
            self.browser.key(how)
            view = self.view()
            self.assertTrue(view["pos"]["live"], how)
            self.assertEqual(view["pos"]["seq"], len(self.records), how)
            self.assertEqual(view["state"], ["file", self.clock(view), False, False], how)
            self.assert_view_at(view)
        self.assertEqual(self.page.evaluate(_BAR), bar, "nothing in the bar moved")
        # At the end nothing advances, so nothing pauses: ▶ is off, Space does
        # nothing and is left to the browser.
        self.assertTrue(self.page.is_disabled("#tr-play"))
        self.assertFalse(self.browser.key_acted(" "), "Space at the end: nothing to do")
        self.assertTrue(self.view()["pos"]["live"])

    def test_hovering_links_keys_and_cards(self):
        layout = self.segment.layout.tree
        self.browser.view("tree")           # the cards and the Blackboard panel
        self.assert_hover_links(layout)     # folded: test_render's live one

    def test_opening_the_inspector_redraws_the_timeline(self):
        # A file sends nothing more, so only the narrower Timeline itself can
        # ask for the repaint: the inspector opens after the render that
        # selected its node painted the Timeline. Without it the axis keeps
        # its old pixel positions.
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
            self.page.wait_for_function(f"({width})() < {start}")
            # The repaint can take a frame or two under load; without it the
            # first tick never comes back to its place on the narrower track.
            self.page.wait_for_function(
                f"(() => {{ const t = ({ticks})(); return t.length"
                f" && Math.abs(t[0] - {before[0]}) < 0.005; }})()", timeout=5000)
            self.assertLessEqual(max(self.page.evaluate(ticks)), 1.0)
            # The 9 s file in the 30 s window: it ends at the file's end, its start marked.
            self.assertEqual(self.assert_timeline_starts("Recording starts", "an opened file")["tMin"],
                             self.first)
        finally:
            self.browser.clear_selection()
            self.frame()


if __name__ == "__main__":
    unittest.main()

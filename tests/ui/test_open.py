"""Opening a file: ``klein-bt --open-log FILE.btlog``.

The gateway runs with no robot on the t11 FileLogger2 fixture, copied next to
a ``.bb.jsonl`` sidecar (``tests.helpers.t11_sidecar``), and the dashboard is
checked in a real browser against the file itself, read by the harness's
independent reader, and against Python's ``state_at`` on the same file:

* the recorder pill says "file: …" (its tooltip "… · no robot"), with no
  connection warning;
* the Log lists exactly the file's records (time, node, from → to);
* every position a stepped cursor reaches shows Python's state on the cards,
  the sidecar's values on the blackboard panel, and the static change mark
  on exactly the keys changed within a sample; the board with no lines
  (DoorClosed::7) shows "—"; Home goes to the file's first moment (Python's
  state there), and Esc, End and the transport's "Go to end" return to
  the file's last state ("● End"), where ▶ is off (nothing to pause); that
  button's one width fits "Go to end ⏭", so nothing beside it moves;
* the Timeline's window, longer than the file, ends at the file's end, its
  start edge marked "Recording starts"; the inspector narrowing it redraws
  it, though a file sends nothing more;
* hovering every key row and card links exactly what the layout's bindings
  name.

A file opened without its sidecar is checked in ``test_save_ui``. Skipped when
Playwright is missing.
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from klein.recording import decode_state
from tests.harness import btlog_ref
from tests.harness.model import BB_SAMPLE, Model
from tests.harness.probes import GatewayProbe
from tests.helpers import T11_BOARDS, T11_SIDECAR, opened, sidecar_at, t11_sidecar
from tests.ui import DashboardCase, mid, overview_t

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
  return { pos, boards, counts, empty: empty.hidden ? null : empty.textContent,
           pastNote: getComputedStyle(document.getElementById('bb-past-note')).display !== 'none',
           marked,
           state: (j => [j.dataset.state, j.textContent, j.disabled])(document.getElementById('tr-jump')) };
}"""

# Whether the jump button's label fits inside its padding at its one width,
# and where the overview beside it starts.
_JUMP = """() => { const j = document.getElementById('tr-jump'), s = getComputedStyle(j);
  const text = document.createRange();
  text.selectNodeContents(j);
  const room = j.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
  return [text.getBoundingClientRect().width <= room,
          document.getElementById('overview').getBoundingClientRect().left]; }"""

# Every Log row, as the Log computes it (the DOM holds only the rows in view).
_ALL_ROWS = """() => { const rows = KleinRecording.logRows(shownRecording());
  return Array.from({length: rows.count}, (_, i) => { const r = rows.at(i);
    return [r.seg, r.seq, r.t, r.uid, r.from, r.to]; }); }"""

_CHIP = """() => ({ text: document.getElementById('drawer-chip').title,
  shown: [...document.querySelectorAll('#drawer-chip-text > span')].map(e => e.textContent),
  state: document.getElementById('drawer-chip').dataset.state,
  conn: document.getElementById('conn-text').textContent,
  dot: document.getElementById('conn-dot').className,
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
        (cls.dir / "t11_filelogger2.bb.jsonl").write_text(t11_sidecar(cls.first))
        cls.segment = opened(cls.path).recording.segments[0]       # as Python loads it
        cls.uids = cls.segment.layout.uids
        super().setUpClass()
        cls.browser.view("timeline")            # the Log is the Timeline view's
        cls.page.wait_for_function("KleinDrawer.debugRows().count > 0")
        cls.frame()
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

    # -- the recorder pill ----------------------------------------------- #
    def test_the_chip_says_file_and_no_robot_and_nothing_warns(self):
        chip = self.page.evaluate(_CHIP)
        span = (self.records[-1][0] - self.first) // 1_000_000
        self.assertEqual(chip["text"], f"file: {T11.name} · {span} s · "
                                       f"{len(self.records)} transitions · no robot")
        self.assertEqual(chip["shown"], [f"file: {T11.name}", f"{span} s"])
        self.assertEqual(chip["state"], "file")
        self.assertEqual(chip["conn"], f"No robot — viewing {T11.name}")
        self.assertEqual(chip["dot"], "dot file")
        self.assertNotIn("connection", chip["banners"])

    def test_the_overview_spans_the_file(self):
        """From the file's first timestamp to its last record (or its
        sidecar's last line, if later), nothing marked on it (one tree run,
        no gaps); at the file's end, the strip ends there with the cursor's
        line, and the time under the pointer reads without "ago"."""
        self.browser.go_live()
        model = Model({"segments": [{"id": 0, "t_begin": self.first, "start_seq": 0,
                                     "head_seq": len(self.records), "layout_id": 1}],
                       "records": [list(r) for r in self.records]})
        v, x = self.assert_overview(model, [], "the file")
        ov = v["ov"]
        end = max(self.records[-1][0], self.first + max(line["t"] for line in T11_SIDECAR))
        self.assertEqual((ov["tMin"], ov["tMax"], ov["m0"]), (self.first, end, end - ov["S"]))
        self.assertEqual((v["gaps"], v["runs"], v["sbGaps"], v["sbRuns"]), ([], [], [], []))
        self.assertAlmostEqual(mid(v["cursor"]), ov["left"] + ov["width"], delta=1)
        strip = self.page.locator("#ov-strip").bounding_box()
        at = round(x((self.first + end) / 2))
        self.page.mouse.move(at, strip["y"] + strip["height"] / 2)
        t = overview_t(v, at)
        self.assertEqual(self.page.text_content("#ov-tip"),
                         self.page.evaluate("(t) => KleinDrawer.formatClock(Math.round(t), 1)", t))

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
        self.browser.go_live()
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        self.frame()
        self.page.click('#log-rows .log-row[data-seq="0"]:not([hidden])')
        view = self.view()
        self.assertEqual(view["pos"]["seq"], 1)
        self.assertEqual(view["state"], ["past", "Go to end ⏭︎", False],
                         "a file has no live: its end")
        self.assertTrue(view["pastNote"])
        fits, overview_left = self.page.evaluate(_JUMP)
        self.assertTrue(fits, "the longest label fits the button's one width")
        seen = []
        while not seen or view["pos"]["seq"] != seen[-1]:   # the last row: it stays put
            seen.append(view["pos"]["seq"])
            self.assert_view_at(view)
            self.browser.key("ArrowDown")
            view = self.view()
        self.assertEqual(seen, list(range(1, len(self.records) + 1)))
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
                self.page.fill("#drawer-filter", "x")
                self.page.fill("#drawer-filter", "")
            self.page.click("#tr-play")
            self.page.wait_for_function(
                "document.getElementById('tr-play').getAttribute('aria-label') === 'Pause'",
                timeout=3000)
            self.page.click("#tr-play")
        # Back to the end (Esc, End and Go to end): "live" is the file's
        # last state.
        for how in ("Escape", "End", "#tr-jump"):
            if how != "Escape":                     # (Esc: from Home)
                self.page.click("#tr-prev")         # from the end: the last row
                self.assertEqual(self.view()["pos"]["seq"], len(self.records))
                self.assertFalse(self.view()["pos"]["live"])
            if how == "#tr-jump":
                self.page.click(how)
            else:
                self.browser.key(how)
            view = self.view()
            self.assertTrue(view["pos"]["live"], how)
            self.assertEqual(view["pos"]["seq"], len(self.records), how)
            self.assertEqual(view["state"], ["end", "End", True], how)
            self.assert_view_at(view)
        self.assertEqual(self.page.evaluate(_JUMP), [True, overview_left], "nothing beside it moved")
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

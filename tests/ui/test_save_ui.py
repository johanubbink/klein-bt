"""The Save button.

Against the mock robot, in a real browser (Playwright), the robot then
stopped so the recording stops growing:

* with one tree, it offers one tree run, one click gives exactly one download,
  ``klein_<date>_<time>.zip``, and the "Saved …zip" banner names it (what a
  file holds and reopens to: tests/unit/test_save.py and test_load.py);
* a ``.btlog`` opened without its sidecar (the t11 fixture) says there is no
  blackboard (live and paused), the rail keeps Save's row blank, and the
  gateway's zip has no ``.bb.jsonl``;
* a failed fetch (gateway gone, or an error status) shows "Save failed";
* disabled while nothing is recorded, the tooltip saying so; the tooltip
  counts tree runs, not segments. (Greyed out without a recording:
  ``test_render``.)

The saved zips go to a temporary folder. Skipped when Playwright is missing.
"""
import io
import json
import re
import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from tests.harness.probes.gateway import GatewayProbe
from tests.harness.targets import free_port
from tests.ui import DashboardCase

SHOTS = "save"                      # screenshot group (KLEIN_SHOTS=1)
NODES = 13                      # the mock's default tree
POLL = 0.02                     # s: the mock steps once per status poll
T11 = Path(__file__).resolve().parent.parent / "fixtures" / "t11_filelogger2.btlog"
ZIP_NAME = re.compile(r"klein_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d\.zip")

# The Save button as shown, and the recorder's state.
_SAVE = """() => { const b = document.getElementById('rec-save');
  return { shown: b.getClientRects().length > 0, disabled: b.disabled, title: b.title,
           recorder: document.getElementById('recorder').dataset.state }; }"""
SAVE_TITLE = re.compile(r"^Save recording · \d+:\d\d · 1 tree run · \d+ kB$")

# The blackboard panel: its empty-state text and its boards.
_PANEL = """() => ({
  empty: (e => e.hidden ? null : e.textContent)(document.getElementById('bb-empty')),
  groups: document.querySelectorAll('#bb-groups .bb-group').length })"""
NO_BOARD = {"empty": "No blackboard in this file", "groups": 0}

_PILLS = """() => [...document.querySelectorAll('#banner-stack .banner')]
  .map(b => ({ key: b.dataset.key, text: b.textContent }))"""


class _SaveCase(DashboardCase):
    """One browser for the class; gateways come and go. The saved files go to
    ``files``, a temporary folder."""

    ROBOT = GATEWAY = OPEN = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.files = Path(tempfile.mkdtemp(prefix="klein-save-"))
        cls.addClassCleanup(shutil.rmtree, cls.files, ignore_errors=True)

    @classmethod
    def show(cls, gw, nodes=NODES):
        cls.browser.base_url = gw.url
        cls.browser.open(wait_nodes=nodes, unfold=True)
        cls.frame()

    @classmethod
    def record_then_stop(cls, mock, gw, until, shot):
        """Show the live recording until ``until(runs)`` (screenshot ``shot``
        on the way), then stop the robot and wait until the gateway and the
        page both see the last segment end."""
        cls.show(gw)
        cls.page.wait_for_function("!document.getElementById('rec-save').disabled")
        cls.browser.screenshot(SHOTS, shot)
        deadline = time.monotonic() + 30
        while not until(json.loads(gw.fetch("/log/runs")[2] or b"[]")):
            if time.monotonic() > deadline:
                raise AssertionError("the recording never got there")
            time.sleep(0.1)
        mock.stop()
        cls.page.wait_for_function(
            "(s => s.length && s[s.length - 1].tEnd !== null)(shownRecording().segments)",
            timeout=10000)
        runs = json.loads(gw.fetch("/log/runs")[2])
        assert runs[-1]["t_end"] is not None, runs
        return runs

    @classmethod
    def save(cls, name, shot=None):
        """Click Save once. Returns (the downloads' file names, the zip's
        ``{entry: bytes}``, the banners shown). The zip is kept as
        ``<files>/<name>.zip`` and unzipped into ``<files>/<name>/``."""
        got = []
        def on_download(download):
            got.append(download)
        cls.page.on("download", on_download)
        try:
            cls.page.click("#rec-save")
            deadline = time.monotonic() + 10
            while not got and time.monotonic() < deadline:
                cls.page.wait_for_timeout(50)
            cls.page.wait_for_selector("#banner-stack .banner[data-key='saved']")
            pills = cls.page.evaluate(_PILLS)
            if shot:
                cls.browser.screenshot(SHOTS, shot)
            cls.page.wait_for_timeout(500)         # any second download would be here by now
        finally:
            cls.page.remove_listener("download", on_download)
        names = [download.suggested_filename for download in got]
        assert len(got) == 1, names
        assert got[0].failure() is None, got[0].failure()
        path = cls.files / f"{name}.zip"
        got[0].save_as(path)
        unzipped = cls.files / name
        shutil.rmtree(unzipped, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
            archive.extractall(unzipped)
            entries = {entry: archive.read(entry) for entry in archive.namelist()}
        return names, entries, pills

class SaveOneTreeTest(_SaveCase):
    ROBOT = {}
    GATEWAY = {"poll_interval": POLL}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.runs = cls.record_then_stop(
            cls.robot, cls.gw, lambda runs: runs and runs[0]["t_begin"] < time.time() * 1e6 - 3e6,
            "live_one_tree")
        cls.controls = cls.page.evaluate(_SAVE)
        cls.names, cls.entries, cls.pills = cls.save("one_tree", shot="saved_banner")

    def test_a_failed_save_says_so(self):
        """The gateway gone (fetch rejects) or an error status: a banner that
        stays until dismissed, no page error."""
        for stub in ("() => Promise.reject(new TypeError('Failed to fetch'))",
                     "() => Promise.resolve(new Response('', {status: 500}))"):
            with self.subTest(stub):
                self.page.evaluate(
                    f"() => {{ window._fetch = window.fetch; window.fetch = {stub}; }}")
                try:
                    self.page.click("#rec-save")
                    self.page.wait_for_function(
                        "[...document.querySelectorAll('#banner-stack .banner')]"
                        ".some(b => b.textContent === 'Save failed')")
                    self.assertIn({"key": "saved", "text": "Save failed", "fades": False},
                                  self.browser.banners(), "it stays until dismissed")
                finally:
                    self.page.evaluate("() => { window.fetch = window._fetch; hideBanner('saved'); }")

    def test_one_click_is_one_zip_named_in_the_banner(self):
        # The robot stopped: not recording, and what was kept can be saved.
        self.assertRegex(self.controls.pop("title"), SAVE_TITLE)
        self.assertEqual(self.controls, {"shown": True, "disabled": False, "recorder": "offline"})
        self.assertEqual(len(self.names), 1)
        self.assertRegex(self.names[0], ZIP_NAME)
        self.assertIn({"key": "saved", "text": f"Saved {self.names[0]}"}, self.pills)
        self.assertEqual(len(self.runs), 1)
        stem = self.runs[0]["filename"].removesuffix(".btlog")
        self.assertEqual(sorted(self.entries), [f"{stem}.bb.jsonl", f"{stem}.btlog"])

class SaveEmptyTest(_SaveCase):
    def test_disabled_while_nothing_is_recorded_and_the_tooltip_counts_runs(self):
        """No robot: greyed out, "Nothing recorded yet", and the canvas says
        which robot it waits for. Then a hand-made mirror: segments of one
        layout (a restart or an outage) are one run, as Recording.runs(): A,
        A (restart), B, A is 3 runs in 4 segments."""
        port = free_port()
        gw = GatewayProbe(port).start()                 # no robot there
        self.addCleanup(gw.stop)
        self.show(gw, nodes=0)
        self.assertEqual(self.browser.waiting_line(), f"Waiting for robot · tcp://127.0.0.1:{port}")
        self.assertEqual(self.page.evaluate(_SAVE), {
            "shown": True, "disabled": True, "recorder": "offline",
            "title": "Nothing recorded yet"})
        title = self.page.evaluate("""() => {
          const a = {root_tree_id: 'A'}, b = {root_tree_id: 'B'};
          const seg = (layout) => ({layout, layoutId: layout.root_tree_id, startSeq: 0, headSeq: 5,
                                   bb: {tStart: null}});
          KleinRecorder.show({segments: [seg(a), seg(a), seg(b), seg(a)], head: 9e6,
                              tMin: 1e6, bytes: [1, 1], capped: []}, "on", true);
          return document.getElementById('rec-save').title; }""")
        self.assertEqual(title, "Save recording · 0:08 · 3 tree runs · <1 kB")


    def test_a_file_opened_without_its_sidecar_has_no_blackboard(self):
        """The panel says so, live and paused, and Save leaves the sidecar out."""
        alone = self.files / "btlog_alone"
        alone.mkdir()
        shutil.copy(T11, alone)
        gw = GatewayProbe(1, extra_args=["--open-log", str(alone / T11.name)]).start()
        self.addCleanup(gw.stop)
        self.show(gw, nodes=1)
        self.page.wait_for_function("KleinLog.debugRows().count > 0")
        self.frame()
        self.assertEqual(self.page.evaluate(_PANEL), NO_BOARD)
        # In file mode the rail keeps Save's row blank; the gateway's zip
        # still holds the file's run.
        self.assertEqual(self.page.evaluate(_SAVE), {
            "shown": False, "disabled": True, "recorder": "file", "title": ""})
        with zipfile.ZipFile(io.BytesIO(gw.fetch("/log.zip")[2])) as archive:
            self.assertEqual(archive.namelist(),
                             [run["filename"] for run in json.loads(gw.fetch("/log/runs")[2])])
        self.browser.view("timeline")
        self.page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        self.frame()
        self.browser.click_log_row(3)
        self.frame()
        self.assertTrue(self.page.evaluate("document.body.classList.contains('viewing-past')"))
        self.assertEqual(self.page.evaluate(_PANEL), NO_BOARD)
        self.browser.screenshot(SHOTS, "no_sidecar_paused")


if __name__ == "__main__":
    unittest.main()

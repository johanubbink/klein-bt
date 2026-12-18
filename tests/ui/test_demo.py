"""The demo site (scripts/make_demo.py) in a real browser: the dashboard
playing a recorded stream from a plain static server, under a sub-path as on
GitHub Pages. Skipped when Playwright is missing.
"""
import functools
import http.server
import tempfile
import threading
import unittest
from pathlib import Path

from tests.helpers import load_script
from tests.ui import DashboardCase

make_demo = load_script("make_demo")

SECONDS, WARM = 4.0, 3.0        # the stream's length, and the history it opens with


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class DemoTest(DashboardCase):
    ROBOT = None
    GATEWAY = None
    OPEN = None

    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        make_demo.build(Path(root.name) / "klein-bt", SECONDS, WARM)
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(_Quiet, directory=root.name))
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        super().setUpClass()
        cls.browser.base_url = f"http://127.0.0.1:{server.server_port}/klein-bt"

    def test_the_demo_plays_live_with_no_klein_and_starts_over_at_its_end(self):
        """Every file loads by a relative path (an absolute one is a 404
        here), the tree runs live from the stream alone, Save is off, and
        at the stream's end it starts over as a restarted klein does: a
        reader paused in the past is back at live, with no banner."""
        b = self.browser
        missing = []
        b.page.on("response", lambda r: r.status >= 400 and missing.append(r.url))
        b.open("/", wait_nodes=2)
        self.assertEqual(missing, [])
        b.wait_connected()
        self.assertEqual(b.klein_debug()["displaySource"], "recording")
        b.page.evaluate("() => { window.__was = JSON.stringify(kleinDebug().displayed); }")
        b.page.wait_for_function("JSON.stringify(kleinDebug().displayed) !== __was", timeout=5000)
        recorder = b.recorder()
        self.assertEqual((recorder["state"], recorder["save"]["disabled"]), ("on", True))
        self.assertEqual(recorder["save"]["title"], "Save needs klein running")

        self.assertTrue(b.key_acted("ArrowLeft"))
        b.next_frame()
        self.assertEqual(b.bar()["mode"], "past")
        head = b.klein_debug()["head"]
        b.page.wait_for_function("(head) => kleinDebug().head < head", arg=head,
                                 timeout=(SECONDS + 5) * 1000)
        b.wait_connected()
        b.next_frame()
        self.assertEqual(b.bar()["mode"], "live")
        again = b.klein_debug()["head"]
        b.page.wait_for_function("(head) => kleinDebug().head > head", arg=again, timeout=5000)
        self.assertEqual(b.banners(), [])


if __name__ == "__main__":
    unittest.main()

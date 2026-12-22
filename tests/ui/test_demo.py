"""The demo site (scripts/make_demo.py) in a real browser: the dashboard
playing a recorded stream from a plain static server, under a sub-path as on
GitHub Pages, on the page's clock. CI's browser smoke test. Skipped when
Playwright is missing.
"""
import unittest

from tests.ui import DashboardCase

SECONDS, WARM = 4.0, 3.0        # the stream's length, and the history it opens with


class DemoTest(DashboardCase):
    REPLAY = {"seconds": SECONDS, "warm": WARM, "path": "klein-bt"}     # the demo, as make_demo builds it
    CLOCK = True
    OPEN = None

    def test_the_demo_plays_live_with_no_klein_and_starts_over_at_its_end(self):
        """Every file loads by a relative path (an absolute one is a 404
        here) with nothing in the console, the tree draws and runs live
        from the stream alone, the Timeline view shows its rows, Save is
        off, and at the stream's end it starts over as a restarted klein
        does: a reader paused in the past is back at live, with no banner."""
        b = self.browser
        missing = []
        b.page.on("response", lambda r: r.status >= 400 and missing.append(r.url))
        b.open("/", wait_nodes=2)
        self.assertEqual(missing, [])
        b.wait_connected()
        self.assertEqual(b.klein_debug()["displaySource"], "recording")
        recorder = b.recorder()
        self.assertEqual((recorder["state"], recorder["save"]["disabled"]), ("on", True))
        self.assertEqual(recorder["save"]["title"], "Save needs klein running")
        b.view("timeline")
        self.assertTrue(b.timeline_rows(), "the Timeline lists no rows")
        b.view("tree")

        self.addCleanup(b.resume)
        b.hold()
        was = b.klein_debug()["displayed"]
        b.advance(1000)
        self.assertNotEqual(b.klein_debug()["displayed"], was, "the stream plays")
        self.assertTrue(b.key_acted("ArrowLeft"))
        b.next_frame()
        self.assertEqual(b.bar()["mode"], "past")
        head = b.klein_debug()["head"]
        b.advance(int(SECONDS * 1000) - 500)       # 0.5 s into the next lap
        self.assertLess(b.klein_debug()["head"], head, "the stream started over")
        b.next_frame()
        self.assertEqual(b.bar()["mode"], "live")
        again = b.klein_debug()["head"]
        b.advance(500)
        self.assertGreater(b.klein_debug()["head"], again)
        self.assertEqual(b.banners(), [])
        self.assertEqual([m for m in b.console if m.startswith(("error", "pageerror"))], [])


if __name__ == "__main__":
    unittest.main()

"""``BrowserProbe`` in a real browser: it reads what the user sees. Skips
without Playwright or a browser."""
import asyncio
import unittest

from klein import mock_robot
from tests.harness.oracles import state_matches
from tests.harness.probes.browser import BrowserProbe
from tests.harness.targets import ReplaySite
from tests.ui import DashboardCase


class BrowserProbeTest(DashboardCase):
    """One browser; each test brings its own played session."""

    ROBOT = GATEWAY = OPEN = None
    # Wide enough that the camera's fixed 0.8 scale shows the whole CrossDoor
    # tree beside the sidebar (at 1400 px SmashDoor runs off the right edge).
    VIEWPORT = (1680, 1000)

    def _open(self, site):
        b = self.browser
        b.base_url = site.url
        b.open(wait_nodes=13, unfold=True)
        b.wait_connected()
        return b

    def test_snapshot_reads_the_card_text_so_tampering_is_caught(self):
        # Hand-edit one card in the same JS task as the read: the state it is
        # painted in (its data-status, which canvas.css paints its outline
        # and cap by), or only the words its cap says. The probe's state
        # comes from what the user sees, not from the d3 datum, so it no
        # longer equals what the page says it painted. Each edit is undone
        # before the next, since a card is repainted only when its status
        # changes: a leftover edit would catch the next one's read for it.
        card = ("const g = [...document.querySelectorAll('#canvas g.node')]"
                ".find(n => n.__data__.data.uid === 13);"
                "const c = g.querySelector('.node-cap');"
                "const was = [g.dataset.status, g.dataset.from, c.getAttribute('aria-label')];"
                "window.__undo = () => { g.dataset.status = was[0];"
                " if (was[1] === undefined) delete g.dataset.from; else g.dataset.from = was[1];"
                " c.setAttribute('aria-label', was[2]); };")
        tampers = {
            "painted": card + "g.dataset.status = g.dataset.status === 'FAILURE' ? 'SUCCESS'"
                              " : 'FAILURE'; delete g.dataset.from",
            "words": card + "c.setAttribute('aria-label', c.getAttribute('aria-label') === 'Failure'"
                            " ? 'Success' : 'Failure')",
        }
        with ReplaySite(seconds=60, warm=5, tree=mock_robot.CROSSDOOR) as site:
            b = self._open(site)
            for what, js in tampers.items():
                with self.subTest(what):
                    tampered = b.snapshot(js)
                    b.page.evaluate("() => window.__undo()")
                    self.assertIsNotNone(tampered["displayed"])
                    failed = state_matches(tampered["state"], tampered["displayed"])
                    self.assertFalse(failed)
                    self.assertIn("uid 13", failed.detail)

    def test_each_probe_starts_clean_even_after_the_browser_died(self):
        """Probes share their process's browser: one started beside another
        sees none of its storage, and one started after the browser closed
        (as in a crash) gets a new browser rather than an error. With no
        page open, the browser leaves the process's asyncio alone: a later
        class's ``asyncio.run`` starts."""
        self.addCleanup(self.browser.start)         # the class's page went with the browser
        stored = "() => localStorage.getItem('klein.probe-test')"
        with ReplaySite(frames=[]) as site:         # the page alone
            first = BrowserProbe(site.url).start().open(wait_nodes=0)
            self.addCleanup(first.stop)
            first.page.evaluate("() => localStorage.setItem('klein.probe-test', 'kept')")
            second = BrowserProbe(site.url).start().open(wait_nodes=0)
            self.addCleanup(second.stop)
            self.assertEqual((first.page.evaluate(stored), second.page.evaluate(stored)), ("kept", None))
            second.browser.close()
            third = BrowserProbe(site.url).start().open(wait_nodes=0)
            self.addCleanup(third.stop)
            self.assertIsNone(third.page.evaluate(stored))
            third.stop()                            # the class's page died with the browser
            self.assertEqual(asyncio.run(asyncio.sleep(0, "ran")), "ran")

if __name__ == "__main__":
    unittest.main()

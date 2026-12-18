"""``BrowserProbe`` in a real browser: it reads what the user sees, and it
works against the real BehaviorTree.CPP t11 robot. Skips without Playwright
or a browser, and the t11 test without a BehaviorTree.CPP build."""
import asyncio
import unittest

from tests.harness.oracles import state_matches
from tests.harness.probes.browser import BrowserProbe
from tests.harness.probes.gateway import GatewayProbe
from tests.harness.targets import MockTarget, T11Target
from tests.ui import DashboardCase


class BrowserProbeTest(DashboardCase):
    """One browser; each test brings its own robot and gateway."""

    ROBOT = GATEWAY = OPEN = None
    # Wide enough that the camera's fixed 0.8 scale shows the whole CrossDoor
    # tree beside the sidebar (at 1400 px SmashDoor runs off the right edge).
    VIEWPORT = (1680, 1000)

    def _open(self, gateway):
        b = self.browser
        b.base_url = gateway.url
        b.open(wait_nodes=13, unfold=True)
        b.wait_connected()
        b.wait_for_status_frames(3)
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
        with MockTarget() as robot, GatewayProbe(robot.port) as gw:
            b = self._open(gw)
            for what, js in tampers.items():
                with self.subTest(what):
                    tampered = b.snapshot(js)
                    b.page.evaluate("() => window.__undo()")
                    self.assertIsNotNone(tampered["displayed"])
                    failed = state_matches(tampered["state"], tampered["displayed"])
                    self.assertFalse(failed)
                    self.assertIn("uid 13", failed.detail)

    def test_the_mock_with_no_tree_shows_the_barista(self):
        with MockTarget(tree=None) as robot, GatewayProbe(robot.port) as gw:
            b = self.browser
            b.base_url = gw.url
            b.open(wait_nodes=1)
            b.wait_connected()
            nodes = {n["uid"]: n["name"] for n in b.snapshot()["nodes"]}
        self.assertEqual(nodes[1], "barista")

    def test_each_probe_starts_clean_even_after_the_browser_died(self):
        """Probes share their process's browser: one started beside another
        sees none of its storage, and one started after the browser closed
        (as in a crash) gets a new browser rather than an error. With no
        page open, the browser leaves the process's asyncio alone: a later
        class's ``asyncio.run`` starts."""
        self.addCleanup(self.browser.start)         # the class's page went with the browser
        stored = "() => localStorage.getItem('klein.probe-test')"
        with GatewayProbe(1) as gw:                 # the page alone: no robot needed
            first = BrowserProbe(gw.url).start().open(wait_nodes=0)
            self.addCleanup(first.stop)
            first.page.evaluate("() => localStorage.setItem('klein.probe-test', 'kept')")
            second = BrowserProbe(gw.url).start().open(wait_nodes=0)
            self.addCleanup(second.stop)
            self.assertEqual((first.page.evaluate(stored), second.page.evaluate(stored)), ("kept", None))
            second.browser.close()
            third = BrowserProbe(gw.url).start().open(wait_nodes=0)
            self.addCleanup(third.stop)
            self.assertIsNone(third.page.evaluate(stored))
            third.stop()                            # the class's page died with the browser
            self.assertEqual(asyncio.run(asyncio.sleep(0, "ran")), "ran")

    def test_t11_shows_thirteen_cards_online(self):
        with T11Target() as robot, GatewayProbe(robot.port) as gw:
            snap = self._open(gw).snapshot()
        self.assertEqual(sorted(n["uid"] for n in snap["nodes"]), list(range(1, 14)))
        self.assertEqual(snap["connection"]["mode"], "live", snap["connection"])


if __name__ == "__main__":
    unittest.main()

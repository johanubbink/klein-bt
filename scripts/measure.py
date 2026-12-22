"""Measure the dashboard's real-time budgets in a real browser: timings the
test suite leaves out, since a loaded machine fails them (docs/testing.md,
"Opt-in scripts").

    .venv/bin/python scripts/measure.py              # both
    .venv/bin/python scripts/measure.py trace        # or one: trace, busy

* ``trace``: 100k Log rows scrolled by real wheel input and scrollbar-style
  jumps under a Chrome performance trace (CDP Tracing): the longest
  main-thread task (budget 100 ms) and the longest requestAnimationFrame gap
  (200 ms), whole frames, paint included. A stall the page's thread mostly
  didn't run through (the machine stalled Chrome) is traced again.
* ``busy``: following live, a Timeline window of 20k records (the most bars
  are drawn for) is rebuilt only as often as it can afford; a head that moves
  while a rebuild waits is drawn by the wait's timer, with no further frame
  to ask for it. How long after the move the bars reach the head (budget
  20 s; the wait is 8x a rebuild).

Each prints its numbers beside its budget, and fails over it: the exit
status is 1 then. Run it on a quiet machine. Needs Playwright, as the UI
tier does (``pip install -e '.[dev]'``), and skips without it.
"""
import argparse
import json
import random
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from klein.recording import Recording  # noqa: E402
from klein.streaming import backfill_frames  # noqa: E402
from tests.make_vectors.reference import names  # noqa: E402
from tests.harness.probes.page import SYNTH_RECORDS  # noqa: E402
from tests.helpers import layout  # noqa: E402
from tests.ui import DashboardCase  # noqa: E402

T0 = 1_759_300_000_000_000          # SYNTH_RECORDS' first moment


class _Measurement(DashboardCase):
    """The page alone: the gateway records nothing, the records come from here."""

    GATEWAY = {"extra_args": ("--record-buffer", "0")}
    OPEN = None

    def tree(self):
        """The mock's tree, as the gateway sends it."""
        with self.gw.watch() as ws:
            return ws.wait_for(lambda w: w.of_type("layout"))[0]["data"]


class Trace(_Measurement):
    ROWS = 100_000

    @classmethod
    def synthetic(cls, tree):
        """The backfill of a seeded 100k-record recording of ``tree``, as the page's frames."""
        tree_layout = layout(tree=tree, uids=names(tree))
        rec = Recording(keep_us=10 ** 15)
        t = T0
        rec.begin_segment(tree_layout, t, bytes(tree_layout.size))
        rng = random.Random(1)
        for _ in range(cls.ROWS // 1000):
            records = []
            for _ in range(1000):
                t += rng.choice((0, 5, 40, 2000))
                records.append((t, rng.choice(tree_layout.uids), rng.choice((1, 2, 3))))
            rec.append(records)
        rec.advance_head(t)
        return backfill_frames("robot", "synthetic", rec)

    def test_scrolling_100k_log_rows(self):
        page = self.page
        self.browser.open(wait_nodes=1)
        self.browser.view("timeline")           # the Log is the Timeline view's
        self.browser.feed(self.synthetic(self.tree()))
        page.wait_for_function(f"KleinLog.debugRows().count === {self.ROWS}")
        box = page.locator("#log-body").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.evaluate("() => { const loop = () => requestAnimationFrame(loop); loop(); }")
        # A freeze is the page's own work. If its thread ran for under half of
        # a long task or frame gap, the machine stalled Chrome: trace again.
        for _attempt in range(2):
            frames, tasks, wheeled = self.traced_scroll()
            a, b = max(zip(frames, frames[1:]), key=lambda g: g[1] - g[0])
            ran = sum(cpu * max(0, min(t + d, b) - max(t, a)) / d for t, d, cpu in tasks if d)
            _t, d, cpu = max(tasks, key=lambda task: task[1])
            if (b - a <= 200_000 or ran >= (b - a) / 2) and (d <= 100_000 or cpu >= d / 2):
                break
            print(f"\n  a {(b - a) / 1000:.1f} ms frame gap with the page running {ran / 1000:.1f} ms"
                  f" of it, the longest task {d / 1000:.1f} ms with {cpu / 1000:.1f} ms of CPU:"
                  " traced again", flush=True)
        gap = (b - a) / 1000
        longest = max(d for _t, d, _cpu in tasks) / 1000
        print(f"\n  {len(frames)} frames, {len(tasks)} main-thread tasks, wheel moved {wheeled} px"
              f"\n  longest task     {longest:7.1f} ms   (budget 100 ms)"
              f"\n  longest rAF gap  {gap:7.1f} ms   (budget 200 ms)", flush=True)
        self.assertGreater(wheeled, 2000)
        self.assertGreater(len(tasks), 100)
        self.assertLess(longest, 100.0, "a main-thread task froze the page")
        self.assertLess(gap, 200.0, "a frame gap froze the page")

    def traced_scroll(self):
        """Scroll from the top under a trace: the renderer main thread's
        animation frames and tasks ((start, wall duration, thread CPU time)),
        in µs on the trace's clock, and how far the wheel moved."""
        page = self.page
        page.evaluate("() => { document.getElementById('log-body').scrollTop = 0; }")
        cdp = page.context.new_cdp_session(page)
        cdp.send("Tracing.start", {"traceConfig": {"includedCategories": [
            "toplevel", "devtools.timeline", "disabled-by-default-devtools.timeline"]},
            "transferMode": "ReturnAsStream"})
        # 40 notches of 300 px: the same 12000 px as 100 of 120 px, in under half the time.
        for _ in range(40):
            page.mouse.wheel(0, 300)
            page.wait_for_timeout(16)
        wheeled = page.evaluate("document.getElementById('log-body').scrollTop")
        for i in range(12):
            page.evaluate(f"() => {{ const b = document.getElementById('log-body');"
                          f" b.scrollTop = {(i * 7919) % 97 / 97} * b.scrollHeight; }}")
            page.wait_for_timeout(16)
        done = {}
        cdp.on("Tracing.tracingComplete", lambda e: done.setdefault("stream", e["stream"]))
        cdp.send("Tracing.end")
        while "stream" not in done:
            page.wait_for_timeout(20)
        chunks = []
        while True:
            r = cdp.send("IO.read", {"handle": done["stream"]})
            chunks.append(r["data"])
            if r.get("eof"):
                break
        cdp.detach()
        trace = json.loads("".join(chunks))
        events = trace["traceEvents"] if isinstance(trace, dict) else trace
        main = {(e["pid"], e["tid"]) for e in events if e.get("name") == "thread_name"
                and e.get("args", {}).get("name") == "CrRendererMain"}
        on_main = [e for e in events if (e.get("pid"), e.get("tid")) in main]
        tasks = [(e["ts"], e["dur"], e.get("tdur", e["dur"])) for e in on_main
                 if e.get("ph") == "X" and e.get("name") == "ThreadControllerImpl::RunTask"]
        frames = sorted(e["ts"] for e in on_main if e.get("name") == "FireAnimationFrame")
        return frames, tasks, wheeled


class Busy(_Measurement):
    def test_a_busy_live_timeline_reaching_the_head(self):
        page, tree = self.page, self.tree()
        self.browser.open(wait_nodes=1)
        self.browser.view("timeline")
        self.browser.go_live()
        page.evaluate("(tree) => { window.__synthTree = tree; }", tree)
        page.evaluate(SYNTH_RECORDS, [40_000, sorted(names(tree))])     # 4 s at 10k/s
        self.frame()
        self.set_span(2_000_000)                # 20k records in the window
        self.frame()
        head = T0 + 3_000_000                   # 3 s in: the window full
        # Nothing else renders from here on (the mock's status frames would).
        page.evaluate("() => { requestRender = () => {}; }")
        # Two head moves in one task: the second lands inside the first's wait.
        drawn = page.evaluate("""(head) => {
            for (const dt of [0, 5e5]) {
                recordingStore.ingest({ type: 'head', seg: 0, t: head + dt,
                                        bytes: [0, 0], capped: [] });
                render();
            }
            window.__movedAt = performance.now();
            const d = KleinTimeline.debug();
            return [d.t1, d.barsT1]; }""", head)
        self.assertEqual(drawn[0], head + 500_000, "the window follows the head")
        self.assertNotEqual(drawn[1], head + 500_000, "the bars wait their turn")
        took = page.wait_for_function(
            f"KleinTimeline.debug().barsT1 === {head + 500_000}"
            " && performance.now() - window.__movedAt", timeout=60_000).json_value() / 1000
        print(f"\n  the bars reached the head {took:.2f} s after it moved   (budget 20 s)", flush=True)
        self.assertLess(took, 20.0, "the bars never caught up with the head")


MEASUREMENTS = {"trace": Trace, "busy": Busy}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("names", nargs="*", metavar="NAME",
                        help=f"what to measure, of {', '.join(MEASUREMENTS)} (default: all)")
    args = parser.parse_args(argv)
    unknown = set(args.names) - set(MEASUREMENTS)
    if unknown:
        parser.error(f"no measurement {', '.join(sorted(unknown))}")
    loader = unittest.TestLoader()
    suite = unittest.TestSuite(loader.loadTestsFromTestCase(MEASUREMENTS[name])
                               for name in args.names or MEASUREMENTS)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())

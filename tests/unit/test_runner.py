"""tests/run.py's own decisions: how many classes run side by side, which
tests a change runs (``--changed``) and how long each tier took."""
import unittest

from tests import run

GIB = 1024 * 1024       # in kB, /proc/meminfo's unit
EVERYTHING = ["tests"]
NO_BROWSER = ["tests/unit", "tests/smoke", "tests/integration"]


def meminfo(available_kb):
    return (f"MemTotal:       32734524 kB\nMemFree:         1203456 kB\n"
            f"MemAvailable:   {available_kb} kB\nBuffers:          812345 kB\n")


class RunnerTest(unittest.TestCase):
    def test_the_default_jobs_fit_the_memory_available(self):
        cases = [
            ("plenty of memory: one per CPU", meminfo(256 * GIB), 12, 12),
            ("the machine the budget was set on", meminfo(26792580), 12, 4),
            ("very little memory: still one", meminfo(2 * GIB), 12, 1),
            ("meminfo unreadable (not Linux): at most 4", None, 12, 4),
            ("unreadable, with few CPUs", None, 2, 2),
        ]
        for name, text, cpus, jobs in cases:
            with self.subTest(name):
                self.assertEqual(run.default_jobs(text, cpus), jobs)

    def test_a_change_runs_what_it_can_affect(self):
        gone = "tests/unit/test_gone.py"
        cases = [
            ("a test module runs itself", ["tests/ui/test_log.py"], ["tests.ui.test_log"]),
            ("a deleted one runs nothing", [gone], []),
            ("the dashboard: the unit and UI tiers", ["klein/static/css/styles.css"],
             ["tests/unit", "tests/ui"]),
            ("klein's Python: the tiers without a browser", ["klein/recording.py"], NO_BROWSER),
            ("the tests' shared code: everything", ["tests/harness/probes/browser.py"], EVERYTHING),
            ("the UI tests' base too", ["tests/ui/__init__.py"], EVERYTHING),
            ("a script: everything", ["scripts/check.py"], EVERYTHING),
            ("docs and the rest: nothing", ["docs/usage.md", "CHANGELOG.md", "pyproject.toml"], []),
            ("several: all they need, once",
             ["README.md", "klein/gateway.py", "tests/unit/test_gateway.py", "klein/cli.py"],
             [*NO_BROWSER, "tests.unit.test_gateway"]),
            ("anything that runs everything wins",
             ["klein/static/app.js", "tests/helpers.py"], EVERYTHING),
        ]
        for name, paths, names in cases:
            with self.subTest(name):
                self.assertEqual(run.tests_for(paths, exists=lambda p: p != gone), names)

    def test_a_tiers_time_is_its_share_of_the_jobs(self):
        alone = sorted(run.ALONE)[0]
        cases = [
            ("unit and smoke are the fast tier, its classes split over the jobs",
             [("tests.unit.test_a.A", 3), ("tests.unit.test_b.B", 3), ("tests.smoke.test_c.C", 2)],
             2, {"fast": 4}),
            ("never less than its longest class", [("tests.ui.test_a.A", 10), ("tests.ui.test_b.B", 2)],
             4, {"ui": 10}),
            ("an ALONE class counts whole", [(alone, 5), ("tests.integration.test_a.A", 4)],
             4, {"integration": 6}),
        ]
        for name, classes, jobs, times in cases:
            with self.subTest(name):
                results = [{"name": n, "time": t} for n, t in classes]
                self.assertEqual(run.tier_times(results, jobs), times)


if __name__ == "__main__":
    unittest.main()

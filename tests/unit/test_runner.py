"""tests/run.py's own decisions: how many classes run side by side, and
which tests a change runs (``--changed``)."""
import unittest

from tests import run

GIB = 1024 * 1024       # in kB, /proc/meminfo's unit
EVERYTHING = ["tests"]
JS = run.JS_MODEL_TESTS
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
            ("the dashboard: the UI tier and its models", ["klein/static/tree.js"],
             ["tests/ui", *JS]),
            ("klein's Python: the tiers without a browser", ["klein/recording.py"], NO_BROWSER),
            ("the tests' shared code: everything", ["tests/harness/probes.py"], EVERYTHING),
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


if __name__ == "__main__":
    unittest.main()

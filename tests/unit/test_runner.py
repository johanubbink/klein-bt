"""tests/run.py's own decisions: how many classes run side by side."""
import unittest

from tests import run

GIB = 1024 * 1024       # in kB, /proc/meminfo's unit


def meminfo(available_kb):
    return (f"MemTotal:       32734524 kB\nMemFree:         1203456 kB\n"
            f"MemAvailable:   {available_kb} kB\nBuffers:          812345 kB\n")


class JobsTest(unittest.TestCase):
    def test_the_default_jobs_fit_the_memory_available(self):
        cases = [
            ("plenty of memory: one per CPU", meminfo(256 * GIB), 12, 12),
            ("the machine the budget was set on", meminfo(26792580), 12, 4),
            ("fewer CPUs than the memory allows", meminfo(26792580), 2, 2),
            ("very little memory: still one", meminfo(2 * GIB), 12, 1),
            ("no MemAvailable line", "MemTotal: 32734524 kB\n", 12, 4),
            ("meminfo unreadable (not Linux)", None, 12, 4),
            ("unreadable, with few CPUs", None, 2, 2),
            ("unreadable, CPU count unknown", None, None, 4),
        ]
        for name, text, cpus, jobs in cases:
            with self.subTest(name):
                self.assertEqual(run.default_jobs(text, cpus), jobs)

    def test_more_jobs_than_the_memory_allows_is_warned_about(self):
        self.assertIsNone(run.jobs_warning(4, 4))
        self.assertIsNone(run.jobs_warning(1, 4))
        self.assertIn("-j 8", run.jobs_warning(8, 4))
        self.assertIn("4", run.jobs_warning(8, 4))


if __name__ == "__main__":
    unittest.main()

"""Run the test suite in parallel, one test class per task.

    python tests/run.py                  # every tier, as many jobs as memory allows
    python tests/run.py --tier ci        # what CI runs: tests/unit + tests/smoke
    python tests/run.py tests/ui         # one tier (a directory) ...
    python tests/run.py -j 4 tests.ui.test_log   # ... or some modules or classes
    python tests/run.py -v               # also print what each class printed
    python tests/run.py --changed        # only what the changes since main can affect
    python tests/run.py --changed=BASE   # ... since another branch or commit

Finds the same tests as ``python -m unittest discover -s tests -t .``. Most of
the suite's time is spent waiting on robots, gateways and browsers, so classes
run side by side in worker processes; ``setUpClass`` still runs once per class.
The longest classes start first, by the times of the last run kept in
``tests/.durations`` (git-ignored; discovery order without it). The few
classes in ``ALONE`` run after the rest, one at a time. ``-j`` defaults to one
job per CPU, capped by the memory available (``default_jobs``).
``--changed`` asks git for the files that differ from BASE's merge base
(committed, staged, unstaged and untracked) and runs what ``tests_for`` says
they can affect. Stdlib only.
"""
import argparse
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ProcessPoolExecutor, as_completed
from multiprocessing import get_context
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# The tiers are directories: unit (in-process), smoke (one end-to-end run),
# integration (real robots and gateways), ui (a real browser).
TIERS = {
    "ci": ["tests/unit", "tests/smoke"],
    "all": ["tests"],
}

# Real-time checks that fail when other classes load the machine. They run
# after the rest, one at a time: even side by side they flaked (a 6.8 ms
# lag, a short t11 recording in about 1 run in 4).
ALONE = {
    # t11's mission runs on its own clock: a gateway slow to start arms late
    # and records too little of it.
    "tests.integration.test_gateway_recording.T11RecordingTest",
    # The outage must start within one 5 ms poll of the last answered drain.
    "tests.integration.test_gateway_recording.MockRecordingTest",
}

# A tier's wall-time budget in seconds (the fast tier is what CI runs); going
# over warns.
TIER_OF = {"unit": "fast", "smoke": "fast"}
TIER_BUDGETS = {"fast": 10, "ui": 60}

# Each class's time in the last run that ran it, {name: seconds}; untracked.
DURATIONS = REPO_ROOT / "tests" / ".durations"

# The memory one job is allowed for, in kB as /proc/meminfo counts. Empirical:
# a UI class drives a real Chrome plus a mock and a gateway, and a 12-core
# machine with about 27 GiB available crashed twice at one job per CPU, while
# 4 jobs are known to be safe there. 6 GiB a job gives that 4.
JOB_MEMORY_KB = 6 * 1024 * 1024

def default_jobs(meminfo, cpus):
    """How many classes to run side by side: one per CPU, but no more than
    the available memory allows at ``JOB_MEMORY_KB`` each (at least one).
    ``meminfo`` is /proc/meminfo's text, or None where it can't be read:
    then at most 4."""
    found = re.search(r"^MemAvailable:\s+(\d+) kB", meminfo or "", re.MULTILINE)
    return max(1, min(cpus or 4, int(found.group(1)) // JOB_MEMORY_KB if found else 4))


def _read_meminfo():
    try:
        return Path("/proc/meminfo").read_text()
    except OSError:
        return None


def longest_first(classes, durations):
    """``classes`` in the order to submit them: the longest by ``durations``
    first, so the long ones don't start last and hold up the end of the run;
    one not timed yet goes before them all (it may be long); ties keep their
    order."""
    return sorted(classes, key=lambda name: -durations.get(name, float("inf")))


def _read_durations():
    """DURATIONS' times, or none from a file that is missing or not one."""
    try:
        durations = json.loads(DURATIONS.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(durations, dict):
        return {}
    return {name: t for name, t in durations.items() if isinstance(t, (int, float))}


def _save_durations(results):
    durations = _read_durations()
    durations.update({r["name"]: round(r["time"], 1) for r in results if r["tests"]})
    with contextlib.suppress(OSError):
        DURATIONS.write_text(json.dumps(durations, indent=0, sort_keys=True) + "\n")


def tier_times(results, jobs):
    """Each tier's share of the run's wall time, {tier: seconds}. The tiers run
    in one pool, so the share is estimated as the tier's class times over the
    jobs (an ALONE class's whole time), but never less than its longest class."""
    total, longest = {}, {}
    for r in results:
        part = r["name"].split(".")[1]
        tier = TIER_OF.get(part, part)
        total[tier] = total.get(tier, 0) + r["time"] / (1 if r["name"] in ALONE else jobs)
        longest[tier] = max(longest.get(tier, 0), r["time"])
    return {tier: max(total[tier], longest[tier]) for tier in total}


def _print_tiers(results, jobs):
    times = tier_times(results, jobs)
    if len(times) < 2 and not TIER_BUDGETS.keys() & times:
        return
    print("\nTiers (class times over the jobs):")
    for tier, seconds in sorted(times.items()):
        budget = TIER_BUDGETS.get(tier)
        over = budget is not None and seconds > budget
        print(f"  {'WARN ' if over else ''}{tier:12} {seconds:6.1f}s"
              + (f"  budget {budget}s" if budget is not None else ""))


def changed_paths(base):
    """The files that differ from ``base``'s merge base with HEAD, in the
    commits since, the index and the working tree, and the untracked ones
    (a renamed file under both names)."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=REPO_ROOT, check=True, text=True,
                              capture_output=True).stdout.splitlines()

    fork = git("merge-base", base, "HEAD")[0]
    return sorted({*git("diff", "--name-only", "--no-renames", fork),
                   *git("ls-files", "--others", "--exclude-standard")})


def _is_file(path):
    return (REPO_ROOT / path).is_file()


def tests_for(paths, exists=_is_file):
    """What a change to ``paths`` (from the repo's root) can affect, as the
    names this runner takes; ``["tests"]`` is everything. A test module runs
    itself (nothing once deleted: ``exists``), the dashboard runs the unit
    tier (its models, tokens and files) and the UI tier, klein's Python the
    tiers without a browser,
    the tests' shared code and the scripts everything, any other file (the
    docs) nothing."""
    names = {}
    for path in paths:
        if re.fullmatch(r"tests/\w+/test_\w+\.py", path):
            chosen = [path[:-3].replace("/", ".")] if exists(path) else []
        elif path.startswith("klein/static/"):
            chosen = ["tests/unit", "tests/ui"]
        elif path.startswith("klein/"):
            chosen = ["tests/unit", "tests/smoke", "tests/integration"]
        elif path.startswith(("tests/", "scripts/")):
            chosen = TIERS["all"]
        else:
            chosen = []
        names.update(dict.fromkeys(chosen))
    return TIERS["all"] if "tests" in names else list(names)


def changed_names(base):
    """``--changed``: what to run for the changes since ``base``, after
    saying which files changed and what they run."""
    paths = changed_paths(base)
    names = tests_for(paths)
    print(f"Changed since {base} ({len(paths)}):")
    for path in paths:
        print(f"  {path}")
    what = "the whole suite" if names == TIERS["all"] else " ".join(names)
    print(f"Running: {what}\n" if names else "Nothing to run.", flush=True)
    return names


def _iter_tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _iter_tests(item)
        else:
            yield item


def class_names(names):
    """The test classes to run, as importable dotted names, in discovery order."""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for name in names:
        if (REPO_ROOT / name).is_dir():
            suite.addTest(loader.discover(name, top_level_dir=str(REPO_ROOT)))
        else:
            suite.addTest(loader.loadTestsFromName(name))
    found = {}
    for test in _iter_tests(suite):
        if isinstance(test, unittest.loader._FailedTest):
            name = test._testMethodName         # the module; loading it again reports the error
        else:
            name = f"{type(test).__module__}.{type(test).__qualname__}"
        found.setdefault(name)
    return list(found)


def run_class(name):
    """Worker: run one class, return a picklable summary of its result."""
    out = io.StringIO()
    start = time.monotonic()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        suite = unittest.TestLoader().loadTestsFromName(name)
        result = unittest.TestResult()
        suite.run(result)
    return {
        "name": name,
        "time": time.monotonic() - start,
        "tests": result.testsRun,
        "failures": [(str(t), tb) for t, tb in result.failures],
        "errors": [(str(t), tb) for t, tb in result.errors],
        "skipped": [(str(t), reason) for t, reason in result.skipped],
        "unexpected": [str(t) for t in result.unexpectedSuccesses],
        "output": out.getvalue(),
    }


def _init_worker():
    os.chdir(REPO_ROOT)
    sys.path.insert(0, str(REPO_ROOT))


def _prebuild_t11():
    """Build t11 once up front, so parallel classes never race to compile it."""
    try:
        from tests.harness.targets import build_t11
        build_t11()
    except unittest.SkipTest:
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("names", nargs="*",
                        help="directories, modules or classes (default: the --tier)")
    parser.add_argument("--tier", choices=sorted(TIERS), default="all")
    parser.add_argument("-j", "--jobs", type=int,
                        help="classes side by side (default: one per CPU, capped by "
                             "the available memory)")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="print each class's output as it finishes")
    parser.add_argument("--changed", nargs="?", const="main", metavar="BASE",
                        help="run only what the changes since BASE (default: main) can "
                             "affect")
    args = parser.parse_args(argv)
    if args.changed and args.names:
        parser.error("--changed picks the tests itself: give no names (another base "
                     "is --changed=BASE)")
    args.jobs = args.jobs or default_jobs(_read_meminfo(), os.cpu_count())
    _init_worker()

    start = time.monotonic()
    names = args.names or TIERS[args.tier]
    if args.changed:
        try:
            names = changed_names(args.changed)
        except subprocess.CalledProcessError as e:
            print(f"--changed: git failed: {e.stderr.strip()}")
            return 2
        if not names:
            return 0
    classes = class_names(names)
    if names == TIERS["all"]:
        for name in sorted(ALONE - set(classes)):     # renamed or deleted: fix ALONE
            print(f"warning: ALONE names {name}, which no longer exists", flush=True)
    _prebuild_t11()
    results = []

    def run_all(names, jobs):
        # spawn, not fork: the parent has imported every test module (zmq included).
        with ProcessPoolExecutor(jobs, mp_context=get_context("spawn"),
                                 initializer=_init_worker) as pool:
            futures = {pool.submit(run_class, name): name for name in names}
            for future in as_completed(futures):
                try:
                    r = future.result()
                except Exception as e:      # the worker died (os._exit, a crash)
                    r = {"name": futures[future], "time": 0.0, "tests": 0, "failures": [],
                         "errors": [(futures[future], f"worker died: {e!r}\n")],
                         "skipped": [], "unexpected": [], "output": ""}
                results.append(r)
                bad = r["failures"] or r["errors"] or r["unexpected"]
                print(f"{'FAIL' if bad else 'ok  '} {r['time']:6.1f}s  {r['name']} "
                      f"({r['tests']}){'  [alone]' if r['name'] in ALONE else ''}", flush=True)
                if args.verbose and r["output"].strip():
                    print("    " + r["output"].strip().replace("\n", "\n    "), flush=True)

    classes = longest_first(classes, _read_durations())
    run_all([c for c in classes if c not in ALONE], args.jobs)
    run_all([c for c in classes if c in ALONE], 1)
    wall = time.monotonic() - start
    _save_durations(results)

    def every(key):
        return [item for r in results for item in r[key]]

    for kind in ("failures", "errors"):
        for test, tb in every(kind):
            print(f"\n{'=' * 70}\n{kind[:-1].upper()}: {test}\n{'-' * 70}\n{tb}")
    for r in results:
        if (r["failures"] or r["errors"]) and r["output"].strip() and not args.verbose:
            print(f"\n--- output of {r['name']} ---\n{r['output'].rstrip()}")
    skipped = every("skipped")
    if skipped:
        print(f"\nSkipped ({len(skipped)}):")
        for test, reason in skipped:
            print(f"  {test}: {reason}")

    print("\nSlowest classes:")
    for r in sorted(results, key=lambda r: -r["time"])[:8]:
        print(f"  {r['time']:6.1f}s  {r['name']}")
    _print_tiers(results, args.jobs)
    total = sum(r["tests"] for r in results)
    failures, errors, unexpected = every("failures"), every("errors"), every("unexpected")
    print(f"\nRan {total} tests in {len(results)} classes in {wall:.1f}s with {args.jobs} jobs: "
          f"{len(failures)} failures, {len(errors)} errors, {len(skipped)} skipped"
          + (f", {len(unexpected)} unexpected successes" if unexpected else ""))
    ok = total and not (failures or errors or unexpected)
    print("OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

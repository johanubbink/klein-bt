"""Measure where the dashboard's and the gateway's time goes, and compare
two versions: numbers, no budgets (those are ``measure.py``'s). Opt-in and
dev-only; see docs/testing.md, "Opt-in scripts".

    .venv/bin/python scripts/perf.py live big --runs 5 --seconds 10
    .venv/bin/python scripts/perf.py live --against origin/main
    .venv/bin/python scripts/perf.py play --profile /tmp/prof

Each run starts its own robot, gateway and page, settles, then measures for
``--seconds``. A browser scenario prints the page's main-thread CPU (CDP's
task time over wall time), style and layout ms per second, renders per
second (calls of app.js's ``render``), the JS heap after a GC, and the
gateway's process CPU (Linux ``/proc``). ``connect`` has no page: it warms a
gateway for ``--seconds`` on the busy robot, then connects a dashboard
socket. It counts the overflow gaps of the warm-up and of the connect, the
seconds to ``backfill_done``, and the longest time between two transition
drains (a ``WireTap``'s) in each: the publisher keeps the newest 1,000.

``--against REF`` runs ``git archive REF``'s gateway and dashboard too
(robots and fixtures stay this tree's), alternating with this tree run by
run, and prints both medians [min-max]; a difference whose ranges overlap is
"within noise". ``--profile DIR`` writes the page's ``.cpuprofile`` (and
prints its top functions) and runs the gateway under py-spy (speedscope
JSON); the profilers' overhead is in the numbers then. Scenarios needing
Playwright and Chrome (or py-spy) skip without them.
"""
import argparse
import contextlib
import math
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from klein.btlog import write_btlog  # noqa: E402
from tests.harness.probes.browser import BrowserProbe  # noqa: E402
from tests.harness.probes.gateway import GatewayProbe  # noqa: E402
from tests.harness.probes.wire import WireTap  # noqa: E402
from tests.harness.targets import MockTarget, ReplayTarget  # noqa: E402

# A scenario: the robot (the barista mock, the big tree served live, or none
# and the big file opened), the view, and whether it plays the file.
SCENARIOS = {
    "live": {"robot": "barista", "view": "tree"},
    "live-timeline": {"robot": "barista", "view": "timeline"},
    "big": {"robot": "big", "view": "tree"},
    "play": {"robot": None, "view": "timeline", "play": True},
    "connect": {"robot": "big", "view": None},
}
SETTLE_S = 2.0
CONNECT_HOLD_S = 5.0
TICK = os.sysconf("SC_CLK_TCK")

# Counts app.js's render() calls; window.render is a setter its own calls see.
COUNT_RENDERS = """() => { if (window.__renders !== undefined) return;
    window.__renders = 0; const inner = window.render;
    window.render = () => { window.__renders++; inner(); }; }"""


def big_tree():
    """A Sequence of 12 stages of 6 steps of 7 actions (589 nodes): its XML and
    ``[(stage uid, [(step uid, [action uids])])]``."""
    uid, body, shape = 1, [], []
    for s in range(12):
        stage, steps = uid + 1, []
        body.append(f'<Sequence name="stage{s}" _uid="{stage}">')
        uid += 1
        for j in range(6):
            step, leaves = uid + 1, list(range(uid + 2, uid + 9))
            uid += 8
            body.append(f'<Sequence name="step{s}_{j}" _uid="{step}">' + "".join(
                f'<Act{k} name="act{s}_{j}_{k}" _uid="{leaf}"/>' for k, leaf in enumerate(leaves))
                + "</Sequence>")
            steps.append((step, leaves))
        body.append("</Sequence>")
        shape.append((stage, steps))
    xml = ('<root BTCPP_format="4" main_tree_to_execute="Main"><BehaviorTree ID="Main"'
           f' _fullpath="Main"><Sequence name="mission" _uid="1">{"".join(body)}</Sequence>'
           "</BehaviorTree><TreeNodesModel>"
           + "".join(f'<Action ID="Act{k}"/>' for k in range(7)) + "</TreeNodesModel></root>")
    return xml, shape


def run_step(records, t, rng, step, leaves):
    """One step's actions in turn until one fails (now and then); the time after."""
    records.append((t, step, 1))
    for leaf in leaves:
        records.append((t, leaf, 1))
        t += rng.choice((200, 400, 800, 1200))
        result = 3 if rng.random() < 0.004 else 2
        records.append((t, leaf, result))
        if result == 3:
            break
    records += [(t, step, result)] + [(t, leaf, 0) for leaf in leaves]
    return t


def big_btlog(path, minutes=3):
    """``big_tree()`` running for ``minutes``, about 5,000 transitions a second."""
    (xml, shape), rng = big_tree(), random.Random(7)
    records, t = [], 0
    while t < minutes * 60_000_000:
        records.append((t, 1, 1))
        for stage, steps in shape:
            records.append((t, stage, 1))
            for step, leaves in steps:
                t = run_step(records, t, rng, step, leaves)
            records += [(t, stage, 2)] + [(t, step, 0) for step, _ in steps]
        records += [(t, 1, 2)] + [(t, stage, 0) for stage, _ in shape] + [(t, 1, 0)]
        t += 20_000
    path.write_bytes(write_btlog(xml, 1_760_000_000_000_000, records))
    return path


def process_cpu_s(pid):
    """CPU seconds (user + system) of ``pid`` and its children (py-spy's gateway)."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
    except OSError:
        return 0.0
    return (int(fields[11]) + int(fields[12])) / TICK + sum(process_cpu_s(int(c)) for c in children)


@contextlib.contextmanager
def stack(spec, checkout, fixture, profile):
    """The scenario's robot and a gateway (``checkout``'s) on it, through a
    ``WireTap`` for ``connect``; yields the gateway and the tap."""
    robot = MockTarget(tree=None) if spec["robot"] == "barista" else (
        ReplayTarget(fixture) if spec["robot"] == "big" else None)
    with contextlib.ExitStack() as held:
        port, tap = 9, None                 # 9: no robot, the file opened
        if robot:
            port = held.enter_context(robot).port
        if spec["view"] is None:
            tap = held.enter_context(WireTap(port))
            port = tap.port
        args = ("--open-log", str(fixture)) if robot is None else ()
        yield held.enter_context(GatewayProbe(
            port, extra_args=args, checkout=checkout, profiler="py-spy" if profile else None,
            profile_path=profile and f"{profile}.speedscope.json")), tap
    if profile:                             # written as the gateway stopped
        print(f"    gateway profile: {profile}.speedscope.json", flush=True)


def page_metrics(browser, cdp, gw):
    """Running totals (CDP's are seconds since ``Performance.enable``)."""
    metrics = {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
    return {"cpu %": 100 * metrics["TaskDuration"], "style ms/s": 1000 * metrics["RecalcStyleDuration"],
            "layout ms/s": 1000 * metrics["LayoutDuration"],
            "renders/s": browser.page.evaluate("window.__renders"),
            "gateway ms/s": 1000 * process_cpu_s(gw.proc.pid), "wall": time.perf_counter()}


def show(browser, spec):
    """Open the page as the scenario has it, and settle."""
    page = browser.page
    browser.open(wait_nodes=0)
    page.wait_for_function("shownRecording()?.head != null", timeout=120_000)
    page.evaluate("() => unfoldAll()")
    browser.view(spec["view"])
    if spec.get("play"):                    # an opened file opens paused at its start
        page.evaluate("() => KleinBar.actions.playPause()")
        page.wait_for_function("clock.mode === 'playing'")
    page.evaluate(COUNT_RENDERS)
    page.wait_for_timeout(SETTLE_S * 1000)


def browser_run(spec, gw, seconds, profile):
    browser = BrowserProbe(gw.url).start()
    try:
        cdp = browser.page.context.new_cdp_session(browser.page)
        cdp.send("Performance.enable")
        show(browser, spec)
        before = page_metrics(browser, cdp, gw)
        cpuprofile = f"{profile}.cpuprofile" if profile else None
        with browser.cpu_profile(cpuprofile) if profile else contextlib.nullcontext() as prof:
            browser.page.wait_for_timeout(seconds * 1000)
        after = page_metrics(browser, cdp, gw)
        wall = after.pop("wall") - before.pop("wall")
        out = {key: (after[key] - before[key]) / wall for key in after}
        out["heap MB"] = browser.heap_used() / 1e6
        if profile:
            print(f"    page profile: {cpuprofile}\n" + prof.summary(top=12), flush=True)
        return out
    finally:
        browser.close()


def overflows(frames):
    """Overflow gaps sent in the backfill (the warm-up's) and after it (connecting's)."""
    done = next((i for i, f in enumerate(frames) if isinstance(f, dict)
                 and f.get("type") == "backfill_done"), len(frames))
    at = [i for i, f in enumerate(frames) if isinstance(f, dict) and f.get("type") == "gap"
          and f.get("kind") == "overflow"]
    return sum(i < done for i in at), sum(i > done for i in at)


def longest_drain_ms(tap, since, until):
    """The longest wait for a ``t`` request that came in ``[since, until)``."""
    at = [m["t"] for m in tap.requests("t")]
    return 1000 * max((b - a for a, b in zip(at, at[1:]) if since <= b < until), default=0.0)


def connect_run(gw, tap, seconds):
    """Warm the gateway on the robot, then connect a dashboard."""
    start = time.monotonic()
    time.sleep(seconds)
    cpu0, t0 = process_cpu_s(gw.proc.pid), time.monotonic()
    with gw.watch() as ws:
        ws.wait_for(lambda w: w.of_type("backfill_done"), timeout=60)
        backfill = time.monotonic() - t0
        time.sleep(max(0.0, CONNECT_HOLD_S - backfill))
    warm, gaps = overflows(ws.frames)
    return {"warm-up gaps": warm, "gaps": gaps, "backfill s": backfill,
            "warm-up drain ms": longest_drain_ms(tap, start + SETTLE_S, t0),
            "drain ms": longest_drain_ms(tap, t0, math.inf),
            "gateway ms/s": 1000 * (process_cpu_s(gw.proc.pid) - cpu0) / (time.monotonic() - t0)}


def one_run(name, checkout, fixture, seconds, profile):
    spec = SCENARIOS[name]
    with stack(spec, checkout, fixture, profile) as (gw, tap):
        if tap:
            return connect_run(gw, tap, seconds)
        return browser_run(spec, gw, seconds, profile)


def change(before, after):
    """``after`` against ``before``: "within noise" when their ranges overlap."""
    if min(before) <= max(after) and min(after) <= max(before):
        return "within noise"
    base = statistics.median(before)
    return f"{100 * (statistics.median(after) / base - 1):+.0f}%" if base else "changed"


def summary(name, results):
    """Median [min-max] per metric and version; with two versions, the change."""
    labels = list(results)
    print(f"\n{name}: {len(results[labels[0]])} runs\n" + f"{'':16}"
          + "".join(f"{label:>24}" for label in labels))
    for key in results[labels[0]][0]:
        values = [[run[key] for run in results[label]] for label in labels]
        cells = "".join(f"{statistics.median(v):.1f} [{min(v):.1f}-{max(v):.1f}]".rjust(24)
                        for v in values)
        print(f"{key:16}{cells}   {change(*values) if len(values) == 2 else ''}".rstrip())


def archive(ref, into):
    """``git archive ref`` unpacked into ``into``: a checkout to run."""
    tar = subprocess.run(["git", "-C", str(REPO_ROOT), "archive", ref], check=True,
                         capture_output=True).stdout
    subprocess.run(["tar", "-x", "-C", str(into)], input=tar, check=True)
    return into


def profile_scenario(name, args, versions, fixture):
    results = {label: [] for label in versions}
    for i in range(args.runs):
        order = list(versions) if i % 2 == 0 else list(reversed(versions))
        for label in order:
            prof = args.profile and Path(args.profile) / f"{name}-{label.replace('/', '_')}-{i}"
            run = one_run(name, versions[label], fixture, args.seconds, prof)
            results[label].append(run)
            print(f"  {name} run {i} {label}: "
                  + ", ".join(f"{k} {v:.1f}" for k, v in run.items()), flush=True)
    summary(name, results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog=__doc__.split("\n\n", 1)[1])
    parser.add_argument("scenarios", nargs="+", choices=SCENARIOS, metavar="SCENARIO",
                        help=f"of {', '.join(SCENARIOS)}")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--seconds", type=float, default=10.0,
                        help="measured per run (connect: the warm-up)")
    parser.add_argument("--against", metavar="REF", help="compare with this git ref")
    parser.add_argument("--profile", metavar="DIR", help="write CPU profiles here")
    args = parser.parse_args(argv)
    if args.profile:
        Path(args.profile).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="klein-profile-") as tmp:
        versions = {"worktree": REPO_ROOT}
        if args.against:
            ref = Path(tmp) / "ref"
            ref.mkdir()
            versions = {args.against: archive(args.against, ref), **versions}
        fixture = None
        if any(SCENARIOS[n]["robot"] != "barista" for n in args.scenarios):
            fixture = big_btlog(Path(tmp) / "big.btlog")
        for name in args.scenarios:
            try:
                profile_scenario(name, args, versions, fixture)
            except unittest.SkipTest as skip:
                print(f"{name}: skipped, {skip}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

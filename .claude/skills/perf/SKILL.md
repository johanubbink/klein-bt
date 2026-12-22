---
name: perf
description: Investigate where klein spends CPU, memory or time (dashboard or gateway) and whether a change makes it faster, by measurement only: A/B runs with spread, profiles that name the function, and for each cost whether a cheaper way to show the same thing exists. Use when the user asks why something is slow, to make klein snappier, or whether a change helps performance.
---

# /perf: measure, don't speculate

Tools: `python scripts/perf.py` (scenarios, `--against REF`, `--profile DIR`),
`scripts/measure.py` (the pass/fail budgets), and docs/testing.md, "Opt-in scripts"
(`BrowserProbe.cpu_profile`, `GatewayProbe(profiler=..., asyncio_debug=True)`).

1. **Baseline first, no edits.** Run the scenarios that match the question
   (a small tree and a big one: costs that matter scale with size). Report
   its medians with [min–max] (the default 5 runs; 3 misled), never one number.
2. **Name the cost.** `--profile` until a function or a browser phase
   (style, layout, paint) owns it. klein's own JS is often cheap; style
   recalc and paint from CSS (`:has()`, SVG animations, transitions) are not.
3. **For each cost, ask what the user would lose.** A cheaper way to show
   the same thing (a step instead of a smooth motion, a still mark, less
   drawn off-screen) can beat optimising code. Prototype by injecting CSS/JS
   or monkeypatching, outside `klein/`, and measure each variant.
4. **A/B honestly.** `--against main`; what it calls "within noise" is
   noise, say so. One benchmark on the machine at a time (agents running
   tests or benchmarks skew both).
5. **Report** a table: thing · scenario · cost now · change · cost after ·
   what the reader loses · lines · risk · verdict (do it / maybe / not worth
   it). Keep "measured" and "not measured" apart; headless Chrome renders
   in software, so say when paint may differ on a real GPU.
6. **Changes go through `/feature`**, with the user choosing anything
   visible (show options: a page or GIFs, with their numbers).

Gotchas: a profiler must launch the gateway (attaching is often refused:
ptrace) and stop it with SIGINT so it writes; the venv's `klein-bt` may
serve another checkout (use `python -m klein.cli` with `PYTHONPATH`); a
faster page can expose races in UI tests (fix the test, check it's a race).

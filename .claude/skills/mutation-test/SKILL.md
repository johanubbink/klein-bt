---
name: mutation-test
description: Mutation-test klein's Python modules with mutmut against the unit tier, triage the surviving mutants into noise, real test gaps and bugs, and report. Use when the user asks for mutation testing, a mutation score, or "how good are the tests" for klein modules.
---

# /mutation-test: how well do the tests pin the code?

Arguments: the modules to mutate, e.g. `klein/recording.py klein/btlog.py`.
No arguments: the pure core plus the recorder, `klein/recording.py
klein/groot2_protocol.py klein/layout.py klein/btlog.py klein/streaming.py
klein/recorder.py` (~2000 mutants, ~5 min on 16 cores).

## 1. Run it

```bash
.claude/skills/mutation-test/mutate.sh <scratchpad>/mutation <modules...>
```

It clones the committed HEAD into the scratch dir, so commit or stash first if
the change under test isn't committed. It builds its own venv, so the repo
and your dev venv are left untouched. It then runs mutmut against `tests/unit`
and writes `summary.txt` (the counts and survivors per function) and
`survivors.txt` (each survivor's diff). In the progress line, 🎉 is killed,
🙁 survived and ⏰ timed out.

Scope: only modules whose behaviour `tests/unit` observes. Don't mutate
`gateway.py`, `robot_link.py`, `routes.py` or `cli.py`: their tests depend on
sockets and timing, so the mutants come back flaky or as timeouts. The
UI and integration tiers are far too slow to run once per mutant. The JS
models aren't covered by mutmut (StrykerJS with a `command` runner over the
gjs vector tests would be the route).

## 2. Triage every survivor

Read `survivors.txt` beside the code. Sort each mutant into one bucket:

- **Equivalent / noise**: the program can't tell the difference. Examples:
  `"UTF-8"` for `"utf-8"`, `None` for `False` as a falsy flag, array
  typecodes (`"Q"` for `"q"`) on values that are never negative, renamed
  stderr text, `c.copy()` where sharing was only an optimisation. Ignore these.
- **Covered by another tier**: for example the unrolled tree's dict keys in
  `layout.py`, which the UI tier checks. Ignore these, but say so.
- **Test gap**: the code makes a promise (a docstring, a cap, a boundary)
  and no unit test would notice it broken. Check by hand: apply the mutant
  (`mutmut apply <name>` in the clone, or edit a copy), read what changes.
- **Bug**: the mutant reveals that the *original* code is wrong or
  fragile, e.g. a loop whose exit depends on a return value that can lie.
  Reproduce it with a few lines against `klein.*` in the real venv before
  calling it a bug. Then say whether it's reachable from the real callers
  (gateway, recorder, `--open-log`), and how.

## 3. Report

- The score per module group (killed / total), and how many survivors were
  noise.
- Bugs first: repro, reachability, the smallest fix.
- Then the test gaps, grouped by the promise they leave unguarded, each with
  the existing test class or table to extend.
- Recommend; don't fix. Fixes go through `/feature` (implementer → check →
  reviewer), one branch for a bug and its tests, one for test-only gaps.
  After they merge, rerun this skill on the same modules to confirm the
  survivors are gone.

Previous run, for comparison (Nov 2026, tests/unit): `recording` +
`groot2_protocol` 664/727 killed; `layout` + `btlog` + `streaming` +
`recorder` 1217/1356 killed. It found a latent hang in the blackboard
sub-cap and five test gaps.

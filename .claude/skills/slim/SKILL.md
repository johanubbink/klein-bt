---
name: slim
description: Slim klein down with no behaviour change: measure sizes, map facts stated in more than one home, trim comments and docs, merge duplicate tests and drop dead code, on a branch, one commit per step. Use before a release, or when the user asks to slim, de-duplicate or trim comments and docs.
---

# /slim: one home per fact, comments that say what code can't

Principles: CLAUDE.md, "Size". No user-visible change and no feature removed (list
candidates instead). Never hand-edit `<!-- gen:… -->` sections; header first
clauses feed architecture.md's module map; keep the DOM-free marker lines and the
token comments in styles.css. Leave d3, released CHANGELOG entries, LICENSE
and assets/ alone. No Claude attribution in commits.

1. **Inspect, no edits.** `python scripts/check.py --diff main` (size report);
   lines per doc section; a map of ~20 facts (thresholds, timings, wording)
   and every place each is stated; candidates with a line estimate per
   category; cold load (bytes, requests, time to first tree against the
   mock) and `scripts/measure.py`. Post it and **wait for a go-ahead**.
2. **On a branch, smallest risk first**, `python tests/run.py --tier ci`
   after each commit, each titled by what it removed:
   - a. One home per fact: delete restated facts or leave a few-word pointer;
     `scripts/docs.py --check` must stay clean (fix every reference).
   - b. Comments: split files across parallel agents with one brief; gate
     with `python .claude/skills/slim/verify_comments.py HEAD`, which fails
     unless only comments changed (Python ASTs, stripped JS/CSS).
   - c. Tests: merge only where another test demonstrably guards the same
     behaviour; never weaken an assertion; keep tests named by behaviour.
   - d. Code: only unused parameters, dead fields, unreachable code. Put
     wrappers and duplicate helpers that need judgment in the report.
3. **Gate**: `python tests/run.py -j 4`, `python scripts/check.py --diff
   main`, measurements no worse than `main` measured the same way.
4. **Report**: before/after table, load numbers, net diff per commit, facts
   moved, what was left alone and why, any flake named. If budgets went
   down, lower `SIZE_BUDGETS` to the new values plus ~5 %.

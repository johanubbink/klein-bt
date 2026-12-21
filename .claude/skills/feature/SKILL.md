---
name: feature
description: Builds a klein change in three phases. Plan it with the user, then the implementer agent builds it test-first, then the reviewer agent cleans it up. Use when the user asks for a feature, a fix or a refactor in klein.
argument-hint: "[what to build or fix]"
---

# /feature: plan → implement → review

Request: $ARGUMENTS

You are the coordinator. You plan and check; the agents do the long work.
One thorough agent per phase. Don't add a second reviewer, and don't redo an
agent's checks in full yourself.

## 1. Plan (main session, with the user)

- Explore enough to know the files, the seams and the tier that observes the
  behaviour. If the work continues earlier work, read its handoff notes (a
  `HANDOFF.md` beside the repo, if there is one).
- Write the plan: the goal, the behaviour to pin with tests (which existing
  table, scenario or class to extend), the code changes, the docs to update,
  and the acceptance criteria. Use plan mode for anything non-trivial.
- **Get the user's approval before continuing.** Settle the open design
  questions now, not in the agents.
- Branch from an up-to-date main: `feature/<short-name>`.

## 2. Implement: the `implementer` agent

Spawn `implementer` with the whole approved plan pasted in (it can't see this
conversation), the branch, and anything already ruled out. Wait for it.

## 3. Quick check (you)

- `python tests/run.py --tier ci`, and the test classes the report names.
- Read the diff. Does it match the plan? Do the tests pin the behaviour?
- Dashboard change: look at the screenshots (`KLEIN_SHOTS=1`) or run it
  against `klein-bt-mock`.
- If something is clearly wrong, send it back to the same agent
  (SendMessage) with the specifics, rather than starting a new one.

## 4. Review: the `reviewer` agent

Spawn `reviewer` with the branch, the base (`main`) and a short summary of
what the change is for and what the implementer reported (decisions and open
points). Wait for it.

## 5. Wrap up

- Quick check again: the CI tier, `python scripts/check.py --diff main`, the
  reviewer's diff.
- Tell the user what was built, what the tests guard, what the reviewer
  changed (with complexity before -> after), and anything left open.
- Commit or open a PR only when the user asks. No Co-Authored-By or Claude
  credit in klein commits.

## Pace

- Run `scripts/measure.py` only when a performance-sensitive path changed.
- No suite-timing comparisons and no flake loops, in any phase.
- Small change (a few lines, one obvious test)? Say so and offer to do it
  directly instead of running the pipeline.

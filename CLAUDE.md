# klein

A Python CLI (`klein-bt`) that connects to a running BehaviorTree.CPP v4 robot
over ZeroMQ and streams live tree status + blackboard values to a D3.js
browser dashboard.

## Read these first

- `docs/protocol.md` — the Groot2 publisher wire protocol. Old two-port
  configs found online (5555/5556) are Groot v1 / BT.CPP v3, a different one.
- `docs/architecture.md` — the design, the reasons behind it, and the module map.
- `docs/usage.md` — the user guide; `docs/testing.md` — tiers, harness, gate.
- `docs/ui-rules.md` — the dashboard's UI rules; every change under
  `klein/static/` follows them.

## Layout

The module map is `docs/architecture.md`, "Module map", generated from each
module's header: write its first clause to stand alone as the module's summary.

- `klein/static/css/` — `styles.css` (the Dim and Crisp theme blocks, the
  page's base) and a stylesheet per area, linked by `index.html` in cascade
  order. `klein/static/d3.klein.min.js` is vendored: the D3 modules klein
  uses.
- The DOM-free modules (their headers say so) are checked by gjs vectors
  (`tests/make_vectors/`); `groot2_protocol.py` is the one source of the
  wire format, shared by the gateway (decode) and the mock (encode).
- `scripts/` — dev tools: `check.py` (the gate: lint, complexity, colour
  literals, docs, size), `docs.py` (generated doc sections, checked
  references), `make_demo.py` (the "Try it" site), `vendor_d3.py` (writes
  `d3.klein.min.js`), and the opt-in
  `measure.py`, `perf.py`, `make_gifs.py` and `shoot.py`.
- `tests/` — stdlib unittest, one directory per tier: `unit/` (in-process),
  `smoke/` (one end-to-end run), `integration/` (real robots and gateways),
  `ui/` (Playwright + Chrome); `harness/` (robot targets, probes, oracles),
  `run.py` (parallel runner).
- `.claude/` — the `implementer` and `reviewer` agents, the `/feature`,
  `/mutation-test`, `/slim` and `/perf` skills, and hooks running ruff and
  `scripts/docs.py` on every file Claude edits.

## Working on it

- Setup: `pip install -e '.[dev]'`.
- Tests: `python tests/run.py` (every tier), `--tier ci` (what CI runs) or
  `tests.ui.test_log` (just those). Stdlib unittest, no pytest.
- Checks: `python scripts/check.py --diff main` before a PR: ruff clean, no
  changed function more complex than its limit, sizes within budget.
- Tests are few, real regression tests: extend an existing table or scenario
  before adding a class, and name tests by the behaviour they guard.
- UI colours come only from the theme tokens in `klein/static/css/styles.css`
  (`docs/ui-rules.md` §2).
- Manual run without a robot: `klein-bt-mock --port 1777` in one shell,
  `klein-bt --robot-port 1777` in another.
- Protocol questions are settled by the BehaviorTree.CPP source
  (`src/loggers/groot2_publisher.cpp`), not by guessing.
- When the wire protocol, the design or a reason behind it changes, update
  `docs/` in the same change (`tests/unit/test_protocol.py` checks
  protocol.md's tables). Behaviour detail lives in tests, not docs.
- Generated doc sections (`<!-- gen:NAME -->`) are rewritten by
  `scripts/docs.py`: change the source (a module header, a docstring,
  `KEYS`, a token, a CLI flag), not the section.
- User-visible changes get a line under `## [Unreleased]` in `CHANGELOG.md`.
- Dashboard feature modules don't import each other; `app.js` connects them
  through hooks.
- Structures that rule out whole classes of bugs: state that is on or off
  is derived in one place from all its inputs and recomputed when any
  changes; a snapshot is read, never the live object; a liveness limit
  (a transition drain before the publisher's 1,000 overflow) is measured
  (`scripts/perf.py connect`), not assumed.

## Size

klein stays small so it stays easy to read and to change. Principles, to
apply with judgment:
- **Say each thing once, where a reader would look for it.** Tests and
  constants pin behaviour; `docs/` explains the design and why; the protocol
  doc mirrors the wire format; the UI rules hold what contributors follow.
  Elsewhere, point rather than repeat: copies drift.
- **Comments say what the code can't:** the reason, an invariant or hazard,
  a fact from BT.CPP and where it comes from.
- **Prefer removing to adding.** A fix that drops an assumption beats one
  that adds a case; a regression test beats a new paragraph.
- **Notice growth.** `scripts/check.py --diff main` shows the net lines per
  area against `SIZE_BUDGETS`; a PR says what it added and why.

# klein

A Python CLI (`klein-bt`) that connects to a running BehaviorTree.CPP v4 robot
over ZeroMQ and streams live tree status + blackboard values to a D3.js
browser dashboard.

## Read these first

- `docs/protocol.md` — the Groot2 publisher wire protocol (ports, framing,
  request types). The robot binds `port` (REP, all data) and `port + 1` (PUB,
  breakpoints only — klein doesn't use it). Old two-port configs found online
  (`groot_zmq_*_port`, 5555/5556) are Groot v1 / BT.CPP v3, a different protocol.
- `docs/architecture.md` — gateway design: one REQ socket + two pollers,
  subtree unrolling, single-port HTTP + WebSocket serving.
- `docs/testing.md` — the test tiers, the harness, and the lint and
  complexity gate.
- `docs/ui-rules.md` — the dashboard's UI rules (tokens, components,
  gestures, selection, keys, time and mode, copy, don'ts); every change under
  `klein/static/` follows them.

## Layout

- `klein/groot2_protocol.py` — protocol constants + reply decoding (status,
  transitions, blackboards); the single source of truth shared by gateway
  (decode) and mock robot (encode).
- `klein/layout.py` — FULLTREE XML -> `parse_layout` -> one frozen `TreeLayout`
  (the unrolled tree, uids, ports, categories, blackboard names); pure.
- `klein/robot_link.py` — `RobotLink`, the one REQ socket to the robot (lock,
  timeout, re-creation, request headers): a `Reply`, or `RobotTimeout` /
  `RobotRefused`. Tests pass a fake as `KleinGateway(..., link=)`.
- `klein/gateway.py` — the gateway process: the handshake, the two pollers
  driving the recorder, the robot frame, the WebSocket and `run()`.
- `klein/recorder.py` — the recording session: `Recorder` arms segments
  (`r start` + S baseline), drains `t`, overflow/outage gaps, a publisher that
  can't record.
- `klein/routes.py` — the plain-HTTP side of the port: every file in `static/`,
  the `/log*` downloads incl. `/log.zip`, `/debug/state`.
- `klein/cli.py` — the `klein-bt` CLI: its flags and startup banner.
- `klein/recording.py` — the recording model: segments, 1024-record chunks with
  keyframes, `state_at`, blackboard track, tree runs, eviction (named
  policies) and size caps.
- `klein/btlog.py` — FileLogger2 `.btlog` read/write, per-run export,
  `.bb.jsonl` blackboard sidecar, `load_btlog` for an opened file.
- `klein/streaming.py` — streams the recording to browsers (backfill, then
  incremental binary record frames).
- `klein/mock_robot.py` — fake publisher (`klein-bt-mock`) for robot-free runs:
  `ScriptedPublisher` / `ReplayPublisher` and a socket-free `handle()`.
- `klein/mock_barista.py` — the mock's default tree, a robot barista (76 nodes,
  Rinse used twice), and the small tick interpreter that writes its script
  from a table of orders; no wire code.
- `klein/static/` — dashboard, native ES modules, no build step: `index.html`
  sets the theme and loads D3, then `app.js` (the root: the hooks, `render`, the one key listener, the one
  selection, and the one "Page globals" block the tests and scripts use), which imports the rest:
  `tree.js` (the canvas: cards, gestures, folds (the one fold set)), `camera.js` (its pan, zoom and
  camera moves, aimed at the visible part of the canvas), `cardtext.js` (its
  cards' text measure and a search's matches on them), `icons.js` (its
  status and category marks and the buttons' icons as SVG strings, Lucide
  geometry, ISC header), `inspector.js` (the selected node's or key's panel),
  `rail.js` (the rail: Tree and Timeline views) over `views.js` (which view is
  shown, for the modules that paint in one), `settings.js` and
  `keysheet.js` (the rail's theme/layout and `?` popovers), `recorder.js`
  (the rail's recorder and Save), `connection.js` (the WebSocket, the two
  links, the waiting line), `banners.js`, `frames.js` (the latest frames),
  `blackboard.js` (the Blackboard panel: boards, key rows, key-card links),
  `find.js` (the search field, top right: its list and keys), `renderers.js`, `ui.js`
  (toolkit: drag, panes, writes, storage, where the focus is for the keys), `log.js` (the Log: the Timeline's window's rows, top left of the Timeline view),
  `bar.js` (the bottom bar: the transport with its failure buttons, the live box, − 30 s +, the
  cursor keys' actions), `timeline.js` (the Timeline view's Timeline: painting
  and gestures) over `rows.js` (its rows and reveal; the folds are the canvas's, one set with the tree map) and
  `tracks.js` (bars, bands, axis), `treemap.js` (the Timeline view's tree map, top right, the inspector docked beside it; folded nodes as +N pills), `splits.js` (the splitters, sizes kept per browser: the sidebar's edge, which folds it, and the Timeline view's two, Log | map and top | Timeline),
  `overview.js` (the overview strips: the bar's long strip and the zoomed-in one) over `scrollbar.js` (the long strip's scrollbar) and `flag.js` (the cursor flag, painted in the zoomed-in strip's ticks and the Timeline's ruler). Pure,
  DOM-free and checked by gjs vectors: `recording.js` + `cursor.js` (browser
  mirror of the recording and the fold set's ids (`foldedIds`), and the shared cursor, with `[` / `]`'s steps), `window.js` (the Timeline's
  window and a typed length, `parseSpan`; where the bar's long strip lies: `longStrip`, with `stripWindow` its scrollbar read backwards), `view.js` (what a render shows, blackboard marks, the Timeline's
  window contents and key levels, the Log's anchor, the Log's window rows, the splitters' sizes, card widths, first
  folds, fold rings and tooltips, the running path, matches below a fold, a node's ports with their values, where the cursor flag sits (`flagPlace`)), `facts.js` (the inspector's activity strip and facts line: `nodeActivity`, `nodeFacts`, `keyActivity`, `keyFacts`, `keyKind`), `keys.js` (the key table, what a
  press means and the `?` sheet: `chord`, `resolve`, `sheet`), `format.js`
  (the words for elapsed times, durations, lengths and counts; `escapeHtml`), `search.js`
  (what a query finds: the fuzzy matcher, ranked results, the Timeline's
  filter), `findlist.js` (the search list's markup and ↑ / ↓), `lanes.js` (the Timeline's lanes and the inspector's strips as markup), `words.js`
  (what is kept, the strips' tooltip, a Log row's change),
  `selection.js` (the one selection: a
  click, the double-click that undoes it). `styles.css` (the Dim and Crisp theme blocks: all
  UI colours come from them), vendored D3.
- `scripts/` — dev tools: `check.py` (lint + complexity gate), and the opt-in
  `measure_worst_case.py`, `make_gifs.py`.
- `tests/` — stdlib unittest, one directory per tier: `unit/` (in-process),
  `smoke/` (one end-to-end run), `integration/` (real robots and gateways),
  `ui/` (Playwright + Chrome); `harness/` (robot targets, probes, oracles),
  `run.py` (parallel runner).
- `.claude/` — shared Claude Code setup: the `implementer` and `reviewer`
  agents, and a hook that runs ruff on every Python file Claude edits.

## Working on it

- Setup: `pip install -e '.[dev]'` (Playwright for the UI tests; ruff,
  complexipy and lizard for `scripts/check.py`).
- Tests: `python tests/run.py` runs every tier in parallel; `--tier ci` runs
  what CI runs (`tests/unit` + `tests/smoke`, a few seconds); `tests/ui` or
  `tests.ui.test_log` runs just those. Stdlib unittest, no pytest. See
  `docs/testing.md`.
- Checks: `python scripts/check.py --diff main` before a PR: ruff must be
  clean, and no changed function may get more complex than its limit allows
  (Python cognitive complexity 15, JS cyclomatic 15). Plain
  `python scripts/check.py` lists the repo's hotspots.
- Tests are few, real regression tests: extend an existing table or scenario
  before adding a class, and name tests by the behaviour they guard.
- UI colours come from the theme blocks' tokens in `klein/static/styles.css`
  (`docs/ui-rules.md` §2); never hard-code a hex, rgb or hsl value elsewhere.
  `scripts/check.py` lists them, and `--diff` fails on a new one.
- Manual run without a robot: `klein-bt-mock --port 1777` in one shell,
  `klein-bt --robot-port 1777` in another.
- Protocol questions are settled by the BehaviorTree.CPP source
  (`src/loggers/groot2_publisher.cpp`), not by guessing.
- When the protocol or gateway design changes, update `docs/` in the same
  change; `groot2_protocol.py` and the docs must not drift apart.
- User-visible changes get a line under `## [Unreleased]` in `CHANGELOG.md`.
- Dashboard feature modules don't import each other; `app.js` connects them
  through hooks.

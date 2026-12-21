# klein

A Python CLI (`klein-bt`) that connects to a running BehaviorTree.CPP v4 robot
over ZeroMQ and streams live tree status + blackboard values to a D3.js
browser dashboard.

## Read these first

- `docs/protocol.md` — the Groot2 publisher wire protocol. Old two-port
  configs found online (5555/5556) are Groot v1 / BT.CPP v3, a different one.
- `docs/architecture.md` — the design and the reasons behind it.
- `docs/usage.md` — the user guide; `docs/testing.md` — tiers, harness, gate.
- `docs/ui-rules.md` — the dashboard's UI rules; every change under
  `klein/static/` follows them.

## Layout

Generated from each module's header (`scripts/docs.py`): its first clause is
the module's one-line summary, so write that clause to stand alone.

<!-- gen:modules -->
- `klein/btlog.py` — FileLogger2 `.btlog` files, read and written in memory.
- `klein/cli.py` — the `klein-bt` command: parse the flags, build the gateway.
- `klein/gateway.py` — ZeroMQ→WebSocket telemetry gateway for BehaviorTree.CPP v4.
- `klein/groot2_protocol.py` — the Groot2 publisher wire protocol.
- `klein/layout.py` — a FULLTREE reply's XML, unrolled into the dashboard's tree.
- `klein/mock_barista.py` — the robot barista, `klein-bt-mock`'s default tree.
- `klein/mock_robot.py` — a fake BehaviorTree.CPP Groot2 publisher for testing klein.
- `klein/recorder.py` — the recording session: one publisher, recorded into a `Recording`.
- `klein/recording.py` — the in-memory recording of a robot's transitions.
- `klein/robot_link.py` — the one ZeroMQ REQ socket to a Groot2 publisher.
- `klein/routes.py` — the plain-HTTP side of the gateway's one port.
- `klein/streaming.py` — the recording, streamed to dashboards over the WebSocket.
- `klein/static/` — the dashboard, native ES modules, no build step; `index.html` sets the theme and loads D3, then `app.js`:
  - `app.js` — the dashboard's entry point and composition root.
  - `banners.js` — one stack of banners along the top of the canvas.
  - `bar.js` — the bottom bar, one row: the transport.
  - `blackboard.js` — the Blackboard panel, the sidebar's one panel.
  - `camera.js` — the tree canvas's camera: pan and zoom by hand, and every move the dashboard makes.
  - `cardtext.js` — the text on the canvas's cards.
  - `connection.js` — the two links the dashboard depends on.
  - `cursor.js` — the shared cursor: which moment of a recording the dashboard shows.
  - `facts.js` — the inspector's activity strip and facts line, decided without the DOM.
  - `find.js` — the search field, top right in both views, at one place that never moves.
  - `findlist.js` — the search field's list as markup.
  - `flag.js` — the cursor flag in a row of tick labels.
  - `focus.js` — what the tree shows: the shape.
  - `focusbar.js` — the views strip, top left in both views, in the search field's band.
  - `format.js` — the words the dashboard writes times, lengths, counts and sizes in.
  - `frames.js` — the latest frames, for when there is no recording to show.
  - `history.js` — undo and redo: two stacks of the states before and after each change, at most `limit` changes back.
  - `icons.js` — klein's marks as SVG markup: the category glyph a node wears.
  - `inspector.js` — the inspector: a panel on the right, from below the top strip down to the bar.
  - `keys.js` — the dashboard's keys: one table of what each key does.
  - `keysheet.js` — the key sheet (?), the rail's popover that lists the keys.
  - `lanes.js` — the Timeline's lanes as markup.
  - `log.js` — the Log, the Timeline view's top left pane.
  - `menu.js` — a menu at the pointer, a component like ui.js's helpers.
  - `namepath.js` — a node's name across trees: its name path, the names from the root down joined by "/".
  - `overview.js` — the overview strips: create(el, {zoomed}) makes one in el.
  - `rail.js` — the rail down the window's left edge.
  - `recorder.js` — the rail's recorder: a stack of fixed height above the key sheet and the settings, the same in every mode.
  - `recording.js` — the browser's mirror of the gateway's Recording.
  - `renderers.js` — how a blackboard value is turned into something readable.
  - `replay.js` — a recorded stream of klein's frames, played back as a source of frames in place of the WebSocket.
  - `rows.js` — the Timeline's rows (timeline.js paints their tracks).
  - `scrollbar.js` — the long strip's scrollbar, in the 8 px under the bar's overview strip.
  - `search.js` — what a query finds: klein's own fuzzy matcher.
  - `sections.js` — the inspector's sections, decided and written without the DOM.
  - `selection.js` — the one selection the dashboard shares.
  - `settings.js` — the settings, the rail's popover with the reader's two choices.
  - `splits.js` — the dashboard's splitters, each a pane.
  - `timeline.js` — the Timeline, the top of the Timeline view.
  - `tracks.js` — what the Timeline draws along its time axis for the window shown.
  - `tree.js` — the tree canvas: a card per node of the tree shown.
  - `treemap.js` — the tree map, the Timeline view's top right pane, beside the Log.
  - `ui.js` — the dashboard's toolkit: the DOM helpers every view uses.
  - `view.js` — what the dashboard shows, decided without the DOM.
  - `views.js` — which of the two views is shown, "tree" or "timeline", kept across visits.
  - `window.js` — the Timeline's window: the stretch of the recording it shows.
  - `words.js` — the dashboard's sentences about a recording, where format.js words one number.
<!-- /gen:modules -->

- `klein/static/css/` — `styles.css` (the Dim and Crisp theme blocks, the
  page's base) and a stylesheet per area, linked by `index.html` in cascade
  order. `klein/static/d3.v7.min.js` is vendored.
- The DOM-free modules (their headers say so) are checked by gjs vectors
  (`tests/make_vectors/`); `groot2_protocol.py` is the one source of the
  wire format, shared by the gateway (decode) and the mock (encode).
- `scripts/` — dev tools: `check.py` (the gate: lint, complexity, colour
  literals, docs, size), `docs.py` (generated doc sections, checked
  references), `make_demo.py` (the "Try it" site), and the opt-in
  `measure.py`, `make_gifs.py` and `shoot.py`.
- `tests/` — stdlib unittest, one directory per tier: `unit/` (in-process),
  `smoke/` (one end-to-end run), `integration/` (real robots and gateways),
  `ui/` (Playwright + Chrome); `harness/` (robot targets, probes, oracles),
  `run.py` (parallel runner).
- `.claude/` — the `implementer` and `reviewer` agents,
  and hooks running ruff and `scripts/docs.py` on every file Claude edits.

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

## Size

Each fact has one home; elsewhere at most a pointer of a few words. Never
restate in prose a number a constant or test holds.
- Exact behaviour (thresholds, timings, wording): the test that pins it.
- Wire format: `groot2_protocol.py`, with `docs/protocol.md`'s tables.
- Design, module boundaries and the reasons: `docs/architecture.md`.
- UI rules: `docs/ui-rules.md`. Use: `docs/usage.md`, README. Changes:
  one CHANGELOG line. A module's job: its header's first clause.
- A comment says what the code can't: why, an invariant or hazard, a
  BT.CPP fact with its source. No restating, history or doc copies.
- A bug fix first asks whether removing an assumption fixes it.
- A fix adds or extends one regression test; it touches docs only if a
  design reason changed.
- Every PR description states net lines for source, tests and docs
  (`scripts/check.py --diff main` prints them; budgets: `SIZE_BUDGETS`).

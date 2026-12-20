# Testing

klein's tests are stdlib `unittest`, in one directory per tier:

| Tier | What | Needs | Runs in |
| --- | --- | --- | --- |
| `tests/unit/` | in-process: the protocol, gateway logic (a stubbed robot), the recording model, `.btlog` files, streaming, the mock (each request through `handle`), the harness's own oracles, the demo site `scripts/make_demo.py` writes (two builds the same bytes, every file its page loads), and the dashboard's JS models under gjs | pyzmq; gjs for the JS models | CI, ~3 s |
| `tests/smoke/` | one end-to-end run: the mock and `klein-bt` as processes, from the page and live frames to a downloaded `.btlog` | — | CI, ~2 s |
| `tests/integration/` | real processes against ground truth: what the gateway records from the mock and from BT.CPP's real `t11`, the wire tap, the mock target | g++ and a BehaviorTree.CPP build for t11 | locally |
| `tests/ui/` | the dashboard in a real browser: cards, the rail and its views, settings, the sidebar and the Timeline view's splitters, camera, Log, Timeline, eviction, Save, opening a file, and the demo site played from a static server under a sub-path | Playwright + Chrome (or Playwright's Chromium) | locally |

```bash
pip install -e '.[dev]'                         # adds playwright (drives installed Chrome)
python tests/run.py                             # every tier in parallel, about 2 minutes at 4 jobs
python tests/run.py --tier ci                   # tests/unit + tests/smoke, what CI runs
python tests/run.py tests/ui                    # one tier
python tests/run.py tests.ui.test_log tests.unit.test_save.LogRoutesTest   # modules or classes
python tests/run.py --changed                   # only what the changes since main can affect
python -m unittest discover -s tests/unit -t .  # CI's own command (then tests/smoke)
KLEIN_SHOTS=1 python tests/run.py tests/ui      # also save screenshots, see below
KLEIN_COLOR_SCHEME=light python tests/run.py tests/ui   # the browser in a light system: Crisp
```

CI runs the unit and smoke tiers on every supported Python, with gjs on one of
them. Run the integration and UI tiers before you push a change to the
gateway, the recording or the dashboard.

`tests/run.py` (stdlib only) runs each test class in its own worker process,
`-j N` at once; `setUpClass` still runs once per class. The default is one
per CPU, but no more than the available memory allows at 6 GiB a job (a UI
class drives a real Chrome, a mock and a gateway); where that can't be read,
at most 4.
Most of the time is spent waiting on robots, gateways and browsers, so classes
side by side finish much sooner. The longest classes start first, by each
class's time in the last run that ran it, kept in `tests/.durations`
(git-ignored; a class not timed yet goes first, and without the file classes
run in discovery order), so a long class never starts last. It prints one summary (failures with their
tracebacks, skips, the slowest classes) and `-v` also prints each class's
output. Parallel classes can't collide: every process binds a free port and
works in its own temp dir. The two real-time checks that still fail on a
loaded machine are listed in `ALONE` and run after the rest, one at a time:
the t11 recording (its mission runs on its own clock) and the mock recording
(an outage within one 5 ms poll). `run.py` warns when an `ALONE` entry no
longer names a class. The dashboard's timing budgets are not in the suite:
`scripts/measure.py` measures them (see "Measurements").
Parallelism is per class, so the longest class is the floor of a run: a
class that grows past about 45 s alone is split by what it guards.

`--changed` (or `--changed=BASE`; the default base is `main`) runs only what
the changes since the base can affect, committed or not, and prints the
files and its choice: a changed test module runs itself, `klein/static/`
runs the unit and UI tiers, klein's Python runs the unit, smoke
and integration tiers, anything else under `tests/` or `scripts/` runs
everything, and other files (the docs) run nothing. It is the quick run
before a review; the full suite stays the gate.

Checks that need something optional **skip, never fail**, and say why:

| Needs | Used by | Skip reason when missing |
| --- | --- | --- |
| g++ and a built `BehaviorTree.CPP` (`$KLEIN_BTCPP_DIR`, or a `BehaviorTree.CPP` dir beside the repo or any parent) | `T11Target` | "no BehaviorTree.CPP checkout found", "build incomplete", "g++ not installed" |
| Playwright + Chrome (or Playwright's Chromium) | `BrowserProbe` | "Playwright not installed", "no browser Playwright can launch" |
| `gjs` | the JS model tests in `tests/unit/` | "gjs … not installed" |

The first run that needs t11 builds it (~4 s, cached in `tests/harness/.build/`).

## Changing tests

- Add a case to an existing table (`subTest`) or scenario before adding a test
  class; name tests by the behaviour they guard. Tests don't depend on the
  order they run in: a check that needs the scenario changed (a robot resumed,
  say) gets its own class.
- Shared code lives in one place, not in another test module: `tests/helpers.py`
  (in-process gateways and `FakeRobot`, `layout`, `random_records`,
  `.bb.jsonl` sidecars, `load_script` for a script of `scripts/`), `tests/harness/` (targets, probes, oracles, the
  debug-dump `Model`), `tests/make_vectors/` (vector scenarios) and
  `tests/ui/__init__.py` (`DashboardCase`, and `RenderCase` for the checks on a
  live mock: `test_render`, `test_canvas`, `test_blackboard_inspector`,
  `test_outage`).
- Don't loosen an oracle, widen a tolerance or add a skip to make a test pass
  without saying why in the commit. A check that is genuinely timing-bound
  is a measurement, not a test, and stays out of the suite.
- The harness decides what is correct independently of klein: `tests/harness/`
  never imports klein's code to decide what is correct, and
  `btlog_ref.py` shares no code with `klein/btlog.py`.
- No assertion depends on a screenshot.

## Lint and complexity — `scripts/check.py`

```bash
python scripts/check.py               # ruff, complexity hotspots, colour literals
python scripts/check.py --diff main   # ruff, the complexity ratchet vs main, colour literals
```

- **ruff** lints `klein/`, `tests/` and `scripts/` with the rules in
  `pyproject.toml` (bugs and dead weight, not style: there is no formatter).
  It must be clean.
- **Complexity**: cognitive complexity (complexipy) for klein's own Python,
  cyclomatic complexity (lizard) for the dashboard's JS; both limits are 15,
  set at the top of `check.py`. Tests aren't measured.
- Without `--diff` the functions over a limit are listed as hotspots, not
  failures. With `--diff REF` they are a ratchet: a changed file's function
  over its limit fails if it is new or more complex than at the merge base.
  So the existing hotspots don't block anything, but nothing gets worse; a
  change that touches one is a good moment to split it.
- **Colour literals**: a hex, `rgb(a)(` or `hsl(a)(` colour in
  `klein/static/` (CSS, JS, HTML; vendored D3 excluded) belongs only in the
  theme blocks of `css/styles.css` (`:root`, `:root[data-theme=…]` and
  `:root:not([data-theme=…])`, also inside an `@media` block;
  `docs/ui-rules.md` §2). CSS comments and selectors don't count, and a hex
  run followed by a name character (`#add-key`, `#bb-groups`) isn't a colour.
  In JS and HTML every other match counts, strings too: an id that reads as
  hex (`"#face"`) gets another name.
  One outside fails the check, with or without `--diff`.
  `tests/unit/test_tokens.py` checks the theme blocks themselves: every
  text and mark pair meets its WCAG contrast in Dim and in Crisp.
- CI runs the ratchet against a PR's base branch, and the plain check on
  pushes to main.

The tools are in the `dev` extras. Claude Code also runs ruff on every Python
file it edits (`.claude/hooks/ruff_edited.py`).

## The harness — `tests/harness/`

Every process a target or probe starts runs this checkout (`python -m
klein.…` with the repo on `PYTHONPATH`, never the `klein-bt` console scripts,
which may point at another tree), binds a free port (retried on a fresh one, up
to 3 times, if another socket took it first), and is killed on `stop()`, on
leaving its `with` block, and at interpreter exit. Targets and `GatewayProbe`
share one base, `targets.Process` (`port`, `proc`, `log()`, `stop()`, a work
directory that outlives the `with` block).

### Targets — `targets.py`

One interface: `start()`, `stop()`, `port`, `ground_truth()`, context manager.
Ground truth is always what the robot did, from the robot's side, as
`[(absolute_us, uid, live_status)]`, never anything klein reported.

<!-- gen:targets -->
- `terminate(proc, grace=3.0)`
- `scratch_dir(owner, prefix)`: A temp directory removed when `owner` is garbage-collected (or at exit).
- `repo_env()`: An environment whose `python -m klein.…` imports this checkout.
- `spawn(argv, log_path, cwd=REPO_ROOT, env=None)`: Start a tracked subprocess with stdout+stderr going to `log_path`.
- `free_port(pair=False)`: A TCP port free right now on 127.0.0.1 (and `port + 1` too, if `pair`).
- `robot_request(port, request_type, payload=None, timeout=1.0)`: One Groot2 request straight to a publisher; returns the reply frames.
- `wait_for_robot(port, proc=None, timeout=10.0, log_path=None)`: Block until a publisher on `port` answers FULLTREE; returns its XML.
- `launch(owner, argv_for, pick_port, cwd=REPO_ROOT, env=None, ready=None)`: Spawn `argv_for(port)` and wait for `ready(port, proc)`, retrying with a fresh port when the process lost its port to someone else.
- **`Process()`**: A tracked subprocess on a free port: `port`, `proc`, `log()`, `stop()`, and a context manager that starts it and stops it again. Methods: `start`, `stop`, `log`, `cleanup`.
- **`Target()`**: Base: a publisher process with `start`/`stop`/`port`/`ground_truth`. Methods: `ground_truth`.
- `read_truth_log(path)`: Parse a mock `--truth-log`: `([(abs_us, uid, status)], [publisher markers])`.
- **`MockTarget(tree='crossdoor', switch_every=0, replay=None, variants=False)`**: `klein.mock_robot` on a free port, with its `--truth-log` as ground truth. Methods: `start`, `restart`, `swap`, `ground_truth`, `publishers`.
- **`ReplayTarget(btlog_path)`**: The mock in `--replay` mode: a recorded `.btlog` served live, looping.
- `find_btcpp()`: The BehaviorTree.CPP checkout: `$KLEIN_BTCPP_DIR`, or a `BehaviorTree.CPP` directory next to this repo or any parent of it.
- `build_t11()`: Compile (or reuse) the port-argument t11; returns its path or raises SkipTest.
- **`T11Target()`**: The real BehaviorTree.CPP `t11_groot_howto` (CrossDoor, looping forever). Methods: `start`, `btlog_bytes`, `ground_truth`.
<!-- /gen:targets -->

The live mock only advances on STATUS requests, so it makes no transitions
unless something polls it. The mock's `r start` reply and its truth share one
clock, so a correct client sees offset 0; t11's reply and FileLogger2 differ by
one clock read (a few µs, constant). `robot_request(port, "S")` sends one
Groot2 request on its own socket, for driving a target without klein.

### Probes — `probes/`

Each probe owns its DOM or wire knowledge; a test calls its methods:
`wire.py` (`WireTap`), `gateway.py` (`GatewayProbe`, `DashboardSocket`) and
`browser.py` (`BrowserProbe`), with the page-side JavaScript it evaluates in
`page.py`. The
index below is generated from their docstrings, which say the details
(what a read returns, what a wait waits for).

A process launches one browser, on its first `BrowserProbe.start()`, and
every probe it starts after shares it: a run's worker pays for Chrome once,
not once per class. Each probe's page has a browser context of its own
(empty storage and cookies, its own viewport and colour scheme), closed by
`stop()`; the browser is relaunched when it has closed or crashed and shut
down when the process exits. While no probe has a page open, Playwright's
event loop is not marked as the thread's running one, so a later class's
`asyncio.run` still starts.

A probe's page starts in the vertical tree layout, which the UI tests'
geometry (below, right of, fold pills, camera fits) is written for: before
each load it stores `klein.layout` = `vertical` where none is stored
(`browser.py`'s `LAYOUT`). A test of the horizontal layout chooses it
(`set_layout`); `BrowserProbe(url, layout=None)` or `new_page(layout=None)`
stores nothing, so the page opens in the dashboard's own default,
horizontal.

The browser reports a dark system (the theme's Auto shows Dim) unless
`KLEIN_COLOR_SCHEME=light`, which runs the UI tests in Crisp and saves
their screenshots as `<name>-light.png`. `page.py`'s snippets
(`SETTLED`, `SHOWN_TIME`, `BOARDS`, `CONTROLS`, `THEME`, …) are the one
copy of each read, for tests that combine it with another in one JS task.

<!-- gen:probes -->
- `decode_message(direction, frames)`: One ZMTP message (all frames up to MORE=0) as a Groot2 record dict.
- **`WireTap(upstream_port)`**: A transparent TCP proxy in front of a robot that logs every Groot2 message. Methods: `start`, `stop`, `messages`, `requests`, `request_sequence`, `transitions`, `wait_for`.
- **`GatewayProbe(robot_port, debug=False, extra_args=(), poll_interval=None, static_dir=None)`**: klein's gateway as a subprocess (`python -m klein.cli`) on a free port. Methods: `url`, `start`, `restart`, `fetch`, `debug_state`, `require_debug_state`, `watch`.
- **`DashboardSocket(url)`**: A WebSocket to the gateway, collecting frames on a background thread. Methods: `of_type`, `wait_for`.
- `label_to_state(label)`: A card cap's words as `{"status", "from"}`: "Running" is RUNNING, "was Success" is IDLE-from-SUCCESS.
- `card_state(node)`: A card's state as painted (`nodes()`'s `status` and `from`), or, when its cap's words say otherwise, a status naming the disagreement, so no oracle can pass it.
- **`BrowserProbe(base_url, viewport=(1400, 900), layout=LAYOUT)`**: The dashboard in a real headless browser, via Playwright's sync API. Methods: `start`, `new_page`, `close`, `open`, `unfold_all`, `next_frame`, `go_live`, `pause`, `feed`, `page_errors`, `wait_for_nodes`, `wait_connected`, `wait_for_status_frames`, `nodes`, `pills`, `click_pill`, `menu`, `click_menu`, `keeps_browser_menu`, `focusbar`, `click_strip`, `pulsed_cards`, `state`, `snapshot`, `status_frames`, `value_summaries`, `selection`, `select`, `clear_selection`, `inspector`, `blackboard`, `board_row`, `click_log_row`, `click_log_row_of`, `click_log_row_in_view`, `board_row_in_view`, `toggle_board`, `click_key`, `timeline_rows`, `short_timeline`, `timeline_row_box`, `scroll_timeline`, `timeline_on_top`, `timeline_shapes`, `timeline_row`, `click_row`, `rows_in_view`, `hover_log_row`, `treemap`, `click_map`, `hover_map`, `on_canvas_background`, `card_box`, `camera`, `klein_debug`, `card`, `click`, `click_card`, `click_inspector_path`, `click_inspector_link`, `click_inspector_key`, `click_inspector_open`, `click_inspector_strip`, `click_inspector_step`, `inspector_steps_kept`, `wheel`, `drag`, `key`, `key_acted`, `focus_control`, `click_control`, `waiting_line`, `search`, `find`, `click_find_result`, `card_search`, `shown_view`, `view`, `toggle_panel`, `panel_size`, `tree_layout`, `popover`, `toggle_popover`, `popover_boxes`, `bar`, `flag`, `scrollbar`, `zoom_buttons`, `click_zoom`, `wait_live_title_change`, `type_span`, `recorder`, `overview`, `strip_box`, `hover_strip`, `strip_tip`, `strips_bare`, `banners`, `click_banner_action`, `click_rail_icon`, `rail_icon`, `setting`, `set_setting`, `set_layout`, `focus_released`, `settle`, `wait_settled`, `screenshot`.
<!-- /gen:probes -->

`tests/ui/__init__.py`'s **`DashboardCase`** is the UI tests' base: class
options `ROBOT` (`MockTarget` options, or another `ROBOT_CLASS`; `None` for
none), `GATEWAY` (`GatewayProbe` options, or `make_gateway()`; `None` for
none), `VIEWPORT` and `OPEN` (cards to wait for on a fresh open, every fold
opened; `None` leaves the page blank). `setUpClass` starts them with class cleanups, so a
failing set-up leaks no process, and every test fails on an uncaught page
error. Its `assert_hover_links(layout, folded=(), opened_folded=())` hovers every key row and
card and checks the outlines and linked rows against `links(layout)`, which
reads them from the layout's `bindings` on its own. `CARD_LABELS` reads what
every card's cap says, `FOLD` folds or unfolds a card as its toggle and its
double-click do, through app.js's `fold` page global, one undo step (`fold(uid)` waits for the cards), `FOLD_MARKERS` the fold toggles as drawn (shown, and
a +N's count, ring, pulse and tooltip, checked against `fold_summary`),
`search_ranking(layout, query)` the Tree view's results in order (from
`fuzzy_score`),
`TOGGLE_BOX` the boxes of a card and of its `−` knob, and
`RUNNING_PATH` the lit edges and stubs, checked against `running_path`, an
independent reading of docs/ui-rules.md §3 ("Edge").

The page code the UI tests and `BrowserProbe` evaluate reaches
the dashboard through globals that `app.js` puts on `window` for them, in
one block at its end ("Page globals"): the modules as app.js imports them
(`KleinRecording`, `KleinCursor`, `KleinWindow`, `KleinView`, `KleinUI`,
`KleinFormat`, `KleinTree`, `KleinBlackboard`, `KleinLog` (its `debugRows`),
`KleinBar` (the bar: its `goLive`), `KleinTimeline` (its `debug`, with
the folds its rows show), `KleinTreemap` (its `debug`), `KleinSplits` (the
splitters: its `debug`), `KleinRail` (its
`view`), `KleinSettings` (its `treeLayout`), `KleinRecorder` (its
`summary`, `show`), `KleinRenderers`, `KleinFind` (the search field: its
`debug`, `clear`)), `kleinDebug`, the two overview
strips (`strips.bar` and `strips.zoomed`, each with `debug()` and
`range()`), app.js's own state and functions (`clock`, `selection`,
`selectNode`, `clearSelection`, `seek`, `render`, `recordingStore`, …),
and a few names that now live in a module but keep the name the tests know:
the canvas's (`rootNodeSnapshot`, `runningFrontier`: tree.js; `svg`,
`zoomBehavior`, `visibleViewport`: camera.js; `sidebarWidth`: splits.js), the blackboard panel's (`bbGroupEls`,
`bbGroupOpen`, `renderBlackboards`, `resetBlackboards`: blackboard.js),
the latest frames' (`frames`, `frameTrack`: frames.js) and the banners'
(`banners`, `showBanner`, `hideBanner`: banners.js). The modules share nothing through `window`, so a name a
test needs goes in that block.
Variables are accessors; a test can set `recordingSupport` or swap `render`,
`requestRender`, `showTree` or `paintStatus` (app.js's binding of the
canvas's painter), and app.js uses the new one. A module's exports can't be
swapped.

### What a test is worth

A test is there to let a change go in fast and to catch a real regression.
One that does neither costs seconds on every run and a rewrite on every
refactor.
1. **Name the mistake it catches** before writing it: a bug someone could
   plausibly make. It fails when that behaviour breaks, and only then.
2. **Test a module at its interface:** what a caller or the reader of the
   dashboard can observe, never how the module gets there. A refactor that
   keeps the behaviour keeps every test green; a test that has to change
   with one was pinning the implementation.
3. **At the lowest tier that can see it:** logic in the unit tier and the
   gjs vectors (milliseconds), one UI test for the wiring. The same check
   isn't made again a tier up.
4. **Hard to test is a design signal.** When a behaviour can't be reached
   without a browser, a sleep or the module's internals, move the logic into
   a pure module with a narrow interface ([architecture.md](architecture.md),
   "Module design") and test that, instead of writing a clever test.
5. **Ground truth over hand-picked asserts:** a scenario checked by an
   oracle that shares no code with klein, or a table of cases, beats a
   dozen single asserts on values copied from a run.
6. **No tests that restate the code:** a constant equal to itself, a mock
   that was called, a getter returning what was set, a test per function by
   rote, a case another test already covers.
7. **A test is worth its seconds.** A slow or flaky one is paid on every
   run: make it fast, merge it into the scenario beside it, or delete it and
   say why. Removing a test that guards nothing is a good change.

### Writing UI tests

UI tests catch real problems without pinning today's markup, so the redesign
and later changes don't break them for nothing:
1. **Assert what the user sees:** the selected uid, the mode, the cursor
   flag's text, a node's status, folded or not, the inspector's subject. Never CSS
   classes, element nesting, or text inside a particular span.
2. **Read it through test hooks:** `data-*` attributes meant for tests
   (`data-uid`, `data-status`, `data-state`, `data-key`, …) and app.js's
   "Page globals". Styling classes are not a test interface; new UI adds the
   data hooks its tests need.
3. **DOM knowledge lives in one place:** `tests/harness/probes/` (and
   `tests/ui/__init__.py`'s helpers). Tests call probe methods, so a UI
   change is fixed there once.
4. **Pure logic is tested without a browser:** it goes into the DOM-free
   modules, checked by gjs vectors (`tests/make_vectors/`).
5. **Layout is asserted as the rules' invariants, not pixels:** positions
   equal across modes (nothing shifts), no overlap (the inspector never
   covers the selection), inside the viewport. No hard-coded coordinates and
   no screenshot comparisons; `KLEIN_SHOTS` is for human eyes.
6. **Every new test fails without the change**; the reviewer checks it by
   mutation.

### The debug dump — `model.py`

`Model(dump)` reads a gateway's `GET /debug/state` independently: each
segment's records, `state_at_seq`, `seq_at(t)`, the cards' `labels`,
`bb_at(seg, t)`, a node's `intervals` and `changes` (where `[` and `]` stop), the tree `runs`, the transitions in
a span (`count_in`), and (given each segment's layout) the Log's `rows`
(filtered as the search field filters). With it, the dashboard's wording
written out again (the Log's `fmt_log` and `change_words`, `fmt_span`, the bar's
`fmt_rel`, `fmt_file`, `fmt_abs` and the recorder's `fmt_hms`,
`card_label`, `names`), and the search field's matcher (`fuzzy_score`,
`name_filter`), from docs/architecture.md, "Search". The UI tests compare the browser with it, the
integration tests a saved file.

**Screenshots and kept files.** With `KLEIN_SHOTS=1`, `screenshot()` saves a
PNG to `tests/ui/artifacts/<group>/<name>.png` (gitignored; groups are named by
feature: `panels`, `log`, `blackboard`, `overview`, …), and the recording
tests keep their downloaded `.btlog` files in `tests/ui/artifacts/groot2/` for
opening in Groot2. Without it nothing is written. Use it to look at a change.

### Oracles — `oracles.py`

Pure functions returning an `OracleResult` (truthy on pass, with a `detail`
that explains a failure). `tests/unit/test_oracles.py` checks each one fails
on known-bad input, since an oracle that wrongly passes would let every test
that uses it pass silently.

<!-- gen:oracles -->
- **`OracleResult(ok, detail)`**: 
- `transitions_match(klein_records, truth_records, max_offset_us=50, from_time=None)`: klein's recorded transitions equal the target's ground truth.
- `state_matches(observed, reference, allow_was_vs_idle=True)`: Node-by-node equality of two `{uid: {"status", "from"}}` states.
- `state_in_frames(observed, frames)`: `observed` equals (strictly, as `state_matches` without the was-vs-IDLE allowance) at least one of `frames`: status snapshots around the moment it was read, e.g.
- `btlog_equivalent(a_bytes, b_bytes)`: Two `.btlog` files describe the same run.
- `request_sequence_matches(seq, pattern)`: The whole request sequence, e.g.
<!-- /gen:oracles -->

`btlog_ref.py` is an independent `.btlog` reader/writer/replayer written from
the BT.CPP sources, importing nothing from klein; `klein/btlog.py` is checked
against it.

### JavaScript — `tests/js/run.js`

`gjs -m tests/js/run.js VECTORS.json` imports the dashboard's DOM-free ES
modules as the browser does (no build step), each under the name the vectors
give it (`"modules": {"KleinRecording": ".../recording.js", …}`, as app.js
imports them), runs the JSON cases (`call` such as
`"KleinRecording.stateAt"`, `args`, `expect`, `save` + `$ref` for
stateful objects, and `same`: the result is that saved object itself;
`{"$base64": "..."}` in `args` stands for those bytes as
an `ArrayBuffer`), and exits 0 only if all pass. Those modules must not
touch `document`, `window` or `d3`. Maps and Sets are compared by content,
an `ArrayBuffer` as `{"$bytes": [...]}`,
and a case with no `expect` fails unless it only `save`s a setup value.
`tests.harness.js.run_js_vectors()` is the Python entry point;
`tests/unit/test_js_model.py` checks the runner fails on bad vectors.

The vectors are built from the Python model when the tests run:
`tests/make_vectors/` (a module per area, listed in its `__init__.py`) builds a recording (a swap, a same-tree restart after
an outage, duplicate timestamps, evicted chunks, blackboard changes and
removals), streams it, and writes the frames (incremental and backfill) plus
the Python model's answers, for `recording.js` and `cursor.js` (tree runs,
the overview's transition counts, `failures` and `ranIn` are checked
against the harness `Model`'s own `failures` and `ran_in`, written without
klein code: on `build_named`, on the visited scenario, and on a hand-made
failure scenario asked as it grows and is evicted, with a Parallel, an
Inverter, a Fallback, a Retry over a Repeat, and a run whose start is
evicted (also after its pin was read); and on one lap of the mock's barista
(its pins on GraspCup and ShotTimeOk);
`ranInTree`, `ranIn` joined over a tree's segments, against the same;
`nodeChange`, the stops of `[` and `]`, and `nodeChanges`, both at once,
from every cursor seq of `build_named` against `Model.changes`, whose
times are checked against `Model.intervals`, and `KleinCursor.changeSteps`,
the paused clocks they give, for a node there and for a key on the
`bbChange` track),
and for `window.js`: a table of the window's moves, each step's window
expected (an opened file shorter than the window fitted to it once, a
length set afterwards kept), and the long strip's place (`longStrip`, `stripWindow`) against
`long_strip` / `strip_window` in `tests/harness/model.py`. `view.js`'s `frame` and `panel` get a case per situation (live,
paused, playing on and reaching the head, a pause whose moment was evicted,
the robot gone and back unable to record, a tree swap, no recording, an
opened file without a sidecar, paused on its failure): which source shows
and the flags and the panel's words written out by hand, the position,
state, boards and failures (and the one the cursor is on) from the Python
model and the harness `Model`. Its `rowMarks` gets a table of behaviours written out by hand
(the fade matrix: moving or paused, primed, shown, first paint, streaming,
reduced motion, the 0.5 s and 1.8 s edges), and, beside the `bbChange`
and `keyChange` vectors (a key's previous and next change, the stops of
`[` and `]` for a key, against `Model.key_change`, which asks
`Model.bb_change`), every key at every time against the harness `Model`: paused, the
static marks are its fresh keys; painted live in turn, each fresh change
restarts a shown row's fade;
`test_log_rows.py` and `test_timeline_model.py` do the same for the Log's rows
(and, for a table of records kept, evicted, filtered out and gone, the row
the Log keeps at its top, `anchorAfter`) and the Timeline's helpers, on
`make_vectors.scenarios.build_named` (trees with named nodes and subtrees: a restart,
a swap, then after an outage a new run of the first tree, left open) fed in
by `make_vectors.store.store_cases`; the Timeline's window
(`KleinView.timelineWindow`) gets a table of windows, each from every
tree's side, its marks written again from their definition and its count
from the harness `Model`; the key rows `timelineSections` lists under the
node opening each board, folded and filtered; each key's lane
(`KleinRecording.keyLane`) over windows of the `bbChange` recording,
against `Model.bb_at` and `Model.bb_change`; the lanes' markup
(`lanes.js`: a node's track and a key's step line) by hand; and the root's run numbers
(`runNumber`) at every kept record of `build_named`, counted over the
whole history the store saw of the segment's tree run (the same-tree restart
before it and evicted runs included). `keys.js`'s `chord` and `resolve` get a table
written out by hand from docs/ui-rules.md, "Keyboard" (`key_vectors`):
each bound key, AltGr and Shift on a symbol, Ctrl/Cmd and Alt left to the
browser, Shift on a letter or arrow its own press, `[` and `]` (also on
AltGr), Ctrl/Cmd+F, and what a focused text field, the search field
(Enter, Shift+Enter, ↑, ↓ and Esc its actions, a second Ctrl+F the
browser's), a choice or a button keeps. `search.js` (`search_vectors`) is
a hand table: where a match lands (word starts, humps, a run), smart case,
what finds nothing (no subsequence, below the cut-off, too long, empty), an
equal text's score, `parse`, `searchAll`'s ranking (nodes by score, ties in
tree order, then keys; two words; `is:<status>` with "was X"; a type match)
and `nameFilter`, with `KleinRecording.searchNodes` (what a tree gives it)
and the list's `marked` and `stepShown` (↑ / ↓ through the rows shown, 50
a group). The filter the Log's and the Timeline's vectors use is
the harness's own reading of the matcher (`model.fuzzy_score`,
`name_filter`), which the UI tests use too. The
selection (`selection.js`) and the inspector's ports
(`KleinView.portValues`) are hand tables too (`inspector_vectors`): a
click, its double-click putting back what it replaced, other selecting
forgetting it, a selection deferred to the next tree taken once; a
literal, a pointer resolved, missing, remapped to
another board, `{=}`, a script; and the facts line (`KleinFacts.nodeFacts`,
`keyFacts`, `keyKind`) for each lead, the ✓ ✕ counts and each strip kind,
plus `nodeActivity` on a recording against the Model's `node_facts`
(`tests/harness/model.py`, which the UI tests use too, with `key_facts`),
and the inspector's sections (`KleinSections.describe`, `render`): each
section's data for a node and a key, and every robot-supplied string
escaped in the markup.
The inspector's strips (`lanes.js` `nodeStrip`, `keyStrip`) are hand
shapes beside the lanes' (`test_timeline_model`). The canvas's rules (`canvas_vectors`) are hand
tables too: `KleinView.runningPath` (nothing running, one leaf, two branches,
a Running node in a fold and a fold in a fold, "was Running" unlit),
`cardGeometry` (measured by `tests/js/measure.js`, a monospace stand-in for
the canvas's text measure), `defaultFolds` (fits, the 11/14 edge,
vertical and horizontal), `foldCount` (the 10 000 edge) and
`columnLefts` (a pill that fits, a `+999` that widens its gap, a pill
beside a narrower card), the camera's `shortfall` (in view, past
either edge, too big and centred), `matchesBelow` (the nodes a fold
hides a search match under), `foldSummary` (a fold's ring, pulse and
tooltip) and `flagPlace` (the cursor flag at either end, against
`flag_place` in `tests/harness/model.py`). `format.js`'s words (`format_vectors`)
are a hand table from docs/ui-rules.md §7 and §9.5: the elapsed clock
(to a tenth, never below `0:00.0`, `1:02:21` from 1 h), the strips' and
the ruler's ticks, the Log's time, durations (340 ms, 9.6 s, 2:03), a
length in full (`2:27`, `1:00:00`), the offline count (`12 s`, `1:00`) and
counts (`4800`, then `12.3k`), `escapeHtml`, and `renderers.js`'s `exactText` of a value too long to show (its length as such a count); the wall time and the Log's time against the
harness `Model`'s wording. `words.js` (`words_vectors`), on `build_named`
and a recording kept whole: the kept span, the dropped-history line, the
eviction banner and the strips' tooltip (a tree run's tab and just off it,
a sweep past both ends online and offline, a stretch that is exactly the
outage gap, one over everything with more than three failing nodes),
expected by hand from the harness `Model`. `KleinView.frame` (`frame_vectors`) also expects
the bar's mode in each situation: live, the past (even with the robot
gone), offline and an opened file. `replay.js` (`stream_vectors`): a
stream file written by `klein.streaming.encode_stream` (text and binary
frames, non-ASCII text, two frames at one time) read back by `parse`, and
a table of the frames `due` at a time. `python -m tests.make_vectors FILE.json` writes
the replay vectors out, to read a failure.

### Fixtures — `tests/fixtures/`

`groot2_mock.btlog` (written by Groot2 against the mock, 616 records) and
`t11_filelogger2.btlog` (the real t11's own FileLogger2, 90 records, two
missions). See [`tests/fixtures/README.md`](../tests/fixtures/README.md).

## Measurements — `scripts/measure.py`

The dashboard's real-time budgets are measured, not tested: a loaded machine
misses them, so in the suite they flaked. Opt-in, like the GIF below (Playwright
from the dev extras); about 10 s. Run it on a quiet machine, after a change
to the Log's scrolling or the Timeline's drawing:

```bash
python scripts/measure.py            # both; or name one: trace, busy
```

- `trace`: 100k Log rows scrolled by wheel and by jumps under a Chrome
  performance trace: the longest main-thread task (budget 100 ms) and
  requestAnimationFrame gap (200 ms), paint included.
- `busy`: a live Timeline window of 20k records, its rebuilds throttled: how
  long after the head moves the bars reach it with no further frame (20 s).

Each prints its numbers beside its budget and fails over it (exit status 1).

## README GIF — `scripts/make_gifs.py`

The README's GIF, `assets/klein-demo.gif`, is made by a script, so it can be
remade after a UI change. Opt-in and dev-only (Playwright from the dev extras,
plus `ffmpeg`), not part of the suite; about a minute, most of it waiting:

```bash
python scripts/make_gifs.py          # --keep keeps the screenshots
```

It starts the barista mock (`klein-bt-mock`'s default tree) on port 1777 and a
gateway, lets it record for 40 s (`--warm`) so the bar's strips have history,
then films klein in a made-up browser outline: the Tree view (horizontal
layout) for 10 s (`--seconds`), a drawn pointer clicking the rail's Timeline
button, and the Timeline view for 10 s. Nothing else is touched and the real
mouse leaves klein after the click, so nothing stays hovered. The mission is
longer than the GIF, so it fades in and out to loop. `assets/klein-tree.png`
and `assets/klein-timeline.png`, the stills in docs/usage.md, are not made by it.

## Screenshots — `scripts/shoot.py`

A UI change has many states, in two themes; a reviewer should see them.
`scripts/shoot.py` screenshots a named list of them at 1440 × 900, each in
Dim and Crisp (`<name>-dim.png`, `<name>-crisp.png`). Opt-in and dev-only
(Playwright from the dev extras), not part of the suite:

```bash
python scripts/shoot.py --out shots              # every state; or name some
python scripts/shoot.py --out shots --url URL    # a running klein-bt instead
```

Without `--url` it builds the "Try it" demo (`scripts/make_demo.py`) into a
temporary directory and serves it. A state is a row of its `STATES` table: a
name and a few page actions (select a node, press a key, click, type,
hover), run on a fresh page once its tree is drawn. Add a row for the states
a change brings.

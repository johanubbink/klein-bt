# Testing

klein's tests are stdlib `unittest`, in one directory per tier:

| Tier | What | Needs | Runs in |
| --- | --- | --- | --- |
| `tests/unit/` | in-process: the protocol, gateway logic (a stubbed robot), the recording model, `.btlog` files, streaming, the mock (each request through `handle`), the harness's own oracles, the demo site `scripts/make_demo.py` writes (two builds the same bytes, every file its page loads), and the dashboard's JS models under gjs | pyzmq; gjs for the JS models | CI, ~3 s |
| `tests/smoke/` | one end-to-end run: the mock and `klein-bt` as processes, from the page and live frames to a downloaded `.btlog` | — | CI, ~2 s |
| `tests/integration/` | real processes against ground truth: what the gateway records from the mock and from BT.CPP's real `t11` | g++ and a BehaviorTree.CPP build for t11 | locally |
| `tests/ui/` | the dashboard in a real browser: cards, the rail and its views, settings, the sidebar and the Timeline view's splitters, camera, Log, Timeline, eviction, Save, opening a file, and the demo site played from a static server under a sub-path | Playwright + Chrome (or Playwright's Chromium) | locally; the demo's in CI |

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
them, and `tests.ui.test_demo` in Playwright's Chromium. Run the integration
and UI tiers before you push a change to the gateway, the recording or the
dashboard.

`tests/run.py` (stdlib only) runs each test class in its own worker process,
`-j N` at once, longest first by the last run's times (`tests/.durations`).
Parallel classes can't collide: every process binds a free port and works in
its own temp dir. The real-time checks that still fail on a loaded machine
are listed in `ALONE` and run after the rest, one at a time. Parallelism is
per class, so a class that grows past about 45 s alone is split by what it
guards. `--changed` runs only what the changes since `main` can affect; the
full suite stays the gate.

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
- What is correct is decided independently of klein: `tests/harness/` and
  `tests/make_vectors/reference.py` never import klein's code to decide it,
  and `btlog_ref.py` shares no code with `klein/btlog.py`.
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
  `klein/static/` belongs only in the theme blocks of `css/styles.css`
  (`docs/ui-rules.md` §2); one anywhere else fails, with or without `--diff`.
- **Size**: lines per category and test tier, test lines per source line,
  comment share and bytes served; with `--diff` the net change, with a
  warning over `SIZE_BUDGETS` (CLAUDE.md, "Size").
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
- `repo_env(root=REPO_ROOT)`: An environment whose `python -m klein.…` imports this checkout (or `root`).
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
- **`ReplaySite(seconds=0.0, warm=10.0, keep_us=600000000, path='', frames=None, **scenario)`**: No robot and no klein: the dashboard as a static site, served from a thread under `path`, playing a session of the mock captured in this process (`scripts/make_demo.py`'s `capture`: `seconds` after `warm`, the `scenario` as it takes it), or the `frames` given, all at once. Methods: `start`, `stop`.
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
- **`WireTap(upstream_port)`**: A transparent TCP proxy in front of a robot that logs every Groot2 message. Methods: `start`, `stop`, `messages`, `requests`, `request_sequence`, `wait_for`.
- **`GatewayProbe(robot_port, debug=False, extra_args=(), poll_interval=None, static_dir=None, profiler=None, profile_path=None, asyncio_debug=False, checkout=None)`**: klein's gateway as a subprocess (`python -m klein.cli`) on a free port. Methods: `url`, `start`, `restart`, `stop`, `fetch`, `debug_state`, `require_debug_state`, `watch`.
- **`DashboardSocket(url)`**: A WebSocket to the gateway, collecting frames on a background thread. Methods: `of_type`, `wait_for`.
- `label_to_state(label)`: A card cap's words as `{"status", "from"}`: "Running" is RUNNING, "was Success" is IDLE-from-SUCCESS.
- `card_state(node)`: A card's state as painted (`nodes()`'s `status` and `from`), or, when its cap's words say otherwise, a status naming the disagreement, so no oracle can pass it.
- **`CpuProfile`**: `BrowserProbe.cpu_profile`'s result: `profile` (CDP's format) and `summary()`, self time per function, the heaviest first. Methods: `summary`.
- **`BrowserProbe(base_url, viewport=(1400, 900), layout=LAYOUT, clock=False)`**: The dashboard in a real headless browser, via Playwright's sync API. Methods: `start`, `new_page`, `close`, `open`, `unfold_all`, `next_frame`, `hold`, `advance`, `resume`, `run_until`, `go_live`, `pause`, `feed`, `page_errors`, `wait_for_nodes`, `wait_connected`, `wait_for_status_frames`, `nodes`, `pills`, `click_pill`, `menu`, `click_menu`, `keeps_browser_menu`, `focusbar`, `click_strip`, `pulsed_cards`, `state`, `snapshot`, `status_frames`, `value_summaries`, `selection`, `select`, `clear_selection`, `inspector`, `blackboard`, `board_row`, `click_log_row`, `click_log_row_of`, `click_log_row_in_view`, `board_row_in_view`, `toggle_board`, `click_key`, `timeline_rows`, `short_timeline`, `timeline_row_box`, `scroll_timeline`, `timeline_on_top`, `timeline_shapes`, `timeline_row`, `click_row`, `rows_in_view`, `hover_log_row`, `treemap`, `click_map`, `hover_map`, `on_canvas_background`, `card_box`, `camera`, `klein_debug`, `card`, `click`, `click_card`, `click_inspector_path`, `click_inspector_link`, `click_inspector_key`, `click_inspector_open`, `click_inspector_strip`, `click_inspector_step`, `inspector_steps_kept`, `wheel`, `drag`, `key`, `key_acted`, `focus_control`, `click_control`, `waiting_line`, `search`, `find`, `click_find_result`, `card_search`, `shown_view`, `view`, `toggle_panel`, `panel_size`, `tree_layout`, `popover`, `toggle_popover`, `popover_boxes`, `bar`, `flag`, `scrollbar`, `zoom_buttons`, `click_zoom`, `wait_live_title_change`, `type_span`, `recorder`, `overview`, `strip_box`, `hover_strip`, `strip_tip`, `strips_bare`, `banners`, `click_banner_action`, `click_rail_icon`, `rail_icon`, `setting`, `set_setting`, `set_layout`, `focus_released`, `settle`, `wait_settled`, `cpu_profile`, `heap_used`, `screenshot`.
<!-- /gen:probes -->

`tests/ui/__init__.py`'s **`DashboardCase`** is the UI tests' base: class
options `ROBOT` and `GATEWAY`, or `REPLAY` (a mock session captured in-process,
played by a static site: `ReplaySite`), `CLOCK` (Playwright's fake clock),
`VIEWPORT` and `OPEN`, started in `setUpClass` with class cleanups, so a
failing set-up leaks no process; every test fails on an uncaught page error. Its helpers (hover links, card labels, folds, the
running path) check the page against independent readings of the layout and
docs/ui-rules.md.

The page code the tests evaluate reaches the dashboard through the globals
`app.js` puts on `window` in one block at its end ("Page globals"). The
modules share nothing through `window`, so a name a test needs goes in that
block. Variables are accessors; a test can swap `render`, `requestRender`
or `paintStatus`, and app.js uses the new one.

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
7. **Run the page's clock, don't wait on it:** a test that needs a recording
   plays one (`REPLAY`, `CLOCK`) and steps time (`advance`, `run_until`);
   sleeps and deadlines are for the live connection (connecting, outages,
   Save), which keeps the real clock. A held clock paints nothing until
   advanced, so "nothing changed" means something only across an `advance`.

### The reference — `tests/make_vectors/reference.py`

`Model(dump)` reads a recording's debug dump (`GET /debug/state`) and answers
what only the browser computes: a node's `intervals` and `changes` (where `[`
and `]` stop), `failures`, `count_in`, the blackboard's marks (`bb_fresh`),
the inspector's facts and (given each segment's layout) the Log's `rows`,
filtered as the search field filters. Beside it the dashboard's wording
written out again (`fmt_log`, `change_words`, `fmt_abs`, `card_label`, …) and
the search field's matcher (`fuzzy_score`, `name_filter`). What klein's
`Recording` answers (the state at a seq, the seq at a time) the tests ask the
`Recording`. The vectors expect the reference's answers, the UI tests show
them once, the integration tests read a saved file's records with it.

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
<!-- /gen:oracles -->

`btlog_ref.py` is an independent `.btlog` reader/writer/replayer written from
the BT.CPP sources, importing nothing from klein; `klein/btlog.py` is checked
against it.

### JavaScript — `tests/js/run.js`

`gjs -m tests/js/run.js VECTORS.json` imports the dashboard's DOM-free ES
modules as the browser does (no build step), each under the name app.js
imports it as, runs the JSON cases (`call`, `args`, `expect`, `save` + `$ref`
for stateful objects, `same` for that saved object itself, `{"$base64": …}`
for an `ArrayBuffer`), and exits 0 only if all pass. Those modules must not
touch `document`, `window` or `d3`. `tests.harness.js.run_js_vectors()` is the
Python entry point; `tests/unit/test_js_model.py` checks the runner fails on
bad vectors.

The vectors are built from the Python model when the tests run, by
`tests/make_vectors/`: a module per area, listed in its `__init__.py`, each
expecting what the Python model, the reference `Model` or a hand table answers.
`python -m tests.make_vectors FILE.json` writes the replay vectors out, to
read a failure.

### Fixtures — `tests/fixtures/`

`groot2_mock.btlog` (written by Groot2 against the mock, 616 records) and
`t11_filelogger2.btlog` (the real t11's own FileLogger2, 90 records, two
missions). See [`tests/fixtures/README.md`](../tests/fixtures/README.md).

## Opt-in scripts

Opt-in, dev-only scripts (Playwright from the dev extras), not part of the
suite; each one's docstring says what it does:

```bash
python scripts/measure.py            # the dashboard's real-time budgets; or name one: trace, busy
python scripts/perf.py live big      # where the time goes, live or played, in the page and the gateway
python scripts/make_gifs.py          # assets/klein-demo.gif (needs ffmpeg)
python scripts/shoot.py --out shots  # named states in Dim and Crisp, for a reviewer
```

The real-time budgets are measured, not tested: a loaded machine misses them,
so in the suite they flaked. Run `measure.py` on a quiet machine after a
change to the Log's scrolling or the Timeline's drawing; it exits 1 over a
budget. Add a row to `shoot.py`'s `STATES` for the states a UI change brings.

`perf.py` measures where the page's and the gateway's time goes, per
scenario (`--help` lists them and what each prints). `--against REF` runs a
`git archive` of REF too, alternating run by run, and `--profile DIR` adds
Chrome's and py-spy's profiles. One run on a busy machine is noise: only a
difference whose [min-max] ranges don't overlap means anything.

**Profiling** (measurement, never an assertion). In the browser,
`BrowserProbe.cpu_profile(path)` wraps any page actions in Chrome's sampling
profiler (its `summary()` names the functions that took the time) and
`heap_used()` reads the JS heap after a GC. A gateway runs under py-spy or
memray with `GatewayProbe(..., profiler="py-spy")` (or `"memray"`), and
`asyncio_debug=True` logs every callback that blocks its event loop. The
profiler has to launch the gateway: attaching to a running one is often
refused (ptrace).

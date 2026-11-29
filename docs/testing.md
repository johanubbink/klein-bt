# Testing

klein's tests are stdlib `unittest`, in one directory per tier:

| Tier | What | Needs | Runs in |
| --- | --- | --- | --- |
| `tests/unit/` | in-process: the protocol, gateway logic (a stubbed robot), the recording model, `.btlog` files, streaming, the mock (each request through `handle`), the harness's own oracles, and the dashboard's JS models under gjs | pyzmq; gjs for the JS models | CI, ~3 s |
| `tests/smoke/` | one end-to-end run: the mock and `klein-bt` as processes, from the page and live frames to a downloaded `.btlog` | — | CI, ~2 s |
| `tests/integration/` | real processes against ground truth: what the gateway records from the mock and from BT.CPP's real `t11`, the wire tap, the mock target | g++ and a BehaviorTree.CPP build for t11 | locally |
| `tests/ui/` | the dashboard in a real browser: cards, the rail and its views, settings, the sidebar and the Timeline view's splitters, camera, Log, Timeline, eviction, Save and opening a file | Playwright + Chrome (or Playwright's Chromium) | locally |

```bash
pip install -e '.[dev]'                         # adds playwright (drives installed Chrome)
python tests/run.py                             # every tier in parallel, ~25 s on 16 cores
python tests/run.py --tier ci                   # tests/unit + tests/smoke, what CI runs
python tests/run.py tests/ui                    # one tier
python tests/run.py tests.ui.test_log tests.unit.test_save.LogRoutesTest   # modules or classes
python -m unittest discover -s tests/unit -t .  # CI's own command (then tests/smoke)
KLEIN_SHOTS=1 python tests/run.py tests/ui      # also save screenshots, see below
KLEIN_COLOR_SCHEME=light python tests/run.py tests/ui   # the browser in a light system: Crisp
```

CI runs the unit and smoke tiers on every supported Python, with gjs on one of
them. Run the integration and UI tiers before you push a change to the
gateway, the recording or the dashboard.

`tests/run.py` (stdlib only) runs each test class in its own worker process,
`-j N` at once (default: one per CPU); `setUpClass` still runs once per class.
Most of the time is spent waiting on robots, gateways and browsers, so classes
side by side finish much sooner. It prints one summary (failures with their
tracebacks, skips, the slowest classes) and `-v` also prints each class's
output. Parallel classes can't collide: every process binds a free port and
works in its own temp dir. The three real-time checks that still fail on a
loaded machine are listed in `ALONE` and run after the rest, one at a time:
the t11 recording (its mission runs on its own clock), the mock recording
(an outage within one 5 ms poll) and the 100k-row Log trace (no task over
100 ms). `run.py` warns when an `ALONE` entry no
longer names a class.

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
  `.bb.jsonl` sidecars), `tests/harness/` (targets, probes, oracles, the
  debug-dump `Model`), `tests/make_vectors.py` (vector scenarios) and
  `tests/ui/__init__.py` (`DashboardCase`).
- Don't loosen an oracle, widen a tolerance or add a skip to make a test pass
  without saying why in the commit. A check that is genuinely timing-bound
  belongs in `scripts/measure_worst_case.py`, not in the suite.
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
  theme blocks of `styles.css` (`:root`, `:root[data-theme=…]` and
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

| Target | What runs | Ground truth |
| --- | --- | --- |
| `MockTarget(tree, switch_every)` | `klein.mock_robot`, on CrossDoor unless `tree` names another (`None`: the mock's own default, the barista); `restart()` gives a new publisher on the same port | the mock's `--truth-log` (every transition, recording or not, plus a `# publisher` line per start/swap/restart) |
| `ReplayTarget(path)` | the mock in `--replay FILE.btlog` mode: the file's tree and transitions, re-emitted in real time, looping | the same truth log |
| `T11Target()` | BehaviorTree.CPP's real `t11_groot_howto`, port-argument copy built by `build_t11.sh` into `tests/harness/.build/` (cached), in a temp cwd | its own FileLogger2 `t11_groot_howto.btlog`, whole records only |

The live mock only advances on STATUS requests, so it makes no transitions
unless something polls it. The mock's `r start` reply and its truth share one
clock, so a correct client sees offset 0; t11's reply and FileLogger2 differ by
one clock read (a few µs, constant). `robot_request(port, "S")` sends one
Groot2 request on its own socket, for driving a target without klein.

### Probes — `probes.py`

- **`WireTap(upstream_port)`**: a transparent TCP proxy that decodes ZMTP 3
  both ways. Point klein at `tap.port`. Records every request (type, argument,
  id, time, connection) with its reply (UUID, sizes, and decoded `status`,
  `transitions` or `payload`). `request_sequence(ignore="B")` gives e.g.
  `"TrSSt"`; `requests("r")` has each `arg`; `transitions()`, `wait_for()`.
- **`GatewayProbe(robot_port, debug=False)`**: `python -m klein.cli` on a
  free port; `restart()` gives a new gateway on the same port, and
  `static_dir` (or `restart(static_dir=)`) serves a test's changed copy of
  the dashboard. `fetch(path)`; `watch()` holds a dashboard WebSocket open
  and collects frames; `debug_state()` reads `GET /debug/state`, which needs
  `debug=True` (it 404s without `--debug`, and then returns `None`);
  `require_debug_state()` skips instead. `poll_interval=0.01` launches the
  same CLI with a faster status poll; the mock steps once per poll, so its
  missions and swaps run ~10x faster while request timeouts stay real time.
- **`BrowserProbe(url)`**: Playwright against the dashboard. `open()`,
  `wait_for_nodes(count)` (that many cards, and no card or link left in a d3
  transition; `unfold=True` also opens every fold it meets, with one
  relayout (`KleinTree.unfoldAll()`), since a tree opens with its SubTree
  cards folded, and `open(unfold=True)` and `unfold_all()` use it), `wait_connected()` (the bar's mode, `#tr-live[data-mode]`, says Live), `waiting_line()` (the canvas's line until a tree arrives), `nodes()` (each card's uid from its d3
  datum, name, the state it is painted in, its `data-status` and
  `data-from`, which `styles.css` paints the outline and cap by, the words
  its cap says (`aria-label`: "Running", "was Success"), whether it wears
  the selection's ring (`data-selected`), and its classes),
  `state()` (`{uid: {status, from}}` as painted; a card whose cap's words
  disagree with its paint gets a status naming that, so no oracle passes
  it), `snapshot()` (cards, the last `status` frame the page received,
  `statusCount`, the bar's mode and its connection words, and `kleinDebug`'s
  `displayed`/`displaySource`, read in one JS task so they agree;
  `painted=True` reads once no render is queued, so `displayed` is painted
  from every frame `statusCount` counts, not an animation frame behind),
  `status_frames(first, last)` (status frames by number; the page keeps the
  latest 50, for checks that allow a poll of lag), `selection()` (the one
  selection, the page global), `select(uid)` and `clear_selection()`,
  `inspector()` (the inspector as shown, from
  its data hooks: what it shows (`kind`), the name and what follows it
  (`#uid`, or a key's board and its tooltip), ‹ › enabled, the
  other-view button's view and tooltip, its box and whether it shows all
  it holds; with a recording shown its strip (kind, window, box, shapes,
  a current pin, the cursor's x) and facts (the lead, a node's ✓ ✕ counts
  or a key's count of changes); for a node the uid, cap's words, path,
  type and ports; for a key its value, detail, the uids of its writers
  and readers and their marks' words; `None` while closed), `blackboard()` (the Blackboard panel
  from its data hooks, `BOARDS`: the header's title and count, each
  board's count, whether it is open and each key's value, the keys marked,
  the rows fading, the selected key and the empty line; `BOARDS` is also a
  part of other one-task reads), `board_row(board, key)`,
  `board_row_in_view(board, key)`, `toggle_board(board)`, `card_box(uid)` (the card's body,
  `data-part="card"`), `camera()` (the zoom transform `{x, y, k}`),
  `on_canvas_background(at)`, `settle()` (no card, link or camera
  transition left: `SETTLED`, the one copy of that check, also for a test
  that waits for it together with something else), `klein_debug()`
  (`window.kleinDebug()`), `click`, `click_card(uid, double=False)` (the
  mouse on a card's middle), `click_key(board, key)` (a key row, then
  the frame that paints it), `click_inspector_path(uid)`,
  `click_inspector_link(uid)` (a key's writer or reader),
  `click_inspector_open()`, `click_inspector_strip(t)` (a press where
  time t is on the strip), `click_inspector_step(direction)` (‹ or ›),
  `wheel(at, dx, dy, modifier)`, `drag`, `key`,
  `key_acted(key)` (whether
  the dashboard acted on a press: `preventDefault`ed it),
  `focus_control(name)`, `click_control(name)` and `focus_released()` (the
  panes' controls by what they are, `CONTROLS`, to put the focus where the
  keys must still work; a setting opens the settings first, the filter
  shows the Timeline view, the search the Tree view),
  `timeline_rows()` (the Timeline's rows as listed: a node's uid or a
  key's board and key, header, context, folded, its ringed `+N`, selected,
  a selected key's link), `timeline_shapes()` (each row's shapes on screen
  from their `data-shape`, with their status, and the row's middle),
  `timeline_row(row)` and `click_row(row, part,
  double)` (a row's label, chevron or `+N`), `timeline_row_box(uid)`,
  `scroll_timeline(by)`, `timeline_on_top(uid)` (the row a sticky header
  shows under the axis), `short_timeline(px)`, `treemap()` (the tree map's
  dots: status, selected, link, hover, dim, name shown, fold pill; its lit
  edges; its pane's box), `click_map(uid, part)` (a dot or its fold's pill)
  and `hover_map(uid)`, `rows_in_view()` (the Log's rows in view: record,
  node, time, filled, cursor, whole; how many Timeline rows show whole),
  `hover_log_row(seg, seq)`, `click_log_row(seq, seg)` and
  `click_log_row_in_view(nth)` (found and clicked in one task),
  `search(text)` (the search field filled), `find()` (the field as shown:
  query, list rows, active row, count, committed, chip, placeholder,
  focus, box) and `card_search()` (per card: matched or not, opacity,
  underlined characters, a +N hiding matches, the preview's outline),
  `view(name)` and `shown_view()` (the Tree or the Timeline view, by its
  rail icon), `rail_icon(view)` (its tooltip, aria-label and pressed
  state), `toggle_panel(panel)` (the Tree view's side panel by its rail
  icon again, or the Timeline view's top by a double-click on its
  splitter) and `panel_size(panel)` (the sidebar, the Log's width, the
  top's height),
  `popover()`, `toggle_popover(name)` and `popover_boxes()` (the key sheet
  or the settings, and where it sits by its button), `setting(name)`,
  `set_setting(setting, value)`, `set_layout(value)` and `tree_layout()`
  (a choice in the settings, as shown and as a person makes it), `bar()`
  (the mode, the live box's state, word and tooltip, the time shown and its
  tooltip, whether the live box acts, the window's length, the transport's
  failure buttons (off or on, tooltip, red), the past's edge and the boxes of the bar's parts;
  tests read the time shown only there, through `SHOWN_TIME` /
  `SHOWN_TIME_TIP` or `flag()` (the shown view's cursor flag, its
  `[data-time]` hook: text, tooltip, side, view and boxes; `None` live and
  offline)), `wait_live_title_change(title)` (until the live box's tooltip
  moves on), `scrollbar(shown)` (the long strip's scrollbar: shown, its
  track and thumb; `shown=True` waits for it to fade in),
  `zoom_buttons()` and `click_zoom(name)` (the Tree canvas's − ⤢ +: each
  button's tooltip and disabled state, the group's box and the boxes it
  stays clear of),
  `type_span(text, key)` (the window's length typed into the bar, then Enter
  or Esc), `recorder()` (the rail's recorder: state, mark, whether it is the
  recorder's red, tooltip, Save, rows and boxes), `banners()` (key, text, whether it fades),
  `overview()` (both strips as drawn, from their `data-part` and
  `data-mark` hooks, with the Timeline's debug), `strip_box(where)`,
  `hover_strip(where, x)`, `strip_tip(where, x=None)` and `strips_bare()`
  (a strip, `"bar"` or `"zoomed"`, its tooltip and its empty state), and
  `screenshot(group, name)`. `new_page(init_script)` opens another page of
  the same browser as a probe of its own (storage that throws, say),
  ended with `close()`. Also `open(fresh=True)` (localStorage cleared
  first: the default panels, view and settings), `next_frame()` (the next frame
  painted), `go_live()`, `feed(frames)` (recording frames, as
  `klein.streaming` makes them, straight into the page's store),
  `value_summaries(boards)` (how the blackboard panel prints each value) and
  `page_errors()`. The browser reports a dark system (the theme's Auto shows
  Dim) unless `KLEIN_COLOR_SCHEME=light`, which runs the UI tests in Crisp
  and saves their screenshots as `<name>-light.png`; `probes.THEME` reads the
  theme a page shows (`"dark"` or `"light"`), and `PARSED_THEME` the
  `data-theme` it had once parsed, before any module ran (with the init
  script `RECORD_PARSED_THEME`).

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
double-click do (`fold(uid)` waits for the cards), `FOLD_MARKERS` the fold toggles as drawn (shown, and
a +N's count, ring, pulse and tooltip, checked against `fold_summary`),
`search_ranking(layout, query)` the Tree view's results in order (from
`fuzzy_score`),
`TOGGLE_BOX` the boxes of a card and of its `−` knob, and
`RUNNING_PATH` the lit edges and stubs, checked against `running_path`, an
independent reading of docs/ui-rules.md §3 ("Edge").

The page code the UI tests, `BrowserProbe` and `scripts/` evaluate reaches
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
3. **DOM knowledge lives in one place:** `tests/harness/probes.py` (and
   `tests/ui/__init__.py`'s helpers). Tests call probe methods, so a UI
   change is fixed there once.
4. **Pure logic is tested without a browser:** it goes into the DOM-free
   modules, checked by gjs vectors (`tests/make_vectors.py`).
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

- `transitions_match(klein, truth, max_offset_us=50, from_time=None)`: same
  (uid, status) sequence from klein's first record to its last, offset within
  50 µs and constant (to 5 µs). `from_time` = klein's arm time: truth records
  after it are owed, so a record dropped at the start fails too.
- `state_matches(observed, reference, allow_was_vs_idle=True)`: node by node on
  `{uid: {status, from}}`; "was X" and plain IDLE count as equal when allowed.
- `state_in_frames(observed, frames)`: strictly equal to at least one of
  `frames` (e.g. `status_frames(n - 1, n + 1)`, one poll either side).
- `btlog_equivalent(a, b)`: version, first timestamp and XML equal, and
  identical replayed state at every record time of either.
- `request_sequence_matches(seq, pattern)`: full regex match over request
  letters, e.g. `r"TrS(St)+"`.

`btlog_ref.py` is an independent `.btlog` reader/writer/replayer written from
the BT.CPP sources, importing nothing from klein; `klein/btlog.py` is checked
against it.

### JavaScript — `tests/js/run.js`

`gjs -m tests/js/run.js VECTORS.json` imports the dashboard's DOM-free ES
modules as the browser does (no build step), each under the name the vectors
give it (`"modules": {"KleinRecording": ".../recording.js", …}`, as app.js
imports them), runs the JSON cases (`call` such as
`"KleinRecording.stateAt"`, `args`, `expect`, and `save` + `$ref` for
stateful objects; `{"$base64": "..."}` in `args` stands for those bytes as
an `ArrayBuffer`), and exits 0 only if all pass. Those modules must not
touch `document`, `window` or `d3`. Maps and Sets are compared by content,
and a case with no `expect` fails unless it only `save`s a setup value.
`tests.harness.js.run_js_vectors()` is the Python entry point;
`tests/unit/test_js_model.py` checks the runner fails on bad vectors.

The vectors are built from the Python model when the tests run:
`tests/make_vectors.py` builds a recording (a swap, a same-tree restart after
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
expected, and the long strip's place (`longStrip`, `stripWindow`) against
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
`make_vectors.build_named` (trees with named nodes and subtrees: a restart,
a swap, then after an outage a new run of the first tree, left open) fed in
by `make_vectors.store_cases`; the Timeline's window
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
(`tests/harness/model.py`, which the UI tests use too, with `key_facts`).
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
gone), offline and an opened file. `python -m tests.make_vectors FILE.json` writes
the replay vectors out, to read a failure.

### Fixtures — `tests/fixtures/`

`groot2_mock.btlog` (written by Groot2 against the mock, 616 records) and
`t11_filelogger2.btlog` (the real t11's own FileLogger2, 90 records, two
missions). See [`tests/fixtures/README.md`](../tests/fixtures/README.md).

## Worst-case measurement — `scripts/measure_worst_case.py`

Opt-in and slow (a few minutes per part), so not part of the suite; run it
after changes to the recording's storage, streaming, the Log, the Timeline or
Save:

```bash
python scripts/measure_worst_case.py                      # all parts, ~10 min
python scripts/measure_worst_case.py --parts file,zip     # 10 min at 10k/s, opened
python scripts/measure_worst_case.py --parts file,zip --minutes 32   # the 200 MiB cap
python scripts/measure_worst_case.py --parts live --live-rates 500,9000
```

It repeats the CrossDoor transitions of `groot2_mock.btlog`, retimed to
`--rate` per second (default 10k/s, the ceiling klein can observe: 1000 per
drain × 10 drains/s). `file` has klein open `--minutes` of it
(whose backfill is exactly a live recording's) in Chrome and reports the
backfill time on load and reload, the JS heap plus ArrayBuffers after a GC
(the recording's typed arrays live outside the V8 heap), scrub frames on the
Timeline at its 30 s window and zoomed out, a pan, Log scrolling, and the
overview strips repainted for a new window length, the zoomed-in one
scrubbed and the bar's box dragged across the recording; plus,
in-process, `KleinGateway.open_file` on it and how long building one
dashboard's backfill blocks the gateway. `zip` times `GET /log.zip` and
probes `GET /` every 20 ms meanwhile, whose longest wait is the event loop's
longest block. `live` replays it through `ReplayTarget` at each rate and
reports the main thread's busy share (CDP `TaskDuration`) in the Timeline
view (after its 30 s window has filled; the Log under it) and in the Tree
view. It prints what it measured, with no pass or fail:
the rule is that nothing crashes or becomes too slow to use (the caps
themselves stay at 200 MiB, 64 MiB of it blackboard).

Typical results on a 16-core development machine with Chrome:

| | 10 min at 10k/s (6M transitions, the default window at the ceiling) | 32 min at 10k/s (19.2M, the 200 MiB cap) |
| --- | --- | --- |
| browser memory | 72 MB (5 MB heap + 67 MB ArrayBuffers) | 224 MB (12 + 212) |
| backfill, load / reload | 5.9 s / 3.0 s | 18.9 s / 9.6 s |
| gateway blocked per connecting dashboard | 0.5 s | 1.7 s |
| scrub frames (30 s window, and zoomed out) | 16.7 ms frame gaps, max 16.8; 0.7 ms of script per step | the same |
| Log wheel scrolling | 16.7 ms frame gaps | the same |
| Timeline pan or zoom | ~35 ms of script and layout at the 20k-record limit (a 2 s window); wider windows draw no bars (<1 ms) | the same |
| overview strip rebuilt for a new window length (its busiest column counted over every record) | 3 ms at 30 s, 9 ms at 1 s and 200 µs | 6 ms, 26 ms |
| overview scrub, and its box dragged across the recording | 16.7 ms frame gaps, max 16.8 | the same |
| `GET /log.zip` | 4.5 s, event loop blocked 2.6 s | 14.3 s, blocked 8.3 s |

Live, the Timeline following the head with its 30 s window full: 10% of the
main thread at 10 transitions/s, 23% at 500/s (15k records in the window,
under the 20k limit, rebuilds paced), 5% at 2k/s and 9k/s (past the limit:
"Zoom in to see bars"). The Log 5–6%, the Tree view 4–6% (measured before
the Log and the Timeline shared a view; not yet remeasured).

## Demo GIFs — `scripts/make_gifs.py`

The README's two GIFs are made by a script, so they can be remade after a UI
change. Opt-in and dev-only (Playwright from the dev extras, plus `ffmpeg`),
not part of the suite; about 3 min 30 s, most of it waiting:

```bash
python scripts/make_gifs.py                 # both, into assets/
python scripts/make_gifs.py --only rewind   # just one (hero, rewind); --keep keeps the PNGs
```

Both film one mock on port 1777, recorded for 165 s first: longer than
the drawer's minimap (eight of the Timeline's 20 s windows), so the minimap
is full and scrolls at a steady pace.

- `assets/klein-demo.gif` (the hero): the mock's CrossDoor tree live, with
  the drawer on the Timeline tab, following live. It films from the start
  of a mission until the start of the next-but-one: two whole laps, so the
  GIF loops cleanly.
- `assets/klein-rewind.gif`: the same live mock, rewound while it runs.
  The pointer goes over the minimap (its scrollbar fades in, the readout
  shows the time there) and drags the window's box back a little; then it
  clicks a burst further back on the minimap, a second after one of
  PickLock's failures among its retries, and drags the Timeline's playhead
  back onto that failure. On the Log tab it is stepped with |◀ |◀ ▶|, each
  step moving the selected row and flipping PickLock's card between RUNNING
  and FAILURE; then a Log row is clicked, `door_open` is hovered in the
  blackboard (its writers and reader outlined on the tree), ▶ plays, and
  **Go live** brings it back to `● Live`.

Chrome draws klein in an iframe inside a made-up browser outline (a tab, ←
→ ↻ and an address bar reading `http://localhost:8080`), styled from
`styles.css`'s own `:root` block. It runs at 1.5× the GIF's 900 px width and
takes a screenshot after every step (about 20 a second), each stamped with the
time it was taken. ffmpeg lays them out at that pace, resamples to 12 fps,
scales to 900 px (area averaging: less shimmer than a sharper filter, so
smaller GIFs), and quantises in two passes (palettegen, then paletteuse)
with one palette and no dithering, so nothing flickers. Headless screenshots
have no cursor; the rewind GIF has a pointer drawn by the outline page. The
scenes are the same each run, apart from the wall-clock times on the axis
and in the drawer's clock, and which failed PickLock the rewind lands on.


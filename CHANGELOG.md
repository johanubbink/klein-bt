# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.12.0] - 2026-12-22

### Changed
- The dashboard loads faster: its files are sent gzipped, kept by the browser until klein serves another build, and fetched all at once; it bundles only the D3 modules it uses.
- The dashboard uses less CPU while live on big trees, most in the Timeline view.
- A big live tree costs far less CPU: a running node's spinner ticks a quarter turn four times a second instead of turning smoothly, card outlines change colour without fading, and the +N pill no longer pulses.

### Fixed
- Opening or reloading a dashboard no longer leaves a gap in a fast robot's recording.

### Development
- `scripts/perf.py` profiles the dashboard and the gateway in one command (`live`, `big`, `connect`, … with `--against REF` for an A/B), and a `/perf` skill sets out the method.
- The tests are leaner and faster: 305 -> 221 tests, the full run 77 s -> 47 s. Most UI tests play a recorded session on a clock they hold instead of a live robot, and assert what the reader is promised rather than exact pixels or wording.
- CI opens the demo site in a browser.
- `scripts/check.py` reports test lines per tier and `tests/run.py` each tier's time against a budget; complexipy is pinned to 9.0.

## [0.11.1] - 2026-12-21

### Changed
- The tree grows left to right by default; Vertical stays in the settings.
- The inspector says "(not shown)" for a port whose key has no value, as the Blackboard panel does, and shows the port's type on hover.

### Fixed
- Keys of an autoremapped subtree are found on the parent board they live on, read off the robot's first blackboard dump (or a file's first sample), instead of "Not set".

## [0.11.0] - 2026-12-20

### Added
- Drag the inspector's left edge to resize it; the width is remembered, a double-click resets it.

### Changed
- The inspector shows a node's ports as Inputs and Outputs, each value in full; a port's `{key}` selects the key.
- The inspector's header, a node's path and a key's writers and readers wrap instead of cutting a long name; a key's board gets its own line.
- The Blackboard panel folds by its own `{ }` rail icon or `B`; the Tree icon only switches views.

### Development
- The stylesheets move into `klein/static/css/`.
- The inspector is built from a table of sections (`sections.js`).
- UI tests no longer flake under load: they pause before reading where to click, and wait for the Log to catch up live.

## [0.10.0] - 2026-12-18

### Added
- A demo of the dashboard on GitHub Pages, linked from the README.
- Focus: S solos and H hides a node (also the inspector's buttons and a right-click menu on any node); hidden siblings show as one pill in both views, the Log leaves out their rows, and All shows everything.
- Saved views: Save keeps what the tree shows (folds and hidden nodes) by name, per main tree; choose, Update, Rename and Delete them; it survives a reload.
- Ctrl/Cmd+Z undoes every change to what the tree shows (folds, V, S, H, the views); Shift+Ctrl/Cmd+Z or Ctrl+Y redoes.
- `klein-bt-mock --variants`: edits of the barista, a robot whose tree changes.

### Changed
- `F` goes to the action without opening folds: a folded card or row stands for what runs in it.

### Fixed
- A pause just before a tree swap no longer leaves the paused moment past the Timeline's right edge, its time flag hidden.

### Development
- The dashboard takes klein's frames from a source: the WebSocket, or a recorded stream played back (`replay.js`).
- `tests/run.py` caps its default `-j` by the memory available; `--changed` runs only what a change can affect.
- Faster UI test runs: the longest classes first, one browser per worker, quicker drags and fresh opens; the timing budgets move to `scripts/measure.py`.
- The four biggest files are split by area: `tests/make_vectors/`, `tests/harness/probes/`, `test_render` into four test modules, and the components' stylesheets beside `styles.css`.
- `scripts/shoot.py` screenshots named dashboard states in both themes.

### Docs
- The README opens with a GIF of klein watching the barista mock, made by `scripts/make_gifs.py`.

## [0.9.1] - 2026-12-01

### Docs
- A shorter README, with ROS 2 / Nav2 setup; the full guide moves to `docs/usage.md`.
- `docs/architecture.md` keeps the design, not a walk through the code.
- Generated doc sections (module list, flags, keys, tokens, test harness) and checked doc references: `scripts/docs.py`, run by `scripts/check.py` and a Claude Code hook.

## [0.9.0] - 2026-12-01

A redesign of the dashboard.

### Look and layout
- Tree and Timeline are two views on a rail (`1`, `2`), with settings (theme, layout) and a `?` key sheet in place of the legend and hint line.
- New Dim (dark) and Crisp (light) themes, following the system setting.
- Compact cards: as wide as their name, a status mark and a type glyph; fold toggles on the branch, `+N` ringed in the worst state inside.
- A click selects, a double-click folds; the wheel pans, Ctrl+wheel or a pinch zooms; zoom buttons in the canvas's corner.
- Big trees open with their subtrees folded; R fits any tree.

### Time and the bar
- One bottom bar: transport with failure stepping (Shift+←/→), the live box (Live, Go live, Offline, End), the window's length, and a strip of the whole recording with failure pins.
- Times count up from the session's start; the time of day is in the tooltips. A cursor flag shows the time in the past.
- A zoomed-in strip across the Tree view; V folds the tree to what ran in its window.
- The recorder and Save move to the rail.

### Timeline view
- The Log and a tree map on top, the Timeline full width below, with remembered splitters.
- Blackboard keys as rows under their board's node; run numbers on the axis.
- One set of folds for the canvas, the Timeline's rows and the tree map.
- The Log lists the window, quieter: time, status, node, change.

### Inspector
- The selected node or key: path, an activity strip over the window, a line of facts, ports with their values at the cursor; a key's value, writers and readers.
- `[` and `]` step to the selection's changes.

### Search and keys
- `/` finds nodes and keys by fuzzy match; in the Timeline view it filters.
- Keys work wherever the focus is; Esc steps back one thing at a time.
- `--open` is now `--open-log` (`--open` still works).

### Mock and recording
- `klein-bt-mock` runs a 76-node robot barista by default; `--tree crossdoor` and `--tree nested` too.
- Run numbers go on counting across a restart or resume of the same tree.

### Fixes
- A subtree used twice shows each copy's own nodes and statuses.
- Reconnecting to the same tree keeps the folds and camera; another tree no longer keeps the old names.
- Folding a tree of hundreds of cards jumps instead of animating.
- A recording cut by an outage, or an opened file, ends at its last blackboard sample.
- A robot restarting between two requests no longer records into the old tree, and a refused baseline no longer stalls recording.
- A subtree named after its own tree ID links its ports to its blackboard.
- A blackboard value that never changes shows on its lane when the window starts before the first sample.
- A click on the live Timeline lands on the moment under the pointer while its bars wait to redraw.
- A dashboard left open across a gateway restart drops the old recording, and a paused cursor goes live.

## [0.8.2] - 2026-11-07

### Added
- **A folded card says what it hides**: a `+N` pill hangs off it, N being
  every node folded away, with a strip of their statuses and a ring in the
  most urgent one (pulsing while one runs). Hover it for what is running and
  what failed in there; click it to unfold.
- **klein shows its version**: in the startup banner, and with
  `klein-bt --version`.
- **An open dashboard reloads itself when klein restarts with a changed
  dashboard**, instead of running its old code against the new klein. klein
  tells dashboards apart by their files, not the version, so this also works
  while editing an editable install.

### Changed
- **The Timeline's playhead can be grabbed anywhere along its line**, not
  only on the axis: drag it in the lanes to scrub. A drag elsewhere in the
  lanes still pans, and a click still moves the playhead.
- **No more `~` on streaming blackboard keys.** A key that changes all the
  time keeps just its steady dim edge, and every row's value gets the width
  the `~` column took.
- **The dashboard receives only blackboard changes.** klein sends the full
  blackboard once (on connect, and for a new tree), then just the keys each
  poll changed or removed, instead of every value twice a second.

### Fixed
- **In Firefox, a dashboard opened after restarting klein no longer sits at
  "Connecting to klein gateway…" for up to a minute.** While klein is down
  the page asks over plain HTTP whether it is back, and only then opens its
  WebSocket, so Firefox's backoff for failed WebSockets never builds up.
- **The blackboard size cap can't stall klein.** Two blackboard samples at
  the same microsecond could make eviction loop forever; it now always makes
  progress.
- **Reduced motion now stops the canvas's animations**: a running card's
  pulse, the writer pulse and the focus flash kept animating when the
  system asked for reduced motion.
- **A paused Timeline holds still.** Paused with a window longer than the
  recording, the Timeline kept sliding sideways as new records arrived; it
  now stays where the pause left it (pan right to see the newest records),
  and follows the head again once you go live.
- **Blackboard marks clear once a key stops changing.** While recording, a
  key's streaming mark (`~`) stayed until some other key changed; it now
  clears within a few seconds of the blackboard going quiet. An idle panel
  no longer redraws twice a second.

## [0.8.1] - 2026-11-07

### Added
- **Each release gets a GitHub Release**, made by the release workflow from
  this changelog, with the wheel and sdist PyPI got.

### Security
- **The dashboard is for this machine only, by default.** klein used to
  listen on every interface, so anyone on the network could open the
  dashboard and download the recording. It now listens on `127.0.0.1`.
  **If you open klein from another machine, pass `--host 0.0.0.0`**: the
  new flag opens it to the network on purpose, with no password.
- **Other sites can't read the telemetry.** klein answers only requests for
  `localhost`, an IP address or this machine's own name, which stops DNS
  rebinding. The WebSocket also refuses a page served elsewhere (its
  `Origin` must match), so a site in another tab can't stream the robot's
  tree from `localhost`.

## [0.8.0] - 2026-11-07

### Added
- **klein is on PyPI.** Install it with `uv tool install klein-bt` or
  `pipx install klein-bt`; no more installing from GitHub. Releases are
  published from a `v*` tag by a GitHub Actions workflow.

### Changed
- **Python 3.10 or newer.** Python 3.9 is end-of-life and no longer on
  GitHub's runners, so klein drops it; 3.14 and 3.15 are now tested.
- **The Timeline ends at now from the first second.** A window longer than
  the recording (a session's first 30 s, or zoomed out past it) ends at
  now, live or paused, instead of starting at the oldest moment and filling
  up towards the right. A dashed edge marks where the recording starts,
  with `⇤ Recording starts` beside the axis; once old history was dropped
  it says so, as before.
- **A shorter live button.** In the past it reads **Go live ⏭** (an opened
  file: **Go to end ⏭**) instead of "Jump to live ⏭", so the overview
  beside it gets the room.
- **The overview is a minimap over a scrollbar.** It shows the recording at
  a fixed zoom, eight of the Timeline's windows (4 min at the default
  30 s), with now at its right edge from the first second: how busy the
  robot was as amber columns, outages hatched, a pink dashed line where
  another tree started, and the moment shown as a line (blue live, amber
  in the past). Hover it for the time and how long ago. Click or drag along
  it to go to any moment. On the Timeline tab a box on it is the Timeline's
  window, the same size however long the recording gets: drag it to pan
  (once the recording is longer than the minimap, one drag crosses all of
  it), or turn the wheel over it; Ctrl+wheel zooms. While the pointer is
  over it, a thin scrollbar for the whole recording shows underneath: drag
  its thumb, or click beside it, to move the Timeline's window there (on
  the Log tab or folded, to go to that moment). The box's edges no longer
  zoom: use − and +, Ctrl+wheel or `\`.

## [0.7.0] - 2026-10-06

### Added
- **A transport row** at the top of the drawer, for both tabs and kept when
  the drawer is folded: |◀ ▶ ▶|, `● Live` (or **Jump to live ⏭** in the
  past; `● End`/**Jump to end** for an opened file), an overview of the
  recording and the clock. Stepping follows the filter on both tabs.
- **An overview of the whole recording** in that row: one slim track from
  the oldest kept moment to now (an opened file's whole span), with outages
  hatched, a pink dashed line where the robot started another tree and a
  knob at the moment shown. Click or drag along it to go to any moment. On
  the Timeline tab a box on it shows the Timeline's window: drag the box
  to pan, drag its edges to zoom.
- **Pause from live.** While live the play button is ❚❚: press it (or
  Space) to freeze the tree, the blackboard and the clock where they are,
  then ▶ to play on.
- **Playback keys.** ←/→ step to the previous/next transition, Space plays
  or pauses, Home goes to the oldest moment kept, End or Esc goes live (an
  opened file: its start and end), and `\` (or the new ⤢ button) zooms the
  Timeline to fit everything kept. Tooltips name the keys.
- **Blackboard keys linked to the tree.** Hover a key to outline the nodes
  that write it (solid) and read it (dashed), the key picked out on their
  port lines (in a subtree's script under the name it has there); hover a node to ring its keys in the panel. A node that
  writes a key gets a small amber dot when it changes. The layout's nodes
  now carry `bindings` (port, direction, board, key and where the port
  names it; see
  [docs/protocol.md](docs/protocol.md#streaming-the-recording-klein--dashboard)).

### Changed
- **A softer blackboard change mark:** a thin amber edge and tint that fade
  out. A key that changes at nearly every sample gets a steady dim edge and
  a `~`.
- **Changes are marked in the past too.** Paused on a Log row, a step or
  the overview, the keys that changed within the last sample keep a steady
  mark; playing a recording fades them in as they pass. Going back to live
  doesn't mark what changed meanwhile.
- **The "Viewing t = …" pill is gone:** in the past the tree gets a thin
  amber edge and the transport clock says when.
- **A tidier tab row:** tabs, a compact filter, the Timeline's zoom and a
  recording pill (`● Recording 10 min · 148 kB`) with **Save** as its right
  half.

### Fixed
- **The recording's size caps hold at every moment.** A dashboard
  connecting just after a blackboard sample could be told sizes slightly
  over the caps, until the next transitions arrived.
- **`klein-bt-mock`'s patrol tree** kept `next_waypoint` on the subtree's
  board; BT.CPP keeps a remapped key on the parent's, so it is there now.

## [0.6.0] - 2026-10-03

### Added
- **klein records every transition**, not just 10 Hz snapshots, so a retry
  that takes 60 µs still shows. It keeps the last 10 minutes in memory,
  blackboard included. Needs BehaviorTree.CPP 4.3.3 or newer. Don't log from
  Groot2 against the same robot at the same time.
- **`--record-buffer DURATION`** sets how much history to keep (default
  `10m`); `0` turns recording off.
- **A drawer under the canvas** with **Log** and **Timeline** tabs, a chip
  saying what klein keeps, and a filter shared by both tabs. Drag its edge
  to resize it, or fold it away.
- **The Log tab** lists every transition. Click a row to see the tree and
  blackboard at that moment; ↑/↓ step, Esc goes back to live.
- **The Timeline tab** draws each node's RUNNING spans as bars, capped by
  how they ended, in sections per subtree that fold with the tree. Drag the
  playhead to scrub, step with |◀ ▶|, play with ▶, zoom from 200 µs to 1 h.
- **Save** downloads everything kept as one `.zip`: a Groot2-compatible
  `.btlog` per tree run, with its blackboard in a `.bb.jsonl` beside it. The
  same files are served at `/log/runs`, `/log.btlog`, `/log.bb.jsonl` and
  `/log.zip`.
- **`klein-bt --open FILE.btlog`** shows a saved recording (from klein,
  Groot2 or a robot's `FileLogger2`) without a robot, blackboard included
  when its `.bb.jsonl` is beside it.
- The Log and Timeline mark where the kept history starts once older history
  was dropped, and a cursor on a dropped moment moves to the oldest kept one.
- **Two camera keys**: <kbd>F</kbd> frames whatever is running, <kbd>R</kbd>
  fits the whole tree into the visible canvas.
- `klein-bt-mock` answers TOGGLE_RECORDING and GET_TRANSITIONS like the real
  publisher, so Groot2's logging works against it.
- **Development**: a test harness with unit, smoke, integration and UI tiers
  (`tests/run.py`), mock test modes (`--truth-log`, `--replay`,
  `--log-requests`), `--debug` for a JSON dump of the recording, and opt-in
  scripts for worst-case measurements and the README GIFs. See
  `docs/testing.md`.

### Changed
- **The sidebar behaves like the drawer**: drag its edge to resize it, fold
  it to a thin strip. Its width is remembered.
- **One banner stack at the top of the canvas** for every message, with a
  coloured dot for its kind.
- **The dashboard WebSocket also streams the recording**, and the dashboard
  paints from it while klein records. The `robot` frame gains `recording`.
  See `docs/protocol.md`.
- **klein polls the robot even with no dashboard open**, so the recording has
  no holes. `--record-buffer 0` brings the pause back.
- With `prefers-reduced-motion`, the camera moves at once instead of flying.

### Fixed
- **A new tree opens fitted to the visible canvas**, as <kbd>R</kbd> does.
- **Cards revealed by unfolding a subtree show the current status at once.**
- **The mock's "was …" statuses follow the publisher's rule.**
- **"was SUCCESS" no longer spills out of its status pill.**

## [0.5.0] - 2026-09-18

### Added
- **klein follows the robot to a new tree.** When the tree UUID changes, or
  telemetry resumes after an outage, klein reloads the tree and says so in a
  brief note. A robot that comes back on the same tree is kept without a redraw.
- **Node categories and types on the canvas.** Each node reports its category
  (`Control`, `Decorator`, `Condition`, `Action`, `SubTree`) from the robot's
  `<TreeNodesModel>`, and each card shows a tinted glyph for it.
- **Subtrees read as a region**: a framed subtree card, and a lighter, tinted
  fill for every node under it, one step more per nesting level.
- **A legend** in the sidebar for the status colours (including "was …"),
  subtree tints and node glyphs.

### Changed
- **A disconnected tree stops pulsing.** RUNNING cards freeze as soon as
  telemetry stops; the colours stay, so the last state is still readable.
- **Node ids are unique across trees**, so a new tree never reuses the old
  tree's cards and labels.
- **A card names its type once** when the node has no name of its own.
- Every node has a hover tooltip, not only nodes with ports.
- `klein-bt-mock` publishes a `<TreeNodesModel>`, carries a second tree
  (`--tree`) and can swap between them (`--switch-every`).

### Fixed
- **The mission's blackboard is listed once**, even when the robot adds the
  root board to every dump under the name `ROOT`.

## [0.4.0] - 2026-09-16

### Added
- **Node ports on the card.** The attributes the author wrote on a node
  (`num_attempts=5`, `if=…`, scripting hooks like `_skipIf`) show along the
  bottom of its card, with the full set on hover.

### Changed
- `klein-bt-mock`'s tree carries ports, remappings and scripting hooks, so
  the port display can be seen without a robot.

## [0.3.0] - 2026-09-01

### Added
- The controls live in a **full-height, collapsible side pane** instead of a
  floating card.
- **Layout** is a segmented control showing which of Vertical / Horizontal is
  active.
- **Renderers for ROS 2 message types** (`Path`, `PoseStamped`, `Pose`,
  `Point`, `Vector3`, `Quaternion`, `Twist`, `Header`, `Time`, `Duration`):
  one readable line each, expanding to their fields.
- Numbers are formatted for reading: float noise trimmed, `DBL_MAX` shown as
  `∞ (DBL_MAX)`, the exact value on hover.
- Boards are paired with their subtree card: hovering a board highlights the
  node, and clicking its uid badge flies the camera there.

### Changed
- **Blackboards** lists every subtree's board, nested under its parent and
  badged with its node's uid; the root board starts expanded. A board with no
  values of its own keeps a dimmed row.
- `klein-bt-mock` publishes ROS-shaped values, so every renderer can be seen
  without a robot.

## [0.2.0] - 2026-07-31

### Added
- **Live blackboard values**, polled at 2 Hz: one group per subtree in tree
  order, rows that flash on change and expand on click. Private `_` keys are
  hidden.
- A subtree that stores nothing itself (all ports remapped) still shows, as
  an empty board.
- Values the robot can't serialize read `(not shown)`, with a tooltip saying
  why; very large values are truncated with their size noted.
- `klein-bt-mock` publishes changing blackboard values.

### Changed
- New runtime dependency: `msgpack`.

## [0.1.0] - 2026-07-08

Initial release.

### Added
- `klein-bt` CLI: connects to a BehaviorTree.CPP v4 robot over the Groot2
  publisher protocol, unrolls nested subtrees, and streams 10 Hz status to a
  D3.js browser dashboard.
- One port serves the dashboard (with D3 vendored, for air-gapped networks)
  and the WebSocket.
- `klein-bt-mock`: a fake Groot2 publisher for running without a robot.

[Unreleased]: https://github.com/johanubbink/klein-bt/compare/v0.12.0...HEAD
[0.12.0]: https://github.com/johanubbink/klein-bt/compare/v0.11.1...v0.12.0
[0.11.1]: https://github.com/johanubbink/klein-bt/compare/v0.11.0...v0.11.1
[0.11.0]: https://github.com/johanubbink/klein-bt/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/johanubbink/klein-bt/compare/v0.9.1...v0.10.0
[0.9.1]: https://github.com/johanubbink/klein-bt/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/johanubbink/klein-bt/compare/v0.8.2...v0.9.0
[0.8.2]: https://github.com/johanubbink/klein-bt/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/johanubbink/klein-bt/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/johanubbink/klein-bt/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/johanubbink/klein-bt/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/johanubbink/klein-bt/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/johanubbink/klein-bt/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/johanubbink/klein-bt/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/johanubbink/klein-bt/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/johanubbink/klein-bt/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/johanubbink/klein-bt/releases/tag/v0.1.0

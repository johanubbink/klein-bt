# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **Click a node to select it, and the inspector shows it**: its path (each
  step selectable), type, uid and ports, with the blackboard value each
  `{key}` holds at the moment shown. `[` and `]` step to the selected node's
  previous and next change; Esc or a click on the background clears the
  selection. Selecting a node folded away unfolds the way to it, and the
  camera moves only if the node is out of view, never under the inspector.
- **Blackboard keys select**: the inspector shows a key's value, board, writers and readers.
- **Inspector activity strip**: the selection's runs, failure pins or values over the window, a click to seek, ‹ › to step, one line of facts.
- **Search**: `/` finds nodes and keys by fuzzy match; the Timeline view filters with the same field (smart case). A key found opens its board.
- **V shows what ran** in the zoomed-in strip's window, folding every
  branch where nothing ran.
- **Overview strips**: activity, failure pins and run numbers in the bar,
  and a zoomed-in strip across the Tree view.
- **Shift+← / Shift+→ step through failures**, as do the transport's red failure buttons (the count in their tooltips); a pin's click goes to one.
- **`klein-bt-mock --tree nested`**: a third mock tree, with a subtree
  inside a subtree and branches that never run.
- **`klein-bt-mock` runs a robot barista by default**: 76 nodes, orders that fail now and then, finished parts reset as BT.CPP resets them; `--tree crossdoor` for t11's tree.
- **Tree map** beside the Timeline: each node's status at the cursor; a click selects.
- **Blackboard keys in the Timeline**: a row per key under its board's node, its value as a step line.
- **Zoom buttons on the canvas**: `− ⤢ +` in its corner zoom a step or fit (R).
- **Run numbers** on the Timeline's axis, the runs as faint bands; a restart or resume of the same tree goes on counting.
- **Development**: the dashboard's UI rules in `docs/ui-rules.md`, and
  `scripts/check.py` fails on a colour literal outside the theme blocks.

### Changed
- **Tree and Timeline are two views on a rail; settings and a key sheet
  replace the legend and the hint line.** The rail on the left switches
  views (or `1` and `2`), keeping the selection and the moment shown; the
  inspector opens the other view on its node. Clicking the Tree icon again folds the
  Blackboard panel away. `?` lists every key; the settings choose the theme
  (Auto, Light, Dark) and the layout, and klein remembers both and the view.
- **One bottom bar, and the recorder moves to the rail.** The bar is one
  row: the transport, the mode (`● Live`, **Go live** in its place in the
  past, `Offline`, `File`) and a clock (an opened file's position,
  `0:12.4 / 0:47.3`; offline the seconds since the robot was last seen), with the time of day in its tooltip, then the
  minimap. An opened file opens at its start, paused, ready to play. The
  rail shows what is kept (`2:27`) and Save. The past is drawn
  in blue, not amber. A lost connection is the Offline mode, not a banner;
  until a tree arrives the canvas says what it waits for. Banners are one
  line with a ✕. The inspector's ◀ ▶ are off with no change to step to, and
  counts below 10 000 are written in full.
- **The Timeline view's layout**: the Log and the tree map on top (the inspector docked beside the map), the Timeline full width below; two splitters, remembered (a double-click halves, or folds the top).
- **One set of folds** for the canvas, the Timeline's rows and the tree map; a folded row shows its ringed `+N`, the map its pill.
- **The Log lists the Timeline's window** and counts its rows; live, its newest row is the cursor's; ←/→ walk on past the window, which follows.
- **Timeline rows select**: a label selects, a bar selects and seeks; soft bars capped in their outcome.
- **A failure's pin points to its cause**: from the root down to the child that failed last, stopping where no child failed (an Inverter over a success pins the Inverter).
- **The Timeline's top row is named after the root node** (`fetch`), not the tree's ID.
- **A double-click on a Timeline bar folds its row**, as on its label.
- **Times count up from the session's start** (`2:21.5`) on the clock, strips, axis and Log, and hold still when old data is dropped; the time of day is in the tooltips.
- **A quieter Log**: Time, status mark, Node, Change ("Idle → Running"); a row's click selects its node, its hover outlines it.
- **The Timeline's fit button is gone** (R fits).
- **The bar's live box and `− 30 s +`**: `● Live`, Go live, `● End` / Go to end, Offline in one box; the window's length is typed or stepped in the bar; the recorder's dot is red while recording.
- **A cursor flag replaces the clock**: in the past and a file the cursor's time hangs from it; the long strip shows the whole recording up to 8 windows, then scrolls, with a scrollbar on hover.
- **"Save failed" stays until dismissed**; news that asks for nothing still fades.
- **Popovers fade in and stay beside their button when the window resizes.**
- **The rail's Tree icon is named "Blackboard" while it folds the panel**, for screen readers too.
- **Keys work wherever the focus is**, the sidebar and the bar included
  (a text field keeps them). **Esc steps back one thing at a time**, and
  goes live once there is nothing else to close. **`\` is now R**: R fits
  the tree, or in the Timeline view zooms the Timeline to fit.
- **A lighter, softer dark theme (Dim) and a light theme (Crisp)**, following
  the system setting. A value that just changed is now marked in blue.
- **`--open` is now `--open-log`**, to say what it opens. `--open` still
  works.
- **Compact nodes**: each card is as wide as its name, with a status mark
  (filled once finished, a spinning arc while running live) and its type
  as a small glyph; the type, ports and uid moved to the inspector, and a
  name cut short shows in full in its tooltip. A fold toggle sits on the
  branch it folds (`−` on hover or while selected, `+N` when folded,
  ringed in the most urgent state inside; `+12.3k` from 10 000 hidden,
  and in the horizontal layout a long `+N` never runs into the next
  column), and the edges to the running nodes light up.
- **A click on a node selects it instead of folding it**: double-click it,
  or use its fold toggle, to fold. **The wheel pans the tree** (Shift:
  sideways); Ctrl+wheel or a pinch zooms. A double-click no longer zooms,
  and the camera moves in 300 ms.
- **A tree that fits opens unfolded**; one too big to read opens with its
  subtrees folded, nested ones too (in the horizontal layout only the
  innermost): double-click a SubTree card to open it, and the subtrees
  inside it are still folded.
- **R fits any tree, however big**: the zoom-out limit follows the tree.
- **Folding on a tree of hundreds of cards no longer animates**: the cards
  jump to their places.

### Removed
- **A board's locate button** and a key row's expand-in-place.
- **The Log's Δ and Subtree columns**, and filtering by a click on a subtree name; a row's tooltip names its subtree.
- **Alt+click on a fold to fold the others**, on the canvas and on a
  Timeline chevron: a click folds or unfolds just that node, Alt or not.
- **The writer dot**: a card no longer gets a dot when a key it writes
  changes; the blackboard row's own mark, and the hover outline on its
  writers, show it.

### Fixed
- **Reconnecting to klein running the same tree keeps your folds and
  camera**; klein restarted with another tree no longer leaves the old
  tree's names on its cards.
- **A subtree used twice shows each copy's own nodes and statuses**: before,
  every copy showed the last one's, on the canvas, the Timeline, the Log and
  in a log opened with `--open-log`.
- **A recording cut by an outage ends at the last blackboard sample** if one came after the last status poll.
- **An opened file shorter than 30 s opens with the window fitted to it**, and ends at its last blackboard sample if that comes after the last record.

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

[Unreleased]: https://github.com/johanubbink/klein-bt/compare/v0.8.2...HEAD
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

# Architecture

klein is a gateway. It polls the robot over ZeroMQ, turns the replies into
JSON, and pushes them to the browser over a WebSocket. It also serves the
dashboard itself.

```
   robot (BT.CPP)          klein gateway              browser (D3.js)
   ZMQ_REP :1667  <──REQ──  status @10Hz  ──WS /ws push──>  one port :8080
                            + transitions
                            blackboard @2Hz
                            recording (memory)
                            serve dashboard ──HTTP GET──>   (HTTP + WebSocket)
```

The code:

- [`klein/groot2_protocol.py`](../klein/groot2_protocol.py): protocol constants
  and the decoding of reply payloads (status, transitions, blackboards). The
  gateway decodes with it and the mock robot encodes with it. The protocol is
  described in [protocol.md](protocol.md).
- [`klein/layout.py`](../klein/layout.py): `parse_layout(xml, generation)`, a
  FULLTREE reply's XML unrolled into the dashboard's tree: a `TreeLayout`
  with subtrees stitched in, node uids, ports and categories, and the
  blackboard names to ask for.
- [`klein/robot_link.py`](../klein/robot_link.py): `RobotLink`, the one
  ZeroMQ REQ socket to the robot ([Robot side](#robot-side-one-socket-two-pollers)).
- [`klein/recorder.py`](../klein/recorder.py): `Recorder`, the recording
  session: arming, `t` drains, overflow and outage gaps, and a publisher that
  can't record ([Recording](#recording)).
- [`klein/routes.py`](../klein/routes.py): `Routes`, the plain-HTTP side of
  the one port: the static files, the recording's downloads and
  `/debug/state` ([Browser side](#browser-side-one-port)).
- [`klein/gateway.py`](../klein/gateway.py): the asyncio process. It holds the
  robot link, the recorder, the pollers, the routes and the WebSocket server.
- [`klein/cli.py`](../klein/cli.py): the `klein-bt` command, which parses the
  flags and runs the gateway.
- [`klein/recording.py`](../klein/recording.py): the recording model
  ([Recording model](#recording-model)). [`klein/streaming.py`](../klein/streaming.py)
  streams it to dashboards, and [`klein/btlog.py`](../klein/btlog.py) saves and
  loads it as `.btlog` files.
- [`klein/static/`](../klein/static/): the dashboard. `app.js` is its
  composition root: it connects the modules' hooks and holds the one render
  path, the shared cursor, the one selection and the key listener.
  `splits.js` holds the splitters: the sidebar's edge and the Timeline
  view's two. `connection.js` holds the WebSocket and the two links'
  state (and the canvas's waiting line), `frames.js` the latest frames for
  when there is no recording, `banners.js` the banners. `tree.js` is the
  tree canvas (cards, gestures, folding), `cardtext.js` its cards' text
  measure and a search's matches on them, `camera.js` its camera (pan and
  zoom by hand, and every move the dashboard makes, in boxes tree.js hands
  it; see [The camera](#the-camera)) and `icons.js` the
  marks it draws (status and category, as SVG) and the buttons' icons;
  `selection.js` is the selection's store and `inspector.js` the panel that
  shows the selected node or key (see [Selection](#selection));
  `blackboard.js` the sidebar's Blackboard panel and its links to the cards; `ui.js` the toolkit the views share (drags,
  panels, stored choices, writes, where the focus is); `format.js` the words times, lengths and
  counts are written in, and `words.js` the sentences about a recording
  (what is kept, a strip's tooltip; both pure); `renderers.js` formats
  blackboard values;
  `recording.js` and `cursor.js` mirror the recording (see
  [Browser model](#browser-model)); `window.js` is the Timeline's window,
  which the Timeline and the overview both show and move; `view.js` decides
  what each render shows (see [Rendering](#rendering)) and `facts.js` the
  inspector's activity strip and facts line (pure); `keys.js` is the
  key table, what a press means and the `?` sheet's rows (see
  [Keys](#keys)); `search.js` what a query finds (the fuzzy matcher, the
  ranked results, the Timeline's filter; pure) and `find.js` the search
  field that shows it, its list's markup `findlist.js` (pure; see
  [Search](#search)); `rail.js` is the rail: the view shown and its popovers,
  `keysheet.js` and `settings.js` (see [The rail](#the-rail)), and
  `recorder.js` its recorder and Save. `bar.js` is the bar (its transport with the failure buttons,
  live box, − 30 s + and the cursor keys' actions) and `overview.js` the
  overview strips (the zoomed-in one's cursor flag too), with the long
  strip's scrollbar in `scrollbar.js` and the cursor flag's painting, shared
  with the Timeline's ruler, in `flag.js` (see [The bar and strips](#the-bar-and-strips)). The Timeline view holds
  `timeline.js` (the Timeline: its painting and gestures, over `rows.js`,
  its rows and their folds, and `tracks.js`, what is drawn along its axis,
  with `lanes.js`'s pure markup) over `log.js` (the Log), and beside them
  `treemap.js` (the tree map; see [Views](#views)). They are native ES modules with no build step: `index.html`
  loads D3 as a classic script (the modules use its global `d3`) and
  `app.js` as a module, which imports the rest; each module imports what it
  uses and exports its interface. D3 is vendored so it works without
  internet. Dependabot can't see a vendored file, so check
  [D3's releases](https://github.com/d3/d3/releases) when cutting a klein
  release.

## Robot side: one socket, two pollers

The gateway keeps one ZeroMQ REQ socket to the robot, behind a `RobotLink`
(`klein/robot_link.py`). REQ/REP is strictly send-then-receive, so every
request goes through one `asyncio.Lock`. If a request times out, the socket
is stuck mid-exchange, so the link throws it away and opens a new one.

`await link.request(kind, payload)` returns a `Reply(tree_uuid, body)`: the
tree UUID from the reply header (`None` if the header is too short to hold
one) and frame 1. Everything else is one of two exceptions, and they mean
different things to the gateway:

- `RobotTimeout`: no reply within `REQUEST_TIMEOUT` (2 s), or a socket
  fault. This is evidence of an outage ([Recording](#recording)); the status
  poller reports the robot lost.
- `RobotRefused`: the robot answered with an error frame, or without a
  payload frame. The robot is there, so it is never an outage. A refused `r`
  means the publisher can't record; any other refused request is skipped
  (the handshake retries it).

The gateway takes the link as `link=`, so the tests run it against a fake
robot with no socket.

At startup the gateway sends a FULLTREE request, retrying with backoff until the
robot answers. It parses the XML (`parse_layout`) into one `TreeLayout`, the
unrolled tree and what klein needs to know about it, and keeps it as
`gateway.tree` until a handshake brings a different XML. Every dashboard gets
its tree as a `layout` frame.

Two pollers then share the socket:

- **status** at 10 Hz: the packed status records, sent on as `{uid: {status, from}}`.
  While recording, each STATUS is followed by a `t` drain of the transitions.
- **blackboard** at 2 Hz: a dump of every subtree's board. Values change more
  slowly than status, and the payload is bigger. Dashboards get the first dump
  of a tree as a full `blackboard` snapshot (even when empty), then only a
  `blackboard_changes` frame per dump: what it changed, or an empty one, whose
  `t` still moves the panel on so a mark ages out without a recording. `LiveBlackboard` diffs each dump with the recording's
  own comparison (`BlackboardDiff` in `klein/recording.py`) and keeps the
  current values for dashboards that connect later. While recording, each
  dump is also added to the recording.

While recording (the default), both pollers run whether or not a dashboard is
connected, so the recording has no holes. With `--record-buffer 0`, or a robot
that can't record, they pause when no dashboard is connected, so an idle klein
puts no load on the robot. Only the status poller decides whether the robot is
reachable, and that state is pushed to dashboards only when it changes.

The poll interval is the module global `gateway.POLL_INTERVAL` (0.1 s), not a
flag; the tests lower it.

## Tree swaps

A robot can load a new tree while klein is watching. The status stream doesn't
say so; the UIDs just start pointing at different nodes. So the status poller
re-runs FULLTREE when either of these happens:

1. The tree UUID in a reply differs from the loaded one. A new UUID means a new
   tree (see [protocol.md](protocol.md#the-tree-uuid)).
2. Telemetry comes back after an outage. Restarting the robot on the same port
   is the usual way a tree changes, and this catches it even if a publisher
   reuses its UUID. ZeroMQ reconnects silently, so the outage only shows up as a
   timed-out poll.

The status buffer that triggered the check is dropped, since its UIDs may
belong to a tree the dashboard doesn't have yet. If the new tree really is
different, klein sends the new layout and a short `notice`.

Rules that keep this safe:

- Only a successful FULLTREE reply updates the stored UUID. If a re-handshake
  fails, the next poll still mismatches and tries again.
- Only the status poller triggers a re-handshake, so two can't overlap. The
  blackboard poller notes the loaded `TreeLayout` before each request and drops
  any reply that lands after a swap replaced it, or that carries another UUID
  (the new publisher answered before the status poller saw it).
- The recorder checks the UUID on its own replies too (`r start`, the
  baseline `S`, each `t`): one from another publisher is never recorded, and
  the recorder stays unarmed until the status poller's next reply triggers
  the re-handshake.
- If the XML is unchanged (a plain restart), klein keeps the current layout and
  the canvas doesn't flash.

## Recording

The gateway owns one `Recording` (see [Recording model](#recording-model)),
and a `Recorder` (`klein/recorder.py`) feeds it from the robot's transition
buffer. The gateway says when: `arm(tree, uuid)` after each handshake, `drain()`
after each good status poll, `add_blackboard` with each blackboard sample,
`note_timeout()` when any request times out and `robot_lost()` when a status
poll does. The recorder keeps the session's state: whether it is `armed`,
its `state` for the dashboard's recorder (`"on"`, `"unsupported"`, or `"off"` with
`--record-buffer 0`, when it sends and records nothing), and whether a
request timed out since the last good poll. The request order on the wire,
and why it loses nothing, is in [protocol.md](protocol.md#how-klein-records).

- **Arming** runs at the end of every successful handshake, including one
  that found the XML unchanged: `r start` (its reply is the segment's
  `t_begin`), the baseline `S` (a uid-indexed state of length max uid + 1),
  then `begin_segment`, which opens a new **segment**.
- **The layout** a segment carries is the gateway's `TreeLayout`, one per
  parsed XML. A handshake that keeps the layout (a same-tree restart or an
  outage resume) reuses it, so `Recording.runs()` keeps those segments in one
  tree run; a new XML gets a new `TreeLayout` and starts a new run.
- **Each status cycle** while armed: `S` is broadcast, then `t` is drained.
  The drained offsets plus `t_begin` are appended, eviction runs, and the head
  moves to the robot's time now. Each blackboard sample stored runs eviction
  too, so a dashboard connecting between two drains is never told sizes
  over the caps.
- **Overflow**: a drain of exactly 1000 adds an `overflow` gap from the
  previous record to the drain's first, appends the drain
  (`append_after_overflow`) and re-arms with the same `TreeLayout`: a new
  segment, same run.
- **Outage**: a request timeout from either poller or the handshake (`T`)
  marks that the robot may have gone; a good `S` clears the mark, so a lone
  timed-out `B` changes nothing. A timed-out `S` ends the open segment when
  klein last heard from the robot (`end_at_head`): the head (the last drain),
  or the newest blackboard sample if a `B` was answered after it, so every
  sample lies inside its segment; the re-handshake when telemetry resumes re-arms and adds an
  `outage` gap from that end (`ended_at`) to the new `t_begin`. If only a
  `B` timed out and the robot is back as a new publisher by the next `S`,
  the re-arm ends the segment the same way and adds the same gap. A restart
  quick enough that nothing times out arrives as a new UUID: a new segment
  in the same run, with no gap.
- **Tree swap**: the re-handshake re-arms; `begin_segment` ends the old
  segment at the new one's `t_begin`.
- **Blackboard**: each successful `B` is added to the open segment at the
  robot's time: the recorder maps klein's monotonic clock onto the robot's
  µs, taking the `r start` reply's timestamp as the midpoint of its round
  trip.
- **No recording support** (`r` errors, BT.CPP < 4.3.3): the open segment
  ends, no new one begins and no `t` is sent to that publisher; the next
  handshake tries again.
- **A refused baseline** (`r start` answered, the `S` after it an error
  frame): `r start` cleared the robot's buffer, so the open segment ends when
  klein last heard from the robot (`end_at_head`), and the next good status
  poll arms again, adding an `outage` gap from that end. The recorder's
  `state` stays `"on"` meanwhile: it is recording again a poll later.

Beside the `layout`, `status`, `blackboard`, `blackboard_changes`, `robot`
and `notice` frames, a
`Streamer(recording, send, source, name)` (`klein/streaming.py`) sends each
dashboard the recording itself. It is the `Recording`'s listener: each
change (a segment beginning or ending, records appended, the head moving, a
gap, a blackboard change, eviction changing the extent) becomes frames for
the subscribed dashboards. A dashboard that connects gets a backfill of the
whole retained recording first, in the same synchronous step that subscribes
it ([protocol.md](protocol.md#streaming-the-recording-klein--dashboard)).
The browser keeps a mirror of it ([Browser model](#browser-model)).

Flags:

| flag | default | effect |
| --- | --- | --- |
| `--record-buffer DURATION` | `10m` | how much recent history to keep (`90s`, `30m`, `1h`). `0` turns recording off: no `r`/`t` on the wire, and the pollers pause without a dashboard |
| `--open-log FILE.btlog` | — | show a saved recording instead of a robot; see [Opening a file](#opening-a-file) |
| `--debug` | off | for the test harness: serve `GET /debug/state` (404 otherwise), a read-only JSON dump of the recording (segments, runs, gaps, every retained record, the head state, the blackboard history, bytes used) |

The size caps are fixed: 200 MiB for the whole recording, of which the
blackboard may use at most 64 MiB (`Recording`'s defaults).

### Opening a file

klein can show a FileLogger2 file (Groot2's, a robot's
own, or one klein saved) with **no robot**: no ZeroMQ request is ever sent,
and `--robot-*` and `--record-buffer` are ignored. `KleinGateway.open_file`
reads the file (`read_btlog`), parses its XML with the same `parse_layout` a
handshake uses, and `load_btlog` turns it and its `FILE.bb.jsonl` sidecar, if
there is one, into an ordinary `Recording` (how the file maps onto it is in
[protocol.md](protocol.md#opening-a-file)). A `Streamer` with `source:
"file"` and the file's name streams it, so the dashboard's Log, Timeline,
cursor and blackboard work as for a robot. The pollers never start; the
`robot` frame says `connected: false`, `recording: "file"`, an empty `endpoint`,
and its detail `No robot — viewing FILE`. Nothing evicts, and the `/log` downloads save the
file's recording again.

A file klein can't read is an error on the command line, before anything is
served (exit status 1), e.g. `[klein] cannot open FILE: not a FileLogger2
.btlog (no BTCPP4-FileLogger2 magic)`. A partial last record (the robot
stopped mid-write) is ignored, with a note.

## Subtree unrolling

FULLTREE returns one `<BehaviorTree>` block per subtree instance: a subtree
used twice is two blocks with the same `ID`, each with its own uids.
`parse_layout` puts each block in place of the `<SubTree>` node that
references it, matched by `_fullpath`. When a reference's `_fullpath` names no
one block (hand-written XML without it, a `name` equal to the `ID`, or a
`name` two instances share before BT.CPP 4.8.4), the n-th reference of an ID
takes the n-th block of that ID: BT.CPP writes them in creation order, depth
first, the order klein unrolls in. A lone definition serves every reference.
The reference keeps its own UID and gets the block as its
child, so every UID in a STATUS reply maps to a node on screen. Cyclic
references are guarded against.

Each node carries its ports: the XML attributes the author wrote, minus `name`,
`ID`, `_uid` and `_fullpath`. Scripting hooks like `_skipIf` and `_onSuccess`
are kept. Ports don't change during a tree's life, so they're sent with the
layout and not polled.

Each subtree instance owns a blackboard, registered under its block's
`_fullpath` (the root uses its tree ID). That is the board on the `<SubTree>`
node and the one its subtree's ports resolve against, even when the
reference's own `_fullpath` differs (a `name` equal to the `ID`: `Work::2`
for the instance `Work`). The gateway collects these names in tree order during
the handshake and uses that order to sort the robot's unordered reply. Boards
klein didn't ask for are dropped, because they have no node to attach to (see
[protocol.md](protocol.md#blackboard-b)).

Each node also gets `bindings`: the `(board, key)` each port reaches, with the
port's direction (format in
[protocol.md](protocol.md#streaming-the-recording-klein--dashboard)). While
unrolling, klein keeps a scope per subtree instance the way BT.CPP builds its
blackboard (`recursivelyCreateSubtree` in `src/xml_parsing.cpp`) and resolves a
key as `Blackboard::getEntry` does (`src/blackboard.cpp`):

- `{key}` names `key`; `{=}` and `=` name the port itself
  (`TreeNode::getRemappedKey`). On a `<SubTree>` only `{=}` does: `=` there is
  a literal.
- `@key` is always on the root board.
- A `<SubTree>` port set to `{outer}` remaps the inner key to the parent's
  `outer`, recursively upward. A port set to anything else is a literal BT.CPP
  stores on the subtree's own board, which wins even under `_autoremap`.
- `_autoremap` sends every other non-`_` key to the parent. A robot's FULLTREE
  never carries it, though: klein honours it only in hand-written XML, and
  against a live robot an autoremapped subtree's keys resolve to its own
  board.
- Scripts (`Script`/`ScriptCondition` `code`, `Precondition` `if` and the
  `_skipIf` … `_post` hooks) are scanned with BT.CPP's tokens: a name before
  `:=` or `=` is written, before `+=` and friends read and written, any other
  name read. Strings, numbers, `true`/`false` and ALL_CAPS names (enums) are
  skipped. There is no grammar.
- Builtins whose plain value is a key name: `SetBlackboard` `output_key` and
  `UnsetBlackboard` `key` write it, the entry-updated nodes' `entry` reads it.
- A `<SubTree>` binding's direction is what the nodes inside do with that
  entry, merged; `"inout"` if none of them touches it.

Node `id`s include the generation `parse_layout` is given, which the gateway
bumps per tree it parses, so two different trees in one gateway never share
ids, and an equal root id is the same tree. A restarted gateway counts from 1
again, so across processes the ids say nothing: the dashboard also compares
the tree's JSON on a reconnect, and drops the old tree's cards before
drawing a new one, so its D3 join (keyed on `id`) never reuses an old card
and its labels. A reconnect gets the kept layout, the same tree, so nothing
is redrawn.

## Node categories

Each node has a `type` (its registration name, like `OpenDoor`) and a
`category` (`Control`, `Decorator`, `Condition`, `Action` or `SubTree`). The
dashboard styles on `category`.

Categories come from the robot's own `<TreeNodesModel>` section, read once per
handshake. If a robot is too old to send it, klein falls back to BT.CPP's
builtin node list and marks anything else `Undefined`. It never guesses from the
tree's shape. Details are in [protocol.md](protocol.md#node-categories).

## Recording model

[`klein/recording.py`](../klein/recording.py) holds every transition klein has
seen, as a pure data model (no asyncio, no ZeroMQ). The gateway feeds it (see
[Recording](#recording)); anything that shows a past moment reads it back.

- **State** is a `bytearray` indexed by uid in the STATUS byte encoding: 0–4
  live, `10 + X` for "IDLE after X". `apply_transition` is the publisher's
  callback rule (IDLE becomes `10 +` the previous live status), so replayed
  state is byte-identical to a STATUS reply. One addition: an IDLE on a node
  that is already idle (0 or `10 + X`) changes nothing, and
  `apply_transition` returns False for it. A robot sends one only after a
  real change klein missed (an overflow, or a publisher created while the
  tree was already ticking), and then the node keeps its stale value until
  the next re-arm or its next transition. Arming replays the records between
  `r start` and the baseline `S` on top of that baseline; every other status
  is idempotent, so with this rule the replay ends on the baseline's bytes.
  The states at the seqs inside that overlap (a round trip long) are
  approximate. `decode_state` gives the `{uid: {status, from}}` shape the
  dashboard paints. A plain 0 only exists before a node's first run, so
  `equivalent` treats it as equal to any `10 + X`.
- **Segment**: one continuous arm (`r start`), with its `TreeLayout` (segments of
  the same XML share one), a baseline state and `t_begin`/`t_end`. Times are
  absolute robot µs. Records are `(ts, uid, status)`, stored in **chunks** of
  up to 1024 in `array` columns (~11 B per record). Each chunk keeps a
  **keyframe**, the state before its first record.
- **Sequence numbers** count records applied within a segment and are never
  reused, so `state_at_seq(n)` is the state after the first `n` records: copy
  the chunk's keyframe, apply at most 1023 records. `seq_at_time(t)` counts the
  records with `ts <= t`, so records sharing a µs are all included and the
  cursor can still step between them by seq.
- **Recording**: the segments in time order, gaps (`outage`, `overflow`) and
  the head time. `t_origin` is the session's start, the first segment's
  `t_begin`: eviction never moves it, so the dashboard's times, which count
  up from it, hold still; a new klein process is a new session, and an
  opened file's is its first timestamp. `runs()` groups consecutive segments sharing a `TreeLayout` into
  tree runs: a same-XML restart stays in its run, a swap starts a new one.
  One `.btlog` is saved per run (`klein/btlog.py`, `export_run`; see
  [protocol.md](protocol.md#saving-a-recording)). `snapshot_run(run)` copies
  a run (full chunks shared, the partial last one copied) so it can be
  exported off the event loop while recording goes on.
- **Lost transitions** are never patched in from a snapshot. An overflow
  drops some, and a node can then show the wrong status until its next
  transition or the re-arm (a fresh baseline) that follows the overflow
  corrects it. `diff_to_transitions(a, b)` gives the transitions that turn
  one state into another; saving a `.btlog` uses it to re-create a run's
  starting state.
- **Eviction** (`Recording.evict`) applies its policies in a fixed order. The
  keep window (`--record-buffer`) goes first: whole sealed chunks older than
  it go, oldest first across segments, and so does the blackboard before it.
  Next the blackboard sub-cap trims the blackboard (see below), and only then
  the total size cap drops more chunks while the total still exceeds it.
  After eviction a segment's `t_start` is the last evicted record's time, and
  `state_at` returns None before it. An ended segment wholly before the
  window is dropped (its blackboard, cleared by the window, counts against
  neither cap), and so is a gap that ends before the earliest retained time.
  Because only whole sealed chunks go, a slow tree can keep up to 1023
  records older than the window. `extent()` is what eviction can change (the
  earliest time, and per segment its first seq, `t_start` and blackboard
  start); the listener hears `evict` only when it changed.
- **Blackboard track**, one per segment: per `(board, key)`, the times and
  JSON strings of each change (as the robot sent them, so an object's fields
  keep its order), or a removal marker. Unchanged values (compared with
  sorted keys) aren't stored again. `at(t)` gives the latest change at or
  before `t` per key, or None before the first sample. The blackboard is
  evicted by the same keep window and by its own sub-cap. The sub-cap is
  applied before the total cap, so the blackboard can't push out transitions
  that fit beside it. Eviction drops the oldest changes but keeps each key's
  latest change at or before the new start, so `at(t)` stays correct for
  every retained time. Each sub-cap step drops at least one change (an ended
  segment's bases too) or stops, once the oldest segment with a blackboard is
  open and holds only bases, so samples that share a timestamp can't stall it.
- **Capped flags**: `Recording.transitions_capped` and `blackboard_capped`
  say that a size cap, not the keep window, decides how far back that
  history reaches: set when the cap evicts, cleared once the window's cutoff
  passes the cut. The rail's recorder shows them.

## Browser side: one port

One `websockets` server owns `--port`. Before any WebSocket handshake it
hands each request to `Routes.handle(path)` (`klein/routes.py`), which
answers it over plain HTTP (a response, or for a download a coroutine that
exports it) or, for `/ws`, returns None so the request upgrades to a
WebSocket. Because both come from the same origin, the page just opens
`ws://<same host:port>/ws`.

The server listens on `--host` (default `127.0.0.1`, this machine only;
`0.0.0.0` for every interface). Every request whose `Host` isn't
`localhost`, an IP address, `--host` or this machine's own name is a 403
(`routes.known_host`, against DNS rebinding). `/ws` also needs no `Origin`
(not a browser) or one naming the `Host` it was sent to
(`routes.same_origin`), so another site's page can't read the telemetry over
`localhost`.

`Routes` serves every `.html`, `.css` and `.js` file in `static/` at
`/<name>` (`/` is `/index.html`), read into memory once at startup, so a new
file needs no list: `index.html` loads the vendored D3 and `app.js`, a
native ES module that imports the rest of the dashboard. A missing
`index.html` is served as a stub page, and a missing `index.html`, D3 or
`app.js` is warned about at startup. `/ping` answers `klein <build>` (plain
text): the build is the first 12 hex digits of a sha256 over the static
files' names and bytes, which `Routes.load()` also fills into index.html's
`<meta name="klein-build">`. It names the dashboard's files rather than the
version, which an editable install keeps while its files change. With
`--debug`, `/debug/state` is a JSON dump for the test harness. Anything
else is a 404. The gateway hands `Routes` the recording and the
`/debug/state` dump as providers, so the tests serve a bare `Recording`
with no gateway.

The page opens its WebSocket straight away on load, but when the WebSocket
closes it reconnects only after `GET /ping` has answered `klein` and the
build its page was served with (every 2 s until then; `reconnectWhenUp` in
`connection.js`). An answer of `klein` with another build is a klein serving a
changed dashboard: the page reloads instead of running its old code against
it. Any other answer (an error, a timeout, another app on the port, a 403)
means: keep asking.

Firefox delays a WebSocket to an endpoint (address, port and path) that
recently failed: 200-400 ms, growing 1.5x per failure up to a minute,
cleared only by a successful connect, and new tabs inherit it. Retrying the WebSocket itself
while klein was down built that delay up, so a dashboard opened after a
restart could wait up to a minute; failed HTTP requests don't count. Firefox
also lets only one WebSocket per IP address be connecting at a time, which
klein can't avoid: another app's dead WebSocket on `localhost` can still
delay klein's by up to one of its backoffs.

While recording, the same port serves the recording as downloads, per tree
run or all in one `.zip` ([protocol.md](protocol.md#saving-a-recording) has
the file formats). All GET; with `--record-buffer 0` they 404.

| path | answer |
| --- | --- |
| `/log/runs` | JSON `[{run, tree_id, t_begin, t_end, filename, blackboard}]` (`run_entries(runs)`), oldest run first: `t_begin` is the run's retained start (µs), `t_end` its end or `null` while it records, `tree_id` the main tree's ID, `filename` `<tree_id>_<YYYY-MM-DD>_<HH-MM-SS>.btlog` from `t_begin` in the gateway machine's local time (a name already used by an earlier run gets `_2`, `_3`… before `.btlog`), `blackboard` whether the run has any blackboard sample |
| `/log.zip` | every run in `/log/runs` in one zip (`application/zip`, `Content-Disposition: attachment; filename="klein_<YYYY-MM-DD>_<HH-MM-SS>.zip"`, the local time of the request): per run its `filename` and, when `blackboard`, the `.bb.jsonl` beside it, each byte for byte the two routes below |
| `/log.btlog?run=N` | run `N`'s `.btlog` (`application/octet-stream`, `Content-Disposition: attachment` with that filename) |
| `/log.bb.jsonl?run=N` | run `N`'s blackboard sidecar, with the matching `.bb.jsonl` name; a 404 when the run has no blackboard (a file opened without its sidecar, or a run that ended before the first 2 Hz poll), since a header-only sidecar would reopen as empty boards instead of "No blackboard in this file" |

An unknown `N` is a 404. Run indices count from the oldest retained run, so
they shift by one each time eviction drops a whole run: an index means the
same run in `/log/runs` and a download only when both are asked for before
the next eviction.

Each download is a synchronous snapshot of the recording at request time:
`Routes` reads the runs and copies them (`snapshot_run`) without yielding
to the event loop, so eviction can't change them halfway and a zip never
mixes two states. All exporting and compressing then runs on the snapshot in
a worker thread (`asyncio.to_thread`), so polling and streaming go on. The
single-file routes export only their own file.

Dashboards only receive. On connect, a dashboard gets the recording's
backfill (while recording), the layout, a `blackboard` snapshot of the
current values and the robot's reachability, then the live stream.

| type | when | content |
| --- | --- | --- |
| `layout` | on connect / re-handshake | the unrolled tree |
| `status` | 10 Hz | `{uid: {status, from}}` |
| `blackboard` | on connect, the first 2 Hz poll of each tree, and after each `layout` broadcast (which clears the dashboard's values) | the full snapshot. `data`: `{board: {key: value}}`, tree order (a board first seen in a later poll goes last); `t`: klein's monotonic clock (µs, not robot time) when the reply arrived, to time changes without a recording |
| `blackboard_changes` | every later 2 Hz poll (empty when it changed nothing) | `t` as above; `changes` (`[[board, key, value]]`, the value as the robot sent it), `removed` (`[[board, key]]`), `boards` (boards first seen at `t`): the `bb` frame's fields without `seg`. A key is compared with sorted object keys; a board missing from a poll keeps its keys. The browser ignores one that comes before its tree's snapshot (which holds it) |
| `robot` | on change | `{connected, detail, endpoint, recording}`; `endpoint` is the robot's address (`tcp://host:port`; empty for an opened file); `recording` is `"on"`, `"off"` (`--record-buffer 0`), `"unsupported"` (the robot answered `r` with an error) or `"file"` (an opened file: no robot) |
| `notice` | on a tree swap | `{text}` |
| `rec`, `segment`, `segment_end`, `gap`, `bb`, `head`, `evict`, `backfill_done`, binary records | backfill on connect, then as the recording changes | the recording; see [protocol.md](protocol.md#streaming-the-recording-klein--dashboard) |

Every frame type except `notice` is cached for new clients (the layout by
being rebuilt from the kept `TreeLayout`, the blackboard as one snapshot of
the current values, the recording's frames from the recording as a
backfill). A notice is about
something that just happened, so a late client doesn't get it.

## Browser model

The browser **mirrors the recording**: it holds the same segments, chunks,
keyframes, seqs and blackboard history as the gateway's `Recording`, filled
from the frames the gateway streams. Everything that shows a past moment
(state, blackboard, log rows, timeline bars, stepping, playing) is computed
locally from that mirror; **scrubbing never asks the backend anything.** The
mirror holds everything the gateway keeps.

A WebSocket (re)connect drops the mirror (`Store.reset`): a gateway that
records rebuilds it from its backfill, and one that doesn't
(`--record-buffer 0`) leaves the latest frames as the source. Each `rec`
frame names the gateway's session (one per `Streamer`). The cursor belongs
to its session: a reconnect to the same one keeps the moment shown, while
another session (a restarted gateway, whose segment and seq numbers start
over) sends the cursor live, and an opened file opens at its start again.

The mirror is two ES modules with no DOM and no d3, the Timeline's window a
third and what a render shows a fourth, so the tests import them under
`gjs` and run them against vectors `tests/make_vectors.py` builds from the
Python model. That pins the two implementations together. Each is named
here as app.js imports it (`import * as KleinRecording from
"./recording.js"`).

- [`klein/static/recording.js`](../klein/static/recording.js) →
  `KleinRecording`. `createStore()` returns a store whose
  `ingest(message)` takes a parsed text frame or a binary `ArrayBuffer`;
  `store.recording` is the one recording klein streams. Its `tOrigin` is
  the `rec` frame's `t_origin`, or, in a backfill sent before anything was
  recorded, the first `segment`'s `t_begin`. The Python model's
  queries have mirrors here (`stateAtSeq`, `seqAtTime`, `stateAt`, `bbAt`,
  `decodeState`), next to what the cursor, the Log (`logRows`: the rows
  listed once, `{count, at(i), indexOf(segId, seq)}`), the Timeline
  (`intervalsAll`, `timelineMarks`, `timelineSections`) and the overview
  (`treeRuns`, `countIn`, `busiestColumn`) need.
- [`klein/static/cursor.js`](../klein/static/cursor.js) →
  `KleinCursor`. A clock is data: `live()`, `pause(segId, seq,
  t?)`, `play(fromSegId, fromSeq, nowMs, t?)` (1× only).
  `cursorPos(clock, nowMs, recording)` gives `{seg, seq, t, live, mode}`,
  `mode` being `"live"`, `"playing"` or `"paused"`: live is the last
  segment's head, and playing moves robot time with wall time until it
  reaches the head, where the mode is `"live"`. `shownTime(pos, recording)`
  is the time a position shows: its own, or live the head's or the newest
  blackboard sample's, whichever is newer. `headTime(recording)` is that time
  at the head; the Timeline's window and the overview strips all end
  there. `pauseAt(recording, t)` is a paused clock at robot time `t`, clamped
  to `[tMin, headTime]` and to its segment's `tStart`; the Timeline's axis,
  the overview and Home use it. `evicted` says whether eviction dropped the
  moment a clock shows.
- [`klein/static/window.js`](../klein/static/window.js) →
  `KleinWindow`: the Timeline's window (its rules: see
  [The Timeline view](#the-timeline-view)). `sync(rec, pos)` applies them once per
  render, and `get()` is `{t0, t1, span, follow}` (null without a
  recording). The reader's moves (`set`, `zoomBy`, `step`, `fit`, `reveal`)
  call the `onMove` listeners; `hold` keeps the window still while a scrub
  lasts. `create()` makes another.
- [`klein/static/view.js`](../klein/static/view.js) → `KleinView`: what
  one render shows (see [Rendering](#rendering)). `frame({rec, clock,
  nowMs, frames, support, online})` is the display at one render: the clock from
  then on and whether it was moved off an evicted moment (`evicted`) or
  plays on (`playing`), `pos`, `source` (`"recording"` or `"frames"`),
  `seg`, `tree`, `status`, the time and the cursor's mode (`clockMode`)
  the blackboard is shown at, the bar's `mode` (`"live"`, `"past"`,
  `"offline"` or `"file"`; see [The bar and strips](#the-bar-and-strips)), `viewingPast` and
  `noBoards`. `panel(view, frames, wasLive)` is the
  blackboard panel's input at it, `{boards, opts}` for `KleinBlackboard.render`
  (`opts.empty` the panel's words when it lists no board), or null to leave
  the panel as it is. `rowMarks({change, t, mode, primed, reducedMotion,
  shown, seen})` is one blackboard row's marks at a paint, `{streaming,
  marked, fade}`, `fade` being `"restart"`, `"clear"` or `"keep"`.
  `timelineWindow(rec, seg, t0, t1, maxRecords)` is what the Timeline's
  window shows for segment `seg`'s tree (see [The Timeline view](#the-timeline-view)):
  `{count, tooMany, per, runs, bands, edge}`, the transitions in it, whether
  that is more than `maxRecords` (then no bars), the marks per uid
  (`timelineMarks`), the root's bars among them with the segment each is
  in (`runs`), the bands of other trees and gaps with their labels
  and tooltips, and `rec.tMin` when the recording starts inside it (else
  null). `anchorAfter(rows, topRow)` is where the Log's top row `{seg,
  seq}` is once the rows are listed again: its index, or null when it is no
  longer listed.

`app.js` routes binary frames (handed over by `connection.js`) and the
recording's message types to the store.

### Rendering

There is one render path. A WebSocket message only stores what it carries
(into the store, or into `frames.js`: "the latest `layout`/`status` frame"
and the current blackboard, a snapshot with the changes since applied,
with its track) and asks for a frame; `render()` runs on the next `requestAnimationFrame`.
`KleinView.frame` decides what is displayed, by the rules below, and
`render()` applies it (the painters, the body classes, the banners); the
board panel's input is `KleinView.panel`'s:

- **The display source.** While the recording has a backfilled segment, the
  source is the **recording**: `pos = cursorPos(clock)`, live being the head
  of the last segment; the status is `decodeState(stateAtSeq(segment,
  pos.seq))` and the blackboard `bbAt(segment, t)` (live takes the newest
  sample). That includes an outage: the ended segment's head is the last
  state klein saw, which can be a tick newer than the last `status` frame, so
  the display doesn't step back when the robot goes away. A live, ended
  segment gives way to the `status` frames only when the `robot` frame says
  `recording: "unsupported"` (the robot came back unable to record).
  Otherwise the source is the **frames**: with `--record-buffer 0`, with a
  robot that can't record, and before the backfill is done. The clock is
  live unless the bar, the Log or the Timeline paused it (see
  [The Timeline view](#the-timeline-view)). While it plays, every render asks for the next
  frame, and once `cursorPos` says live the clock becomes live.
- **Layout.** The canvas shows the source's tree: the cursor's segment's
  layout, or the latest `layout` frame. It is redrawn only for another tree
  (`sameTree` in app.js). Node ids are generation-prefixed, so equal ids are
  the same tree: a swap's `segment` and `layout` frames draw it once, and a
  same-tree restart or re-arm (a new segment sharing the layout) doesn't
  redraw. A WebSocket reconnect re-sends everything, maybe from a restarted
  klein whose generations start at 1 again, so a tree object that isn't the
  drawn one is the same tree only with the same root id *and* the same JSON.
  A reconnect to klein running the same tree so keeps the reader's folds and
  camera; one to another tree redraws (`KleinTree.show` drops the old cards,
  whose ids may match) and resets them.
- **Painting.** The same `KleinTree.paintStatus` (tree.js: each card's
  `data-status` and `data-from`, skipping cards whose status is unchanged;
  then the fold toggles and the running path) and
  `KleinBlackboard.render` (blackboard.js) draw either source. A relayout
  (`updateTreeLayout`) repaints the displayed state too, so cards revealed by
  unfolding show it at once. `KleinBlackboard.render(boards, {track, t, mode})`
  marks changes from a segment's blackboard `track` at time `t` in mode
  `live`, `playing` or `paused`. `KleinRecording.bbChange(track, board, key,
  t)` gives a key's last change at or before `t` (`tChange`; a value at or
  before the blackboard's start is not a change) and the count of changes in
  `(t − KleinRecording.BB_RECENT, t]` (3 s). A key is *fresh* when it changed
  within 0.5 s (one sample) and *streaming* with 4+ changes in 3 s; streaming
  wins (`data-mark="streaming"`: a steady dim edge). A fresh key fades once
  (`data-fresh`, `--changed` over `--fade` in `styles.css`, 1.8 s) live or
  playing, and is marked statically (`data-mark="changed"`) when paused or
  with reduced motion.
  Switching mode only primes the rows, so a jump never animates; closed or
  hidden rows never start a fade. `KleinView.rowMarks` decides each row's
  marks from its `bbChange`, the paint's mode, whether the panel was last
  painted in that mode from the same source (`primed`), and the change the
  row was last painted for (`seen`); `KleinBlackboard.render` only
  reconciles the boards and rows with the DOM (`syncKeyed` in ui.js, which
  reorders rows only when the order is wrong, since re-appending one
  restarts its fade) and applies the marks. Without a recording, the same rule runs
  on a local track of the `blackboard` snapshots (`addBoards`) and
  `blackboard_changes` frames (`add`), at their newest `t`, kept to the
  last 3 s: timed by the gateway, so a busy browser doesn't change the
  answer. The board panel is re-rendered when a blackboard input changed
  (an empty `blackboard_changes` frame changes none) or the cursor moved,
  not on every `head`; besides, a render repaints it while its last paint
  left a mark that time ends (either `data-mark`) and the time shown
  has moved a sample (0.5 s) past that paint's (`KleinView.marksAgeOut`),
  so a mark clears once its key goes quiet, live with or without a
  recording (the `head` frames, or the empty `blackboard_changes` frames,
  move the time). Paused (the time still), or with no mark, an idle panel
  is never repainted.
- **Cards.** A card is 28 px high and as wide as its name
  (`KleinView.cardGeometry`, measured with a 2D canvas in the name's font;
  48 px before the name for the status cap and the category glyph, 10 after,
  at most 220, a longer name ending in "…"). Its state is the card's
  `data-status` and `data-from` ("was X"), which `styles.css` paints the
  outline and the cap by: the cap is filled only for a finished status
  (Success toned to `--cap-SUCCESS`), a ¾ arc for Running, a ring for Idle,
  a dashed ring in X's colour for "was X" (marks from `icons.js`); its
  `aria-label` says it in words ("Running", "was Success"). The arc spins
  only while telemetry arrives at the moment shown (not under
  `body.telemetry-stale` or `body.viewing-past`, nor with reduced motion);
  offline, the cards, edges and folds are desaturated
  (`body.telemetry-stale`, except on an opened file, `body.viewing-file`).
  A SubTree card wears a pink ring. Type, ports and uid are in the
  inspector (see [Selection](#selection)); a card's tooltip (`<title>`) is
  its name in full, and only when the card cuts it short. Vertically, d3's tree puts siblings their half
  widths plus 16 px apart (cousins 24) and a level every 56 px; horizontally,
  rows are 36 px apart and each depth is a column as wide as its widest
  card, 48 px from the next, or as far as a folded card's `+N` pill needs
  to stay 4 px clear of it (`KleinView.columnLefts`).
- **Folds.** A card's double-click folds it (moves `children` to
  `_children`) or unfolds it, keeping the selection (see
  [Selection](#selection)), and so does a click on its **fold toggle**, on
  its outgoing connector (14 px past the bottom centre vertical, the right
  middle horizontal): a "−" knob shown while the card is hovered or
  selected, and while folded a dashed stub
  to a `+N` pill (N: every node below it, nested folds included; `+12.3k`
  from 10 000, `KleinView.foldCount`), always
  shown, ringed in the most urgent status it hides (Failure, Running,
  Success, Skipped; otherwise like an idle card) and pulsing while a
  Running node hides in it, live. Its tooltip says `+N hidden` and names the
  running frontier and the failed nodes inside (ring, pulse and tooltip:
  the pure `KleinView.foldSummary`). A toggle click stops there,
  so it never reaches the card and never selects. A toggle is rewritten only when what it says changed
  (`_foldKey`). A new tree's first folds are `KleinView.defaultFolds`: none
  when the whole unfolded tree fits the visible canvas at a scale that keeps
  names readable (11 px of 14), otherwise every SubTree card, nested ones
  included, or in the horizontal layout only the innermost ones
  (`KleinTree.show`). Each keeps its own fold: unfolding one shows the ones
  inside it still folded. A redraw (a reconnect to another tree, a tree
  swap) decides again; a same-tree restart or reconnect doesn't redraw, so
  it keeps the reader's folds. **V** ("What ran") folds the tree down to
  what ran in the zoomed-in strip's window (live the last window, else the
  one round the cursor; offline shifted on to now as the strip is:
  `strips.zoomed.range()`). Ran is any status but IDLE at some point of
  the window: `KleinRecording.ranIn(rec, seg, t0, t1)` (the state at `t0`,
  or at the segment's kept start for an earlier `t0`, plus every record in
  `(t0, t1]` to a status other than IDLE), joined over the drawn tree's
  segments in the window (`KleinRecording.ranInTree(rec, treeId, t0, t1)`:
  those whose layout is the drawn tree and that had not ended before `t0`). `KleinView.foldsToRan(tree, ran)` gives
  the containers to fold: the nodes that ran and their ancestors are open,
  every other container is folded, nested ones too (the root too, when
  nothing ran). V sets the folds exactly and refits the camera once (as R
  does); a second press with the same window changes nothing, the camera
  included. Without a recording (`--record-buffer 0`) ran is every uid the
  cards have shown not idle since the tree was drawn (`paintStatus`).
- **The running path.** `KleinView.runningPath(tree, status, folded)` gives
  the cards shown whose edge in is lit (the node is Running; a "was
  Running" is not) and the folds shown whose stub is lit (a Running node
  hides inside). Those edges and stubs are drawn 2 px in `--color-RUNNING`,
  static; repainted only when the path changed or a relayout redrew the
  edges.
- **Relayout.** `updateTreeLayout` moves the links and cards to their new
  places over 250 ms (d3 transitions), or at once when more than
  `MANY_CARDS` (300) cards are shown: hundreds of moving cards cost more
  frames than the motion is worth. `KleinTree.unfoldAll()` opens every fold
  with one relayout (no key or button: the test harness's `unfold=True`).
- **Keys and nodes.** `KleinBlackboard.show` indexes a new tree's
  `bindings` once: `(board, key)` to its writers (`out`, `inout`) and readers (`in`), a node
  that does both counting as a writer. Hovering a key row, or else the
  selected key, outlines the writers' cards solid and the readers' dashed
  (`rect.node-link`, outside the card, so the status outline stays
  readable; on a SubTree card between its pink ring and the selection's,
  so no two rings overlap). A node hidden by a fold is outlined on its
  outermost folded ancestor's card, and a fold or unfold moves the outline
  there. Hovering a card rings its keys'
  rows (`.linked`; a folded card's include the nodes it hides, and folding
  the hovered card by its toggle re-rings them). The canvas knows nothing of
  the panel: the panel paints its outlines on `KleinTree.cards()`, and the
  canvas tells it of a relayout (`cardsMoved`) and of a card hovered
  (`cardHovered`) through the hooks app.js connects.
- **An opened file** is the same recording source, with
  three differences: it opens paused at its first moment, ▶ ready (once
  per session, after its first backfill: a reconnect keeps the moment shown);
  "live" is the file's end (Esc and End return to it), and the bar's mode is File wherever the cursor is, with no Go live and no
  accent edge; without a sidecar the board panel says **No blackboard in
  this file.** at every moment (`body.no-blackboard`); and the rail's
  recorder shows a file icon, the file's name in its tooltip (see
  [The recorder](#the-recorder)).
- **The past.** `body.viewing-past` (the cursor isn't live) stops the
  Running caps' spin, like `body.telemetry-stale`; the bar's past
  (`body[data-mode=past]`: not an opened file) draws a 2 px accent edge
  round the view shown (right of the side panel, above the bar:
  `#past-edge`). Which moment is shown is the cursor flag's, with the bar's
  **Go live** (see [The bar and strips](#the-bar-and-strips)).
- **The bar, the recorder and the Timeline view** (see
  [The bar and strips](#the-bar-and-strips)):
  `KleinRecorder.show(rec, support, online)`,
  `KleinBar.update(rec, pos, mode, {detail, offline, fails, at})` and
  `KleinLog.update(rec, pos, selectedUid)` run on
  every render (they read `pos.mode` and keep no clock of their own), then,
  once the cursor's tree is
  on the canvas, `KleinWindow.sync(rec, pos)` (the Timeline's window),
  `KleinTimeline.update(rec, pos, hierarchy, {status, statusKey, selection,
  links, query})` and
  each overview strip's `update(rec, pos, {offline, fails, at})`, which
  paint that window, and `KleinTreemap.update(hierarchy, {status, selected,
  links, query, orientation})` (`links`: a selected key's writers and
  readers, from `KleinBlackboard.keyInfo`; `query`: the search field's). `fails` and `at` are the frame's `fails` and `failAt`:
  `KleinRecording.failures(rec)` while the recording is the source (else
  none) and the one the cursor is on (`KleinView.failureAt`), worked out
  once per render for the failure buttons and both strips. `offline` is the time
  since the robot was last seen (`KleinConnection.offlineFor()`, µs) while
  the mode is Offline, else 0: the live box's tooltip counts it and both strips
  run on by it, so offline app.js renders once a second (one timer). They move
  the cursor through one `seek(clock)` (`KleinBar.connect`,
  `KleinTimeline.connect`, each strip's `connect`; the Log's row clicks go
  through the transport's, the Log's `pick` hook, `KleinBar.goTo`; the bar steps
  the Log's rows through its `stepRow` and `follow` hooks, `KleinLog.step`
  and `KleinLog.setFollow`, so it imports no other feature module),
  which sets the clock and asks for a render, and the window through
  `KleinWindow`'s moves, which repaint both at once (`onMove`). The rows,
  the tree map and the Log select and hover through app.js's one set of
  selection gestures (see [Selection](#selection); a Log row's node is
  selected in its segment's tree, deferred like a failure's until that
  tree is drawn); the rows and the map fold the canvas's folds, the one
  set (see [The Timeline view](#the-timeline-view), "Folds"). The
  Timeline, the tree map and the Log are painted only while the Timeline view is shown
  (`KleinRail.view()`), the Log and the map only while the top isn't folded, so a change of
  view renders at once (`KleinRail.onView`, views.js's, then app.js brings the
  selection into the view; the view is painted when the click returns)
  and a fold on the next frame. The zoomed-in strip is
  painted only in the Tree view.

`window.kleinDebug()` is read-only, for the test harness: the mirror's
`describe(rec)` facts (when there is a recording) plus `displaySource`
(`"recording"` or `"frames"`) and `displayed`, the `{uid: {status, from}}`
last painted. It is one of the page globals app.js sets for the tests, in
one block at its end; the modules themselves share nothing
through `window` (see [testing.md](testing.md), "Probes").

Because the mock answers `S` and then steps, the drain after a reply already
holds the next tick, so live cards can be one poll ahead of the latest
`status` frame (a real robot's head is ahead by whatever ran between `S` and
`t`).

A node card shows each piece of information in its own place:

| question | shown by | from |
| --- | --- | --- |
| what is it doing? | outline colour and status cap | the displayed state (recording or `status`) |
| is that still live? | a Running cap spins only while telemetry arrives; offline the canvas is desaturated | `robot` |
| which subtree is it in? | a pink ring on its SubTree card | `is_subtree_root` |
| what kind of node is it? | a category glyph before the name | `category` |
| what does it read and write? | hovering a key row outlines it (solid: writes, dashed: reads); its ports, with their values, in the inspector | `bindings` |

When the robot is unreachable, the spin stops but the colours stay, so you can
still read the last known state. Status is shown by the cap's shape as well
as colour, and type by glyph and name, so cards read fine with colour vision
deficiency. If a node's name is just its type (BT.CPP writes
`name="Inverter"` on an unnamed `<Inverter>`), the card shows it once.

### Selection

One selection for the whole page (`docs/ui-rules.md` §5): nothing, a node
(`{kind: "node", uid}`) or a key (`{kind: "key", board, key}`). The
store is [`klein/static/selection.js`](../klein/static/selection.js) (pure,
checked by gjs vectors); app.js holds the one instance and paints what it
holds on every render, as it does the clock (`paintSelection`): the
canvas's ring (`KleinTree.paintSelection`), the Blackboard panel's row
and the key's outlines (`KleinBlackboard.paintSelection`), the
inspector, and in the Timeline view the selected row and the outlined
ones, the tree map's ring and outlines, and the Log's filled rows (each
`update` is given it; see [The Timeline view](#the-timeline-view)).

- **Gestures** (rules §4). Every view that selects (the canvas, the tree
  map, the Timeline, the Log, the Blackboard panel, the inspector) is
  connected to one set from app.js (`gestures(from)`): `select(sel,
  {click})` (a node may carry `seg`, a node of that segment's tree),
  `restoreSelection()`, `clearSelection()`, and `hover(uid, segId)`,
  which outlines the node on the tree map and on its Timeline row, except
  in the view the pointer is in, and nothing for another tree's node.
  On the canvas (tree.js) a card's click selects its node
  (`selection.click`, which remembers what it replaced). A click on the
  background clears it. A double-click on a card with children folds or
  unfolds it (`toggleFold`) and puts back the selection its first click
  replaced (`selection.restore`), so it never changes the selection; it
  folds the card its first click hit, even if revealing that selection has
  moved the camera off it since. On a leaf it is just its click. The fold
  toggle's clicks stop there, so they never select. A press that moves
  more than 3 px is a drag (d3's `clickDistance`), which pans and makes no
  click. A key row's click selects its key (`selection.select`) and never
  expands the row: the row is `aria-current` (the `--selected` fill), its
  writers and readers stay outlined on the canvas, and the inspector shows
  it. A board's header folds the board.
- **Revealing, once.** Selecting a node reveals it in the view shown;
  in the Timeline view its row (`KleinTimeline.reveal`: the folds above it
  unfold, a key's board node too, through `KleinTree.unfold`, which leaves
  the camera be; the row scrolls into view if it is out of it), the
  canvas's camera left as it is until the Tree view is opened. In the Tree view, selecting a node (a card's click, a path
  button in the inspector, `selectNode` from the tests; not a double-click's
  restore) reveals it (`KleinTree.reveal`): its folded ancestors unfold,
  and stay unfolded, then the camera pans the least that puts its card
  (plus 12 px) wholly in `visibleViewport()`, at the same zoom, over
  `--t-camera` (`KleinCamera.bringIntoView`, by the pure
  `KleinView.shortfall` on each axis); a card already in view leaves the
  camera be. Selecting a key reveals nothing and leaves the camera be: its
  row is where it was clicked, its writers and readers are outlined where
  they are shown (a hidden one on its folded ancestor's card), and their
  buttons in the inspector select and reveal a node. The cards the opening
  inspector covers stay covered, as for a node; R fits the tree beside it.
- **The inspector** ([`klein/static/inspector.js`](../klein/static/inspector.js);
  rules §3) is open only while something is selected: `--inspector-width`
  (300 px) wide on the right, from 40 px below the top (`--insp-top`) down to
  the bar: a full-height column whatever it shows (so it never jumps in
  height between selections).
  The camera keeps it clear (`rightInset`, read from the same token, so
  `visibleViewport()` ends at its left edge: R, F and revealing all frame
  the space beside it). In the Timeline view it docks at the map pane's
  right edge, under the search field and down to the Timeline
  (`--split-top`), the map fitting into the width left of it; while the
  top is folded it hides, the selection kept. Its header is the
  node's status mark (its words in the tooltip, sentence case), its name
  and, faint after it, `#uid`; the other view's rail icon ("Open in
  Timeline 2" in the Tree view, "Open in Tree 1" in the Timeline view; see
  [Views](#views)) and ✕. Then the path, each ancestor a button that
  selects it, and the type, only when it differs from the name. Then, with
  a recording shown, the **activity strip**: 24 px over the shared window
  (`KleinWindow`), the node's Timeline row (`lanes.js` `nodeStrip`: the same
  bars, caps and marks as `nodeTrack`, from `KleinRecording.timelineMarks`
  over the window, every segment of the cursor's tree joined as its row
  joins them, `KleinFacts.nodeActivity`) with a red pin at each of its
  failures (the cursor's current) and the cursor line; a press on it pauses
  the cursor there (`KleinCursor.pauseAt`), or exactly on a failure when a
  pin is within 4 px. ‹ › at its two ends step the node's changes
  (`KleinRecording.nodeChanges(seg, uid, seq)`, both ways of the same
  `nodeChange` as `[` and `]`, kept per segment for the position it was
  asked at, since it is asked on every render), each disabled with none
  that way. Under it one line of facts (`KleinFacts.nodeActivity` →
  `nodeFacts`, from the node's last three changes up to the cursor):
  "Running 2.3 s", "Failure after 400 ms" (or the word alone without a run
  before it), idle "Last run 1.1 s · at 2:20.0" ("Last run at 2:20.0" with
  its length unknown, "Was Success" with no run kept, "Not run"), then the
  Successes and Failures it entered in the whole window (as its strip
  shows them, past the cursor too) as `4 ✓ 1 ✕` with the status marks. Past `MAX_WINDOW_RECORDS` records in the
  window the strip draws no marks and the counts go, as the Timeline's bars
  do. Last the ports, each as written and, for a `{key}` pointer (or
  `{=}`), the value its entry holds at the moment shown
  (`KleinView.portValues(node, KleinView.boardsAt(view, frames))`: the entry
  is the node's binding for that port, so a key remapped into a subtree
  reads the board it lives on; a literal or a script shows as written), so
  stepping to a failure shows what the node saw then. For a key its header
  is the key's name (mono, no mark) with its board faint in the uid's place
  as the Blackboard panel names it (the last path segment without
  `::uid`), the full path in the tooltip; then its value at the moment shown
  (`KleinView.boardsAt`) as `renderers.js` prints it, with the renderer's
  detail (the fields of a struct, or pretty JSON); its strip
  (`KleinFacts.keyActivity`, `lanes.js` `keyStrip` over its `keyLane`, kind
  `KleinFacts.keyKind`): a number a step sparkline, an enum or a string
  shaded segments labelled where the label fits, anything else a tick per
  change, with ‹ › (`KleinRecording.keyChange`, as `[` and `]`); the facts
  "Changed at 2:20.0 · 23 changes" (its last change at or before the
  cursor, its changes in the window; `keyFacts`); and its writers and
  readers (`KleinBlackboard.keyInfo`, from the bindings), each a button
  with the node's status mark at the moment shown, its glyph and name, that
  selects the node. The strip and facts are repainted apart from the rest,
  which is rewritten only when what it says changed, and follow a window
  the reader moves at once (`KleinWindow.onMove`), as the Log does, with no
  frame to wait for. Data hooks:
  `#inspector[data-kind]` (`node`, `key`), `#inspector[data-uid]` (a node),
  `#insp-open[data-view]`, `#insp-strip[data-kind]` (`node`, `number`,
  `enum`, `object`) with `data-t0` / `data-t1` (the window), each strip
  shape's `data-shape` (and `data-status`, `data-value`, a current pin's
  `data-current`), `#insp-counts[data-ok][data-bad]`, each path, writer
  and reader button's `data-uid`, each port's `data-port` and, with a
  value, `data-value`.
- **Esc** clears the selection before it goes live (the third step of its
  chain, see [Keys](#keys)); ✕ does the same.
- **`[` and `]`** step the cursor, paused, to the selection's previous
  or next change in the shown segment (`KleinCursor.changeSteps(rec, sel,
  pos)`, the paused clocks both ways, pure; the inspector's ‹ › ask it
  too). A node's: `KleinRecording.nodeChange(seg, uid,
  seq, dir)` is the cursor seq just past the record that changed its state
  (an IDLE on an idle node changes nothing), or null. A key's:
  `KleinRecording.keyChange(track, board, key, t, dir)` is the time of its
  last change before the time shown, or its first after it, in the
  segment's blackboard track (a value at or before the track's start is no
  change, as for `bbChange`), or null; the cursor pauses at that time
  (`KleinCursor.pauseAt`). They do nothing
  without a selection or a recording shown, or with no change that
  way, and stop at the segment's ends (a restart's segment boundary
  included). The inspector's ‹ › are the same.
- **Time and trees.** Scrubbing, playing and going live keep the
  selection. A new tree drops it (`showTree`); a same-tree restart or a
  reconnect to the same tree doesn't redraw, so it keeps it. A failure's
  node in another tree run than the one drawn (Shift+arrows, a pin) waits
  for its tree: `selection.defer(sel)` holds it, and the next render takes
  it (`takeDeferred`), selecting it once that render has drawn the new
  tree; a render that draws none drops it.

The page globals `selection` (read-only), `selectNode(uid)` and
`clearSelection()` are for the tests.

### Theming

Two themes, Dim (dark, the default) and Crisp (light), share one set of
CSS custom properties in `styles.css` (`docs/ui-rules.md` §2): the sizes,
type and motion tokens, then Dim's colours in `:root`, Crisp's in
`:root[data-theme=light]` and again for Auto as
`:root:not([data-theme=dark])` under `@media (prefers-color-scheme: light)`,
then the colours derived from them (`--hover`, `--selected`, `--changed`,
`--cap-SUCCESS`, …) with `color-mix`, which follow whichever theme is on.
Every other rule names a token, so a theme is just those blocks;
`scripts/check.py` fails on a colour literal anywhere else, and
`tests/unit/test_tokens.py` checks every text and mark pair's contrast in
both themes.

The choice is `localStorage["klein.theme"]` (`auto`, `light` or `dark`;
Auto when unset or unreadable). A small script in `index.html`'s `<head>`
writes it to `<html data-theme>` while the page parses, before the first
paint and before any module loads, so the other theme never flashes. It
leaves the attribute off for Auto, so the stylesheet alone follows the
system, also when it changes while the page is open. Reduced motion
zeroes the duration tokens (`--t-fast`, `--t-move`, `--t-camera`) and the
change fade.

## The rail

The rail ([`klein/static/rail.js`](../klein/static/rail.js); `docs/ui-rules.md`
§3, §6) runs down the window's left edge, `--rail` (40 px) wide: the two
views' icons at the top; at the bottom the recorder (`recorder.js`, see
[The recorder](#the-recorder)), the key sheet (`?`, `keysheet.js`) and the
settings (`settings.js`). Choices kept in `localStorage` (the view, the
settings, the panels' sizes) go through `ui.js`'s `stored` and `store`,
which fall back to the default when storage is missing or throws.

### Views

Two views share the window right of the rail and above the bar: the
**Tree view** (the Blackboard panel and the canvas) and the **Timeline
view** (the Timeline over the Log, the tree map beside them). Which is
shown is [`views.js`](../klein/static/views.js)'s (`view()`, also
`KleinRail.view()`, which passes it on): `setView` changes it, writes
`localStorage["klein.view"]` (the Tree view without storage) and tells
the listeners (`onView`, in the order they asked: the Log forgets what it
last painted; the rail writes `body[data-view]`, so the stylesheet shows
one view and hides the other, and its icons; the search field closes its
list; then app.js renders at once and brings the selection into the new
view). The modules that paint in one view only read `views.js`, not the
rail. The view hidden is laid out
but `visibility: hidden`: the canvas keeps measuring a tree drawn
meanwhile, and the Timeline and the Log keep their scroll positions.

A rail icon, the inspector's other-view button and the keys `1` / `2` all go
through `KleinRail.setView(v)`: the selection and the cursor stay, and
app.js's `onView` listener brings the selection into the new view
(rules §5.8, `revealSelection`), its row in the
Timeline (`KleinTimeline.reveal`: a node's or a key's, the folds above
it opened, as it paints) or a node's card on the canvas
(`KleinTree.reveal`, once painted), each moved only if it is out of view. The shown
view's key does nothing. Clicking the shown view's icon toggles that view's
side panel (rules §6.5): the Tree view's is the Blackboard panel (its
tooltip and aria-label then read "Blackboard"; see
[The sidebar](#the-sidebar)); the Timeline view has none. The icons
are `aria-pressed` for the view shown.

**The Timeline view** (`#timeline-view`) covers the canvas right of the
rail and above the bar: on top (`#tl-top`) the Log (`#log-panel`,
log.js) on the left and the tree map's pane (`#tl-map-pane`) on the
right, the search field over its top right corner and the inspector,
when open, docked at its right edge under the search; under them the
Timeline (`#tl-panel`, see [The Timeline view](#the-timeline-view)) across
the whole width. Each scrolls on its own. Only the Log has a header (`Log`
and the count of the rows in the window); the corner left of the ruler
stays empty, and the view has no Blackboard panel (its keys are Timeline
rows). Two splitters (splits.js, each through the same `pane(...)` as the
sidebar): the Log's right edge (`#split-side`, `--split-side`: at least
320 px, leaving the map pane 460, the inspector's 300 and 160 of map;
half the view at first; a double-click splits the top in half) and the
top's bottom edge (`#split-top`, `--split-top`: at least 120 px, leaving
the Timeline 160; 40 % of the view at first; a double-click folds the top
to its 32 px strip, the Log's header, which hides the map and the
inspector and keeps the selection, and back). The limits are the pure
`KleinView.splitSize` (`SPLITS`), applied again when the window resizes.
The sizes and the fold are kept per browser in `localStorage`
(`klein.split.side` `{width}`, `klein.split.top` `{height, collapsed}`;
the defaults without storage). The Log and the map repaint when their
boxes resize (a `ResizeObserver` each). Folded, neither is painted.

### The key sheet and the settings

Both are click popovers (rules §3, row 15): one at a time, beside its rail
button with its bottom level with the button's (placed again when the
window resizes), fading in over `--t-move` (rules §8.5), until Esc (the
first step of Esc's chain), a press outside it, or its button again
(`togglePopover`, `closePopover`); `?` toggles the key sheet too. rail.js
opens them; their content is `keysheet.js`'s and `settings.js`'s `build()`. Data hooks:
`#popover[data-popover]` (`keys` or `settings`), each trigger's
`aria-expanded`.

- **The key sheet** is the only place that lists the keys (rules §6.1). It
  is built from `keys.js`'s table (`KleinKeys.sheet()`): per group (Time,
  Tree), a row per label with a key chip for every press that shares it
  (`keyName`: `←`, `Space`, `Esc`, `F`), then a row of the status marks and
  one of the category marks, each named. It cannot drift from the keys.
- **The settings** are Theme (`Auto | Light | Dark`, see
  [Theming](#theming)) and Layout (`Vertical | Horizontal`, the tree's
  orientation, `KleinTree.setOrientation`), each a segmented control (rules
  §3, row 5: only here): an ARIA radio group whose arrows move the choice
  (a focused segment keeps its arrows and Space, so no key is trapped
  elsewhere). Each is kept in `localStorage` (`klein.theme`, `klein.layout`;
  Auto and Vertical without storage) and applied at once (app.js reads the
  layout, `KleinSettings.treeLayout()`, and hears of a change through its
  `layout` hook); the theme also
  before the first paint, by `index.html`'s head script. Data hooks:
  `[data-setting]` on each group, `[data-value]` and `aria-checked` on each
  segment.

### The recorder

The recorder ([`klein/static/recorder.js`](../klein/static/recorder.js);
rules §7.9) is a stack above `?` and the settings, 40 px high in every mode:
a mark (16 px) and Save (24 px). Its tooltip (on the mark) is the whole summary
(`KleinRecorder.summary(rec, support, online)`), from the browser's mirror,
the `robot` frame's `recording` and whether the robot is reachable:

| State | Mark | Tooltip |
|---|---|---|
| `on`: klein records | a steady muted-red dot (`--rec`, the one red that isn't Failure) | `Recording · 2:27 · 4800 transitions · 60 kB` |
| `offline`: the robot or klein is gone, what was kept stays | a slashed ring | `Not recording · 2:27` |
| `off`: `--record-buffer 0`, or a robot that can't record | a slashed ring | `Recording off (--record-buffer 0)`, `Recording needs BehaviorTree.CPP ≥ 4.3.3` |
| `file`: an opened file | a file icon | `t11.btlog · 0:09 · 90 transitions` |

The length is the span actually kept, head back to the oldest retained
record (a slow tree keeps up to a chunk more than `--record-buffer`, a size
cap less), in full (`hms`); before the robot's first records the tooltip
reads `Recording · waiting for the robot`. Counts
follow rules §9.5 (`4800`, then `12.3k`, `3.5M`); under 500 bytes the size
reads `<1 kB`. The size is the `head` frame's `bytes`, and its `capped`
adds the size-limit notes on a second line of the tooltip:
`transitions: last 3 min (size limit) · blackboard history: last 1 min
(size limit)`. Data hooks: `#recorder[data-state]`, the mark's
`[data-mark]`, `#rec-info[title]`.

**Save** is one download of everything kept: it fetches `/log.zip` as a
blob and saves it through an `<a download>` under the name in the
gateway's `Content-Disposition`, which is how the banner afterwards
("Saved klein_2026-10-02_12-36-26.zip", fading after 4 s) knows the name (rules
§8.10: it writes at once, no dialog). One download means no "download
multiple files" prompt. Its tooltip counts the tree runs in the mirror
(segments split where the layout changes, as `Recording.runs()`) and the
size, after the length kept: "Save recording · 2:27 · 3 tree runs · 60 kB". It is disabled until the
mirror has a head ("Nothing recorded yet") and while klein doesn't record
(the tooltip then says why); offline, what was kept can still be saved. An
opened file has none: its row stays blank (the gateway still serves
`/log.zip`). If the fetch fails, a banner reads "Save failed" and stays
until dismissed or replaced. What is kept in words (`keptSpan`, and the
dropped-history line the Log and the Timeline show, `droppedNote`) is
`words.js`'s, which the recorder's summary uses too.

## The sidebar

The sidebar is the Tree view's side panel, the Blackboard panel: a pane
right of the rail over the canvas's left edge, from the top down to the bar
(its pane `splits.js`'s, its panel `blackboard.js`'s). Its one header (rules §3, row 13) says "Blackboard",
counts the keys shown and holds the collapse button; under it a group per
board, in tree order, its header a list row that folds it (chevron, the
SubTree glyph, the board's name, its key count), then a 22 px list row per
key (key and value, mono; rules §3, row 11). One Tab stop for the list: the
first board header that opens (the arrows are the dashboard's keys, so the
list has no focus to move within). With no board it says **No values**
until the first sample (or why there is none).

- **Width.** Drag the right edge; the width is clamped between 200 px and
  half the window, and re-clamped when the window resizes. The Tree icon in
  the rail, clicked while the Tree view is shown, the header's collapse
  button or a double-click on the edge folds it to nothing (0 px, no
  strip: rules §6.5); folded, only the rail's icon brings it back to the
  chosen width. Width and
  folded state are kept in `localStorage` (`klein.sidebar`); without storage
  it starts at 320 px every time. In the Timeline view it is hidden.
- **Who follows.** The shown width (0 folded) is the `--sidebar-width`
  custom property on `<html>`; `--side` on `<body>` adds the rail's
  (`--rail` alone in the Timeline view), and the banner stack's centre and
  the past's edge follow `--side` in CSS alone, live while dragging.
  `sidebarWidth()` (splits.js) returns the rail's and the panel's width,
  which app.js hands the camera (`KleinCamera.connect`) for `visibleViewport()`, so R and
  F frame the space right of it. Folding nudges the camera by half the
  change (`KleinCamera.nudge`, with a tree shown) so the tree stays centred;
  dragging leaves it be. A change of width also asks for a render.
- **Shared with the Timeline view's splitters:** `pane(...)` in `ui.js`
  (the dashboard's toolkit), the dragged-edge, foldable, remembered panel
  each is, made in `splits.js`, and the grip's CSS. Each keeps its own
  state and storage.

## The bar and strips

The bar ([`klein/static/bar.js`](../klein/static/bar.js);
`docs/ui-rules.md` §7.8) is one row of 24 px controls along the bottom,
right of the rail, in both views, with the long strip's 8 px scrollbar
under them (`--bar-row`, 40 px, and its top border: `--bar-edge`, 41 px);
in the Tree view the zoomed-in overview strip spans the width above it
(`--zoom-strip`, 49 px: 8 px, its 24 px band, its 16 px tick row), carries
the top border, and the bar's row starts 4 px under it (`--bar-edge`,
36 px). The Timeline view ends above the bar; the Blackboard panel, the
inspector and the past's edge end above whatever covers the bottom of the
view shown (`--bottom`: the bar and, in the Tree view, the zoomed-in
strip), and the camera's viewport ends at the zoomed-in strip's top. Left to right, at fixed widths, so
nothing moves between modes. There is no clock: the cursor flag says the
time shown (below).

Every part sits 4 px from the next (rules §7.8); the transport and
`− 30 s +` are boxed groups (rules §3, row 4).

- **The transport**, a boxed group of icon buttons, `|◁ ‹✕ ‹ ▷ › ✕›`:
  oldest (Home; an opened file's start), previous failure (Shift+←),
  previous transition (←), play or pause (Space), next transition (→) and
  next failure (Shift+→), each tooltip its name and key ("Previous
  transition ←"). The steps go to the previous/next row of the Log as
  filtered, in either view (the same rule as ↑/↓, see
  [The Timeline view](#the-timeline-view)): with no filter that is
  consecutive seqs, across segment boundaries. From live, previous takes
  the newest row and next is off. Play plays at 1× from the cursor and
  pause pauses, in either view; playing that reaches the head goes live.
  Live, pause pauses at the moment shown, so the cards, blackboard and
  time stay put: `pause(seg, headSeq, t)` with `t =
  KleinCursor.shownTime(pos, rec)` as last painted (live shows the newest
  blackboard sample, so `bbAt(seg, t)` keeps it). Play plays on from there.
  At an opened file's end play is off. Without a recording all six are
  off.
- **The failure buttons**, in the transport: pin-shaped previous and
  next icons, failure-red while they have a failure to go to. They are
  always there, off with no failure that way (none at all, the first or
  the last, live for next), so nothing reserves room and nothing shifts;
  the freed width is the long strip's. There is no count in the bar: each
  button's tooltip counts the failure it goes to ("Previous failure, 2 of
  3 Shift+←"; off, its name and key only). A step (`KleinView.failureStep`,
  in (segment, seq) order; live, every failure lies before the cursor)
  pauses just after the root's failing record and selects the failure's
  node (`KleinBar.goToFailure`); if that failure is in another tree run,
  the node is selected once the next render has drawn its tree (a
  deferred selection, see [Selection](#selection)). An opened file counts
  only its own failures, from 1. Failures are defined under
  [Failures](#failures).
- **The live box**, 94 px wide (rules §7.10): one control in one place, the
  mode and the way out of it. `KleinView.frame`'s `mode` picks it:

  | Mode | When | The live box (`data-state`) | Cursor flag |
  |---|---|---|---|
  | `live` | the cursor is live and klein and the robot are reachable | `● Live`, success-tinted, inert (`live`) | none |
  | `past` | the cursor isn't live (paused or playing), even with the robot gone | **Go live**, the primary button (`go-live`; tooltip "Paused · End" or "Playing · End") | `2:21.5` |
  | `offline` | the cursor is live and klein or the robot is unreachable | a muted slashed ring and `Offline`, inert (`offline`; tooltip "Last seen 12 s ago", then the connection, counted on by app.js's one render a second while offline) | none |
  | `file` | an opened file, wherever its cursor is | at its end `● End`, tinted and inert (`end`); elsewhere **Go to end** (`go-end`), which goes there as End does, paused at the end | `0:12.4` |

  Otherwise its tooltip is the connection in words: the `robot` frame's
  `detail`, or "klein gateway offline — reconnecting…"
  (`KleinConnection.detail()`). Go live and Go to end are `goLive`, End's
  action. Offline at the head the play button stays pause: the cursor still
  follows the head, and pausing there works. Data hooks:
  `#tr-live[data-mode]` (the mode), `#tr-live[data-state]`,
  and `body[data-mode]`.
- **The cursor flag** (rules §7.3), in the past and a file: the moment
  shown as the time elapsed since the session's start (`rec.tOrigin`, see
  [Recording model](#recording-model); `format.js`'s `elapsed`: one
  decimal, from an hour `1:02:21`; a file's from its start), an accent
  flag hung from the cursor among the tick labels: in the Tree view the
  zoomed-in strip's tick row (`overview.js`), in the Timeline view the
  ruler over the playhead's grip (`timeline.js`), so it never covers a
  pin. `KleinView.flagPlace` (pure, gjs vectors) puts it right of the
  cursor, flipped to end on it where it would pass the row's right end,
  never past either end; `flag.js`'s `paintFlag` draws it and covers the tick
  labels under it (`data-covered`). It shows only while the cursor is on
  the strip or the ruler; live and offline there is none. Its tooltip is
  the absolute wall time (`abs`, `10:28:06.7 · 2026-11-28`). Data hooks:
  `[data-time]` (each view's flag; the tests read the shown view's),
  `data-side` (`right`, or `left` flipped).
- **`− 30 s +`**, a boxed group: the window's length (`KleinWindow`,
  `format.js`'s `formatWindow`) between − and +, which step its ladder
  (`KleinWindow.step`). The length is a text field: a click selects it,
  Enter applies what `KleinWindow.parseSpan` reads (`45`, `45s`, `500ms`,
  `2m`, `1h`, `1:30`; held to 200 µs … 1 h; `KleinWindow.setSpan`, anchored
  as the steps are), text it can't read puts the old length back, and Esc
  cancels, stopped in the field so the Esc chain never sees it; either
  leaves the field. app.js syncs the window before the bar paints, so the
  length shown is this render's. Without a window it is hidden, its slot
  kept. Data hooks: `#tr-span[data-empty]`, `#tr-span-value`.
- **The overview strips** ([`klein/static/overview.js`](../klein/static/overview.js);
  rules §7.8): `create(el, {zoomed})` makes one; app.js makes two
  (`strips.bar`, `strips.zoomed`), both a 24 px band on one solid
  background. The bar's, the **long strip**, takes the rest of the bar,
  after `− 30 s +`, to its right edge. `KleinWindow.longStrip` (pure, gjs
  vectors against `long_strip` in `tests/harness/model.py`) places it:
  while the recording, `rec.tMin` (the oldest kept moment, which eviction
  moves) to now (`KleinCursor.headTime`; an opened file: its first
  timestamp to its end), is at most 8 windows long, and always
  for an opened file, it shows all of it (`fits`); longer, it shows 8
  windows (main's overview), the window's place on the strip being its
  place in the recording, so the box sweeps it from end to end as a
  minimap's does. A scrub holds it still. Its **box** is the Timeline's
  window (`KleinWindow`), cut to the strip, which is the zoomed-in strip's
  whole range: in the Timeline view the same box is the brush. Under it,
  shown while the pointer is over the strip, a thin **scrollbar** for the
  whole recording (main's): its thumb the long strip's stretch (hidden
  while it fits), its tick the cursor; a drag of the thumb moves the
  strip with the pointer, and a press beside it brings the strip there,
  centred, then drags on, the window following
  (`KleinWindow.stripWindow`, `longStrip` read backwards). The **zoomed-in
  strip** spans the Tree view's width above the bar and shows that window,
  with ticks under it counted from the session's start (`format.js`'s
  `elapsedTick`: `0:05`, `2:00`, `0:12.5`, none before the start, a 1-2-5
  step at least 120 px apart) and the cursor flag among them. Where the
  recording starts inside a strip, a dashed start mark; the waveform
  starts there. **Offline** both run on to now: the window is
  shifted by the time since the robot was last seen and that time is
  hatched after the head (app.js repaints them once a second).
  - **On each strip** (red pins are their only colour, rules §2): the
    density, kept transitions per column (`KleinRecording.countIn`, columns
    on a grid of whole µs, a 1-2-5 width about 8 px wide, so a column keeps
    its count as the strip scrolls) as a grey line over a quiet fill,
    log-scaled: the zoomed-in strip against the busiest column of
    everything kept at its column width (`busiestColumn`, counted once per
    width, then only over new records, so heights hold still as it
    scrolls), the bar's against its own busiest column (it shows it all);
    each gap hatched like the Timeline's bands; a neutral tab numbered 2,
    3, … (no `#`) where each tree run after the first starts
    (`KleinRecording.treeRuns`, as Save counts them); a red pin per failure
    (`KleinRecording.failures`; at most one per pixel, so a tree that fails
    every tick stays cheap), the one the cursor is on heavier and ringed;
    and the cursor's line in the accent.
  - **The tooltip**, 500 ms after the pointer comes over a strip, states
    the stretch under it (a 50th of the bar's strip, a 25th of the
    zoomed-in one), elapsed time first, then the wall-clock range, then
    its facts: `2:20.0 – 2:21.2 · 10:28:06.7 – 10:28:07.9 · 49 transitions
    · 4 failures: navigate, fetchSteps` (the failures' pin nodes, three
    names at most), or `· Not recorded`, `· Offline`; over a run tab,
    `Tree reloaded · PatrolTree · 2:20.0 · 10:28:06.7`. The long strip's
    adds the recording's length, from the session's start to the head:
    `· 4:32.0 recorded`. No instruction.
    The words are
    `KleinWords.stripTip` (pure, checked by gjs vectors against the harness
    Model).
  - **A press** puts the cursor there (`KleinCursor.pauseAt`) and a drag
    scrubs, with the window held still (`KleinWindow.hold`); after a scrub
    on the bar's strip the cursor counts as moved (`KleinWindow.reveal`),
    so one outside the window brings it along. A press on a pin (within
    4 px) waits: released there, it goes to that failure as Shift+arrows
    do. A drag of the bar's box pans the window with the box under the
    pointer (at the strip's scale while it fits, the minimap's once it
    scrolls); a click on it (under 3 px) is a press there.
  - **The wheel** over either strip pans the window as the Timeline's
    sideways wheel does; Ctrl+wheel zooms it around the time under the
    pointer.

  A mouse press doesn't focus a strip, so R and F keep working; they have
  no keys of their own. Without a recording (`--record-buffer 0`, or a
  robot that can't record) both are bare strips that ignore presses. Data
  hooks: `[data-part]` (`strip`, `box`, `cursor`, `tip`, `tick`, `flag`,
  `scrollbar`, `thumb`, `sb-tick`) and the marks' `[data-mark]` (`gap`,
  `offline`, `run` with `data-run`, `pin` with `data-current` on the one
  the cursor is on, `start`); `[data-empty]` on a strip with nothing to
  show.
A mouse click on any of the bar's buttons lets go of the focus, so the
keys work at once.

### Failures

A failure is one failed run of a segment's root: a kept record of the
root node (the layout tree's top) going to FAILURE.
`KleinRecording.failures(rec)` lists them oldest first as `{t, segId,
seq, uid}`: `t` the record's time, `seq` the cursor just past it (where a
step pauses), and `uid` the node its pin stands for:

- its **cause**: walk down from the root, each time to the child whose
  FAILURE came last in its parent's run (a node's run: the records after
  its previous record, up to its FAILURE), and stop at the first node none
  of whose children failed in its run. Under a Sequence that is the child
  that failed; under a Fallback every child failed, so the last one; under
  a Parallel the last child to fail, the one that tipped it over; under a
  Retry its last try. A decorator or control node that failed over no
  child's failure (an Inverter over a success, a ForceFailure) is the
  cause itself, even when a leaf below it failed in an earlier round (an
  Inverter succeeding over it while a Repeat went round again); a leaf
  ends the walk, and a root without children pins itself;
- only what is kept counts: once eviction takes the start of a run, it is
  read from the segment's kept start, so the answer is the same as for a
  recording that never held those records: the walk stops at the deepest
  node none of whose kept children failed.

It reads the records as they arrive (per segment, noting each root
FAILURE), so each render reads only what came since; a failure's cause is
read back from its root's record once, and again only when eviction takes
a record that reading went through. A leaf failing while the root carries
on (a Fallback trying its next child) is no failure.

## The Timeline view

The Timeline view (see [Views](#views)) is the Log (top left) and the tree
map (top right, the inspector docked at its right edge when something is
selected) over the Timeline, full width, split by two splitters; the
search field sits top right (see [Search](#search); it filters the rows
and the Log). The window's zoom is the bar's `− 30 s +` (see
[The bar and strips](#the-bar-and-strips)). In the past one accent frame
goes round all the panes, the docked inspector's too.

- **The Log** (top left) lists one table row per retained transition in
  the Timeline's window (`KleinView.windowRows`: the filtered list's rows
  whose time lies in it), oldest first; its header counts them
  (docs/ui-rules.md §3 row 12): Time, the
  new status's mark, node, change. Time is elapsed since the session's
  start to the ms (`2:20.603`, `KleinFormat.logElapsed`), so a row's time
  never changes; the absolute time is its tooltip. The change reads `Idle → Running`
  (`KleinWords.changeWords`): `from` is the node's state just before the
  record, so an "IDLE after X" reads `Idle`. The first row of a segment
  after another has a dashed top edge and a note after its change, `new
  tree` (another layout) or `resumed` (the same tree after an outage or an
  overflow). The node's subtree and `#uid` are its tooltip. The cursor's
  row has a 2 px accent bar (`data-cursor`), the selected node's rows the
  selected fill (`data-selected`); they can differ. The head row (`s`,
  `Node`, `Change`) sticks. Rows are 22 px; `#log-rows` is as tall as all of
  them and only those in view plus 4 either side exist, a small pool placed
  by index. Browsers cap an element's height (Chrome near 33.5M px, about
  1.5M rows), so past 10M px the spacer stops growing and the scroll range
  maps linearly onto the rows (`virtualTop()`); `#log-rows` clips the rows
  (`overflow: clip`), so overscan rows can't lengthen the scroll range.
  Below that the mapping is exact. The rows are listed again from the mirror
  (`KleinRecording.logRows`) whenever records arrive, eviction drops some,
  or the filter changes, so an evicted row is never shown. While live and
  scrolled to the newest row, the log follows it, its newest row marked
  as the cursor's; scrolling up stops that
  until you scroll back down or go back to live. Scrolled up, the row at the
  top stays at the top when rows are listed again; if eviction dropped that
  row, or the window moved past it, the list shows its top
  (`KleinView.anchorAfter`). With no row: `No matches` (filtered) or
  `Nothing recorded`.
- **Dropped history.** Once eviction has dropped transitions
  (`historyDropped`), the Log's first line, hatched like the Timeline's
  not-recorded bands, reads "Transitions older than the kept 10 min were
  dropped", with the span actually kept (as the recorder's size-limit notes word it), and the
  rows sit one line lower, while the window reaches back to the oldest
  kept row. While nothing was dropped the Log has no such
  line. The Timeline marks where the recording starts whenever that is in
  its window (panned back to the oldest record, or a window longer than the
  recording): a dashed edge over the rows at `rec.tMin`, nothing drawn
  left of it, and its mark on the ruler (`data-part="edge"`), each with
  the tooltip `Recording starts` (an opened file too), or once eviction
  dropped some, the Log's note.
- **The filter** (the search field, placeholder `Filter` in this view,
  shared by the Log and the Timeline) keeps the rows whose node name or
  subtree name matches the query by the search's own fuzzy matcher
  (`KleinSearch.nameFilter`, see [Search](#search)): `door` matches the
  `DoorClosed` subtree's rows and `IsDoorClosed`, `dc` both too, `Door`
  only names with that capital. The Timeline keeps a key's row when the
  key's name matches; the tree map dims the nodes it doesn't keep. There
  is no click-a-subtree-name filter in the Log: the field is the one
  filter.
- **The shared cursor.** Clicking a Log row selects its node and pauses the
  cursor just after that transition, at `(seg, seq + 1)`: the tree shows
  `stateAtSeq`, and the
  blackboard `bbAt` at the row's time, nothing fading but the keys fresh at
  that time marked statically (see Painting above). A moment before its segment's first sample
  shows no boards, only "No blackboard sample yet"; a moment
  whose blackboard history eviction dropped (it is cut at the exact cutoff,
  transitions only by whole chunks, so the oldest kept rows can be older)
  says "Blackboard history dropped" instead
  (`Segment.bbDropped` in the mirror). Live keeps what it shows. The row is
  the cursor's, the cursor flag says the row's moment (`2:20.6`) and
  **Go live** takes the mode's place, and the view gets its accent edge. Recording goes on
  underneath. When eviction drops the moment shown (`KleinCursor.evicted`),
  the cursor pauses just after the oldest kept record, its Log row the
  cursor's, and a banner says so for 6 s: "Older than the kept 10 min: moved to the oldest
  kept transition". **↑/↓** (as ←/→ and the bar's step buttons) step to the
  previous/next row as listed: with no filter that is consecutive seqs, across
  segment boundaries; with one, the previous/next matching transition. They
  walk the whole filtered list, not only the window's rows: a step past
  the window's edge brings the window along, the cursor two thirds in
  (`KleinWindow`'s rule), and the Log lists and marks its row. From
  live, ↑ takes the newest row; at either end the cursor stays (and the key
  is still taken, so holding it doesn't scroll the page: docs/ui-rules.md
  §6). **Esc** (once nothing is selected), **End** or **Go live** goes back
  to live and scrolls to the newest row.
  When the cursor moves elsewhere (the Timeline's playhead, stepping,
  playing), the Log scrolls its row into view (the next listed row when the
  filter hides it), at once or when the Log is shown again; going live by any
  route follows the newest row again.
- **The tree map** (`klein/static/treemap.js`, the top right pane) is the
  drawn tree with the one fold set (see Folds), as a dot and a name per
  node, in the Layout setting's orientation: leaves spread across the pane
  (vertical) or down it (horizontal), a parent centred over its children,
  fitted to the pane left of the docked inspector and below the search
  field's band. A folded node's dot carries its `+N` pill (beyond the dot
  along the depth axis), ringed in the most urgent status it hides
  (`KleinView.foldSummary`); the pill's click unfolds it, and a hidden
  node's hover or selection shows on that dot. Each dot is the node's
  status mark at the cursor. Names are placed once per tree, fold and
  size, beside, above or below their dot (shifted along to stay inside
  the pane when the dot is near its side), clear of every dot, pill, edge and
  name placed before (the root's and the SubTree nodes' first, then the
  leaves'; a tree over 400 nodes names only the first two kinds), so
  nothing moves as the robot runs. The edges into
  Running nodes are lit (`KleinView.runningPath`, as on the canvas). The
  selected node is ringed and its name bold; a name with no clear place
  is shown while selected, over the names it would cover. A selected key's
  writers and readers are outlined (solid, dashed). A dot's click selects
  its node; a row hovered, in the Timeline or the Log, outlines its dot
  (and a Log row's, its Timeline row too: the gestures' `hover`, nothing
  for a row of another tree's segment), and a dot hovered outlines its
  Timeline row.
- **The Timeline** (`klein/static/timeline.js`, the bottom, full width;
  its rows are `rows.js`'s, what is drawn along the axis `tracks.js`'s,
  in markup from the pure `lanes.js`)
  has a row per node of the tree on the canvas (the cursor's segment's
  tree), in tree order, under a time axis that stays at the top (the
  corner beside it is empty; its zoom, stepping and playing are in the
  bar). A
  240 px label column (indent, chevron, the card's glyph, name; a folded row
  the ringed `+N` after it) is followed by the lanes.
  - **Sections.** One per subtree: the root opens the main tree's (its header
    reads the root node's name, as on the canvas, not the tree's ID) and
    every SubTree node its own, nested where it occurs. A section's rows
    are tinted in its nesting depth's region fill (`--subtree-fill-N`); the
    header of the section you are scrolled into sticks under the axis (a
    nested one covers its parent's). The rows scroll a whole row at a time
    (snapped) and end on a whole row at the panel's bottom (rows.js pads
    them), so no part of a row shows under the stuck header. Besides the
    node's own bar, a header carries small red marks for every FAILURE
    inside its section.
  - **Keys.** Each blackboard key the shown segment has recorded is a row
    of its own, first under the node that opens its board (the root, a
    SubTree; `timelineSections`' `keys`), one level deeper: the key's name
    and its value at the cursor (as the Blackboard panel words it). Its lane
    is a step line (`KleinRecording.keyLane`: the value at the window's
    start, or from the blackboard's first sample when the window opens
    before it, which is drawn but not counted as a change, and each change
    inside it): numbers at their level between the
    window's least and most (`KleinView.keyLevels`), anything else flat,
    with a short value beside each change's dot where there is room; unset
    stretches are blank, a removal a hollow dot; more than one change per
    4 px draws the line alone.
  - **Folds.** One fold set for the canvas, the rows and the tree map:
    the canvas's hierarchy (a folded node keeps its children in
    `_children`), so folding a node anywhere folds it everywhere, in both
    layouts, and a reconnect to the same tree keeps it (`sameTree` keeps
    the hierarchy). A row folds by its chevron or its `+N` (ringed in the
    most urgent status it hides, `KleinView.foldWorst`; counted as the
    canvas counts, `KleinView.foldCount`), or a double-click on a
    container's row, its label or a bar (which puts back the selection
    its first click replaced; a bar keeps the first click's seek); the
    map by its pill; each through app.js to `KleinTree.toggleFold`. The
    first folds are the canvas's (`defaultFolds`), and **V** folds the one
    set down to what ran in the zoomed-in strip's window in either view
    (`foldsToRan`), refitting the canvas's camera. A folded row carries
    small grey marks where a hidden node changed, and hides its keys too.
    Selecting a node or a key in this view, or opening it on a selection,
    unfolds the folds above it (a key: its board's node too), once
    (`KleinTree.unfold`, the camera left be), and scrolls its row into view
    only if it is out of view.
  - **Selection.** A label's click selects its node or key; a click on a
    bar (3 px either side) or on a key's lane selects it and moves the
    cursor there; a click on an empty lane only moves the cursor. Either
    selecting click is one its double-click undoes (`selection.click`,
    then `restore`). The lanes hold the pointer while it is down, so the
    row a lane click selects is the one pressed. The
    selected row is filled; a selected key's writers' and readers' labels
    are outlined (solid, dashed).
  - **Filter.** The search field's filter keeps the rows the Log keeps (node or
    subtree name), and keys by name, folded away or not; sections around
    them stay as dimmed context headers. The folds are still there, and
    apply again when the filter is cleared.
  - **Bars.** From `KleinView.timelineWindow`: `intervalsAll` and
    `timelineMarks` over the window, for every segment of the drawn tree in
    it (a resume after an outage is the same tree): a soft bar per RUNNING
    span, filled in the colour of the outcome that ended it (green SUCCESS,
    red FAILURE, blue SKIPPED; Running's amber when still running or
    halted), capped by a 3 px mark in that outcome's colour, and a single
    3 px mark for an outcome reached in the tick it started. Shapes on the
    same pixel are drawn once; each carries `data-shape` (`bar`, `cap`,
    `mark`, and `kid` / `fail` for the marks below a folded row and inside
    a header) and, coloured by a status, `data-status`. The root's runs
    (its RUNNING spans, `timelineWindow`'s `runs`) are faint bands, every
    other one filled, numbered on the axis's top line
    (`KleinRecording.runNumber` in the run's segment: counted from the first run the page saw in
    the segment's tree run, so a restart or a resume goes on counting, eviction keeping the count; no number before the first
    run seen, nor closer than 36 px to the last). Not recorded stretches
    (gaps, `outage`/`overflow`) and stretches where the robot ran another
    tree (`tree: PatrolTree`; a later run of the same XML is a new layout
    too, titled "Earlier run of …") are hatched bands over every row; a
    band's label is cut to fit, and dropped when the band is a sliver.
    Bars are rebuilt when the window, the rows or the recorded part inside
    the window (records, blackboard samples) change; the playhead moves on
    its own. **Bars are drawn for at most 20,000 records in the window**
    (`MAX_WINDOW_RECORDS`); a window holding more shows "Zoom in to see
    bars: N transitions in this window…" over the lanes instead, and its
    axis, bands, start edge, key lanes and playhead still work. While
    following live, a rebuild also waits at least 8× the last one's script
    and layout time, so a busy window steps rather than taking the main
    thread; a timer makes the last rebuild when nothing else asks. Paused,
    panned or zoomed, every change rebuilds at once. The pointer is read
    against the window last drawn (`tracks.js` `timeAt`), so a click
    while a rebuild waits lands on the bar and the moment under it.
  - **The axis** counts from the session's start (docs/ui-rules.md §7.6),
    as the zoomed-in strip's (`0:05`, `1:30`, `0:12.5`; none before the
    start), a 1-2-5 step at least 100 px apart. The
    window is 30 s by default (an opened file shorter than that opens
    fitted to its length, once); the bar's − and + step it along 200 µs, 500 µs, 1 ms …
    10 s (1-2-5), 20 s, 30 s, 1, 2, 5, 10, 20, 30 min and 1 h, keeping the
    head at the right edge while following live, else the playhead in place
    when it is in view, else the middle; **Ctrl+wheel** zooms around the
    pointer (held inside the window), **dragging the lanes** (or Shift+wheel, or a sideways wheel)
    pans; a plain wheel scrolls the rows. The window is
    [`window.js`](../klein/static/window.js)'s (`KleinWindow`), whose rules
    run on every render, whichever view is shown. It never runs past the
    head, nor before the oldest record once the recording is longer than
    it. Live, one longer than the recording ends at the head, so now is at
    the axis's right end from a session's first second; the time before the
    oldest record is empty, its start edge marked (see Dropped history).
    While live it follows the head, until you pan or zoom it off the head
    (back onto the head, or back to live, follows again). Paused, it holds
    still: the window remembers where its right end was at the pause (the
    head it followed, else the head then), and a window longer than the
    recording ends no earlier than that, so new records arrive off its right
    edge; it pans and zooms right up to the head and left down to that pause
    point (or to the oldest record, for a window shorter than the recording
    at the pause). **R** zooms to fit: the window
    becomes everything kept, `rec.tMin` to the head, its length kept within
    the ladder's 200 µs and 1 h; while live it then follows the head at
    that length, so the oldest moment drifts off its left edge.
  - **The playhead** is the shared cursor. Pressing the axis, or grabbing
    the playhead's line anywhere in the lanes (an invisible 8 px hit area,
    the `ew-resize` cursor), pauses there, and dragging scrubs: the cursor
    is paused at that time to the µs, `pause(seg, seqAtTime(seg, t), t)` in
    the segment holding it, so the tree shows `state_at(t)` and the clock
    that time, and the playhead stays under the pointer between
    transitions: the window holds still while it is dragged, and after the
    release, as any paused window does. A click on the lanes without a drag
    does the same (selecting what it hit, above); a drag starting off the
    line pans. Stepping and playing are the bar's (see
    [The bar and strips](#the-bar-and-strips)). A cursor moved elsewhere (a Log row, a step, a
    failure) that leaves the window brings the window along with the
    cursor two thirds into it, so what led up to it shows; playing, the
    window re-centres on the cursor, so as much lies ahead as behind.
  - **F** in the Timeline view unfolds the folds above the running frontier
    and scrolls its first row into view, under the axis and its section's
    header, only if it is out of view (rules §5.3); so does opening the
    view on a selection (see [Views](#views)). The hidden canvas's camera
    stays as it was (tree.js's `canvasShown` hook). The axis
    repaints whenever it changes width (a `ResizeObserver`: the window
    resized).

## Keys

One table and one listener for the whole page. The table is
[`klein/static/keys.js`](../klein/static/keys.js) (pure, checked by gjs
vectors): `KEYS` lists each key's action, `chord` names a press from
`event.key` and its modifiers, and `resolve(press, {focus})` gives the
action or null. `app.js` has the page's only `keydown` listener: it
resolves the press and runs the action's handler, which says whether it
acted. The cursor's handlers are `KleinBar.actions`, the canvas's
`KleinTree.actions`; each does what its button does, in either view:

| Key | Does | Button |
|---|---|---|
| ← / → (and ↑ / ↓) | previous / next transition as filtered | the bar's steps |
| Shift+← / Shift+→ | previous / next failure (see [Failures](#failures)); out of the window in the past or a file, the window brings the cursor two thirds along | the transport's failure buttons |
| Space | play / pause (live: pause there; an opened file's end: nothing) | play / pause |
| Home | pause at the oldest kept moment: `rec.tMin`, the records of that µs applied (an opened file: its first moment) | oldest |
| End | go live (an opened file: its end) | Go live |
| Esc | step back one thing (below) | — |
| `[` / `]` | the selected node's or key's previous / next change (see [Selection](#selection)) | ‹ / › at the ends of the inspector's strip |
| F | follow the action (see [The camera](#the-camera)); in the Timeline view, the running rows unfolded and scrolled into view | — |
| R | show everything in the view shown: fit the tree, or zoom the Timeline's window to everything kept | — |
| `/`, Ctrl/Cmd+F | focus the search field, its text selected (Ctrl+F again in it is the browser's) | the field |
| Enter / Shift+Enter (in the field) | commit the next / previous match and leave the field (Tree view) | a result's row |
| ↑ / ↓ (in the field) | move through the results and preview (Tree view) | — |
| n / N | the next / previous match while a search is committed (Tree view) | — |
| V | fold the tree down to what ran in the zoomed-in strip's window, refitting once; in the Timeline view, the rows down to what ran in its window | — |
| 1 / 2 | the Tree view / the Timeline view (see [Views](#views)) | the rail's icons |
| ? | the key sheet (see [The rail](#the-rail)) | the rail's `?` |

**Esc** runs an ordered list of steps in `app.js` and stops at the first
that acts: close the open popover (the key sheet, the settings;
`KleinRail.closePopover`) or the search list (`KleinFind.closeList`);
clear the search query and leave its field (`KleinFind.clear`; also when
the field holds the focus with nothing typed); clear the selection; go
live.

**The key sheet** (`?`) is built from the same table: each row also names
its group and its words (`group`, `label`), and `sheet()` gathers the
presses sharing a label into one sheet row.

**Which presses count** (`chord`): matched on `event.key`. Ctrl/Cmd and
Alt leave a press to the browser (Ctrl+R reloads, Alt+← goes Back),
except on a symbol (`\ / ? [ ]`, a printed character that is not a
letter), which counts as typed whatever Shift or AltGr the layout needs
(Windows reports AltGr as Ctrl+Alt). On a letter (either case, so caps
lock doesn't matter) or a named key, Shift makes a press of its own
(Shift+← and Shift+→ step failures; the sheet writes them `Shift+←`). `\` is no
longer bound: it merged into R. Ctrl/Cmd+F (no Alt, no Shift) is the one
modified letter the page takes: `Ctrl+f`, search.

**Where the focus is** (`focus`, read by `focusKind` in `ui.js`): keys
work in every pane, the sidebar, the rail and the bar included. A text field keeps every key. The search
field (`focus: "search"`) keeps every key but its own presses (Enter,
Shift+Enter, ↑, ↓: rows marked `field` in the table, which name its
actions there) and Esc, which runs the steps above, so Esc clears it; a
second Ctrl+F in it is the browser's find. A choice (a settings segment, `role="radio"`) keeps its arrows and
Space; a focused button or disclosure keeps Space. A mouse click on any
button, disclosure or choice in the sidebar, the rail, a popover, the bar
or the Timeline's zoom releases the focus (`blurOnClick` in
`ui.js`), so the keys work at once; a key press keeps it.

A press that acted is `preventDefault`ed, so the Log doesn't scroll;
one with nothing to do (no recording or tree, → or ↓ from live, End or
Esc while live) is left to the browser. ←/↑ at the first Log row and
→/↓ at the last count as acted (the cursor stays), so holding an arrow
doesn't scroll the Log (docs/ui-rules.md §6).

## Search

One field, top right in both views (`#find`, [`klein/static/find.js`](../klein/static/find.js);
rules §3 row 6): 276 px (`--find-width`) wide, 12 px from the right edge
and centred in the top 32 px, in the same place in either view, with or
without the inspector (which opens below it, at 40 px). A leading search
icon, the input, the match count inside it, ✕ while filled, and a `/` key
chip only while it is empty and unfocused. One query, shared by the views;
what it finds is [`klein/static/search.js`](../klein/static/search.js)
(pure, checked by gjs vectors), with no runtime library.

- **The matcher** (`fuzzy(query, text)` → `{score, pos}` or null): fzy's
  model. A match is a subsequence of the text; each matched character
  earns a bonus at the text's start (0.9), after a separator (space `_ - :
  / { } = . >`, 0.8) or on a lower-to-upper hump (0.7), each one right
  after the last matched earns 1.0, a gap costs 0.02 a character and a late
  start 0.005. Two tables (best ending here, best so far) and a backtrack
  give the score and the matched positions. **Smart case:** an upper-case
  letter in the query matches case for case, else case is ignored. A score
  below 0.3 per typed character is no match (junk such as `suc` in
  `Sequence`); a text equal to the query scores 2 a character. Several
  words must each match (their scores summed, their positions merged).
- **The prefix** (`parse`): `is:<status>`, any case, a status's first
  letters (`is:fail`), keeps the nodes whose status at the cursor (or the
  "was X" an idled one shows) starts so. It is the only prefix.
- **Tree view** (`searchAll(nodes, keys, query, state)`, placeholder
  `Search`): the drawn tree's nodes by name (else by type, at 0.85 of the
  score, nothing underlined), ranked by score with ties in tree order,
  then a `Keys` group of the keys shown in the Blackboard panel (none with
  a status prefix). While the field has the focus a list hangs under it
  (rules §3 rows 11 and 15): per node its status mark, category glyph,
  name with the matched characters underlined, owning subtree (muted) and
  `#uid` (faint); per key its name and board; at most 50 rows a group (the
  count says how many match); `No matches` for none (the markup is the
  pure `findlist.js`'s). The count reads `1/5`,
  the active result of five. **↑ / ↓** move the active row through the
  rows the list shows (`stepShown`; from one n / N reached beyond them, to
  the next shown one) and preview it:
  its card (or the folded card that hides it) is outlined in the accent
  and brought into view if it is off-screen, a key's writers and readers
  outlined as a hovered row does; nothing is selected and nothing unfolds.
  **Enter** commits the active result (once one is committed, the next
  one); **Shift+Enter** the previous; so does a row's click. Committing
  selects it, which for a node reveals it (its folded ancestors unfold,
  the camera moves only if it is off-screen; see [Selection](#selection))
  even when it was selected already, and for a key opens its board if it
  is closed and scrolls its row into view if it is out of view
  (`KleinBlackboard.revealKey`), closes the list and leaves the field
  (vim's `/`), so **n / N** step on and back at once and every other key
  works again; before a commit n / N are the browser's. `/` goes back to
  the field with the query selected; Esc clears the query from anywhere
  (the Esc steps above).
  On the canvas (`KleinTree.paintSearch`, on every render and relayout,
  painted by `cardtext.js`) a
  card that doesn't match, and the edge into it, drops to 35 %; a matching
  card underlines its matched characters (those its truncated label still
  shows) in the accent; **typing never unfolds**: a folded card hiding
  matches keeps full strength and its `+N` gets an accent underline (the
  count stays in the list; `KleinView.matchesBelow`, one walk of the tree
  per paint). The Blackboard panel dims the key rows that
  don't match.
- **Timeline view** (placeholder `Filter`): the same query filters the
  Timeline's rows and the Log's (`KleinSearch.nameFilter`, read by
  `recording.js`'s `timelineSections` and `logRows`): a node is kept when
  its name or its subtree's name matches every word. The same matcher in
  both views, so one query means one thing; a status prefix filters
  nothing here (a list that changed with the cursor would move under the
  reader). No list; the count is the nodes kept.

The query, the list, the active row and whether a search is committed are
find.js's; app.js hands it what it searches on each render
(`KleinFind.update`: the nodes, `KleinRecording.searchNodes` of the drawn
tree; the boards shown, from which find.js builds its key list again
only when their keys change; the state and its word, so that an `is:`
query is ranked once per moment shown), paints its hits on the cards and
the key rows, and connects its hooks: a preview, a commit (the
selection), a new query (app.js passes it to the Log, `KleinLog.setFilter`,
and to the Timeline on the render it asks for).

## Banners

A banner is only for a one-off event that needs a reaction (rules §8.3); a
persistent state is the bar's mode: a link down is Offline (its word's
tooltip says which), not a banner. Until a tree is drawn the canvas shows
one muted line instead (`#canvas-waiting`, `KleinConnection.paintWaiting`; rules §8.1): `Waiting for robot ·
tcp://127.0.0.1:1667` (the `robot` frame's `endpoint`), or `Waiting for klein
· host:port` while the page can't reach klein.

Every banner is one line in one stack (`#banner-stack`), 12 px from the top
and centred over the view shown: right of the rail and the sidebar at its
current width (`--side`; the rail alone when the sidebar is folded or in the
Timeline view). Each is 34 px high, drawn as a popover is, with a dismiss ✕
at its end; a line too long for the canvas ends in "…", its tooltip the
whole. `show(key, text, {kind, timeout})` in `banners.js` (the page
global `showBanner`) adds or replaces the banner for `key`; `hide(key)`
(`hideBanner`, and its ✕) removes it. A banner that asks for a reaction
stays until dismissed or replaced; a purely informational one is given a
`timeout` and fades (rules §8.3). A
banner's kind is its dot colour and its place in the stack:

| kind | dot | order | used for |
| --- | --- | --- | --- |
| `error` | red (`--color-FAILURE`) | then | "Save failed" (stays) |
| `info` | blue (`--accent`) | last | notices, e.g. "New behaviour tree loaded" (fades after 4 s), "Saved klein_….zip" (4 s), or the cursor moved off a dropped moment (6 s, `KleinWords.evictedNote`) |

The stack is an `aria-live="polite"` status region, so new banners are
announced. It lets pointer events through to the canvas, except on the
banners themselves. The moment shown is the cursor flag's.

## The camera

`R` fits the whole tree. `F` frames the running frontier: every RUNNING node
with no RUNNING node below it. Parents like `Sequence` are RUNNING whenever a
child is, so only the frontier tells you what the robot is actually doing. A
`Parallel` can have several, so `F` frames all of them.

The camera is [`klein/static/camera.js`](../klein/static/camera.js). It
knows boxes, not cards: tree.js hands it the screen-oriented box of the cards
to show (`cardBounds`, a folded card's +N included) and draws into the group
it moves (`stage`). Its moves are `fit` (R), `frame` (F), `bringIntoView` (the selection) and `nudge` (the sidebar
folding). Every move aims at `viewport()` (the page global
`visibleViewport()`), the part of the canvas you can see: right of the
rail and the sidebar (`sidebarWidth()`, which app.js hands it), left of the inspector
while it is open (`rightInset`), below a
56 px strip kept clear for one banner
(always, so the tree never sits under a banner and one coming or going
doesn't move the camera; a second at once may overlap the tree's top for
a moment), and above the bar (its top edge). `R` scales the whole unfolded tree to fit it, never
past 1:1, with the tree's top edge at the top and centred across (vertical
layout), or its left edge at the left and centred down (horizontal). It is
also what a new tree and a layout change do. The wheel zooms out to 0.1
(`MIN_ZOOM`), or as far as `R` last needed: `R` sets the zoom floor to the
smaller of 0.1 and the tree's fit, so any tree, however big, fits. The floor
moves only on `R`, a new tree or a layout change, so after unfolding more
the wheel stops at the old floor until the next `R`; `F` keeps to it too.

The frontier is computed from the displayed state (see [Rendering](#rendering),
so it follows the cursor) over the full hierarchy (`children` and
`_children`), so it still finds nodes inside collapsed subtrees. Framing only
zooms out, never in. With nothing running, `F` frames the frontier of the last
displayed state that had one, so a finished tree shows where it ended. If
nothing has run since the tree loaded, `F` does the same as `R`.

`V`, a key beside them that leaves the camera where it is, folds the tree
down to the part that has run (see Folds, under [Rendering](#rendering)).
The three are `KleinTree.actions`, run by the page's one key listener
(see [Keys](#keys)) wherever the focus is; with no
tree shown they do nothing.

Selecting a node brings it into view the least it takes (see
[Selection](#selection)).

By hand (`docs/ui-rules.md` §4): a drag pans (past 3 px; shorter is a
click), the wheel pans (Shift: sideways), and Ctrl/Cmd+wheel or a
trackpad's pinch (a Ctrl+wheel) zooms round the pointer; d3's zoom takes
only those (`zoomFilter`), so a double-click doesn't zoom (it folds), and
every step zooms in proportion to its delta, one rate for every device,
at most one even step (`MAX_WHEEL_STEP`, ×1.23), so a pinch zooms smoothly
and a mouse notch or a flick is never a jump (`wheelDelta`).

The canvas's `− ⤢ +` (its bottom-right corner, above the zoomed-in strip,
left of the inspector while it is open; the Tree view's only): − and +
are `zoomStep`, one such even step round the viewport's centre, flown like
every move and held to the zoom's limits, where its button is disabled; a
click while a move flies steps from where it is going, so quick clicks add up;
⤢ is R's fit (the `fit` hook app.js hands it).

Every camera move flies over `--t-camera` (300 ms), easing out; with
`prefers-reduced-motion: reduce` the token is 0 and it moves at once.

## Development

[`klein/mock_robot.py`](../klein/mock_robot.py) (`klein-bt-mock`) is a fake
publisher built on the same protocol module. It runs the whole pipeline with no
C++ involved. By default it publishes a robot barista
([`klein/mock_barista.py`](../klein/mock_barista.py): 76 nodes, 7 subtrees,
Rinse used by both Brew and Clean): its script is generated by a small tick
interpreter over the tree, from a table of orders and per-Action ticks, and its
orders fail now and then, at the root too. It ticks as BT.CPP does: a node
that finishes resets its children (`resetChildren()` / `resetChild()`), so
they read "was Success" / "was Failure" (from the next tick: a frame is one
tick) while the finished node keeps its colour until its parent finishes,
and a Condition answers in the tick it is ticked, never RUNNING. `--tree crossdoor` (t11's CrossDoor,
the tree the tests use) and `--tree patrol` are the two `--switch-every` swaps
between, drawing a fresh UUID each time, so you can test tree swaps.
`--tree nested` (a fetch mission: FetchItem's subtree holds a GraspItem
subtree) is never swapped to; it has a fold inside a fold and, at each of its
three levels, a branch the mission never runs, for V.
For tests it can also write every transition it makes to a file
(`--truth-log`) and publish a recorded `.btlog` in real time (`--replay`).
Its socket loop only receives and sends: `handle(publisher, frames)` answers
one request with no socket, from a `ScriptedPublisher` (the built-in trees,
one tick per STATUS poll, and the swaps) or a `ReplayPublisher` (`--replay`),
so each request type is tested in-process.

The tests, their tiers and the harness are described in
[testing.md](testing.md).

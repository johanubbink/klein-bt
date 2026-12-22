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

The [module map](#module-map) is at the end. The dashboard (`klein/static/`) is
native ES modules with no build step: `index.html` loads D3 as a classic
script (the modules use its global `d3`) and `app.js` as a module, the
composition root, which imports the rest and connects their hooks. D3 is
vendored so it works without internet: `d3.klein.min.js` holds only the D3
modules the dashboard uses, at the versions `scripts/vendor_d3.py` pins.
Dependabot can't see a vendored file, so check
[D3's releases](https://github.com/d3/d3/releases) when cutting a release.

## Robot side: one socket, two pollers

The gateway keeps one ZeroMQ REQ socket to the robot, behind a `RobotLink`.
REQ/REP is strictly send-then-receive, so every request goes through one
`asyncio.Lock`. A timed-out socket is stuck mid-exchange, so the link throws
it away and opens a new one. A request returns a `Reply(tree_uuid, body)` or
raises one of two exceptions, which mean different things:

- `RobotTimeout`: no reply in time, or a socket fault. This is evidence of an
  outage ([Recording](#recording)); the status poller reports the robot lost.
- `RobotRefused`: an error frame, or no payload frame. The robot is there, so
  it is never an outage. A refused `r` means the publisher can't record; any
  other refused request is skipped (the handshake retries it).

The tests pass a fake robot as `link=`.

At startup the gateway sends FULLTREE, retrying with backoff, and parses it
into one `TreeLayout`, kept until a handshake brings a different XML. A new
XML also asks for one BLACKBOARD dump before the layout goes out, to learn
which subtrees are autoremapped ([Subtree unrolling](#subtree-unrolling)). A
refused dump leaves the layout as the XML alone gives it; a timed-out one is
an outage, and the handshake starts over. Two pollers then share the socket:

- **status**: each STATUS is broadcast, and while recording it is followed by
  a `t` drain of the transitions.
- **blackboard**, less often: values change more slowly than status and the
  payload is bigger. Every dump is sent on, even an empty one, so a change
  mark can age out without a recording.

While recording (the default), both pollers run whether or not a dashboard is
connected, so the recording has no holes. Otherwise they pause without a
dashboard, so an idle klein puts no load on the robot. Only the status poller
decides whether the robot is reachable.

## Tree swaps

A robot can load a new tree while klein is watching. The status stream doesn't
say so; the UIDs just start pointing at different nodes. So the status poller
re-runs FULLTREE when either of these happens:

1. The tree UUID in a reply differs from the loaded one (see
   [protocol.md](protocol.md#the-tree-uuid)).
2. Telemetry comes back after an outage. Restarting the robot on the same port
   is the usual way a tree changes, and this catches it even if a publisher
   reuses its UUID. ZeroMQ reconnects silently, so the outage only shows up as
   a timed-out poll.

The status buffer that triggered the check is dropped, since its UIDs may
belong to a tree the dashboard doesn't have yet. Rules that keep this safe:

- Only a successful FULLTREE reply updates the stored UUID, so a failed
  re-handshake is tried again on the next poll.
- Only the status poller triggers a re-handshake, so two can't overlap. The
  blackboard poller drops any reply that lands after a swap, or that carries
  another UUID.
- The recorder checks the UUID on its own replies too: one from another
  publisher is never recorded.
- If the XML is unchanged (a plain restart), klein keeps the current layout and
  the canvas doesn't flash.

## Recording

The gateway owns one `Recording` ([Recording model](#recording-model)), and a
`Recorder` feeds it from the robot's transition buffer; the gateway tells it
when (a handshake, a good status poll, a blackboard sample, a timeout). The
request order on the wire, arming, overflow and why nothing is lost are in
[protocol.md](protocol.md#how-klein-records). What klein keeps of it:

- A **segment** is one continuous arm. Its layout is the gateway's
  `TreeLayout`, one per parsed XML, so segments of one XML (a same-tree
  restart, an outage resume, an overflow re-arm) form one **tree run** and a
  new XML starts a new run.
- An **outage** ends the open segment when klein last heard from the robot,
  so every sample lies inside its segment, and the re-arm adds an `outage`
  gap. Only a timed-out `S` counts: a good `S` clears a timed-out `B`'s
  suspicion. A restart quick enough that nothing times out arrives as a new
  UUID: a new segment in the same run, with no gap.
- A refused baseline `S` after `r start` ends the segment as an outage
  would, since `r start` already cleared the robot's buffer.

A `Streamer` (`klein/streaming.py`) is the `Recording`'s listener: each change
becomes frames for the subscribed dashboards, and a dashboard that connects
gets a backfill of the whole retained recording first
([protocol.md](protocol.md#streaming-the-recording-klein--dashboard)). A busy
robot's backfill can take a second to encode, longer than the robot's buffer
lasts, so it never blocks the pollers: it is taken from a `Recording.snapshot()`
(the full chunks shared, not copied), each frame encoded only as the gateway
sends it, with a yield to the event loop every `BACKFILL_SLICE`. The changes
made meanwhile are held for that dashboard and follow its backfill; taking
the last of them subscribes it. The gateway's other frames (`status`,
`robot`, …) can arrive inside a backfill: the browser keeps the latest frames
apart from its mirror.

### Opening a file

klein can show a FileLogger2 file with **no robot**: no ZeroMQ request is ever
sent. The file's XML goes through the same `parse_layout` a handshake uses,
and `load_btlog` turns it and its sidecar into an ordinary `Recording`
([protocol.md](protocol.md#opening-a-file)), streamed with `source: "file"`,
so the dashboard works as for a robot. Nothing evicts. A file klein can't read
is an error on the command line before anything is served.

## Subtree unrolling

FULLTREE returns one `<BehaviorTree>` block per subtree instance: a subtree
used twice is two blocks with the same `ID`, each with its own uids.
`parse_layout` puts each block in place of the `<SubTree>` node that
references it, matched by `_fullpath`. When a reference's `_fullpath` names no
one block (hand-written XML without it, a `name` equal to the `ID`, or a
`name` two instances share before BT.CPP 4.8.4), the n-th reference of an ID
takes the n-th block of that ID: BT.CPP writes them in creation order, depth
first, the order klein unrolls in. The reference keeps its own UID and gets
the block as its child, so every UID in a STATUS reply maps to a node on
screen.

Each subtree instance owns a blackboard, registered under its block's
`_fullpath` (the root uses its tree ID). That is the board its subtree's ports
resolve against, even when the reference's own `_fullpath` differs (a `name`
equal to the `ID`: `Work::2` for the instance `Work`). Boards klein didn't ask
for have no node and are dropped ([protocol.md](protocol.md#blackboard-b)).

Each node also gets `bindings`: the `(board, key)` each port reaches
([protocol.md](protocol.md#streaming-the-recording-klein--dashboard)). klein
keeps a scope per subtree instance the way BT.CPP builds its blackboard
(`recursivelyCreateSubtree` in `src/xml_parsing.cpp`) and resolves a key as
`Blackboard::getEntry` does (`src/blackboard.cpp`):

- `{key}` names `key`; `{=}` and `=` name the port itself
  (`TreeNode::getRemappedKey`). On a `<SubTree>` only `{=}` does: `=` there is
  a literal.
- `@key` is always on the root board.
- A `<SubTree>` port set to `{outer}` remaps the inner key to the parent's
  `outer`, recursively upward. A port set to anything else is a literal BT.CPP
  stores on the subtree's own board, which wins even under `_autoremap`.
- `_autoremap` sends every other non-`_` key to the parent. A robot's FULLTREE
  never carries it (`WriteTreeToXML` writes only ports), so klein reads it off
  the robot's first blackboard dump (`infer_autoremap`): BT.CPP creates an
  entry for every `{key}`, `{=}` or `=` port as it builds the tree, on the
  board that keeps it, and the dump lists every entry, written or not. A
  subtree board in the dump that would hold such entries but holds none of
  them is autoremapped. A board missing from the dump says nothing. Known
  limit: a subtree whose every such key was removed (`UnsetBlackboard`) before
  klein connected reads as autoremapped. An opened file's sidecar stands in
  for the dump with its first sample.
- Scripts are scanned with BT.CPP's tokens, with no grammar: a name before
  `:=` or `=` is written, before `+=` and friends read and written, any other
  name read.

Node `id`s include a generation the gateway bumps per tree it parses, so two
different trees in one gateway never share ids, and an equal root id is the
same tree. A restarted gateway counts from 1 again, so across processes the
ids say nothing: the dashboard also compares the tree's JSON on a reconnect,
and drops the old tree's cards before drawing a new one, so its D3 join
(keyed on `id`) never reuses an old card.

## Node categories

Each node has a `type` (its registration name) and a `category`, which the
dashboard styles on. Categories come from the robot's own `<TreeNodesModel>`;
for a robot too old to send it, klein falls back to BT.CPP's builtin list. It
never guesses from the tree's shape
([protocol.md](protocol.md#node-categories)).

## Recording model

[`klein/recording.py`](../klein/recording.py) holds every transition klein has
seen, as a pure data model (no asyncio, no ZeroMQ).

- **State** is a `bytearray` indexed by uid in the STATUS byte encoding.
  `apply_transition` is the publisher's callback rule, so replayed state is
  byte-identical to a STATUS reply. One addition: an IDLE on a node that is
  already idle changes nothing. A robot sends one only after a real change
  klein missed (an overflow, or a publisher created while the tree was
  ticking). Arming replays the records between `r start` and the baseline `S`
  on top of that baseline; every other status is idempotent, so with this
  rule the replay ends on the baseline's bytes.
- **Segment**: one continuous arm, with its `TreeLayout`, a baseline state
  and `t_begin`/`t_end`, in absolute robot µs. Records are stored in
  **chunks** in `array` columns; each chunk keeps a **keyframe**, the state
  before its first record, so any moment costs a copy and at most one chunk
  of replay.
- **Sequence numbers** count records applied within a segment and are never
  reused. `seq_at_time(t)` counts the records with `ts <= t`, so records
  sharing a µs are all included and the cursor can still step between them
  by seq.
- **Recording**: the segments in time order, gaps and the head time.
  `t_origin`, the first segment's `t_begin`, never moves on eviction, so the
  dashboard's times, which count up from it, hold still. `runs()` groups
  consecutive segments sharing a `TreeLayout` into tree runs, one `.btlog`
  each ([protocol.md](protocol.md#saving-a-recording)).
- **Lost transitions** are never patched in from a snapshot: after an
  overflow a node can show the wrong status until its next transition or the
  re-arm corrects it.
- **Eviction** goes by the keep window (`--record-buffer`), then the
  blackboard's sub-cap, then the total size cap, in that order, so the
  blackboard can't push out transitions that fit beside it. Only whole sealed
  chunks go, so the keyframes stay valid, and a slow tree can keep up to a
  chunk of records older than the window. Each key keeps its latest change at
  or before the new start, so `at(t)` stays correct for every retained time.
- **Blackboard track**, one per segment: per `(board, key)`, the times and
  JSON strings of each change, as the robot sent them (so an object's fields
  keep their order), or a removal marker.

## Browser side: one port

One `websockets` server owns `--port`. Before any WebSocket handshake it
hands each request to `Routes.handle(path)`, which answers it over plain HTTP
or, for `/ws`, lets it upgrade. Same origin, so the page just opens
`ws://<same host:port>/ws`.

A request whose `Host` isn't `localhost`, an IP address, `--host` or this
machine's own name is a 403 (against DNS rebinding). `/ws` also needs no
`Origin` or one naming the `Host` it was sent to, so another site's page
can't read the telemetry over `localhost`.

`Routes` serves every file under `static/` at its path there, so a new file
needs no list. `/ping` answers `klein <build>`, a hash of the static files
(not the version, which an editable install keeps while its files change).
Each file is also served at `/b/<build>/<path>`, cached for good: a new
build is a new URL. The page itself is never cached; `load()` points its
relative URLs there with a `<base>` and lists every module as a
`modulepreload`, so a warm load asks only for the page and a cold one
fetches the module graph at once, not import by import. The files are
gzipped once at startup and sent so to a browser that takes gzip.
A page served just before a restart asks for its old build's files, which
404: a few inline lines in index.html then ask `/ping` and reload onto the
new build.
When its WebSocket closes, the page reconnects only after `/ping` has
answered with its own build (another build: the page reloads). It doesn't
retry the WebSocket itself because Firefox delays a WebSocket to an endpoint
that recently failed, up to a minute and in new tabs too; failed HTTP
requests don't count.

While recording, the same port serves the recording as downloads: `/log/runs`
lists the runs, `/log.btlog?run=N` and `/log.bb.jsonl?run=N` are one run's
files, `/log.zip` all of them. Each download is a synchronous snapshot
(`snapshot_run`, so a zip never mixes two states), exported in a worker
thread so polling goes on.

Dashboards only receive: on connect, the recording's backfill, the layout,
the blackboard and the robot's reachability, then the live stream (the frames
are in [protocol.md](protocol.md#streaming-the-recording-klein--dashboard)).

The dashboard depends on that stream of frames, not on the WebSocket.
`connection.js` takes the frames from one **source**, picked once when the
page loads: a function handed a sink, on which it calls `opened()`,
`message(json)`, `records(buffer)` and `closed()`. No other module knows which
source runs. There are two: the WebSocket, and `replay.js`, which plays a
recorded stream back ([The demo](#the-demo)).

## Browser model

The browser **mirrors the recording**: the same segments, chunks, keyframes,
seqs and blackboard history as the gateway's `Recording`, filled from the
streamed frames. Everything that shows a past moment is computed locally
from that mirror; **scrubbing never asks the backend anything.**

A WebSocket (re)connect drops the mirror: a gateway that records rebuilds it
from its backfill, one that doesn't leaves the latest frames as the source.
The cursor belongs to the gateway's session (named in each `rec` frame): a
reconnect to the same one keeps the moment shown; another session's segment
and seq numbers start over, so the cursor goes live.

The mirror (`recording.js`, `cursor.js`) and the decisions on it
(`window.js`, `view.js`, …) are pure modules, so the tests run them under
`gjs` against vectors `tests/make_vectors/` builds from the Python model;
that pins the two implementations together. The cursor's clock is data:
live, paused at `(seg, seq, t)`, or playing at 1×.

## Rendering

There is one render path. A WebSocket message only stores what it carries
(into the mirror, or `frames.js`'s latest frames) and asks for a frame;
`render()` runs on the next `requestAnimationFrame`, `KleinView.frame`
decides what is displayed, and every painter paints from that one frame,
keeping no clock of its own.

- **The display source** is the recording at the cursor while there is a
  backfilled segment, including during an outage (the ended segment's head
  is the last state klein saw, so the display doesn't step back). Otherwise
  it is the latest frames: no recording, a robot that can't record, or
  before the backfill is done.
- **Layout.** The canvas is redrawn only for another tree. The same tree
  keeps the reader's folds, camera and selection; another resets them.
- **Joins.** A d3 join's enter sets only what the key alone decides;
  everything else drawn from the data is set on the merged selection on
  every render.
- **The blackboard's change marks** are computed from the track, not from
  when frames arrived; without a recording the same rule runs on a local
  track timed by the gateway, so a busy browser doesn't change the answer.
  An idle panel is never repainted.
- **Theming.** Two themes are the token blocks in `css/styles.css`
  ([ui-rules.md](ui-rules.md) §2). A script in `index.html`'s `<head>` sets
  `<html data-theme>` before the first paint, so the other theme never
  flashes. The stylesheets are linked in cascade order: no `@import`.

The page globals for the tests (`kleinDebug()` and others) are set in one
block at the end of app.js; the modules share nothing through `window` (see
[testing.md](testing.md), "Probes").

### What the tree shows

What the tree shows is one state, app.js's **shape** (`focus.js`, pure): every
node is open, folded or hidden, by layout id. `Focus.shown(tree, shape)` is
the tree every view draws: the canvas, the Timeline's rows and the tree map
read the same shown tree, so folding or hiding a node anywhere does so
everywhere ([ui-rules.md](ui-rules.md) §4.5), and none of them counts
anything itself. A run of hidden siblings is one **pill**, keyed by its place
so a run that grows keeps its key.

Every change to the shape goes through app.js's one `commit()`, which records
the state before in the undo history (`history.js`), draws, stores, and
clears a selection the new shape hides. So every fold, S, H, V, All, reveal
and saved-view action is one undo step, and a change that changes nothing
records nothing. Time, selection and the camera never change the shape.

A **saved view** names its nodes by **name path** (`namepath.js`), not by id,
because ids and uids change with every tree a robot loads. A path that
matches no node is skipped, never guessed, so a renamed node is another
node to a view. Views are stored in `localStorage`
per main tree ID.

### Selection

One selection for the whole page ([ui-rules.md](ui-rules.md) §5): nothing, a
node or a key. The store is `selection.js`; app.js holds the one instance,
paints it everywhere on every render, and connects every view to one set of
gestures. The inspector is built from one table of sections per kind of
subject (`sections.js`, pure), each computing plain data from the world
app.js gives it once per render; `inspector.js` repaints a section only when
its data changed. A failure's node in another tree run waits for its tree
(`selection.defer`).

A failure's pin stands for its **cause** (`KleinRecording.failures`): the
walk down from the root to the child whose failure came last, read only from
what is kept, so an evicted run start gives the answer a recording that never
held those records would.

The keys are one table (`keys.js`, pure) and one `keydown` listener; the key
sheet is built from the same table, so it cannot drift from them.

## Module design

The rules new code follows, in Python and in the dashboard:
- **Deep modules, narrow interfaces.** A module hides real work behind a few
  exports: a caller needs its header, not its body. A wrapper that only
  passes calls on, an export only the module itself uses, and an internal a
  caller has to know about are each a sign the line is in the wrong place.
- **One job a module.** Its header's first clause says what that is. A module
  doing two jobs, or grown well past its peers, is split along the seam
  between them, not by size.
- **Pure logic in pure modules.** What can be decided without the DOM, a
  socket or a clock lives in a module that has none (the headers say so),
  takes its inputs as arguments, and is tested in milliseconds. The DOM and
  socket modules stay thin around it.
- **One direction.** `app.js` connects the feature modules through hooks;
  they don't import each other; the pure models import nothing with a DOM.
  In Python the gateway composes the link, the recorder and the routes the
  same way.
- **Add an interface last.** A new export, hook or option is added when a
  caller needs it, shaped by what its callers ask.

A design that follows these is also the one that is cheap to test
([testing.md](testing.md), "What a test is worth").

## Development

[`klein/mock_robot.py`](../klein/mock_robot.py) (`klein-bt-mock`) is a fake
publisher built on the same protocol module, so the whole pipeline runs with
no C++. Its default tree, a robot barista
([`klein/mock_barista.py`](../klein/mock_barista.py)), ticks as BT.CPP does.
`handle()` answers one request with no socket, so each request type is
tested in-process. The tests are described in [testing.md](testing.md).

## The demo

The demo page on GitHub Pages is the dashboard itself with no klein: a static
copy of `klein/static/` playing a recorded session of the barista mock.
[`scripts/make_demo.py`](../scripts/make_demo.py) builds it, and
`.github/workflows/pages.yml` publishes it on every push to `main`.

The generator runs the mock and the gateway in one process with no sockets
and a made-up clock: the mock answers through `handle()` as the gateway's
`link=`, the gateway's `clock=` and `broadcast=` take the clock and collect
the frames. The clock, the robot's wall time and the session id are fixed, so
two builds are the same bytes. The `status` frames a dashboard showing a
recording never reads are left out (95 % of the bytes).

In the page, `replay.js` fetches the stream by a relative URL (every path in
`index.html` is relative, so the site works under `/klein-bt/`). At the end it
starts over as a restarted klein would: `opened()` again and a new session,
the path a real gateway restart takes, rather than rewriting every frame's
time to append a lap.

## Module map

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

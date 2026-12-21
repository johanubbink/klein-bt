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

The module map is CLAUDE.md's Layout; each module's docstring or header
comment says what it does. The dashboard (`klein/static/`) is native ES
modules with no build step: `index.html` loads D3 as a classic script (the
modules use its global `d3`) and `app.js` as a module, the composition root,
which imports the rest and connects their hooks; feature modules don't
import each other. D3 is vendored so it works without internet. Dependabot
can't see a vendored file, so check
[D3's releases](https://github.com/d3/d3/releases) when cutting a release.

## Robot side: one socket, two pollers

The gateway keeps one ZeroMQ REQ socket to the robot, behind a `RobotLink`.
REQ/REP is strictly send-then-receive, so every request goes through one
`asyncio.Lock`. If a request times out, the socket is stuck mid-exchange, so
the link throws it away and opens a new one. A request returns a
`Reply(tree_uuid, body)` or raises one of two exceptions, which mean
different things:

- `RobotTimeout`: no reply within 2 s, or a socket fault. This is evidence
  of an outage ([Recording](#recording)); the status poller reports the
  robot lost.
- `RobotRefused`: an error frame, or no payload frame. The robot is there,
  so it is never an outage. A refused `r` means the publisher can't record;
  any other refused request is skipped (the handshake retries it).

The tests pass a fake robot as `link=`.

At startup the gateway sends FULLTREE, retrying with backoff, and parses it
into one `TreeLayout`, kept until a handshake brings a different XML. A
handshake that brings a new XML also asks for one BLACKBOARD dump before the
layout goes out, and parses the XML again with it, to learn which subtrees
are autoremapped (see [Subtree unrolling](#subtree-unrolling), the `_autoremap` rule). A refused
dump, or one from another publisher, leaves the layout as the XML alone
gives it (with a note on stderr); a timed-out one is an outage, and the
handshake starts over. Two pollers then share the socket:

- **status** at 10 Hz, sent on as `{uid: {status, from}}`. While recording,
  each STATUS is followed by a `t` drain of the transitions.
- **blackboard** at 2 Hz: every subtree's board. Values change more slowly
  than status, and the payload is bigger. Dashboards get a tree's first dump
  as a snapshot, then a `blackboard_changes` frame per dump, even an empty
  one, whose `t` lets a mark age out without a recording.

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
- The recorder checks the UUID on its own replies too (`r start`, the
  baseline `S`, each `t`): one from another publisher is never recorded.
- If the XML is unchanged (a plain restart), klein keeps the current layout and
  the canvas doesn't flash.

## Recording

The gateway owns one `Recording` ([Recording model](#recording-model)), and a
`Recorder` feeds it from the robot's transition buffer; the gateway tells it
when (a handshake, a good status poll, a blackboard sample, a timeout). Its
`state` is `"on"`, `"unsupported"`, or `"off"` with `--record-buffer 0`
(it then sends and records nothing). The request order on the wire, and why
it loses nothing, is in [protocol.md](protocol.md#how-klein-records).

- **Arming** runs at the end of every successful handshake, including one
  that found the XML unchanged: `r start` (its reply is the segment's
  `t_begin`), the baseline `S`, then a new **segment**.
- **The layout** a segment carries is the gateway's `TreeLayout`, one per
  parsed XML, so segments of one XML (a same-tree restart, an outage resume)
  form one tree run and a new XML starts a new run.
- **Each status cycle** while armed: `S` is broadcast, `t` is drained and
  appended, eviction runs, and the head moves to the robot's time now.
- **Overflow**: a drain of exactly 1000 adds an `overflow` gap from the
  previous record to the drain's first, appends the drain and re-arms with
  the same `TreeLayout`: a new segment, same run.
- **Outage**: any request timeout marks that the robot may have gone; a good
  `S` clears the mark, so a lone timed-out `B` changes nothing. A timed-out
  `S` ends the open segment when klein last heard from the robot (the last
  drain, or a newer blackboard sample, so every sample lies inside its
  segment); the re-handshake when telemetry resumes re-arms and adds an
  `outage` gap from that end to the new `t_begin`. If only a `B` timed out
  and the robot is back as a new publisher by the next `S`, the same
  happens. A restart quick enough that nothing times out arrives as a new
  UUID: a new segment in the same run, with no gap.
- **Blackboard**: each `B` is stored at the robot's time, taking the
  `r start` reply's timestamp as the midpoint of its round trip.
- **No recording support** (`r` errors, BT.CPP < 4.3.3): the open segment
  ends, no new one begins and no `t` is sent to that publisher; the next
  handshake tries again.
- **A refused baseline** (`r start` answered, the `S` after it an error):
  `r start` cleared the robot's buffer, so the open segment ends as for an
  outage, and the next good status poll arms again, adding an `outage` gap.
  The `state` stays `"on"`.

A `Streamer` (`klein/streaming.py`) is the `Recording`'s listener: each
change becomes frames for the subscribed dashboards, and a dashboard that
connects gets a backfill of the whole retained recording first, in the same
synchronous step that subscribes it
([protocol.md](protocol.md#streaming-the-recording-klein--dashboard)).

`--record-buffer` (default `10m`) is how much history to keep; `0` turns
recording off. The size caps are fixed: 200 MiB in all, of which the
blackboard may use 64 MiB.

### Opening a file

klein can show a FileLogger2 file (Groot2's, a robot's own, or one klein
saved) with **no robot**: no ZeroMQ request is ever sent. The file's XML goes
through the same `parse_layout` a handshake uses (with the sidecar's first
sample as the first dump, `first_blackboard`), and `load_btlog` turns it
and its `FILE.bb.jsonl` sidecar, if there is one, into an ordinary
`Recording` (the mapping is in [protocol.md](protocol.md#opening-a-file)),
streamed with `source: "file"`, so the dashboard works as for a robot. The
`robot` frame says `recording: "file"`. Nothing evicts. A file klein can't
read is an error on the command line before anything is served; a partial
last record (the robot stopped mid-write) is ignored, with a note.

## Subtree unrolling

FULLTREE returns one `<BehaviorTree>` block per subtree instance: a subtree
used twice is two blocks with the same `ID`, each with its own uids.
`parse_layout` puts each block in place of the `<SubTree>` node that
references it, matched by `_fullpath`. When a reference's `_fullpath` names no
one block (hand-written XML without it, a `name` equal to the `ID`, or a
`name` two instances share before BT.CPP 4.8.4), the n-th reference of an ID
takes the n-th block of that ID: BT.CPP writes them in creation order, depth
first, the order klein unrolls in. A lone definition serves every reference.
The reference keeps its own UID and gets the block as its child, so every UID
in a STATUS reply maps to a node on screen. Cyclic references are guarded
against.

Each node carries its ports, the XML attributes the author wrote (minus
`name`, `ID`, `_uid` and `_fullpath`), sent with the layout, not polled.

Each subtree instance owns a blackboard, registered under its block's
`_fullpath` (the root uses its tree ID). That is the board its subtree's ports
resolve against, even when the reference's own `_fullpath` differs (a `name`
equal to the `ID`: `Work::2` for the instance `Work`). The gateway asks for
these names in tree order and sorts the robot's unordered reply by it; boards
klein didn't ask for have no node and are dropped (see
[protocol.md](protocol.md#blackboard-b)).

Each node also gets `bindings`: the `(board, key)` each port reaches, with the
port's direction (format in
[protocol.md](protocol.md#streaming-the-recording-klein--dashboard)). klein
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
  never carries it (`WriteTreeToXML` writes only ports), so klein reads it
  off the robot's first blackboard dump (`infer_autoremap`): BT.CPP creates
  an entry for every `{key}`, `{=}` or `=` port as it builds the tree,
  following remaps and autoremap up to the board that keeps it, and the dump
  lists every entry, written or not. A subtree board that the dump holds, on
  which such entries would be made (not a literal's key, not a `_` key, not
  from a script or a key-name port, which make none) but which holds none of
  them, is autoremapped. `parse_layout(xml, generation, boards=)` repeats the
  parse until no new board turns up, a level a round (a container subtree
  with no ports is found once the subtree inside it is). A board missing
  from the dump says nothing. An opened file's sidecar stands in for the
  dump with its first sample, where a board with no lines counts as held and
  empty (a sidecar with no lines at all says nothing). Known limit: a subtree whose every such key was removed
  (`UnsetBlackboard`) before klein connected reads as autoremapped. An
  explicit `_autoremap` (hand-written XML) is honoured as written.
- Scripts (`Script`/`ScriptCondition` `code`, `Precondition` `if` and the
  `_skipIf` … `_post` hooks) are scanned with BT.CPP's tokens: a name before
  `:=` or `=` is written, before `+=` and friends read and written, any other
  name read. Strings, numbers, `true`/`false` and ALL_CAPS names (enums) are
  skipped. There is no grammar.
- `SetBlackboard` `output_key` and `UnsetBlackboard` `key` write the key they
  name, the entry-updated nodes' `entry` reads it.
- A `<SubTree>` binding's direction is what the nodes inside do with that
  entry, merged; `"inout"` if none of them touches it.

Node `id`s include a generation the gateway bumps per tree it parses, so two
different trees in one gateway never share ids, and an equal root id is the
same tree. A restarted gateway counts from 1 again, so across processes the
ids say nothing: the dashboard also compares the tree's JSON on a reconnect,
and drops the old tree's cards before drawing a new one, so its D3 join
(keyed on `id`) never reuses an old card.

## Node categories

Each node has a `type` (its registration name) and a `category` (`Control`,
`Decorator`, `Condition`, `Action` or `SubTree`), which the dashboard styles
on. Categories come from the robot's own `<TreeNodesModel>`; for a robot too
old to send it, klein falls back to BT.CPP's builtin list and marks anything
else `Undefined`. It never guesses from the tree's shape (see
[protocol.md](protocol.md#node-categories)).

## Recording model

[`klein/recording.py`](../klein/recording.py) holds every transition klein has
seen, as a pure data model (no asyncio, no ZeroMQ).

- **State** is a `bytearray` indexed by uid in the STATUS byte encoding: 0–4
  live, `10 + X` for "IDLE after X". `apply_transition` is the publisher's
  callback rule (IDLE becomes `10 +` the previous live status), so replayed
  state is byte-identical to a STATUS reply. One addition: an IDLE on a node
  that is already idle (0 or `10 + X`) changes nothing. A robot sends one
  only after a real change klein missed (an overflow, or a publisher created
  while the tree was already ticking), and the node keeps its stale value
  until the next re-arm or its next transition. Arming replays the records
  between `r start` and the baseline `S` on top of that baseline; every other
  status is idempotent, so with this rule the replay ends on the baseline's
  bytes. The states inside that overlap (a round trip long) are approximate.
- **Segment**: one continuous arm, with its `TreeLayout`, a baseline state
  and `t_begin`/`t_end`, in absolute robot µs. Records are
  `(ts, uid, status)`, stored in **chunks** of up to 1024 in `array` columns
  (~11 B per record). Each chunk keeps a **keyframe**, the state before its
  first record.
- **Sequence numbers** count records applied within a segment and are never
  reused, so `state_at_seq(n)` is the state after the first `n` records: copy
  the chunk's keyframe, apply at most 1023 records. `seq_at_time(t)` counts
  the records with `ts <= t`, so records sharing a µs are all included and
  the cursor can still step between them by seq.
- **Recording**: the segments in time order, gaps (`outage`, `overflow`) and
  the head time. `t_origin` is the session's start, the first segment's
  `t_begin`: eviction never moves it, so the dashboard's times, which count
  up from it, hold still. `runs()` groups consecutive segments sharing a
  `TreeLayout` into tree runs, one `.btlog` each
  ([protocol.md](protocol.md#saving-a-recording)).
- **Lost transitions** are never patched in from a snapshot: after an
  overflow a node can show the wrong status until its next transition or
  the re-arm corrects it.
- **Eviction** applies its policies in a fixed order. The keep window
  (`--record-buffer`) goes first: whole sealed chunks older than it go,
  oldest first across segments, and so does the blackboard before it. Next
  the blackboard sub-cap trims the blackboard, and only then the total size
  cap drops more chunks while the total still exceeds it. After eviction a
  segment's `t_start` is the last evicted record's time, and `state_at`
  returns None before it. An ended segment wholly before the window is
  dropped, and so is a gap that ends before the earliest retained time.
  Because only whole sealed chunks go, a slow tree can keep up to 1023
  records older than the window. The listener hears `evict` only when the
  extent changed.
- **Blackboard track**, one per segment: per `(board, key)`, the times and
  JSON strings of each change (as the robot sent them, so an object's fields
  keep its order), or a removal marker. Unchanged values (compared with
  sorted keys) aren't stored again. `at(t)` gives the latest change at or
  before `t` per key, or None before the first sample. The sub-cap comes
  before the total cap, so the blackboard can't push out transitions that
  fit beside it. Eviction keeps each key's latest change at or before the new
  start, so `at(t)` stays correct for every retained time. Each sub-cap step
  drops at least one change or stops, so samples that share a timestamp
  can't stall it.
- **Capped flags** (`transitions_capped`, `blackboard_capped`) say that a
  size cap, not the keep window, decides how far back that history reaches;
  cleared once the window's cutoff passes the cut.

## Browser side: one port

One `websockets` server owns `--port`. Before any WebSocket handshake it
hands each request to `Routes.handle(path)`, which answers it over plain HTTP
or, for `/ws`, lets it upgrade. Same origin, so the page just opens
`ws://<same host:port>/ws`.

The server listens on `--host` (default `127.0.0.1`). A request whose `Host`
isn't `localhost`, an IP address, `--host` or this machine's own name is a
403 (against DNS rebinding). `/ws` also needs no `Origin` or one naming the
`Host` it was sent to, so another site's page can't read the telemetry over
`localhost`.

`Routes` serves every file under `static/` at its path there (`/app.js`,
`/css/styles.css`), so a new file needs no list. `/ping` answers
`klein <build>`, a hash of the static files (not the version, which an
editable install keeps while its files change). When its
WebSocket closes, the page reconnects only after `/ping` has answered with
its own build (another build: the page reloads). It doesn't retry the
WebSocket itself because Firefox delays a WebSocket to an endpoint that
recently failed, up to a minute and in new tabs too; failed HTTP requests
don't count.

While recording, the same port serves the recording as downloads (formats in
[protocol.md](protocol.md#saving-a-recording)); with `--record-buffer 0`
they 404.

| path | answer |
| --- | --- |
| `/log/runs` | JSON `[{run, tree_id, t_begin, t_end, filename, blackboard}]`, oldest run first; `filename` is `<tree_id>_<YYYY-MM-DD>_<HH-MM-SS>.btlog` in local time (`_2`, `_3`… on a clash) |
| `/log.zip` | every run's `.btlog` and, when it has a blackboard, its `.bb.jsonl`, byte for byte the two routes below |
| `/log.btlog?run=N` | run `N`'s `.btlog` |
| `/log.bb.jsonl?run=N` | run `N`'s sidecar; a 404 when the run has no blackboard, since a header-only sidecar would reopen as empty boards instead of "No blackboard in this file" |

Run indices shift when eviction drops a run. Each download is a synchronous
snapshot (`snapshot_run`, so a zip never mixes two states), exported in a
worker thread so polling goes on.

Dashboards only receive. On connect: the recording's backfill (while
recording), the layout, a `blackboard` snapshot and the robot's
reachability, then the live stream.

The dashboard depends on that stream of frames, not on the WebSocket.
`connection.js` takes the frames from one **source**, picked once when the
page loads: a function handed a sink, on which it calls `opened()` when a
connection begins (everything is sent again right after), `message(json)`
and `records(buffer)` for each frame, and `closed()` when it ends. The link
state, the offline clock and the waiting line follow from those calls, and
no other module knows which source runs. There are two: the WebSocket
(with the `/ping` wait above), and `replay.js`, which plays a recorded
stream back at its recorded pace on a page whose `klein-stream` meta names
one ([The demo](#the-demo)). A played stream has no klein behind it, so
Save is off there (`KleinConnection.saves()`).

| type | when | content |
| --- | --- | --- |
| `layout` | on connect / re-handshake | the unrolled tree |
| `status` | 10 Hz | `{uid: {status, from}}` |
| `blackboard` | on connect, the first poll of each tree, and after each `layout` broadcast (which clears the dashboard's values) | `data`: `{board: {key: value}}`, tree order (a board first seen later goes last); `t`: klein's monotonic clock (µs, not robot time), to time changes without a recording |
| `blackboard_changes` | every later poll (empty when it changed nothing) | `t` as above; `changes` (`[[board, key, value]]`, the value as the robot sent it), `removed` (`[[board, key]]`), `boards` (boards first seen at `t`): the `bb` frame's fields without `seg`. A key is compared with sorted object keys; a board missing from a poll keeps its keys. The browser ignores one that comes before its tree's snapshot |
| `robot` | on change | `{connected, detail, endpoint, recording}`; `endpoint` is `tcp://host:port` (empty for a file); `recording` is `"on"`, `"off"`, `"unsupported"` or `"file"` |
| `notice` | on a tree swap | `{text}` |
| `rec`, `segment`, `segment_end`, `gap`, `bb`, `head`, `evict`, `backfill_done`, binary records | backfill, then as the recording changes | the recording; see [protocol.md](protocol.md#streaming-the-recording-klein--dashboard) |

Every frame type except `notice` is cached for new clients. A notice is about
something that just happened, so a late client doesn't get it.

## Browser model

The browser **mirrors the recording**: the same segments, chunks, keyframes,
seqs and blackboard history as the gateway's `Recording`, filled from the
streamed frames. Everything that shows a past moment is computed locally
from that mirror; **scrubbing never asks the backend anything.**

A WebSocket (re)connect drops the mirror: a gateway that records rebuilds it
from its backfill, one that doesn't leaves the latest frames as the source.
The cursor belongs to the gateway's session (named in each `rec` frame): a
reconnect to the same one keeps the moment shown, another session (a
restarted gateway, whose segment and seq numbers start over) sends the
cursor live, and an opened file opens at its start again.

The mirror (`recording.js`, `cursor.js`) and the decisions on it
(`window.js`, `view.js`, …) are pure modules, so the tests run them under
`gjs` against vectors `tests/make_vectors/` builds from the Python model;
that pins the two implementations together. The cursor's clock is data:
live, paused at `(seg, seq, t)`, or playing at 1×; live is the last
segment's head, and playing moves robot time with wall time until it
reaches the head, where it is live. The time a position shows is its own,
or live the head's or the newest blackboard sample's, whichever is newer;
at the head that is where the window and the strips end.

## Rendering

There is one render path. A WebSocket message only stores what it carries
(into the store, or `frames.js`'s latest frames) and asks for a frame;
`render()` runs on the next `requestAnimationFrame`, `KleinView.frame`
decides what is displayed by the rules below, and every painter paints from
that one frame, keeping no clock of its own.

- **The display source.** While the recording has a backfilled segment, the
  source is the **recording**: the state at the cursor's seq and
  `bbAt(segment, t)`. That includes an outage: the ended segment's head is
  the last state klein saw, which can be a tick newer than the last `status`
  frame, so the display doesn't step back when the robot goes away. A live,
  ended segment gives way to the `status` frames only when the robot came
  back with `recording: "unsupported"`. Otherwise the source is the
  **frames**: with `--record-buffer 0`, a robot that can't record, and
  before the backfill is done.
- **Layout.** The canvas is redrawn only for another tree. Equal ids are the
  same tree, so a swap draws once and a same-tree restart doesn't redraw.
  After a reconnect (maybe to a restarted klein, generations from 1 again) a
  tree is the same only with the same root id *and* the same JSON. The same
  tree keeps the reader's folds, camera and selection; another resets them.
- **Joins.** A d3 join's enter sets only what the key alone decides;
  everything else that is drawn from the data is set on the merged selection
  on every render.
- **The blackboard's marks** (`KleinView.rowMarks`). A key's last change at
  or before `t` and its changes in `(t − 3 s, t]` come from the segment's
  track (a value at or before the blackboard's start is not a change). A key
  is *fresh* when it changed within 0.5 s (one sample) and *streaming* with
  4+ changes in 3 s; streaming wins (a steady dim edge). A fresh key fades
  once live or playing, and is marked statically when paused or with
  reduced motion. Switching mode only primes the rows, so a jump never
  animates; closed or hidden rows never start a fade. Without a recording
  the same rule runs on a local track of the blackboard frames, timed by the
  gateway, so a busy browser doesn't change the answer. The panel repaints
  when its input changed or the cursor moved, and also while its last paint
  left a mark and the time shown has moved a sample past it
  (`marksAgeOut`), so a mark clears once its key goes quiet; an idle panel
  is never repainted.
- **The panel's words.** No board yet: **No values**. A moment before its
  segment's first sample: "No blackboard sample yet"; a moment whose
  blackboard history eviction dropped (cut at the exact cutoff, transitions
  only by whole chunks, so the oldest kept rows can be older): "Blackboard
  history dropped". An opened file without a sidecar: **No blackboard in
  this file.**
- **Keys and nodes.** A tree's `bindings` give each `(board, key)` its
  writers (`out`, `inout`) and readers (`in`), outlined on the cards (a
  node folded away on its outermost folded ancestor, a hidden one on its
  pill; the Timeline's rows and the tree map alike). The panel paints on the
  cards; the canvas tells it of a relayout or a hover through app.js's hooks.
- **An opened file** opens paused at its first moment, once per session;
  "live" is its end.

The page globals for the tests (`kleinDebug()` and others)
are set in one block at the end of app.js; the modules share nothing through
`window` (see [testing.md](testing.md), "Probes").

### What the tree shows

What the tree shows is one state, app.js's **shape** (`focus.js`, pure):
every node is open, folded or hidden. It is three sets of layout ids: the
folded nodes, the hidden ones, and every node it has met. Every action
changes the shape and the last one wins. `Focus.shown(tree, shape)` is the
tree the canvas draws: a fresh copy of the layout in which every node
carries what it displays, `folded` and `below` (the items drawn under it,
cards and pills one each), and each run of hidden siblings is one **pill**
(`members`, the layout nodes it hides, their `uids`, `names` and `count`,
every node it hides). A pill's key is its place, `pill:<parent id>:<the
shown sibling before it, or "first">`: a run that grows up or down keeps
its key, two runs under one parent never share one, and hiding the
sibling between two runs merges them under the earlier place. The canvas
builds its hierarchy from the shown tree (a folded node keeps its
children in `_children`) and counts nothing itself; the Timeline's rows
and the tree map read the same tree (a pill is a row, and a pill on the
map), so folding or hiding a node anywhere does so everywhere. The Log
leaves out the rows of the nodes the pills hide (`Focus.hiddenUids`), in
the segments of the cursor's layout only: uids are renumbered between
trees, so another tree's uid is another node. A fold's `+N` is its
`below`, a pill's number its `count`, and both are ringed in the most
urgent status they hide (Failure, Running, Success, Skipped); their
tooltips are one function's (`KleinView.foldSummary`), which names the
running and the failed nodes inside.

The transitions: a fold, **H** (the node hidden; never the root), **S**
(a one-shot: every sibling of the node and of each ancestor hidden,
nothing inside the node changed, folds included; S again changes nothing,
S on a node inside narrows further; there is no unsolo but Ctrl+Z, a pill
or All), a pill's click (its nodes shown), a **reveal** (selecting a
node: it and its ancestors shown, the folds above it opened, the least
that takes), **V** (what ran open, the rest folded, nothing hidden: V
always wins) and **All** (every node shown, every fold open; the strip's
All reads as chosen only while that is the shape, so a tree that opens
with its subtrees folded opens with All not chosen).

Every change to the shape goes through app.js's one `commit()`: a fold
(the canvas's toggle and double-click, a row's chevron, the map's pill),
S, H, a pill's click, V, All, what a selection reveals, and the saved
views' actions ([Saved views](#saved-views)). It records the state before
(the shape and the views) in the undo history (`history.js`, 50 steps),
draws, stores, and clears a selection the new shape folds away or hides.
A change that changes nothing records nothing, and each action is one
step. A camera effect goes with the commit (`fit` for V, S and All;
`bring`, the cards a pill showed, panned into view only if they are out
of it) and is never undone. R, F, selecting, time and the camera never
change the shape, so they record nothing; a view switch reveals the selection by
camera and scroll alone. **Ctrl/Cmd+Z** undoes, **Shift+Ctrl/Cmd+Z** and
**Ctrl+Y** redo; an undo or redo goes through the same drawing and the
same selection rule, and records nothing.

**The node menu.** A right-click on a node (its card, Timeline row, tree
map dot, Log row or search result) or on a pill (canvas, row, map) opens
app.js's node menu: Solo, Hide, a pill's Show N, All, each the same commit
as its key or click, on that node rather than the selection, and greyed
where it would change nothing (the commit's own test: the transition
returns the same shape). The views only report the right-click (their
`menu` hook, with `{uid}`, a Log row's `seg` too, or `{pill}`: its key);
app.js builds the items. `menu.js` is a component, like `ui.js`'s helpers:
it draws any list of items at the pointer and owns its keys (↑ / ↓, Enter,
each row's key), so while it is open S and H are its rows', and any other
key closes it before the key listener acts. It closes on a press outside
it, so a rail popover opening closes it; opening it closes the popover and
the search list.

**Changing trees.** Ids are per tree (`gen:seq`), so a shape can hold
several trees' folds and hides; a tree shows only its own. A tree the shape
hasn't met gets, for each node it doesn't name, the state the stored shape
gives it ([Saved views](#saved-views)), else its first folds (below);
looking at an older tree's segment and back keeps every fold and the
history. A *different* tree arriving live (its JSON unlike the last one
drawn live) starts a new shape and clears the history; a reconnect or
restart with the same tree keeps both.

A new tree's first folds: none when the whole tree fits the visible canvas
at a scale that keeps names readable (11 px of 14), otherwise every SubTree,
nested ones included (horizontal layout: only the innermost ones).

**V** ("What ran") folds the tree down to what ran in the zoomed-in strip's
window (live the last window, else the one round the cursor). Ran is any
status but IDLE at some point of the window: the state at `t0` (or at the
segment's kept start for an earlier `t0`) plus every record in `(t0, t1]` to
a status other than IDLE, over the drawn tree's segments in the window. The
nodes that ran and their ancestors are open, every other container folded
(the root too, when nothing ran). V refits the camera once; a second press
with the same window changes nothing. Without a recording, ran is every uid
shown not idle since the tree was drawn.

### Saved views

A **view** is a saved shape, by name. app.js's state is the shape plus the
views of the drawn tree's main tree and the one chosen (`focus.js`'s
`{shape, views, active}`); the views strip (`focusbar.js`) paints it (All,
a tag per view, a rule, Save) and reports what the reader asks for. Every
view action is one `commit()`, like a fold: **choose** (every node of the
tree as the view says), **Save** (the shape as a new view, `View N`, chosen;
the name typed in the field it opens is part of the same step),
**Update** (the chosen view takes the shape), **Rename** and **Delete**
(the chosen one deleted: every node shown, the folds kept, none chosen).
So Ctrl+Z undoes them as it undoes a fold, and a step is a whole state.
A view is `edited` while the shape shows the tree otherwise than it does,
and Save is greyed, "Same as X", while the shape is a view's or All's
(`Focus.edited`, `Focus.sameAs`). All is a built-in view: every node shown
and every fold open. Delete says so in a banner whose Undo is the undo of
that step; the next change or tree takes the banner down, so its Undo
never undoes anything else.

**Name paths.** Ids and uids change with every tree a robot loads, so a
view names its nodes by **name path** (`namepath.js`): the names from the
root, `barista/Brew/brew/Rinse`, a name a sibling before it already has
numbered `~2`. A view holds three lists of paths: the hidden nodes, the
folded containers and the open ones. A path matches the node that has it,
else the one node with its last name if only one has it (a node moved
under another parent), unless the view names that node by its own path;
otherwise it matches nothing, and is skipped: never a guess, never a
"missing". So a view follows names: a renamed node is another node to it.
A node a view names nothing of (new in this tree) is shown, and a
container folded as a new tree's first folds would fold it.

**Storage.** `localStorage["klein.views.<main tree ID>"]` (the root's
`root_tree_id`) holds the views, the one chosen and the shape, by name
path (`Focus.toStorage`): written on every change, read whenever a tree is
drawn, live or by the cursor, which only reads. A tree of another main tree
shows its own views; a robot's edited tree keeps its main tree's. Storing
keeps the stored paths that match nothing in the tree drawn now (an Update
or a hide while the robot runs a tree that lacks a node never drops it),
and a step undone while another main tree is drawn puts its views back in
that tree's store. On a reload the live tree gets the stored shape back.

### Selection

One selection for the whole page (`docs/ui-rules.md` §5): nothing, a node or
a key. The store is `selection.js`; app.js holds the one instance, paints it
everywhere on every render, and connects every view to one set of gestures.

- **Click and double-click.** A click selects and remembers what it
  replaced; a double-click on a container folds or unfolds it and puts that
  back, so it never changes the selection. A press that moves more than 3 px
  is a drag.
- **Revealing, once.** Selecting a node reveals it in the view shown: it
  shows if hidden and its folded ancestors unfold (one undo step,
  [What the tree shows](#what-the-tree-shows)), then in the
  Tree view the camera pans the least that puts its card in view, at the
  same zoom; in the Timeline view its row scrolls into view, the camera left
  be. Selecting a key reveals nothing on the canvas; in the Timeline view
  its board's row unfolds. Switching views reveals the selection by camera
  and scroll alone, folding nothing.
- **The inspector** shows the selection; for a node its ports with the value
  each `{key}` holds at the moment shown, read through the node's binding, so
  stepping to a failure shows what the node saw then. It is built from one
  table of sections per kind of subject (`sections.js`, pure): each section
  computes plain data from the world app.js gives once per render (the
  recording, the cursor, the window, the boards, the state) and the subject,
  and writes its markup; `inspector.js` keeps the header and one `<section>`
  per entry in a body that scrolls, repainting a section only when its data
  changed. `facts.js` stays the raw analysis under it; the words are the
  sections'.
- **`[` and `]`** step the cursor, paused, to the selection's previous or
  next change in the shown segment. A node's change is a record that changed
  its state (an IDLE on an idle node changes nothing); the cursor pauses just
  past it. A key's is its last change before the time shown, or its first
  after it, in the segment's track (a value at or before the track's start
  is no change); the cursor pauses at that time. They stop at the segment's
  ends.
- **Time and trees.** Scrubbing, playing and going live keep the selection.
  A new tree drops it, and so does a fold, S, H, V or an undo that hides
  the selected node. A failure's node in another tree run waits for its
  tree (`selection.defer`): the next render selects it once it has drawn
  that tree, or drops it.

### Theming

Two themes, Dim (dark, the default) and Crisp (light), are the token blocks
in `css/styles.css` (`docs/ui-rules.md` §2); every other rule names a token
(the components' stylesheets, one per area in `css/`, are linked by
`index.html` after it, in cascade order: no build step, no `@import`), and
`scripts/check.py` fails on a colour literal anywhere else. A script in
`index.html`'s `<head>` sets `<html data-theme>` from `localStorage` before
the first paint, so the other theme never flashes; for Auto it leaves it
off, so the stylesheet alone follows the system.

## The rail

The rail (`rail.js`) holds the two views' icons, the Blackboard panel's
toggle, the recorder, the key sheet and the settings. The view icons only
switch views; the toggle (and B) folds the sidebar, and its pressed state
follows every fold through `splits.js`'s `folded` hook. Kept choices go
through `ui.js`, which falls back to the default when `localStorage` is
missing or throws.

### Views

The **Tree view** (the Blackboard panel and the canvas) and the **Timeline
view** (the Log and the tree map over the Timeline); which is shown is
`views.js`'s. The hidden view is laid out but `visibility: hidden`, so the
canvas keeps measuring a tree drawn meanwhile and the Log keeps its scroll.

### The key sheet and the settings

The key sheet is the only place that lists the keys and is built from
`keys.js`'s table, so it cannot drift from them. The settings are Theme
(Auto unless one is stored) and Layout (the tree's orientation, Horizontal
unless one is stored).

### The recorder

The recorder (`recorder.js`) is a mark and Save; its state (`on`,
`offline`, `off`, `file`) comes from the mirror, the `robot` frame's
`recording` and whether the robot is reachable. **Save** fetches `/log.zip`
and saves it under the gateway's name: one download, so no "download
multiple files" prompt. With no klein to ask (a recorded stream played
back) it is off, its tooltip "Save needs klein running".

## The sidebar

The Tree view's Blackboard panel (`blackboard.js`, its pane `splits.js`'s):
a group per board, in tree order. Its width, `--sidebar-width`, also drives
the banner stack and the past's edge in CSS, and the camera's viewport;
folding it nudges the camera by half the change so the tree stays centred.
The inspector's left edge (`--inspector-width`, one width for both views)
and the Timeline view's two splitters are the same `pane(...)` from
`ui.js`; the inspector's width drives the zoom buttons and the tree map in
CSS and the camera's viewport, and its strip repaints when it resizes. The
Log's limit leaves the map pane 160 px of map beside it however wide it is.

## The bar and strips

The bar (`bar.js`; `docs/ui-rules.md` §7.8) is one row in both views: the
transport, the live box, `− 30 s +` and the long strip; in the Tree view the
zoomed-in strip is above it. Fixed widths, so nothing moves between modes.
There is no clock: the cursor flag says the time shown.

- **The transport**'s steps go to the previous/next row of the Log as
  filtered, in either view (the rule of ↑/↓, see [The Timeline
  view](#the-timeline-view)). Playing that reaches the head goes live. Live,
  pause pauses at the moment shown, so the cards, blackboard and time stay
  put: at the head seq with `t` the shown time as last painted.
- **The failure buttons** are always there, off with no failure that way,
  so nothing shifts; each tooltip counts the failure it goes to ("Previous
  failure, 2 of 3"). A step, in (segment, seq) order, pauses just after the
  root's failing record and selects the failure's node. An opened file
  counts only its own failures. See [Failures](#failures).
- **The live box** is the mode (`KleinView.frame`'s `mode`) and the way out
  of it:

  | Mode | When | The live box | Cursor flag |
  |---|---|---|---|
  | `live` | the cursor is live and klein and the robot are reachable | `● Live` | none |
  | `past` | the cursor isn't live (paused or playing), even with the robot gone | **Go live** | `2:21.5` |
  | `offline` | the cursor is live and klein or the robot is unreachable | `Offline` | none |
  | `file` | an opened file, wherever its cursor is | `● End` at its end, else **Go to end** | `0:12.4` |

  Offline, app.js renders once a second so the strips run on to now.
- **The cursor flag** is the moment shown, elapsed since `rec.tOrigin`,
  among the tick labels, so it never covers a pin. `KleinView.flagPlace`
  puts it right of the cursor, flipped where it would pass the row's end.
- **`− 30 s +`** is the window's length (its ladder and typed forms:
  `KleinWindow.parseSpan`, docs/ui-rules.md §7.8).
- **The long strip** (`KleinWindow.longStrip`): while the recording,
  `rec.tMin` (the oldest kept moment) to now (an opened file: its first
  timestamp to its end), is at most 8 windows long, and always for an
  opened file, it shows all of it (`fits`); longer, it shows 8 windows, the
  window's place on the strip being its place in the recording, so the box
  sweeps it from end to end as a minimap's does. A scrub holds it still. Its
  box is the Timeline's window; under it, while the pointer is over it, a
  scrollbar for the whole recording (`stripWindow` is `longStrip` read
  backwards).
- **On each strip:** the density, kept transitions per column on a grid of
  whole µs (so a column keeps its count as the strip scrolls), log-scaled;
  gaps hatched; a tab numbered 2, 3, … where each tree run after the first
  starts; a red pin per failure; the cursor's line.
- **The tooltip** (`KleinWords.stripTip`) states the stretch under the
  pointer (a 50th of the bar's strip, a 25th of the zoomed-in one, on a grid
  from the strip's start): elapsed time, then wall-clock range, then its
  facts: `2:20.0 – 2:21.2 · 10:28:06.7 – 10:28:07.9 · 49 transitions · 4
  failures: navigate, fetchSteps` (the failures' pin nodes, three names at
  most), or `· Not recorded`, `· Offline`; over a run tab, `Tree reloaded ·
  PatrolTree · 2:20.0 · 10:28:06.7`. The long strip's adds the length from
  the session's start to the head: `· 4:32.0 recorded`.

### Failures

A failure is one failed run of a segment's root: a kept record of the root
node (the layout tree's top) going to FAILURE. `KleinRecording.failures(rec)`
lists them oldest first as `{t, segId, seq, uid}`: `t` the record's time,
`seq` the cursor just past it (where a step pauses), and `uid` the node its
pin stands for:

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

The records are read as they arrive, so each render reads only what came
since; a cause is read again only when eviction takes a record its reading
went through. A leaf failing while the root carries on (a Fallback trying
its next child) is no failure.

## The Timeline view

The Log (top left) and the tree map (top right) over the Timeline. The
search field filters the rows and the Log ([Search](#search)).

- **The window** (`window.js`) is shared by the Timeline, both strips and
  the inspector, and its rules run on every render, whichever view is
  shown. It is 30 s by default (an opened file shorter than that opens
  fitted to its length, once); − and + step it along 200 µs, 500 µs, 1 ms …
  10 s (1-2-5), 20 s, 30 s, 1, 2, 5, 10, 20, 30 min and 1 h, keeping the
  head at the right edge while following live, else the playhead in place
  when it is in view, else the middle. It never runs past the head (or a
  paused cursor past it: live shows a blackboard sample newer than the head,
  and a tree swap can start the next segment before it), nor
  before the oldest record once the recording is longer than it. Live, one
  longer than the recording ends at the head, so now is at the axis's right
  end from a session's first second. While live it follows the head, until
  you pan or zoom it off the head (back onto the head, or back to live,
  follows again). Paused, it holds still: the window remembers where its
  right end was at the pause (the head it followed, else the head then),
  and a window longer than the recording ends no earlier than that, so new
  records arrive off its right edge; it pans and zooms right up to the head
  and left down to that pause point (or to the oldest record, for a window
  shorter than the recording at the pause). **R** zooms to fit: everything
  kept, `rec.tMin` to the head, within 200 µs and 1 h; while live it then
  follows the head at that length. A cursor moved elsewhere (a Log row, a
  step, a failure) that leaves the window brings the window along with the
  cursor two thirds into it, so what led up to it shows; playing, the
  window re-centres on the cursor. A scrub holds it still.
- **The Log** lists one row per retained transition in the window (the
  filtered list's rows whose time lies in it), oldest first; its header
  counts them. Columns: time, the new status's mark, node, change. Time is
  elapsed since the session's start to the ms (`2:20.603`), so a row's time
  never changes; the absolute time is its tooltip. The change reads
  `Idle → Running`: `from` is the node's state just before the record, so an
  "IDLE after X" reads `Idle`. The first row of a segment after another has
  a dashed top edge and a note, `new tree` (another layout) or `resumed`
  (the same tree after an outage or an overflow). The node's subtree and
  `#uid` are its tooltip. The cursor's row and the selected node's rows are
  marked apart; they can differ. With no row: `No matches` (filtered) or
  `Nothing recorded`.
- **Hidden nodes** ([What the tree shows](#what-the-tree-shows)): the Log
  leaves out the rows of the nodes the drawn tree's pills hide, in the
  segments of that layout only (`logRows`' `hidden`; another tree's
  segments keep every row), and its header says how many of the window's
  rows it left out, faint after the count (`13  201 hidden`). The steps
  (↑/↓, the transport) walk what it lists.
- **The Log's rows** are listed again from the mirror whenever records
  arrive, eviction drops some, the filter changes or other nodes are
  hidden, so an evicted row is never shown. Scrolled up, the top row
  stays at the top; if eviction dropped it, or the window moved past it,
  the list shows its top (`anchorAfter`). Only the rows in view exist, and
  past 10M px (browsers cap an element's height) the scroll range maps
  linearly onto the rows.
- **Dropped history.** Once eviction has dropped transitions, the Log's
  first line reads "Transitions older than the kept 10 min were dropped",
  with the span actually kept.
- **The shared cursor.** Clicking a Log row selects its node and pauses the
  cursor just after that transition, at `(seg, seq + 1)`. When eviction
  drops the moment shown, the cursor pauses just after the oldest kept
  record and a banner says so. **↑/↓** (as ←/→ and the bar's steps) step to
  the previous/next row as listed: with no filter consecutive seqs, across
  segment boundaries; with one, the previous/next matching transition. They
  walk the whole filtered list, not only the window's rows. From live, ↑
  takes the newest row; at either end the cursor stays (and the key is
  still taken, so holding it doesn't scroll the page).
- **The Timeline** has a row per node of the cursor's segment's tree, in
  tree order, under a time axis.
  - **Sections.** One per subtree: the root opens the main tree's (its
    header reads the root node's name) and every SubTree node its own,
    nested where it occurs. A header carries small red marks for every
    FAILURE inside its section.
  - **Keys.** Each blackboard key the shown segment has recorded is a row
    under the node that opens its board, one level deeper. Its lane is a
    step line (`keyLane`: the value at the window's start, or from the
    blackboard's first sample when the window opens before it, which is
    drawn but not counted as a change, and each change inside it): numbers
    at their level between the window's least and most
    (`KleinView.keyLevels`), anything else flat; unset stretches are blank,
    a removal a hollow dot; more than one change per 4 px draws the line
    alone.
  - **Folds and pills** ([What the tree shows](#what-the-tree-shows)): the
    rows draw the shown tree. A folded row carries small grey marks where a
    node under it changed, and hides its keys too. A pill is one row where
    its nodes would be: its ringed `⋯ N` and their names, its lane the
    changes and failures of the nodes it hides; its click shows them.
  - **Filter.** The filter keeps the rows the Log keeps (so no pill), and
    keys by name; sections around them stay as dimmed context headers.
  - **Bars** (`timelineWindow`, `timelineMarks`), over the window, for
    every segment of the drawn tree in it (a resume after an outage is the
    same tree): a soft bar per RUNNING span, filled in the colour of the
    outcome that ended it (SUCCESS, FAILURE, SKIPPED; Running's when still
    running or halted), capped by a 3 px mark in that outcome's colour, and
    a single 3 px mark for an outcome reached in the tick it started. Shapes
    on the same pixel are drawn once. The root's runs are bands, numbered
    on the axis (`runNumber`: counted from the first run the page saw in the
    segment's tree run, so a restart or a resume goes on counting, eviction
    keeping the count; no number before the first run seen, nor closer than
    36 px to the last). Gaps and stretches where the robot ran another tree
    (`tree: PatrolTree`; a later run of the same XML is a new layout too,
    "Earlier run of …") are hatched bands over every row.
  - **At most 20,000 records** in the window get bars
    (`MAX_WINDOW_RECORDS`); more shows "Zoom in to see bars: N transitions
    in this window…". Following live, a rebuild waits at least 8× the last
    one's cost, so a busy window steps rather than taking the main thread.
  - **The playhead** pauses the cursor at a time to the µs,
    `pause(seg, seqAtTime(seg, t), t)`, so it stays under the pointer
    between transitions.
- **The tree map** draws the same shown tree as a dot per node: a folded
  dot carries its `+N`, a pill is a small `⋯ N` where its dots would be;
  both ringed and titled by `foldSummary`, and their click folds or shows
  as the canvas's. The uids under a fold or in a pill stand in on it, for
  a hover, a key's writers and readers and the running path (lit into a
  pill while a node in it runs). It is laid out again for each new shown
  tree (every change of the shape) and size, never as the robot runs.

## Keys

One table (`keys.js`, pure) and one `keydown` listener (app.js) for the whole
page. Each key does what its button does; the key sheet lists them. An open
menu (`menu.js`) is asked first: its own keys are its, any other closes
it and goes on.

**Esc** runs an ordered list of steps and stops at the first that acts:
close the menu, the open popover or the search list; clear the search query and leave
its field; clear the selection; go live.

**Which presses count** (`chord`): matched on `event.key`. Ctrl/Cmd and Alt
leave a press to the browser (Ctrl+R reloads, Alt+← goes Back), except on a
symbol (`\ / ? [ ]`, a printed character that is not a letter), which counts
as typed whatever Shift or AltGr the layout needs (Windows reports AltGr as
Ctrl+Alt). On a letter (either case, so caps lock doesn't matter) or a named
key, Shift makes a press of its own (Shift+← and Shift+→ step failures).
Ctrl/Cmd+F (search), Ctrl/Cmd+Z (undo), Shift+Ctrl/Cmd+Z and Ctrl+Y (redo)
are the modified letters the page takes; Cmd+Y is the browser's.

A text field keeps every key, Ctrl+Z its own undo; the search field all but
its own presses and Esc (`focusKind` in `ui.js`). A press that acted is `preventDefault`ed; one
with nothing to do is left to the browser. ←/↑ at the first Log row and →/↓
at the last count as acted, so holding an arrow doesn't scroll the Log.

## Search

One field, top right in both views (`find.js`), one query shared by the
views; what it finds is `search.js` (pure), with no runtime library.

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
- **Tree view** (placeholder `Search`): the drawn tree's nodes by name
  (else by type, at 0.85 of the score), ranked by score with ties in tree
  order, then a `Keys` group of the keys shown in the Blackboard panel
  (none with a status prefix). ↑ / ↓ preview a result without selecting or
  unfolding; Enter commits it (selects and reveals it) and leaves the field,
  like vim's `/`, so **n / N** step on and back at once. **Typing never
  unfolds**: a folded card hiding matches marks its `+N` instead.
- **Timeline view** (placeholder `Filter`): the same query filters the
  Timeline's rows and the Log's (`KleinSearch.nameFilter`): a node is kept
  when its name or its subtree's name matches every word. `door` matches the
  `DoorClosed` subtree's rows and `IsDoorClosed`, `dc` both too, `Door`
  only names with that capital. One matcher in both views, so one query
  means one thing; a status prefix filters nothing here (a list that changed
  with the cursor would move under the reader).

## Banners

A banner is only for a one-off event that needs a reaction (rules §8.3); a
persistent state is the bar's mode: a link down is Offline, not a banner.
Until a tree is drawn the canvas shows one muted line instead: `Waiting for
robot · tcp://127.0.0.1:1667`, or `Waiting for klein · host:port`. Banners
are one stack, each addressed by a key so news about the same thing
replaces it (`banners.js`). An error ("Save failed") stays until dismissed;
information ("New behaviour tree loaded", "Saved klein_….zip", the cursor
moved off a dropped moment) fades. A banner may carry one action, a text
button before its ✕: the Delete banner's Undo. The stack sits below the
views strip's band.

## The camera

`R` fits the whole tree. `F` frames the running frontier: every RUNNING node
with no RUNNING node below it. Parents like `Sequence` are RUNNING whenever a
child is, so only the frontier tells you what the robot is actually doing. A
`Parallel` can have several, so `F` frames all of them. `V` folds to what
ran ([What the tree shows](#what-the-tree-shows)).

Every camera move aims at the part of the canvas you can see
(`visibleViewport()`): beside the sidebar and the inspector, above the bar,
and below a strip always kept clear for one banner, so a banner coming or
going doesn't move the camera.

`R` fits the whole unfolded tree, never past 1:1, and sets the zoom floor to
the smaller of 0.1 and that fit, so any tree fits. The frontier is computed
from the displayed state (so it follows the cursor) over the full hierarchy,
so it finds nodes inside folds. `F` opens no fold: a folded card (in the
Timeline view, a folded row) stands for the frontier inside it. Framing only
zooms out. With nothing running, `F` frames the last frontier, so a finished
tree shows where it ended; if nothing has run, `F` is `R`.

## Module design

The rules new code follows, in Python and in the dashboard:
- **Deep modules, narrow interfaces.** A module hides real work behind a few
  exports: a caller needs its header, not its body. A wrapper that only
  passes calls on, an export only the module itself uses, and an internal a
  caller has to know about are each a sign the line is in the wrong place.
- **One job a module.** Its header's first clause says what that is. Code
  goes into the module whose job it is; a module doing two jobs, or grown
  well past its peers, is split along the seam between them, not by size.
- **Pure logic in pure modules.** What can be decided without the DOM, a
  socket or a clock lives in a module that has none (the headers say so),
  takes its inputs as arguments, and is tested in milliseconds. The DOM and
  socket modules stay thin around it.
- **One direction.** `app.js` connects the feature modules through hooks;
  they don't import each other; the pure models import nothing with a DOM.
  In Python the gateway composes the link, the recorder and the routes the
  same way.
- **Add an interface last.** A new export, hook or option is added when a
  caller needs it, not before, shaped by what its callers ask, not by what
  the module happens to hold.

A design that follows these is also the one that is cheap to test
([testing.md](testing.md), "What a test is worth").

## Development

[`klein/mock_robot.py`](../klein/mock_robot.py) (`klein-bt-mock`) is a fake
publisher built on the same protocol module, so the whole pipeline runs with
no C++. Its default tree, a robot barista
([`klein/mock_barista.py`](../klein/mock_barista.py)), ticks as BT.CPP does:
a node that finishes resets its children, so they read "was Success" / "was
Failure". `--switch-every` swaps between `--tree crossdoor` and `patrol`
with a fresh UUID each time. `handle()` answers one request with no socket,
so each request type is tested in-process.

The tests, their tiers and the harness are described in
[testing.md](testing.md).

## The demo

The demo page on GitHub Pages is the dashboard itself with no klein: a
static copy of `klein/static/` playing a recorded session of the barista
mock. [`scripts/make_demo.py`](../scripts/make_demo.py) builds it, and
`.github/workflows/pages.yml` publishes it on every push to `main`.

The generator runs the mock and the gateway in one process with no sockets
and a made-up clock: the mock answers through `handle()` as the gateway's
`link=`, the gateway's `clock=` and `broadcast=` take the clock and collect
the frames, and `poll_status()` / `poll_blackboard()` are one poll each of
its two pollers. A dashboard connects after 100 s (so the demo opens with
history, a failed order in it) and what it is sent over the next 120 s is
written, each frame with its time, to `stream.bin`
(`klein.streaming.encode_stream`, which documents the format), without the
10 Hz `status` frames a dashboard showing a recording never reads (95 % of
the bytes). The `robot` frame names the demo, not a robot address, and the
tab is titled "klein demo". The clock, the robot's wall time and the session id are fixed,
so two builds are the same bytes.

In the page, `replay.js` fetches the stream by a relative URL (every path
in `index.html` is relative, so the site works under `/klein-bt/`) and
hands the frames over as they fall due. At the end it starts over as a
restarted klein would: `opened()` again and the `rec` frame under a new
session, so the mirror is replaced and a paused cursor goes live, the path
a real gateway restart takes. Shifting the times to append each lap as a
robot restart would mean rewriting every frame.

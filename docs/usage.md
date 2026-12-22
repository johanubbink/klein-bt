# Using klein

## Flags

<!-- gen:cli-flags -->
| Flag | Default | Meaning |
| --- | --- | --- |
| `--robot-host` | `127.0.0.1` | IP address of the robot |
| `--robot-port` | `1667` | the robot's Groot2 publisher port |
| `--host` | `127.0.0.1` | interface to serve the dashboard on; 0.0.0.0 lets other machines open it, with no password |
| `--port` | `8080` | port for the klein dashboard + telemetry server |
| `--no-browser` |  | do not auto-open the system browser |
| `--record-buffer DURATION` | `10m` | how much recent history to record, e.g. 90s, 30m, 1h; 0 turns recording off and polls the robot only while a dashboard is open |
| `--debug` |  | serve a read-only JSON dump of the recording at /debug/state |
| `--open-log FILE.btlog` |  | show a saved FileLogger2 recording (and its FILE.bb.jsonl blackboard, if present) instead of a robot |
<!-- /gen:cli-flags -->

klein opens `http://localhost:8080` for you. You can start it before the robot
is up; it keeps retrying until the robot appears. If the robot loads a
different tree, the dashboard switches to it by itself.

### Watching from another machine

By default only this machine can open the dashboard. To watch from another
computer (klein on the robot, the browser on your laptop), pass
`--host 0.0.0.0` and open `http://<this machine's address>:8080` there.
There is no password: anyone who can reach that port sees the live tree and
blackboard values and can download the recording. Do this only on a network
you trust, or use an SSH tunnel instead
(`ssh -L 8080:localhost:8080 robot`, then `http://localhost:8080`).

## The Tree view

![klein's Tree view: a CrossDoor tree paused on PickLock's failure, the Blackboard on the left, the inspector on the right, and the bar's strips below](../assets/klein-tree.png)

- Each card's outline and mark show its status: green Success, amber
  Running (the mark turns while live), red Failure, grey Idle.
- Scroll to pan (Shift+scroll sideways), Ctrl+scroll or pinch to zoom, and
  drag to pan. Double-click a node, or click the `−` under it, to fold or
  unfold its children; a folded node shows `+N` for what it hides. A tree
  that fits opens unfolded, a bigger one with its subtrees folded. The
  edges to the running nodes light up.
- Click a node to select it: the inspector on the right shows its path, its
  activity over the window (a click on it goes to that moment) and its
  ports, with the blackboard value each `{key}` holds at the moment shown.
  Click a blackboard key to select it instead: the inspector shows its
  value, its board and the nodes that write and read it. `[` and `]` step
  to the selection's previous and next change. Drag the inspector's left
  edge to widen it; a double-click sets it back. Click the background, or
  press Esc, to clear the selection. Press `/` to search for a node or key
  by name.
- Press `R` to see the whole tree again, or `F` to jump to whatever is
  running. `V` folds the tree down to the part that ran in the zoomed-in
  strip's window.
- With a node selected, `H` hides it and `S` (Solo) hides everything beside
  its path (also the inspector's buttons, and a right-click on any node:
  its menu, wherever it is shown). Hidden siblings show as one `⋯ N`
  pill: click it to show them again, or click **All**, top left, to show
  every node and open every fold. The Timeline view shows the same: a pill
  is one row and one pill on the tree map, and the Log leaves out the hidden
  nodes' rows. `Ctrl+Z` undoes any of these, and V.
- **Save**, top left beside All, keeps what the tree shows (its folds and
  hidden nodes) as a view: name it in place, and click its name later to
  show the tree that way again. Once you change something the view reads
  `edited`; right-click it to Update it, Rename it or Delete it (the
  banner's Undo brings it back). klein keeps the views per tree, by the
  main tree's ID, in your browser, and names nodes by their names, so a
  view still applies after the robot loads an edited tree: a node it no
  longer finds is skipped. The tree as you left it also comes back on a
  reload.
- The rail on the left switches between the **Tree** and the **Timeline**
  (or press `1` and `2`); the selection and the moment you look at stay.
  Its `?` lists every key, and its settings choose the theme (Auto, Light,
  Dark) and the tree's layout: Horizontal (the default, growing left to
  right) or Vertical (growing down).
- The **Blackboard** panel shows every subtree's values. A value that just
  changed gets a thin blue edge that fades; a key that changes all the time
  (a position, a counter) gets a steady dim edge instead. Hover a board to
  find its node in the tree. See [blackboards.md](blackboards.md) for how
  values are shown.
- Hover a key to see which nodes use it: writers outlined solid, readers
  dashed. Hover a node to ring its keys.
- Drag the side panel's right edge to resize it, or fold it away with the
  `{ }` icon in the rail or `B` (or by double-clicking the edge).
  klein remembers both.

## Record, rewind and replay

klein records everything the robot does (BehaviorTree.CPP 4.3.3 or newer),
blackboard included, and keeps the last 10 minutes. Change that with
`--record-buffer` (`30m`, `1h`, or `0` to turn recording off). Don't log
from Groot2 against the same robot at the same time: each would get only
some of the transitions.

The bar along the bottom shows the recording, in both views:

- The buttons on the left go to the oldest moment kept, step to the
  previous or next failure (red) or transition, and play at 1×. While live,
  the play button reads pause: press it to freeze the tree and the
  blackboard right where they are.
- Beside them, **● Live** says you are live. In the past **Go live** takes
  its place and takes you back; the view gets a thin blue frame and a flag
  on the cursor gives its time, counting up from when klein started
  recording (`2:21.5`; hover it for the time of day). The robot gone reads
  **Offline**; an opened file shows **Go to end**, or **● End** at its end.
- `− 30 s +` sets the window: how much the zoomed-in strip, the Timeline,
  the Log and the inspector show (type a length, or step it).
- The strip to the right shows the whole recording: its waveform shows how
  busy the robot was, red pins are failures, hatched stretches are outages,
  and its box is the window. Click or drag it to go to that moment.
- The keys work wherever the focus is (except in a text field); `?` lists
  them all.

The recorder sits in the rail, above `?`: a dot and how much is kept, and
**Save**, which downloads one `.zip` with a `.btlog` per tree run (Groot2
opens these) and its blackboard in a `.bb.jsonl` beside it.

## The Timeline view

![klein's Timeline view: the Log and the tree map on top, each node's and key's activity over the window below, and the bar](../assets/klein-timeline.png)

- **Timeline**, along the bottom: each node's running time as bars, so
  every retry shows, and each blackboard key's value under its board's
  node. Drag the playhead to go back in time.
- **Log**, top left: every transition in the window. Click a row to select
  its node and see the tree and blackboard at that moment.
- The **tree map**, top right: every node's status at that moment; click a
  dot to select it. The search field above it filters the rows and the Log
  to the nodes and subtrees you name.
- Drag the splitters to share the room; klein remembers them.

## Opening a saved recording

`klein-bt --open-log FILE.btlog` shows a saved recording without a robot,
in the same views. It opens paused at its start, ready to play, and End
takes you to its end. Unzip a saved `.zip` first; the `.bb.jsonl` beside
the file brings its blackboard along.

## The mock robot

`klein-bt-mock` runs a robot barista: 76 nodes, seven subtrees, orders that
fail now and then. `--tree crossdoor` publishes BehaviorTree.CPP's t11
CrossDoor tree instead, `--tree nested` a tree with a subtree inside a
subtree, and `--switch-every 200` swaps between two trees every 20 seconds
or so. `--variants` publishes edits of the barista in turn (a node renamed,
removed, added or moved, two subtrees reordered, a third Rinse, every uid
renumbered, then CrossDoor), each on the next swap: `--switch-every`, or
`kill -USR1` the mock.

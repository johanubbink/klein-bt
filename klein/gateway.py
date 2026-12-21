"""klein.gateway — ZeroMQ→WebSocket telemetry gateway for BehaviorTree.CPP v4.

klein connects to a running BehaviorTree.CPP robot node exposing the Groot2
publisher protocol (a ``ZMQ_REP`` socket, default port 1667) over one
``RobotLink``, performs the FULLTREE handshake, unrolls nested subtrees into a
single tree (klein/layout.py), and then streams 10 Hz status telemetry — plus
2 Hz blackboard values, one board per subtree — to browser dashboards over
WebSockets. A robot that loads a *different* tree is noticed on the next
poll, from the tree UUID every reply carries, and the handshake is re-run.
Unless ``--record-buffer 0``, a ``Recorder`` (klein/recorder.py) also drains
every transition the robot reports, after each status poll, into an
in-memory ``Recording`` (see docs/architecture.md, "Recording").

Everything the browser needs is served from a **single port** (``--port``):

* plain HTTP (``Routes``, klein/routes.py) for every file in ``static/``:
  ``index.html`` (also ``/``) loads the bundled D3.js and ``app.js``, a native
  ES module that imports the rest of the dashboard; and, while recording, the
  recorded tree runs as downloads: ``/log/runs``, ``/log.btlog?run=N``,
  ``/log.bb.jsonl?run=N``, and all of them in one ``/log.zip`` (the Save
  button), and
* a WebSocket endpoint (``/ws``) that pushes the unrolled tree layout on connect
  and then broadcasts live status and blackboard frames — and, while recording,
  streams the recording itself (``klein/streaming.py``).

``open_file`` shows a saved recording instead, with no robot: the file
(and its ``FILE.bb.jsonl`` blackboard sidecar, if present) is loaded into the
same ``Recording`` and streamed exactly as a live one.

Serving both from one origin means the dashboard just opens
``ws://<same-host:port>/ws`` — no port to configure, inject, or firewall twice.

The browser can only speak HTTP/WebSocket — never ZeroMQ — so klein is the
translator between the robot's REQ/REP world and the browser's push world.
"""

import asyncio
import json
import logging
import socket
import sys
import time
import webbrowser
import xml.etree.ElementTree as ET
from pathlib import Path

import websockets

from .groot2_protocol import (REQ_BLACKBOARD, REQ_FULLTREE, REQ_STATUS, parse_blackboard,
                              parse_status)
from .btlog import BtlogError, first_blackboard, load_btlog, read_btlog
from .layout import parse_layout
from .recorder import Recorder
from .recording import BlackboardDiff
from .robot_link import REQUEST_TIMEOUT, RobotLink, RobotRefused, RobotTimeout, tree_changed
from .routes import STATIC_DIR, Routes, is_loopback
from .streaming import Streamer

# Timeouts / cadence
# 10 Hz status poll. Read on every poll: the tests set it lower, since the mock
# steps once per STATUS and so runs its missions and swaps faster. Not a flag.
POLL_INTERVAL = 0.1
BLACKBOARD_POLL_INTERVAL = 0.5  # 2 Hz blackboard poll — values change slower than status
LAYOUT_RETRY_MAX = 5.0          # cap on handshake retry backoff


class LiveBlackboard:
    """One tree's live blackboard, as dashboards are sent it: a full snapshot
    first (and to each dashboard that connects), then each poll's changes."""

    def __init__(self):
        self._diff = BlackboardDiff()
        self.values = {}            # board -> {key: value}, each value as received
        self.t = None               # the newest sample, klein's clock in µs

    def update(self, t, boards):
        """Take one ``{board: {key: value}}`` sample. Returns the frame to
        broadcast: the snapshot for the first, else a ``blackboard_changes``
        frame, sent even when empty: its ``t`` moves the dashboard's panel on,
        so a mark ages out while no value changes (without a recording)."""
        first = self.t is None
        self.t = t
        new_boards = [board for board in boards if board not in self.values]
        for board in new_boards:
            self.values[board] = {}
        changes, removed = [], []
        for board, key, text in self._diff.update(boards):
            if text is None:
                del self.values[board][key]
                removed.append([board, key])
            else:
                self.values[board][key] = boards[board][key]
                changes.append([board, key, boards[board][key]])
        if first:
            return self.snapshot()
        return json.dumps({"type": "blackboard_changes", "t": t, "changes": changes,
                           "removed": removed, "boards": new_boards})

    def snapshot(self):
        """Every current value as one ``blackboard`` frame, or None before the first sample."""
        if self.t is None:
            return None
        return json.dumps({"type": "blackboard", "t": self.t, "data": self.values})


class KleinGateway:
    """Bridges the robot's ZeroMQ REQ/REP channel to browser WebSockets, and
    serves the dashboard + telemetry from a single HTTP/WebSocket port."""

    def __init__(self, robot_host, robot_port, port, recording=None, debug=False, link=None,
                 host="127.0.0.1", clock=time.monotonic, broadcast=None):
        self.robot_endpoint = f"tcp://{robot_host}:{robot_port}"
        self.host = host        # the dashboard's interface: loopback unless --host says so
        self.port = port
        # The robot's REQ socket (klein/robot_link.py); the tests pass a fake.
        # REQUEST_TIMEOUT is read here, not at import: the UI tests lower it
        # before the CLI builds the gateway.
        self.link = link if link is not None else RobotLink(self.robot_endpoint,
                                                            REQUEST_TIMEOUT)
        # klein's monotonic clock in seconds, and ``broadcast(clients, frame)``,
        # which sends one frame to dashboards (None: ``websockets.broadcast``):
        # scripts/make_demo.py passes a fake clock and collects the frames.
        self._clock = clock
        self._broadcast_frame = broadcast

        # Transition recording (docs/architecture.md, "Recording"). None is
        # --record-buffer 0: no r/t on the wire, and the pollers idle without clients.
        self.recording = recording
        # The session: arm, drain, outages.
        self.recorder = Recorder(recording, self.link, clock=clock)
        # Mirrors the recording into every dashboard (docs/protocol.md,
        # "Streaming the recording"): backfill on connect, then each change.
        self.streamer = (None if recording is None else
                         Streamer(recording, self._send, name=self.robot_endpoint))
        self._file = None                   # the opened .btlog's name: no robot

        # The loaded tree (klein/layout.py), replaced only by a handshake that
        # brings a different XML. The segments recorded under it share it.
        self.tree = None
        self._tree_uuid = None              # publisher UUID the loaded tree came from
        self._blackboard = LiveBlackboard()  # the loaded tree's values, for broadcasts and joiners
        self.clients = set()

        # Robot reachability, mirrored to dashboards so a blank canvas is never
        # ambiguous. Starts "not connected" until the first successful handshake.
        self._robot_connected = False
        self._robot_detail = f"Connecting to robot at {self.robot_endpoint}…"
        self._robot_state_json = None
        self._publish_robot_state()

        # The HTTP side of the port (klein/routes.py): the static files, the
        # recording's downloads and, with --debug, GET /debug/state.
        # Host names it answers to besides localhost and IPs: --host itself,
        # and this machine's names (robot.local) for a dashboard opened by name.
        machine = socket.gethostname()
        self.routes = Routes(STATIC_DIR, recording=lambda: self.recording,
                             debug_state=self.debug_state if debug else None,
                             names=(host, machine, f"{machine}.local", socket.getfqdn()))

    # ------------------------------------------------------------------ #
    # Layout: the FULLTREE handshake (the unrolling is klein/layout.py)
    # ------------------------------------------------------------------ #
    def _layout_frame(self):
        """The ``layout`` frame: the loaded tree, unrolled."""
        return json.dumps({"type": "layout", "data": self.tree.tree})

    def _broadcast_layout(self):
        """Push the loaded tree's layout, then its blackboard snapshot if a
        poll already took one. That poll may have broadcast it during the
        handshake's arm, before this layout, which clears a dashboard's values:
        the changes that follow would then have nothing to apply to."""
        self._broadcast(self._layout_frame())
        snapshot = self._blackboard.snapshot()
        if snapshot is not None:
            self._broadcast(snapshot)

    def _send(self, clients, frame):
        """One pre-serialized frame to ``clients``."""
        (self._broadcast_frame or websockets.broadcast)(clients, frame)

    def _broadcast(self, frame):
        """Send one pre-serialized frame to every dashboard, if any is watching."""
        if self.clients:
            self._send(self.clients, frame)

    def _mark_connected(self):
        """Report the robot reachable. One spelling of the detail string, because
        ``_set_robot_state`` suppresses re-broadcasts by comparing it."""
        self._set_robot_state(True, f"Connected to robot at {self.robot_endpoint}")

    def _set_robot_state(self, connected, detail):
        """Record robot reachability and push it to dashboards on change."""
        self._robot_connected = connected
        self._robot_detail = detail
        self._publish_robot_state()

    @property
    def robot_state(self):
        """The ``robot`` frame's fields: reachability in words and the robot's
        address (the canvas waits for it; none for an opened file), and what
        the dashboard's recorder says about recording: the recorder's
        ``"on"``, ``"off"`` (--record-buffer 0) or ``"unsupported"``, or
        ``"file"`` (an opened file: no robot)."""
        file = self._file is not None
        return {"connected": self._robot_connected, "detail": self._robot_detail,
                "endpoint": "" if file else self.robot_endpoint,
                "recording": "file" if file else self.recorder.state}

    def _publish_robot_state(self):
        """Push the ``robot`` frame to dashboards when it changed.

        The latest frame is cached so a dashboard that connects later is told
        immediately whether the robot is reachable (see ``ws_handler``). Only
        real changes are broadcast, so this is safe to call on the 10 Hz path.
        """
        frame = json.dumps({"type": "robot", **self.robot_state})
        if frame != self._robot_state_json:
            self._robot_state_json = frame
            self._broadcast(frame)

    def _broadcast_notice(self, text):
        """Push a one-off message to dashboards. Never cached, unlike every other
        frame type — see the frame table in docs/architecture.md."""
        self._broadcast(json.dumps({"type": "notice", "text": text}))

    async def _reload_tree(self, why):
        """Re-run the handshake because the tree on the robot may have changed.

        Only ``status_poller`` calls this, and only after its own request has
        released the link's non-reentrant lock, so two handshakes can never
        overlap and this cannot deadlock. ``fetch_layout`` owns the retry and
        backoff; parking here while the robot is away is correct, since every
        status buffer would have to be discarded until the new layout lands.
        """
        print(f"[klein] {why}; re-running the handshake.")
        if await self.fetch_layout():   # False when the tree came back unchanged
            # After the layout, so the canvas has already redrawn by the time the
            # note explains why.
            self._broadcast_notice("New behaviour tree loaded")

    def open_file(self, path):
        """Show a saved ``.btlog`` instead of a robot. Its
        ``<stem>.bb.jsonl`` sidecar beside it, if any, is the blackboard.

        Raises ``OSError``, ``BtlogError`` (not a FileLogger2 file),
        ``ET.ParseError`` or ``ValueError`` (unusable XML or sidecar). Returns
        the bytes of a trailing partial record, which are ignored.
        """
        path = Path(path)
        log = read_btlog(path.read_bytes())
        self.tree = parse_layout(log.xml, 1)
        sidecar = path.with_suffix(".bb.jsonl")
        try:
            text = sidecar.read_text(encoding="utf-8") if sidecar.is_file() else None
            if text is not None:            # its first sample stands in for the first dump
                self.tree = parse_layout(log.xml, 1, boards=first_blackboard(
                    text, self.tree.blackboard_names))
            self.recording = load_btlog(log, self.tree, text)
        except IndexError:                  # a record's uid past the state's end
            raise BtlogError("a record names a node uid the file's tree doesn't have") from None
        except (ValueError, KeyError, TypeError) as exc:     # the sidecar, not UTF-8 or not ours
            raise ValueError(f"{sidecar.name} is not a klein blackboard sidecar ({exc!r})") from exc
        self._file = path.name
        self.streamer = Streamer(self.recording, self._send, source="file", name=path.name)
        self._set_robot_state(False, f"No robot — viewing {path.name}")
        return log.trailing

    async def fetch_layout(self):
        """Handshake with the robot to load the tree, retrying until it works.

        klein may be started before the robot; rather than crash we back off and
        keep trying so the dashboard comes alive as soon as the robot appears.
        Any dashboards already connected are pushed the layout once it loads.

        Returns True when the tree that came back differs from the one already
        loaded, so a caller re-handshaking after a UUID change can tell a real
        swap from a robot that merely restarted with the same tree.
        """
        attempt = 0
        while True:
            attempt += 1
            try:
                reply = await self.link.request(REQ_FULLTREE)
                if not reply.body:
                    raise ValueError("reply carries no tree XML")
                xml_str = reply.body.decode("utf-8", errors="ignore")
                # A restarted robot publishes a fresh UUID even when it is running
                # the very same tree, and re-parsing then would retire every node
                # id and rebuild the identical canvas — a flash reporting nothing.
                changed = self.tree is None or xml_str != self.tree.xml
                if changed:
                    generation = self.tree.generation + 1 if self.tree else 1
                    self.tree = await self._first_dump_layout(
                        parse_layout(xml_str, generation), reply.tree_uuid)
                    self._blackboard = LiveBlackboard()  # the previous tree's values are stale
                # Read from this same reply, so the loaded tree and the UUID the
                # status poller compares against are always one publisher's. After
                # parse_layout, so a parse failure leaves the previous UUID in
                # place and the mismatch keeps driving the retry.
                self._tree_uuid = reply.tree_uuid
                self._mark_connected()
                # Every handshake, the unchanged-XML one too; only replies from
                # the publisher this tree came from are recorded.
                await self.recorder.arm(self.tree, self._tree_uuid)
                # The recorder says whether klein records. After the arm, so that a
                # dashboard told "on" already has the segment it records into,
                # and one told "unsupported" the end of the last one.
                self._publish_robot_state()
                if not changed:
                    print(f"[klein] robot restarted with the same tree "
                          f"({self.tree.node_count} nodes); layout kept.")
                    return False
                print(
                    f"[klein] tree layout loaded from {self.robot_endpoint} "
                    f"({self.tree.node_count} nodes unrolled)."
                )
                if not self.tree.categories:
                    # Once per handshake: otherwise grey nodes read as a klein bug.
                    print(
                        "[klein] robot sent no <TreeNodesModel>; node categories "
                        "fall back to the BehaviorTree.CPP builtin table.",
                        file=sys.stderr,
                    )
                self._broadcast_layout()    # dashboards that connected while we waited
                return True
            except (RobotTimeout, RobotRefused, ValueError, ET.ParseError) as exc:
                if isinstance(exc, RobotTimeout):
                    self.recorder.note_timeout()
                wait = min(float(attempt), LAYOUT_RETRY_MAX)
                print(
                    f"[klein] waiting for robot at {self.robot_endpoint} "
                    f"({exc}); retrying in {wait:.0f}s...",
                    file=sys.stderr,
                )
                self._set_robot_state(
                    False, f"Waiting for robot at {self.robot_endpoint}…"
                )
                await asyncio.sleep(wait)

    async def _first_dump_layout(self, layout, uuid):
        """``layout`` parsed again with the robot's first blackboard dump,
        which shows the subtrees that are autoremapped: the XML can't say
        (klein/layout.py, ``infer_autoremap``). ``uuid`` is the FULLTREE
        reply's. A refused dump, or another publisher's, leaves ``layout``
        as it is; a ``RobotTimeout`` propagates, to the handshake's retry."""
        if not layout.blackboard_names:
            return layout
        try:
            reply = await self.link.request(REQ_BLACKBOARD, layout.blackboard_request)
        except RobotRefused as exc:
            why = f"was refused ({exc})"
        else:
            if not tree_changed(uuid, reply.tree_uuid):
                boards = parse_blackboard(reply.body, layout.blackboard_names)
                return parse_layout(layout.xml, layout.generation, boards=boards)
            why = "came from another publisher"
        print(f"[klein] the first blackboard dump {why}: an autoremapped subtree's "
              "keys show on its own board.", file=sys.stderr)
        return layout

    def debug_state(self):
        """The read-only dump behind ``GET /debug/state`` (``--debug`` only)."""
        dump = {} if self.recording is None else self.recording.debug_dump()
        autoremapped = [] if self.tree is None else sorted(self.tree.autoremapped)
        return {"recording": self.recorder.armed, "autoremapped": autoremapped, **dump}

    def _idle(self):
        """True when the pollers should wait: no dashboard is watching and there
        is nothing to record (recording off, or a publisher that can't). Not
        while an outage interrupts recording, so the robot's return is noticed."""
        return not self.clients and self.recorder.state != "on"

    # ------------------------------------------------------------------ #
    # Telemetry: STATUS poll -> parse -> broadcast
    # ------------------------------------------------------------------ #
    async def blackboard_poller(self):
        """Poll every subtree's blackboard at 2 Hz (without clients only while
        recording), broadcast the values and add them to the recording.

        Robot reachability is deliberately *not* reported here: ``status_poller``
        already owns that at 10 Hz, and a second reporter on a different cadence
        would make the connection indicator flap. Tree-change detection is the
        status poller's alone for the same reason, plus one more: a single owner
        means two handshakes can never overlap.
        """
        while True:
            if not self._idle():
                await self.poll_blackboard()
            await asyncio.sleep(BLACKBOARD_POLL_INTERVAL)

    async def poll_blackboard(self):
        """One blackboard poll (``blackboard_poller``'s, and
        scripts/make_demo.py's on its own clock); nothing without a tree
        that has boards."""
        if self.tree is None or not self.tree.blackboard_names:
            return
        try:
            # Captured before the await: a swap can land while this request
            # is in flight, and a reply for the retired tree must be dropped —
            # adding it would fill the fresh LiveBlackboard that
            # fetch_layout just made, leaving the next dashboard to connect
            # a list of dead boards that no later frame would ever clear.
            # Likewise a reply from a new publisher the status poller has
            # not seen yet: its boards are another tree's.
            tree = self.tree
            reply = await self.link.request(REQ_BLACKBOARD, tree.blackboard_request)
            received = self._clock()
            if self.tree is tree and not tree_changed(self._tree_uuid, reply.tree_uuid):
                self._take_blackboard(parse_blackboard(reply.body, tree.blackboard_names),
                                      received)
        except RobotRefused:
            pass                        # an error reply: no values this time
        except RobotTimeout:
            # status_poller reports the outage; values just stop updating.
            self.recorder.note_timeout()
        except Exception as exc:  # never let the poller die
            print(f"[klein] blackboard poller error: {exc}", file=sys.stderr)

    def _take_blackboard(self, boards, received):
        """One poll's ``{board: {key: value}}``, received at klein's clock
        ``received``: to the dashboards (the first a snapshot even when
        empty, so the dashboard can say so; then only changes, timed in µs
        of klein's clock) and to the recording."""
        frame = self._blackboard.update(int(received * 1e6), boards)
        if frame is not None:
            self._broadcast(frame)
        self.recorder.add_blackboard(received, boards)

    def _broadcast_status(self, buffer):
        """Decode one status buffer and push it to dashboards."""
        updates = parse_status(buffer)
        if updates:
            self._broadcast(json.dumps({"type": "status", "data": updates}))

    async def status_poller(self):
        """Poll the robot at 10 Hz (without clients only while recording),
        broadcast parsed status frames, and drain transitions after each.

        Also the sole owner of tree-change detection: the handshake is re-run,
        before any further status is believed, when a reply's tree UUID no longer
        matches the loaded layout, and again whenever telemetry resumes after an
        outage — a robot that went away and came back may be a different process
        running a different tree.
        """
        while True:
            if not self._idle():
                await self.poll_status()
            await asyncio.sleep(POLL_INTERVAL)

    async def poll_status(self):
        """One status poll (``status_poller``'s, and scripts/make_demo.py's
        on its own clock)."""
        try:
            reply = await self.link.request(REQ_STATUS)
            # Either way the buffer is dropped rather than broadcast: its
            # UIDs index a tree the dashboard may not have been sent, so
            # they could land on the previous tree's cards.
            if tree_changed(self._tree_uuid, reply.tree_uuid):
                await self._reload_tree("robot published a different tree")
            elif not self._robot_connected:
                # Telemetry resumed after an outage, which is what killing
                # a robot and starting another looks like from here. The
                # UUID check above should already have caught a swap, but
                # it trusts the robot to draw a fresh UUID per process;
                # an outage is evidence klein owns, so re-handshake on it
                # too rather than let one implementation detail decide
                # whether the dashboard is showing the right tree. Costs
                # one FULLTREE, and fetch_layout keeps the layout — no
                # re-render, no notice — when the XML comes back the same.
                await self._reload_tree("robot telemetry resumed")
            else:
                self._broadcast_status(reply.body)
                await self.recorder.drain()
                # An overflow re-arms, which may find the robot can't record.
                self._publish_robot_state()
        except RobotRefused:
            pass                        # an error reply: neither a swap nor an outage
        except RobotTimeout:
            if self._robot_connected:
                print("[klein] robot status poll timed out; retrying...",
                      file=sys.stderr)
            self.recorder.robot_lost()  # the resume re-handshake re-arms
            self._set_robot_state(
                False, f"Lost connection to robot at {self.robot_endpoint} — retrying…"
            )
        except Exception as exc:  # never let the poller die
            print(f"[klein] poller error: {exc}", file=sys.stderr)

    # ------------------------------------------------------------------ #
    # WebSocket + HTTP on one port (the HTTP side is klein/routes.py)
    # ------------------------------------------------------------------ #
    async def ws_handler(self, websocket):
        """Push the recording's backfill and the layout on connect (if loaded),
        then keep the connection open for broadcasts."""
        self.clients.add(websocket)
        print(f"[klein] dashboard connected ({len(self.clients)} active).")
        try:
            if self.streamer is not None:
                self.streamer.subscribe(websocket)  # synchronous: nothing can overtake it
            if self.tree is not None:
                await websocket.send(self._layout_frame())
            # else: fetch_layout() will broadcast the layout to us once it loads.
            snapshot = self._blackboard.snapshot()
            if snapshot is not None:
                # Don't make a new dashboard wait for its first values: later
                # polls send it only their changes.
                await websocket.send(snapshot)
            await websocket.send(self._robot_state_json)  # tell it the robot's reachability now
            async for _message in websocket:
                pass  # clients are receive-only
        except websockets.ConnectionClosed:
            pass
        finally:
            self.clients.discard(websocket)
            if self.streamer is not None:
                self.streamer.unsubscribe(websocket)
            print(f"[klein] dashboard disconnected ({len(self.clients)} active).")

    @property
    def exposed(self):
        """Whether other machines can reach the dashboard (``--host``)."""
        return not is_loopback(self.host)

    @property
    def url(self):
        """Where a browser on this machine opens the dashboard: localhost
        for loopback and every-interface binds, else the one address bound."""
        local = not self.exposed or self.host in ("0.0.0.0", "::", "")
        name = "localhost" if local else (f"[{self.host}]" if ":" in self.host else self.host)
        return f"http://{name}:{self.port}"

    async def run(self, open_browser=False):
        """Serve HTTP+WebSocket on one port; load the layout and poll forever."""
        # Stray non-WebSocket TCP connections to the port (health checks, port
        # scans) otherwise dump noisy handshake tracebacks; we report real
        # client connects/disconnects ourselves, so silence the library log.
        logging.getLogger("websockets.server").setLevel(logging.CRITICAL)

        self.routes.load()

        # The server starts accepting connections here, so the dashboard page
        # loads (and shows "connecting…") even while we wait for the robot.
        async with websockets.serve(
            self.ws_handler, self.host, self.port,
            # Plain HTTP, before any handshake: a Response, or None for /ws.
            process_request=lambda _connection, request: self.routes.handle(
                request.path, request.headers),
            # An HTTP answer is part of the opening handshake, which this
            # bounds (default 10 s): a Save of a full 200 MiB recording takes
            # ~15 s to export and compress, and would be cut off unanswered.
            open_timeout=60,
        ):
            print(f"[klein] dashboard + telemetry live on {self.url}")
            # The server is now listening, so it's safe to open the browser — do
            # it off-thread so a slow launcher can't stall the event loop.
            if open_browser:
                asyncio.get_running_loop().run_in_executor(None, _open_browser, self.url)
            if self._file is not None:
                await asyncio.Future()      # an opened file: nothing to poll
            await self.fetch_layout()      # retries until the robot answers
            # Both pollers run forever, sharing the one link to the robot.
            await asyncio.gather(self.status_poller(), self.blackboard_poller())


# --------------------------------------------------------------------------- #
# Browser launch (the CLI's --no-browser turns it off)
# --------------------------------------------------------------------------- #
def _open_browser(url):
    try:
        webbrowser.open(url)
    except Exception:
        pass  # headless / no browser available — the printed link still works

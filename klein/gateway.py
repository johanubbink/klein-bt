"""klein.gateway — ZeroMQ→WebSocket telemetry gateway for BehaviorTree.CPP v4.

Handshakes with the robot, polls status and blackboards, records, and serves
the dashboard and ``/ws`` from one port. See docs/architecture.md.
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

# Read on every poll: the tests set it lower, since the mock steps once per
# STATUS and so runs its missions faster.
POLL_INTERVAL = 0.1
BLACKBOARD_POLL_INTERVAL = 0.5
LAYOUT_RETRY_MAX = 5.0          # seconds
BACKFILL_SLICE = 0.01           # seconds of a backfill's work between yields to the pollers


class LiveBlackboard:
    """One tree's live blackboard, as dashboards are sent it: a full snapshot
    first (and to each dashboard that connects), then each poll's changes."""

    def __init__(self):
        self._diff = BlackboardDiff()
        self.values = {}            # board -> {key: value}
        self.t = None               # µs

    def update(self, t, boards):
        """Take one sample; returns the frame to broadcast. A
        ``blackboard_changes`` frame is sent even when empty: its ``t`` lets a
        mark age out while no value changes."""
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
        """One ``blackboard`` frame, or None before the first sample."""
        if self.t is None:
            return None
        return json.dumps({"type": "blackboard", "t": self.t, "data": self.values})


class KleinGateway:
    """Bridges the robot's ZeroMQ REQ/REP channel to browser WebSockets, and
    serves the dashboard + telemetry from a single HTTP/WebSocket port."""

    def __init__(self, robot_host, robot_port, port, recording=None, debug=False, link=None,
                 host="127.0.0.1", clock=time.monotonic, broadcast=None):
        self.robot_endpoint = f"tcp://{robot_host}:{robot_port}"
        self.host = host
        self.port = port
        # REQUEST_TIMEOUT is read here, not at import: the UI tests lower it.
        self.link = link if link is not None else RobotLink(self.robot_endpoint,
                                                            REQUEST_TIMEOUT)
        # scripts/make_demo.py passes a fake clock and collects the frames.
        self._clock = clock
        self._broadcast_frame = broadcast

        self.recording = recording          # None: --record-buffer 0
        self.recorder = Recorder(recording, self.link, clock=clock)
        self.streamer = (None if recording is None else
                         Streamer(recording, self._send, name=self.robot_endpoint))
        self._file = None                   # the opened .btlog's name: no robot

        # Replaced only by a handshake that brings a different XML.
        self.tree = None
        self._tree_uuid = None
        self._blackboard = LiveBlackboard()
        self.clients = set()

        self._robot_connected = False
        self._robot_detail = f"Connecting to robot at {self.robot_endpoint}…"
        self._robot_state_json = None
        self._publish_robot_state()

        # This machine's names too, for a dashboard opened by name (robot.local).
        machine = socket.gethostname()
        self.routes = Routes(STATIC_DIR, recording=lambda: self.recording,
                             debug_state=self.debug_state if debug else None,
                             names=(host, machine, f"{machine}.local", socket.getfqdn()))

    def _layout_frame(self):
        return json.dumps({"type": "layout", "data": self.tree.tree})

    def _broadcast_layout(self):
        """Push the layout, then the blackboard snapshot again: a poll during
        the handshake's arm may have sent it before this layout, which clears
        a dashboard's values."""
        self._broadcast(self._layout_frame())
        snapshot = self._blackboard.snapshot()
        if snapshot is not None:
            self._broadcast(snapshot)

    def _send(self, clients, frame):
        (self._broadcast_frame or websockets.broadcast)(clients, frame)

    def _broadcast(self, frame):
        if self.clients:
            self._send(self.clients, frame)

    def _mark_connected(self):
        """One spelling of the detail: re-broadcasts are suppressed by comparing it."""
        self._set_robot_state(True, f"Connected to robot at {self.robot_endpoint}")

    def _set_robot_state(self, connected, detail):
        self._robot_connected = connected
        self._robot_detail = detail
        self._publish_robot_state()

    @property
    def robot_state(self):
        file = self._file is not None
        return {"connected": self._robot_connected, "detail": self._robot_detail,
                "endpoint": "" if file else self.robot_endpoint,
                "recording": "file" if file else self.recorder.state}

    def _publish_robot_state(self):
        """Push the ``robot`` frame when it changed; cached for ``ws_handler``.
        Safe on the 10 Hz path."""
        frame = json.dumps({"type": "robot", **self.robot_state})
        if frame != self._robot_state_json:
            self._robot_state_json = frame
            self._broadcast(frame)

    def _broadcast_notice(self, text):
        self._broadcast(json.dumps({"type": "notice", "text": text}))

    async def _reload_tree(self, why):
        """Re-run the handshake because the tree on the robot may have changed.

        Only ``status_poller`` calls this, after its request released the
        link's lock, so handshakes never overlap. Parking here while the robot
        is away is right: every status buffer would be discarded anyway.
        """
        print(f"[klein] {why}; re-running the handshake.")
        if await self.fetch_layout():
            # After the layout, so the canvas has redrawn when the note explains why.
            self._broadcast_notice("New behaviour tree loaded")

    def open_file(self, path):
        """Show a saved ``.btlog`` (and its ``.bb.jsonl`` sidecar) instead of a
        robot. Returns the ignored bytes of a trailing partial record.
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
        except (ValueError, KeyError, TypeError) as exc:     # the sidecar
            raise ValueError(f"{sidecar.name} is not a klein blackboard sidecar ({exc!r})") from exc
        self._file = path.name
        self.streamer = Streamer(self.recording, self._send, source="file", name=path.name)
        self._set_robot_state(False, f"No robot — viewing {path.name}")
        return log.trailing

    async def fetch_layout(self):
        """Handshake with the robot to load the tree, retrying until it works.

        Returns True when the tree differs from the one loaded: a real swap,
        not a robot restarted with the same tree.
        """
        attempt = 0
        while True:
            attempt += 1
            try:
                reply = await self.link.request(REQ_FULLTREE)
                if not reply.body:
                    raise ValueError("reply carries no tree XML")
                xml_str = reply.body.decode("utf-8", errors="ignore")
                # A restarted robot has a fresh UUID for the same tree: re-parsing
                # would rebuild the identical canvas, a flash reporting nothing.
                changed = self.tree is None or xml_str != self.tree.xml
                if changed:
                    generation = self.tree.generation + 1 if self.tree else 1
                    self.tree = await self._first_dump_layout(
                        parse_layout(xml_str, generation), reply.tree_uuid)
                    self._blackboard = LiveBlackboard()
                # From this same reply, so tree and UUID are one publisher's; after
                # parse_layout, so a parse failure keeps the mismatch driving retry.
                self._tree_uuid = reply.tree_uuid
                self._mark_connected()
                await self.recorder.arm(self.tree, self._tree_uuid)
                # After the arm, so a dashboard told "on" already has its segment.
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
                self._broadcast_layout()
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
        which shows the autoremapped subtrees the XML can't (``infer_autoremap``).
        A ``RobotTimeout`` propagates, to the handshake's retry."""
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
        dump = {} if self.recording is None else self.recording.debug_dump()
        autoremapped = [] if self.tree is None else sorted(self.tree.autoremapped)
        return {"recording": self.recorder.armed, "autoremapped": autoremapped, **dump}

    def _idle(self):
        """True when no dashboard is watching and nothing is recorded. Not
        during an outage, so the robot's return is noticed."""
        return not self.clients and self.recorder.state != "on"

    async def blackboard_poller(self):
        """Poll every subtree's blackboard forever.

        Reachability and tree changes are ``status_poller``'s alone: a second
        reporter would make the indicator flap, and overlap handshakes.
        """
        while True:
            if not self._idle():
                await self.poll_blackboard()
            await asyncio.sleep(BLACKBOARD_POLL_INTERVAL)

    async def poll_blackboard(self):
        """One blackboard poll (scripts/make_demo.py calls it on its own clock)."""
        if self.tree is None or not self.tree.blackboard_names:
            return
        try:
            # Captured before the await: a reply for a tree swapped meanwhile,
            # or from a new publisher, would fill the fresh LiveBlackboard with
            # dead boards no later frame clears.
            tree = self.tree
            reply = await self.link.request(REQ_BLACKBOARD, tree.blackboard_request)
            received = self._clock()
            if self.tree is tree and not tree_changed(self._tree_uuid, reply.tree_uuid):
                self._take_blackboard(parse_blackboard(reply.body, tree.blackboard_names),
                                      received)
        except RobotRefused:
            pass
        except RobotTimeout:
            self.recorder.note_timeout()
        except Exception as exc:  # never let the poller die
            print(f"[klein] blackboard poller error: {exc}", file=sys.stderr)

    def _take_blackboard(self, boards, received):
        """One poll's boards, to the dashboards and the recording; ``received``
        is in seconds."""
        frame = self._blackboard.update(int(received * 1e6), boards)
        if frame is not None:
            self._broadcast(frame)
        self.recorder.add_blackboard(received, boards)

    def _broadcast_status(self, buffer):
        updates = parse_status(buffer)
        if updates:
            self._broadcast(json.dumps({"type": "status", "data": updates}))

    async def status_poller(self):
        """Poll the robot's status forever; the sole owner of tree-change detection."""
        while True:
            if not self._idle():
                await self.poll_status()
            await asyncio.sleep(POLL_INTERVAL)

    async def poll_status(self):
        """One status poll (scripts/make_demo.py calls it on its own clock)."""
        try:
            reply = await self.link.request(REQ_STATUS)
            # Either way the buffer is dropped: its UIDs may index a tree the
            # dashboard hasn't been sent.
            if tree_changed(self._tree_uuid, reply.tree_uuid):
                await self._reload_tree("robot published a different tree")
            elif not self._robot_connected:
                # A resume after an outage may be a different robot process; the
                # UUID check trusts a fresh UUID per process, an outage klein
                # sees itself. Costs one FULLTREE when the XML is the same.
                await self._reload_tree("robot telemetry resumed")
            else:
                self._broadcast_status(reply.body)
                await self.recorder.drain()
                # An overflow re-arms, which may find the robot can't record.
                self._publish_robot_state()
        except RobotRefused:
            pass                        # neither a swap nor an outage
        except RobotTimeout:
            if self._robot_connected:
                print("[klein] robot status poll timed out; retrying...",
                      file=sys.stderr)
            self.recorder.robot_lost()
            self._set_robot_state(
                False, f"Lost connection to robot at {self.robot_endpoint} — retrying…"
            )
        except Exception as exc:  # never let the poller die
            print(f"[klein] poller error: {exc}", file=sys.stderr)

    async def ws_handler(self, websocket):
        """Send a new dashboard the current state, then keep it for broadcasts."""
        self.clients.add(websocket)
        print(f"[klein] dashboard connected ({len(self.clients)} active).")
        try:
            if self.streamer is not None:
                await self._send_backfill(websocket)
            if self.tree is not None:
                await websocket.send(self._layout_frame())
            snapshot = self._blackboard.snapshot()
            if snapshot is not None:
                await websocket.send(snapshot)
            await websocket.send(self._robot_state_json)
            async for _message in websocket:
                pass                    # dashboards are receive-only
        except websockets.ConnectionClosed:
            pass
        finally:
            self.clients.discard(websocket)
            if self.streamer is not None:
                self.streamer.unsubscribe(websocket)
            print(f"[klein] dashboard disconnected ({len(self.clients)} active).")

    async def _send_backfill(self, websocket):
        """Awaited per frame, so a slow dashboard holds back only its own
        backfill (docs/architecture.md, "Recording")."""
        resume = time.monotonic() + BACKFILL_SLICE
        for frame in self.streamer.backfill(websocket):
            await websocket.send(frame)
            if time.monotonic() > resume:
                await asyncio.sleep(0)
                resume = time.monotonic() + BACKFILL_SLICE

    @property
    def exposed(self):
        return not is_loopback(self.host)

    @property
    def url(self):
        """Where a browser on this machine opens the dashboard."""
        local = not self.exposed or self.host in ("0.0.0.0", "::", "")
        name = "localhost" if local else (f"[{self.host}]" if ":" in self.host else self.host)
        return f"http://{name}:{self.port}"

    async def run(self, open_browser=False):
        """Serve HTTP+WebSocket on one port; load the layout and poll forever."""
        # Stray TCP connections (health checks, port scans) would dump
        # handshake tracebacks; klein reports real connects itself.
        logging.getLogger("websockets.server").setLevel(logging.CRITICAL)

        self.routes.load()

        async with websockets.serve(
            self.ws_handler, self.host, self.port,
            process_request=lambda _connection, request: self.routes.handle(
                request.path, request.headers),
            # An HTTP answer is part of the opening handshake this bounds: a
            # Save of a full recording takes ~15 s to export.
            open_timeout=60,
        ):
            print(f"[klein] dashboard + telemetry live on {self.url}")
            # Off-thread, so a slow launcher can't stall the event loop.
            if open_browser:
                asyncio.get_running_loop().run_in_executor(None, _open_browser, self.url)
            if self._file is not None:
                await asyncio.Future()      # an opened file: nothing to poll
            await self.fetch_layout()      # retries until the robot answers
            await asyncio.gather(self.status_poller(), self.blackboard_poller())


def _open_browser(url):
    try:
        webbrowser.open(url)
    except Exception:
        pass  # headless: the printed link still works

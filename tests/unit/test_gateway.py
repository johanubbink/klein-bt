"""Unit tests for klein.gateway: status and blackboard decoding, the robot
frame, tree swaps, recording, and the CLI; and the static files klein.routes
serves (the recording's downloads are in test_save.py). The tree it unrolls
is klein.layout's, tested in test_layout.py; the recorder it drives is
tested in test_recorder.py.

``TreeSwapTest`` and ``RecordingGatewayTest`` drive the real pollers, since the
re-handshake and the recording live inside them, against a ``FakeRobot`` link
rather than a socket.
"""
import argparse
import asyncio
import contextlib
import gzip
import io
import json
import re
import shutil
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import msgpack
from websockets.datastructures import Headers

from klein import cli, gateway, routes
from klein.cli import _port_available
from klein.groot2_protocol import parse_blackboard, parse_status
from klein.layout import parse_layout
from klein.recording import Recording
from klein.robot_link import RobotTimeout
from klein.routes import Routes, http_response
from tests.helpers import (INFERRED_DUMP, INFERRED_XML, MODEL_LESS_XML, UUID_A, UUID_B, FakeRobot,
                           FakeSocket, answer, collect_ids, collect_uids, new_gateway, nodes,
                           status_record)


class GatewayTestCase(unittest.TestCase):
    def setUp(self):
        self.gw = new_gateway(self)


class ParseStatusTest(unittest.TestCase):
    def test_parse_status(self):
        cases = [
            ("structured", status_record(1, 1) + status_record(2, 12) + status_record(3, 0), {
                1: {"status": "RUNNING", "from": None},
                2: {"status": "IDLE", "from": "SUCCESS"},
                3: {"status": "IDLE", "from": None},
            }),
            # one valid record + a stray byte
            ("trailing partial", status_record(1, 1) + b"\x99", {1: {"status": "RUNNING", "from": None}}),
            ("unknown int", status_record(9, 7), {9: {"status": "UNKNOWN", "from": None}}),
            ("empty", b"", {}),
        ]
        for label, buf, expected in cases:
            with self.subTest(label):
                self.assertEqual(parse_status(buf), expected)


class StaticAssetsTest(unittest.TestCase):
    def setUp(self):
        self.routes = Routes(gateway.STATIC_DIR)
        self.routes.load()

    def request(self, path, encoding=None):
        """``GET path``, the browser accepting ``encoding`` if given."""
        if encoding is None:
            return answer(self.routes, path)
        return self.routes.handle(path, Headers({"Accept-Encoding": encoding}))

    def build(self, routes=None):
        """The build id ``/ping`` names, and the one in the served page's meta."""
        ping = answer(routes or self.routes, "/ping").body.decode()
        self.assertRegex(ping, r"^klein [0-9a-f]{12}$")
        meta = re.findall(rb'<meta name="klein-build" content="([^"]*)">',
                          answer(routes or self.routes, "/").body)
        return ping.removeprefix("klein "), meta

    def served_index(self):
        """index.html as served, less its <base> and preload links (see
        ``without_links``): the file with the build filled in."""
        return (gateway.STATIC_DIR / "index.html").read_bytes().replace(
            routes.BUILD_META,
            f'<meta name="klein-build" content="{self.build()[0]}">'.encode())

    @staticmethod
    def without_links(body):
        return re.sub(rb'<base href="[^"]*">|<link rel="modulepreload" href="[^"]*">', b"", body)

    def test_every_static_file_served(self):
        # Every file in static/ and its css/ is served at its path there with
        # its type, so a new script needs no list; the package ships both.
        # Also under its build's URL, cached for good (a new build is a new
        # URL); gzipped to a browser that takes it, to which the answer varies.
        static = gateway.STATIC_DIR
        files = sorted(f.relative_to(static).as_posix() for f in static.rglob("*") if f.is_file())
        self.assertGreaterEqual(set(files),
                                {"index.html", "css/styles.css", "d3.klein.min.js", "app.js"})
        build = self.build()[0]
        for name in files:
            want = self.served_index() if name == "index.html" else (static / name).read_bytes()
            for path, cache in ((f"/{name}", "no-store"),
                                (f"/b/{build}/{name}", "public, max-age=31536000, immutable")):
                with self.subTest(path):
                    plain, packed = self.request(path), self.request(path, "gzip, deflate, br")
                    self.assertEqual(plain.status_code, 200)
                    self.assertEqual(self.without_links(plain.body), want)
                    self.assertEqual(gzip.decompress(packed.body), plain.body)
                    self.assertEqual((plain.headers.get("Content-Encoding"),
                                      packed.headers.get("Content-Encoding")), (None, "gzip"))
                    for r in (plain, packed):
                        self.assertEqual((r.headers["Content-Type"], r.headers["Cache-Control"],
                                          r.headers["Vary"]),
                                         (routes.CONTENT_TYPES[Path(name).suffix], cache,
                                          "Accept-Encoding"))
        pyproject = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text()
        self.assertIn('klein = ["static/*", "static/css/*"]', pyproject)

    def test_every_script_reference_resolves(self):
        # The page's <script src>s (relative: the page also works under a
        # sub-path) and every relative import between the dashboard's
        # modules name a file in static/. The served page loads them from
        # its build's URL, and asks for every module at once rather than
        # import by import: it preloads the whole graph, and only that.
        static = gateway.STATIC_DIR
        refs = [("index.html", src) for src in
                re.findall(r'<script[^>]*\ssrc="([^"]+)"', (static / "index.html").read_text())]
        for js in sorted(static.glob("*.js")):
            refs += [(js.name, name) for name in
                     re.findall(r'^\s*(?:import|export)\b[^;]*?\bfrom\s+"\./([^"]+)"',
                                js.read_text(), re.M)]
        self.assertIn(("index.html", "app.js"), refs)
        for where, name in refs:
            with self.subTest(f"{where} -> {name}"):
                self.assertTrue((static / name).is_file())
        graph, todo = set(), ["app.js"]
        while todo:
            name = todo.pop()
            graph.add(name)
            todo += [to for where, to in refs if where == name and to not in graph]
        page = self.request("/").body.decode()
        self.assertEqual(re.findall(r'<base href="([^"]*)">', page), [f"/b/{self.build()[0]}/"])
        self.assertLess(page.index("<base"), page.index(' src="'))
        self.assertEqual(sorted(re.findall(r'<link rel="modulepreload" href="([^"]+)">', page)),
                         sorted(graph))

    def test_the_page_links_every_stylesheet_once(self):
        # The cascade is index.html's <link> order (styles.css, the tokens,
        # first): a stylesheet left out, or a link to no file, would only
        # show as a broken layout.
        static = gateway.STATIC_DIR
        links = re.findall(r'<link[^>]*\shref="([^"]+\.css)"', (static / "index.html").read_text())
        self.assertEqual(links[0], "css/styles.css")
        self.assertEqual(sorted(links), sorted(f.relative_to(static).as_posix()
                                               for f in static.rglob("*.css")))

    def test_routes(self):
        self.assertIsNone(self.request("/ws"))          # deferred to the upgrade
        index = self.served_index()
        self.assertNotEqual(index, (gateway.STATIC_DIR / "index.html").read_bytes())
        cases = [
            ("root serves index", "/", 200, index),
            ("query string stripped", "/index.html?v=2", 200, index),
            ("unknown path", "/nope", 404, b"not found"),
            ("a path out of a folder", "/css/../index.html", 404, b"not found"),
            ("a path out of static/", "/../routes.py", 404, b"not found"),
            ("ping", "/ping", 200, f"klein {self.build()[0]}".encode()),
            ("another build's file", "/b/000000000000/app.js", 404, b"not found"),
            ("this build's, of no file", f"/b/{self.build()[0]}/nope", 404, b"not found"),
            ("this build's, of no path", f"/b/{self.build()[0]}/", 404, b"not found"),
        ]
        for label, path, status, body in cases:
            with self.subTest(label):
                r = self.request(path)
                self.assertEqual(r.status_code, status)
                self.assertEqual(self.without_links(r.body), body)
        self.assertEqual(self.request("/").headers["Content-Type"], "text/html; charset=utf-8")
        # Only the static files are gzipped, and only to a browser that takes it.
        for path, encoding in (("/ping", "gzip"), ("/app.js", "br, deflate")):
            with self.subTest(path=path, encoding=encoding):
                r = self.request(path, encoding)
                self.assertEqual(r.body, answer(self.routes, path).body)
                self.assertNotIn("Content-Encoding", r.headers)
        self.assertNotIn("Vary", self.request("/ping", "gzip").headers)

    def test_the_build_names_the_dashboards_files(self):
        # An open tab reloads when klein comes back serving another build, so
        # /ping and the page name the same one, and it follows the files'
        # bytes, not where they are.
        build, meta = self.build()
        self.assertEqual(meta, [build.encode()])
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "static"
            shutil.copytree(gateway.STATIC_DIR, copy)
            same = Routes(copy)
            same.load()
            self.assertEqual(self.build(same)[0], build)
            css = copy / "css" / "styles.css"
            edits = [("a same-length edit", lambda b: b.swapcase()),
                     ("an appended line", lambda b: b + b"/* changed */\n")]
            for label, edit in edits:
                with self.subTest(label):
                    css.write_bytes(edit(css.read_bytes()))
                    changed = Routes(copy)
                    changed.load()
                    changed_build, changed_meta = self.build(changed)
                    self.assertNotEqual(changed_build, build)
                    self.assertEqual(changed_meta, [changed_build.encode()])
                    build = changed_build

    def test_only_the_dashboards_own_page_is_answered(self):
        # Any page in the browser may open a WebSocket to localhost; only the
        # dashboard's own (Origin names the host:port asked) may read it. And
        # a DNS-rebound name (Origin and Host both the attacker's) is refused
        # on every path, the downloads too.
        self.routes = Routes(gateway.STATIC_DIR, names=("robot.local",))
        self.routes.load()
        rebound = {"Host": "rebind.evil:8080", "Origin": "http://rebind.evil:8080"}
        for path in ("/ws", "/", "/log.zip", "/ping"):
            with self.subTest("rebound", path=path):
                self.assertEqual(self.routes.handle(path, Headers(rebound)).status_code, 403)
        cases = [
            ("by machine name", {"Host": "robot.local:8080",
                                 "Origin": "http://robot.local:8080"}, None),
            ("by IPv6", {"Host": "[::1]:8080", "Origin": "http://[::1]:8080"}, None),
            ("own page", {"Host": "localhost:8080", "Origin": "http://localhost:8080"}, None),
            ("own page, by LAN address", {"Host": "10.0.0.5:8080",
                                          "Origin": "http://10.0.0.5:8080"}, None),
            ("not a browser", {"Host": "localhost:8080"}, None),
            ("another site", {"Host": "localhost:8080", "Origin": "https://evil.example"}, 403),
            ("another port", {"Host": "localhost:8080", "Origin": "http://localhost:3000"}, 403),
            ("sandboxed page", {"Host": "localhost:8080", "Origin": "null"}, 403),
        ]
        for label, headers, status in cases:
            with self.subTest(label):
                r = self.routes.handle("/ws", Headers(headers))
                self.assertEqual(None if r is None else r.status_code, status)

    def test_missing_files_fall_back(self):
        # A package where none of the static assets are bundled.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        empty = Routes(tmp.name)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            empty.load()
        self.assertEqual(answer(empty, "/").body, routes.INDEX_FALLBACK)
        for path in ("/css/styles.css", "/app.js", "/d3.klein.min.js"):
            with self.subTest(path):
                self.assertEqual(answer(empty, path).status_code, 404)
        # Both render-critical assets are reported missing.
        self.assertIn("d3.klein.min.js not bundled", err.getvalue())
        self.assertIn("app.js not bundled", err.getvalue())


class RobotStateTest(GatewayTestCase):
    def test_initial_state_is_disconnected(self):
        self.assertEqual(self.gw.robot_state,
                         {"connected": False, "recording": "off",      # --record-buffer 0
                          "detail": "Connecting to robot at tcp://127.0.0.1:1667…",
                          "endpoint": "tcp://127.0.0.1:1667"})
        recording = new_gateway(self, recording=Recording())
        self.assertEqual(recording.robot_state["recording"], "on")


class BlackboardTest(unittest.TestCase):
    """Decoding the robot's msgpack blackboards."""

    def test_decoded_values(self):
        cases = [
            # The publisher replies msgpack nil when no requested name matched.
            ("nil payload", None, {}),
            ("private keys filtered",
             {"MainTree": {"speed": 1, "_debug_internal": "x", "_scratch": 4}},
             {"MainTree": {"speed": 1}}),
            ("value types survive", {"MainTree": {
                "flag": 1,                                   # BT.CPP stores bools as ints
                "name": "gripper",
                "speed": 0.25,
                "vec": [1.1, 2.2],
                "pos": {"__type": "Position2D", "x": 1.0},
                "unset": None,                               # declared but never written
            }}, {"MainTree": {"flag": 1, "name": "gripper", "speed": 0.25, "vec": [1.1, 2.2],
                              "pos": {"__type": "Position2D", "x": 1.0}, "unset": None}}),
            # A subtree whose only port is remapped to its parent holds nothing
            # locally and the publisher sends nil; the dashboard still lists it.
            ("nil board is empty, not dropped", {"MainTree": {"a": 1}, "DoorClosed::7": None},
             {"MainTree": {"a": 1}, "DoorClosed::7": {}}),
            ("unexpected board shape", {"Good": {"a": 1}, "Bad": "not a board"},
             {"Good": {"a": 1}, "Bad": {}}),
            ("integer keys stringified", {"MainTree": {1: "one"}}, {"MainTree": {"1": "one"}}),
        ]
        for label, payload, expected in cases:
            with self.subTest(label):
                board = parse_blackboard(msgpack.packb(payload))
                self.assertEqual(board, expected)
                json.dumps(board)      # must not raise

    def test_board_selection_and_order(self):
        cases = [
            # The robot walks an unordered map, so it may answer in any order;
            # the dashboard should still list the root tree first.
            ("requested order", {"DoorClosed::7": {"a": 1}, "MainTree": {"b": 2}},
             ["MainTree", "DoorClosed::7"], ["MainTree", "DoorClosed::7"]),
            # Some publishers attach the root board under "ROOT", duplicating the
            # board listed under the tree ID. A board klein never asked for
            # matches no node in the layout, so there is nowhere to put it.
            ("unrequested dropped", {"ROOT": {"b": 2}, "MainTree": {"b": 2}},
             ["MainTree", "Absent"], ["MainTree"]),
            ("nothing requested keeps all", {"Surprise": {"a": 1}, "MainTree": {"b": 2}},
             None, ["Surprise", "MainTree"]),
        ]
        for label, payload, order, expected in cases:
            with self.subTest(label):
                parsed = parse_blackboard(msgpack.packb(payload), order)
                self.assertEqual(list(parsed), expected)

    def test_output_is_always_browser_parseable_json(self):
        # NaN/Infinity would serialize to bare NaN/Infinity, which JSON.parse
        # rejects — killing the dashboard's whole message stream. Bytes and
        # non-string keys are not JSON-serializable at all.
        raw = msgpack.packb({"MainTree": {
            "nan": float("nan"),
            "inf": float("inf"),
            "blob": b"\xff\xfe",
            "nested": [float("-inf"), {"deep": float("nan")}],
        }}, use_bin_type=True)
        board = parse_blackboard(raw)
        encoded = json.dumps({"type": "blackboard", "data": board})
        for token in ("NaN", "Infinity"):
            self.assertNotIn(token, encoded.replace('"', ""))   # not as bare literals
        decoded = json.loads(encoded)["data"]["MainTree"]
        self.assertEqual(decoded["nan"], "nan")
        self.assertEqual(decoded["inf"], "inf")
        self.assertEqual(decoded["nested"][1]["deep"], "nan")
        self.assertIsInstance(decoded["blob"], str)


class HttpResponseTest(unittest.TestCase):
    def test_headers_and_body(self):
        r = http_response(200, b"hello", "text/plain; charset=utf-8")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.body, b"hello")
        self.assertEqual(r.headers["Content-Type"], "text/plain; charset=utf-8")
        self.assertEqual(r.headers["Content-Length"], "5")
        self.assertEqual(r.headers["Cache-Control"], "no-store")


class PortAvailableTest(unittest.TestCase):
    def test_rejects_live_listener_then_frees(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("0.0.0.0", 0))           # wildcard, matching the probe
        port = listener.getsockname()[1]
        listener.listen(1)
        try:
            self.assertFalse(_port_available("0.0.0.0", port))   # a live listener holds it
            self.assertFalse(_port_available("127.0.0.1", port))  # ... on every interface
        finally:
            listener.close()
        self.assertTrue(_port_available("127.0.0.1", port))   # freed (no TIME_WAIT)


class DashboardUrlTest(unittest.TestCase):
    def test_url_follows_host(self):
        cases = [("127.0.0.1", "http://localhost:8080"), ("0.0.0.0", "http://localhost:8080"),
                 ("::", "http://localhost:8080"), ("10.0.0.5", "http://10.0.0.5:8080"),
                 ("fe80::1", "http://[fe80::1]:8080")]
        for host, url in cases:
            with self.subTest(host):
                self.assertEqual(new_gateway(self, host=host).url, url)


class ConstructionTest(unittest.TestCase):
    def test_no_event_loop_required(self):
        # Every sync test in this suite builds a gateway, and unittest runs them
        # after IsolatedAsyncioTestCase has closed its loop. On Python 3.9 an
        # asyncio.Lock() built here would reach for get_event_loop() and raise,
        # so nothing in __init__ may touch the loop.
        asyncio.set_event_loop(None)
        try:
            new_gateway(self)               # and its link, which makes its lock on first use
        finally:
            asyncio.set_event_loop(asyncio.new_event_loop())


class TreeIdentityTest(unittest.TestCase):
    """Deciding, from a reply's tree UUID alone, whether the robot swapped trees."""

    def test_tree_changed(self):
        cases = [
            # Before the first handshake there is nothing to differ from.
            ("nothing loaded yet", None, UUID_A, False),
            # Absence of information must never be reported as a change, or a
            # header too short to carry a UUID would send the gateway into a
            # handshake loop. (An error reply never gets here: RobotRefused.)
            ("no uuid in the reply", UUID_A, None, False),
            ("same tree", UUID_A, UUID_A, False),
            ("swapped", UUID_A, UUID_B, True),
        ]
        for label, loaded, uuid, changed in cases:
            with self.subTest(label):
                self.assertEqual(gateway.tree_changed(loaded, uuid), changed)


class TreeSwapTest(unittest.IsolatedAsyncioTestCase):
    """A swapped tree, end to end through status_poller, against a
    ``FakeRobot`` link that handed over CROSSDOOR under ``UUID_A``."""

    async def asyncSetUp(self):
        await self.fresh_gateway()

    async def fresh_gateway(self):
        self.robot = FakeRobot(limit=2)
        self.gw = new_gateway(self, link=self.robot)
        # Handshaken before any client exists, so the poller's own
        # _mark_connected stays a no-op and the broadcast log holds only the
        # frames these tests are about.
        with contextlib.redirect_stdout(io.StringIO()):
            await self.gw.fetch_layout()
        self.gw.clients = {object()}        # else both pollers idle
        self.robot.sent = []                # requests the poller issued
        self.frames = []                    # frames broadcast to dashboards

    async def run_poller(self, limit, poller=None):
        """Run one poller until the robot has answered ``limit`` requests and
        parked on the next, then stop it. The logs then hold just its run."""
        self.robot.sent, self.frames = [], []
        self.robot.limit = limit
        self.robot.done.clear()
        with contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()), \
             mock.patch.object(gateway, "POLL_INTERVAL", 0), \
             mock.patch.object(gateway, "BLACKBOARD_POLL_INTERVAL", 0), \
             mock.patch.object(gateway.websockets, "broadcast",
                               side_effect=lambda _c, m: self.frames.append(json.loads(m))):
            task = asyncio.create_task((poller or self.gw.status_poller)())
            try:
                await asyncio.wait_for(self.robot.done.wait(), 2)
                await asyncio.sleep(0)      # let the poller finish the iteration
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    def seq(self):
        return "".join(self.robot.sent)

    def types(self):
        return [f["type"] for f in self.frames]

    async def lose_robot(self):
        """A status poll times out, as when the robot goes away."""
        self.robot.timeouts = {1}
        await self.run_poller(limit=1)
        self.robot.timeouts = set()

    async def connect(self):
        """The frame types a dashboard that connects now is sent."""
        socket = FakeSocket()
        socket.closed.set()                 # it leaves as soon as it is told the state
        with contextlib.redirect_stdout(io.StringIO()):
            await self.gw.ws_handler(socket)
        return [json.loads(frame)["type"] for frame in socket.sent]

    async def test_the_handshake_asks_the_first_dump_which_subtrees_autoremap(self):
        # The FULLTREE drops _autoremap, so a new tree's handshake asks for
        # one dump before the layout goes out, and binds by what it shows.
        # Without a usable dump the layout binds as the XML says; a timeout
        # is an outage like any other: the handshake starts over.
        def other_publisher(robot):
            robot.uuid = UUID_B
        leave, mission = "Core::2/Leave::4", "Mission"
        cases = [("the first dump", {}, "TB", mission, False),
                 ("refused", {"refusals": {2}}, "TB", leave, True),
                 ("another publisher's", {"on_request": {2: other_publisher}}, "TB", leave, True),
                 ("timed out, then answered", {"timeouts": {2}}, "TBTB", mission, False)]
        for label, script, sent, board, logged in cases:
            with self.subTest(label):
                robot = FakeRobot(limit=10)
                robot.xml, robot.blackboard = INFERRED_XML, INFERRED_DUMP
                for name, value in script.items():
                    setattr(robot, name, value)
                gw = new_gateway(self, link=robot)
                gw.clients = {object()}
                frames, err = [], io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err), \
                     mock.patch.object(gateway, "LAYOUT_RETRY_MAX", 0), \
                     mock.patch.object(gateway.websockets, "broadcast",
                                       side_effect=lambda _c, m, out=frames: out.append(json.loads(m))):
                    await gw.fetch_layout()
                self.assertEqual("".join(robot.sent), sent)
                layouts = [f["data"] for f in frames if f["type"] == "layout"]
                self.assertEqual(len(layouts), 1)
                (move,) = [n for n in nodes(layouts[0]) if n["uid"] == 6]
                self.assertEqual({b["board"] for b in move["bindings"]}, {board})
                self.assertEqual(err.getvalue().count("first blackboard dump"), int(logged),
                                 err.getvalue())

    async def test_matching_uuid_just_streams_status(self):
        await self.run_poller(limit=1)
        self.assertEqual(self.seq(), "S")               # and then the next S
        self.assertEqual(self.types(), ["status"])

    async def test_a_new_uuid_re_handshakes_and_sends_only_a_layout_then_a_notice(self):
        old_ids = set(collect_ids(self.gw.tree.tree))
        await self.run_poller(limit=1, poller=self.gw.blackboard_poller)
        self.assertEqual(await self.connect(), ["layout", "blackboard", "robot"])
        self.robot.uuid, self.robot.xml = UUID_B, MODEL_LESS_XML
        await self.run_poller(limit=4)
        self.assertEqual(self.seq(), "STBS")
        layout = self.frames[0]["data"]
        self.assertEqual(layout["root_tree_id"], "MainTree")
        self.assertEqual(sorted(collect_uids(layout)), [1, 2, 3, 4, 5])
        # The next generation's ids: none can match the old tree's cards.
        self.assertEqual(set(collect_ids(layout)) & old_ids, set())
        # No "status" for the buffer that carried the new UUID: it indexes a
        # tree the dashboard has not been sent, so broadcasting it would land
        # those UIDs on the old tree's cards. The note comes after the layout,
        # so the canvas has already redrawn by the time it explains why. Only
        # the next poll's status, under the UUID the handshake adopted, streams.
        self.assertEqual(self.types(), ["layout", "notice", "status"])
        self.assertEqual(self.frames[1]["text"], "New behaviour tree loaded")
        # A dashboard that connects now gets the new layout, but not the old
        # tree's values (stale), nor the notice: unlike every other frame it
        # is never cached, since it reports something the client didn't see.
        self.assertEqual(await self.connect(), ["layout", "robot"])
        # The new tree's first values are a full snapshot again, not changes
        # against the old tree's.
        await self.run_poller(limit=1, poller=self.gw.blackboard_poller)
        self.assertEqual(self.types(), ["blackboard"])

    async def test_the_same_tree_again_is_absorbed_quietly(self):
        # A robot restart yields a fresh publisher UUID even when the tree is
        # unchanged, and a resume after an outage re-handshakes too. Re-rendering
        # the identical canvas would be a flash that reports nothing. The robot
        # frame is sent only on a change: here, only once reachable again.
        cases = [("restart under a new uuid", True, UUID_B, []),
                 ("reconnect after an outage", False, UUID_A, ["robot"])]
        for label, connected, uuid, robot_frames in cases:
            with self.subTest(label):
                await self.fresh_gateway()
                if not connected:
                    await self.lose_robot()
                tree = self.gw.tree
                self.robot.uuid = uuid
                await self.run_poller(limit=3)
                self.assertEqual(self.seq(), "STS")
                self.assertIs(self.gw.tree, tree)                   # not re-parsed
                self.assertEqual(self.types(), robot_frames + ["status"])  # the UUID adopted

    async def test_telemetry_resuming_after_an_outage_re_handshakes(self):
        # Killing a robot and starting another on the same port looks like this
        # from here. Detection must not rest on the new process having drawn a
        # fresh UUID — here it deliberately reuses its predecessor's, and the
        # swap still has to be caught.
        await self.lose_robot()
        self.robot.xml = MODEL_LESS_XML
        await self.run_poller(limit=3)
        self.assertEqual(self.seq(), "STB")
        self.assertEqual(self.types(), ["robot", "layout", "notice"])
        layout = self.frames[1]["data"]
        self.assertEqual(layout["root_tree_id"], "MainTree")
        self.assertEqual(sorted(collect_uids(layout)), [1, 2, 3, 4, 5])

    async def test_an_error_reply_does_not_re_handshake(self):
        self.robot.refusals = {1}
        await self.run_poller(limit=1)
        self.assertEqual(self.seq(), "S")               # and then the next S, not a T
        self.assertEqual(self.frames, [])

    async def test_blackboard_is_sent_as_a_snapshot_then_only_its_changes(self):
        # A fresh dashboard needs every value; after that only what a poll
        # changed goes out, and a poll that changed nothing sends an empty
        # changes frame: its t still moves the panel on, so marks age out.
        # Values are compared field order aside, and sent as the robot sent them.
        door = "DoorClosed::7"
        no_change = {"type": "blackboard_changes", "boards": [], "removed": [], "changes": []}
        polls = [
            ("first poll, empty: a snapshot", {},
             {"type": "blackboard", "data": {}}),
            ("unchanged: an empty changes frame", {}, no_change),
            ("a new board and keys", {"MainTree": {"a": 1, "b": {"y": 1, "x": 2}}},
             {"type": "blackboard_changes", "boards": ["MainTree"], "removed": [],
              "changes": [["MainTree", "a", 1], ["MainTree", "b", {"y": 1, "x": 2}]]}),
            ("same values, fields reordered: no change",
             {"MainTree": {"b": {"x": 2, "y": 1}, "a": 1}}, no_change),
            ("a value changed, a key removed, an empty board",
             {"MainTree": {"a": 2}, door: {}},
             {"type": "blackboard_changes", "boards": [door], "removed": [["MainTree", "b"]],
              "changes": [["MainTree", "a", 2]]}),
            ("a board missing from the sample keeps its keys", {door: {}}, no_change),
        ]
        for label, sample, frame in polls:
            with self.subTest(label):
                self.robot.blackboard = sample
                await self.run_poller(limit=1, poller=self.gw.blackboard_poller)
                self.assertEqual(len(self.frames), 1, self.frames)
                self.assertIsInstance(self.frames[0].pop("t"), int)
                self.assertEqual(self.frames[0], frame)
        # A dashboard connecting now gets every current value at once.
        socket = FakeSocket()
        socket.closed.set()
        with contextlib.redirect_stdout(io.StringIO()):
            await self.gw.ws_handler(socket)
        snapshot = json.loads(socket.sent[1])
        self.assertEqual(snapshot["type"], "blackboard")
        self.assertEqual(snapshot["data"], {"MainTree": {"a": 2}, door: {}})

    async def test_blackboard_values_from_a_retired_tree_are_dropped(self):
        # The blackboard poller does not detect swaps, so one can land while its
        # request is in flight. See the guard in blackboard_poller for why the
        # reply must then be dropped rather than cached.
        # Or the reply comes from the new publisher before the status poller
        # has seen it: its UUID says so.
        swap = parse_layout(MODEL_LESS_XML, 2)
        cases = [("swapped in flight", lambda _r: setattr(self.gw, "tree", swap)),
                 ("another publisher's reply", lambda r: setattr(r, "uuid", UUID_B))]
        for label, change in cases:
            with self.subTest(label):
                await self.fresh_gateway()
                self.robot.on_request[1] = change
                await self.run_poller(limit=1, poller=self.gw.blackboard_poller)
                self.assertEqual(self.types(), [])
                self.assertEqual(await self.connect(), ["layout", "robot"])


class RecordingGatewayTest(unittest.IsolatedAsyncioTestCase):
    """The pollers driving the recorder end to end, against a ``FakeRobot``
    link: a swap, outages, blackboard samples, a publisher that can't record,
    and idling. The recorder's own cases are in test_recorder.py. No dashboard
    is connected unless a test says so: a recording gateway polls regardless."""

    def make_gateway(self, robot=None, record=True, debug=False):
        patch = mock.patch.object(gateway, "POLL_INTERVAL", 0)
        patch.start()
        self.addCleanup(patch.stop)
        return new_gateway(self, link=robot, recording=Recording() if record else None,
                           debug=debug)

    async def run_gateway(self, gw, blackboard=False):
        """Handshake, then the status poller (and optionally the blackboard
        poller), until the robot has answered ``robot.limit`` requests."""
        robot = gw.link
        frames = []

        async def main():
            await gw.fetch_layout()
            pollers = [gw.status_poller()] + ([gw.blackboard_poller()] if blackboard else [])
            await asyncio.gather(*pollers)

        with contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()), \
             mock.patch.object(gateway, "BLACKBOARD_POLL_INTERVAL", 0), \
             mock.patch.object(gateway.websockets, "broadcast",
                               side_effect=lambda _c, m: frames.append(json.loads(m))):
            task = asyncio.create_task(main())
            try:
                await asyncio.wait_for(robot.done.wait(), 2)
                await asyncio.sleep(0)
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        return frames

    def seq(self, robot):
        return "".join(robot.sent)

    async def test_blackboard_polls_interleave_and_are_recorded(self):
        robot = FakeRobot(limit=30)
        gw = self.make_gateway(robot)
        gw.clients = {object()}
        frames = await self.run_gateway(gw, blackboard=True)
        seq = self.seq(robot)
        self.assertIn("B", seq)
        self.assertRegex(seq.replace("B", ""), r"^TrS(St)+S?$")
        track = gw.recording.segments[0].blackboard
        self.assertIsNotNone(track.t_start)
        self.assertEqual(set(track.at(gw.recording.head + 10**6)), {"MainTree"})
        # A snapshot, then a changes frame per poll (the value changes every
        # time), each stamped with klein's clock when its reply arrived.
        bb = [f for f in frames if f["type"].startswith("blackboard")]
        self.assertEqual({f["type"] for f in bb[1:]}, {"blackboard_changes"})
        self.assertEqual(bb[0]["type"], "blackboard")
        ts = [f["t"] for f in bb]
        self.assertGreater(len(ts), 1)
        self.assertEqual(ts, sorted(ts))
        self.assertLess(ts[0], ts[-1])
        self.assertLessEqual(ts[-1], time.monotonic() * 1e6)

    async def test_a_tree_swap_starts_a_segment_with_a_new_layout(self):
        # Between two polls, or between a poll's S and its t: the drain that
        # reaches the new publisher is dropped, not recorded into the old tree.
        for label, at, drained in (("between polls", 7, 1), ("between S and t", 6, 0)):
            with self.subTest(label):
                await self.check_tree_swap(at, drained)

    async def check_tree_swap(self, at, drained):
        robot = FakeRobot(limit=13)
        gw = self.make_gateway(robot)

        def swap(r):
            r.uuid, r.xml = UUID_B, MODEL_LESS_XML
            r.status = b"".join(status_record(uid, 0) for uid in range(1, 6))
            # The blackboard poller's first reply for the new tree lands while
            # the handshake arms, before the layout goes out.
            r.on_letter["r"] = lambda _r: gw._take_blackboard({"MainTree": {"x": 1}},
                                                              time.monotonic())
        robot.on_request[at] = swap
        robot.drains = [[(5, 1, 1)], [(7, 3, 1)]]
        gw.clients = {object()}
        frames = await self.run_gateway(gw)
        self.assertEqual(self.seq(robot), "TBrSSt" "S" "TBrSSt")
        rec = gw.recording
        first, second = rec.segments
        self.assertIs(second.layout, gw.tree)
        self.assertEqual([[s.id for s in run] for run in rec.runs()], [[0], [1]])
        self.assertEqual(rec.gaps, [])
        self.assertEqual(first.head_seq, drained)
        self.assertEqual(second.head_seq, 1)            # drained after the swap
        # Recording adds no frame types for the browser.
        types = [f["type"] for f in frames]
        self.assertEqual(set(types), {"robot", "status", "layout", "notice", "blackboard"})
        # The layout clears a dashboard's values, so the snapshot sent before
        # it is sent again after: else later changes have nothing to apply to.
        swapped = len(types) - 1 - types[::-1].index("layout")
        self.assertEqual(types[swapped - 1:swapped + 2], ["blackboard", "layout", "blackboard"])

    async def test_an_outage_ends_the_segment_and_the_resume_reuses_the_layout(self):
        robot = FakeRobot(limit=13)
        gw = self.make_gateway(robot)
        robot.timeouts = {7}                            # the 2nd poll's S
        heads = []                                      # the head when the robot went
        robot.on_request[7] = lambda r: heads.append(gw.recording.head)
        await self.run_gateway(gw)
        # The same XML again: no first dump to ask for.
        self.assertEqual(self.seq(robot), "TBrSSt" "S" "S" "TrSSt")
        rec = gw.recording
        first, second = rec.segments
        self.assertIs(first.layout, second.layout)      # same XML: one tree run
        self.assertEqual([[s.id for s in run] for run in rec.runs()], [[0, 1]])
        # Ended at the last drain: the last time klein heard from the robot.
        self.assertEqual(first.t_end, heads[0])
        self.assertIsNotNone(first.t_end)
        self.assertLess(first.t_end, second.t_begin)
        self.assertEqual(rec.gaps, [(first.t_end, second.t_begin, "outage")])
        self.assertEqual(gw.tree.generation, 1)         # not re-parsed

    async def test_an_outage_seen_only_by_a_blackboard_timeout_still_gets_a_gap(self):
        # The robot dies while a B is in flight and is back, as a new publisher,
        # before any S times out: B's timeout marks where the segment ends.
        robot = FakeRobot(limit=40)
        gw = self.make_gateway(robot)
        heads = []                          # the head when the re-handshake began

        def die(r):
            r.uuid = UUID_B                 # restarted by the time S gets through
            r.on_letter["T"] = lambda _r: heads.append(gw.recording.head)
            raise RobotTimeout("stub timeout")
        # The poller's B, not the handshake's: armed by then.
        robot.on_letter["r"] = lambda r: r.on_letter.update(B=die)
        await self.run_gateway(gw, blackboard=True)
        first, second = gw.recording.segments[:2]
        self.assertEqual(first.t_end, heads[0])
        self.assertIs(first.layout, second.layout)
        self.assertLess(first.t_end, second.t_begin)
        self.assertEqual(gw.recording.gaps[0], (first.t_end, second.t_begin, "outage"))

    async def test_a_robot_without_recording_gets_no_t_and_the_same_status(self):
        robot = FakeRobot(limit=8)
        robot.supports_recording = False
        gw = self.make_gateway(robot)
        gw.clients = {object()}
        frames = await self.run_gateway(gw)
        self.assertEqual(self.seq(robot), "TBr" "SSSSS")
        self.assertEqual(gw.recording.segments, [])
        self.assertFalse(gw.recorder.armed)
        # Status broadcasts are exactly those of a non-recording gateway.
        plain = FakeRobot(limit=7)
        other = self.make_gateway(plain, record=False)
        other.clients = {object()}
        plain_frames = await self.run_gateway(other)
        self.assertEqual(self.seq(plain), "TBSSSSS")
        self.assertEqual([f for f in frames if f["type"] == "status"],
                         [f for f in plain_frames if f["type"] == "status"])
        # The recorder is told why there is no recording.
        self.assertEqual([f["recording"] for f in frames if f["type"] == "robot"],
                         ["on", "unsupported"])
        self.assertEqual({f["recording"] for f in plain_frames if f["type"] == "robot"}, {"off"})
        # The robot frame says recording is on again after a capable handshake.
        robot.supports_recording, robot.sent, robot.limit = True, [], 4
        robot.done.clear()
        frames = await self.run_gateway(gw)
        self.assertEqual([f["recording"] for f in frames if f["type"] == "robot"], ["on"])

    async def poll_without_clients(self, gw):
        """Handshake, then give both pollers 50 loop turns with no dashboard."""
        with contextlib.redirect_stdout(io.StringIO()), \
             contextlib.redirect_stderr(io.StringIO()):
            await gw.fetch_layout()
        with mock.patch.object(gateway, "BLACKBOARD_POLL_INTERVAL", 0):
            tasks = [asyncio.create_task(gw.status_poller()),
                     asyncio.create_task(gw.blackboard_poller())]
            for _ in range(50):
                await asyncio.sleep(0)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def test_idle_without_clients(self):
        cases = [("recording off", False, True, "TB"),
                 ("robot cannot record", True, False, "TBr")]
        for label, record, supports, expected in cases:
            with self.subTest(label):
                robot = FakeRobot(limit=20)
                robot.supports_recording = supports
                gw = self.make_gateway(robot, record=record)
                await self.poll_without_clients(gw)
                self.assertEqual(self.seq(robot), expected)     # then nothing polled
                if supports:
                    continue
                self.assertEqual(gw.recorder.state, "unsupported")
                # The next handshake tries again, and a robot that can record is polled.
                robot.supports_recording, robot.sent = True, []
                await self.poll_without_clients(gw)
                self.assertEqual(gw.recorder.state, "on")
                self.assertTrue(self.seq(robot).startswith("TrSSt"), self.seq(robot))

    async def test_debug_state_reports_the_recording(self):
        robot = FakeRobot(limit=8)
        robot.drains = [[(10, 1, 1)], [(20, 1, 2)]]
        gw = self.make_gateway(robot, debug=True)
        await self.run_gateway(gw)
        response = answer(gw.routes, "/debug/state")
        self.assertEqual(response.status_code, 200)
        state = json.loads(response.body)
        start = robot.starts[0]
        self.assertTrue(state["recording"])
        self.assertEqual(state["records"], [[start + 10, 1, 1], [start + 20, 1, 2]])
        self.assertEqual(state["segments"], [{"id": 0, "t_begin": start, "t_end": None,
                                              "start_seq": 0, "head_seq": 2,
                                              "start_state": [0] * 14,
                                              "layout_id": 1}])
        self.assertEqual(state["runs"], [[0]])
        self.assertEqual(state["gaps"], [])
        self.assertEqual(state["state"]["1"], {"status": "SUCCESS", "from": None})
        self.assertEqual(state["state"]["2"], {"status": "IDLE", "from": None})
        self.assertEqual(state["t_min"], start)
        self.assertEqual(len(state["bytes"]), 2)
        self.assertEqual(state["blackboard"], [{"seg": 0, "t_start": None, "boards": {},
                                               "changes": []}])
        gw.recording.add_blackboard(start + 30, {"MainTree": {"x": 1}})
        response = answer(gw.routes, "/debug/state")
        self.assertEqual(json.loads(response.body)["blackboard"],
                         [{"seg": 0, "t_start": start + 30, "boards": {"MainTree": start + 30},
                           "changes": [[start + 30, "MainTree", "x", "1"]]}])
        quiet = self.make_gateway()                     # without --debug
        response = answer(quiet.routes, "/debug/state")
        self.assertEqual(response.status_code, 404)


class CliTest(unittest.TestCase):
    def test_record_buffer_durations(self):
        self.assertEqual(cli._duration_us("90s"), 90_000_000)
        self.assertEqual(cli._duration_us("30m"), 1_800_000_000)
        self.assertEqual(cli._duration_us("1h"), 3_600_000_000)
        self.assertEqual(cli._duration_us("30"), 30_000_000)
        self.assertEqual(cli._duration_us("0"), 0)          # recording off
        for bad in ("abc", "-5m", "", "inf", "nan", "infm"):
            with self.subTest(bad), self.assertRaises(argparse.ArgumentTypeError):
                cli._duration_us(bad)

    def gateway_for(self, *argv):
        """The ``recording`` and ``debug`` main_cli would hand the gateway."""
        with mock.patch.object(sys, "argv", ["klein-bt", "--no-browser", *argv]), \
             mock.patch.object(cli, "_port_available", return_value=True), \
             mock.patch.object(cli, "KleinGateway") as cls, \
             mock.patch.object(cli.asyncio, "run", side_effect=lambda coro: coro), \
             contextlib.redirect_stdout(io.StringIO()):
            cli.main_cli()
        return cls.call_args.kwargs

    def test_flags(self):
        cases = [
            ("defaults", (), 600_000_000, False),
            ("--record-buffer 90s", ("--record-buffer", "90s"), 90_000_000, False),
            ("--record-buffer 0", ("--record-buffer", "0"), None, False),
            ("--debug", ("--debug",), 600_000_000, True),
        ]
        for label, argv, keep_us, debug in cases:
            with self.subTest(label):
                kwargs = self.gateway_for(*argv)
                recording = kwargs["recording"]
                self.assertEqual(None if recording is None else recording.keep_us, keep_us)
                self.assertEqual(kwargs["debug"], debug)


if __name__ == "__main__":
    unittest.main()

"""Probes: read what klein actually did, from the outside.

* ``WireTap`` sits between klein and a robot and decodes every Groot2 message.
* ``GatewayProbe`` runs klein's gateway as a subprocess and talks HTTP/WS to it.
* ``BrowserProbe`` drives the dashboard in a real browser (Playwright).

None of them import klein's gateway code: a probe that shared klein's decoding
would agree with klein's bugs.
"""
import asyncio
import base64
import itertools
import json
import os
import struct
import threading
import time
import unittest
import urllib.error
import urllib.request

from tests.harness.targets import PYTHON, REPO_ROOT, Process, free_port, launch

ARTIFACTS_DIR = REPO_ROOT / "tests" / "ui" / "artifacts"      # gitignored
SHOTS = bool(os.environ.get("KLEIN_SHOTS"))     # BrowserProbe.screenshot saves PNGs
# The system colour scheme the browser reports, which the dashboard's Auto
# theme follows: dark (Dim) unless KLEIN_COLOR_SCHEME=light (Crisp).
COLOR_SCHEME = os.environ.get("KLEIN_COLOR_SCHEME", "dark")
# The theme a page shows, "dark" (Dim) or "light" (Crisp): its color-scheme.
THEME = "() => getComputedStyle(document.documentElement).colorScheme"
# An init script: the data-theme <html> has once the page is parsed, before any
# deferred or module script runs (null for Auto), read by PARSED_THEME.
RECORD_PARSED_THEME = """document.addEventListener("readystatechange", () => {
    if (document.readyState === "interactive")
        window.kleinParsedTheme = document.documentElement.dataset.theme || null;
});"""
PARSED_THEME = "() => window.kleinParsedTheme"


# --------------------------------------------------------------------------- #
# WireTap
# --------------------------------------------------------------------------- #
ZMTP_GREETING_SIZE = 64
FLAG_MORE, FLAG_LONG, FLAG_COMMAND = 0x01, 0x02, 0x04


def decode_message(direction, frames):
    """One ZMTP message (all frames up to MORE=0) as a Groot2 record dict."""
    frames = frames[1:]                         # drop the REQ/REP envelope delimiter
    rec = {"dir": direction, "sizes": [len(f) for f in frames]}
    head = frames[0]
    if head == b"error":                        # e.g. `r` on a BT.CPP without recording
        rec["error"] = frames[1].decode("utf-8", "replace")
        return rec
    rec["type"] = chr(head[1])
    rec["id"] = struct.unpack_from("<I", head, 2)[0]
    if len(head) >= 22:                         # replies carry the tree UUID
        rec["uuid"] = head[6:22].hex()
    if len(frames) < 2:
        return rec
    body = frames[1]
    kind = rec["type"]
    if direction == "req":
        rec["arg"] = body[:200].decode("utf-8", "replace")
    elif kind == "t":
        rec["transitions"] = [
            (int.from_bytes(body[o:o + 6], "little"), *struct.unpack_from("<HB", body, o + 6))
            for o in range(0, len(body), 9)]
    elif kind == "S":
        rec["status"] = dict(struct.iter_unpack("<HB", body))
    elif kind == "r":
        rec["payload"] = body.decode("utf-8", "replace")
    return rec


class _ZmtpParser:
    """Incremental ZMTP 3 stream decoder for one direction of one connection."""

    def __init__(self, emit):
        self._buf = bytearray()
        self._greeted = False
        self._frames = []
        self._emit = emit

    def feed(self, data):
        self._buf += data
        if not self._greeted:
            if len(self._buf) < ZMTP_GREETING_SIZE:
                return
            del self._buf[:ZMTP_GREETING_SIZE]
            self._greeted = True
        while len(self._buf) >= 2:
            flags = self._buf[0]
            if flags & FLAG_LONG:
                if len(self._buf) < 9:
                    return
                size, hdr = struct.unpack_from(">Q", self._buf, 1)[0], 9
            else:
                size, hdr = self._buf[1], 2
            if len(self._buf) < hdr + size:
                return
            body = bytes(self._buf[hdr:hdr + size])
            del self._buf[:hdr + size]
            if flags & FLAG_COMMAND:            # READY, PING, … — not messages
                continue
            self._frames.append(body)
            if not flags & FLAG_MORE:
                frames, self._frames = self._frames, []
                self._emit(frames)


class WireTap:
    """A transparent TCP proxy in front of a robot that logs every Groot2 message.

    Point klein at ``tap.port``; the tap forwards bytes unchanged to the
    upstream port, decoding ZMTP 3 on the side. It runs its own asyncio loop in
    a thread, so it works from plain synchronous tests::

        with WireTap(robot.port) as tap:
            ... start klein with --robot-port tap.port ...
            tap.request_sequence(ignore="B")      # e.g. "TSSSSS"

    Each request record carries ``t`` (monotonic), ``wall`` (time.time()),
    ``conn`` (connection number), ``type``, ``id``, ``arg``, ``sizes``, and once
    answered, ``reply`` — the reply record, with ``uuid``, ``sizes``, ``t`` and
    the decoded ``transitions`` (t), ``status`` (S) or ``payload`` (r).
    """

    def __init__(self, upstream_port):
        self.upstream = ("127.0.0.1", upstream_port)
        self.port = None
        self._lock = threading.Lock()
        self._messages = []
        self._pending = {}          # conn -> requests awaiting their reply
        self._conn_ids = itertools.count(1)
        self._loop = None
        self._thread = None
        self._server = None
        self._writers = set()

    # -- lifecycle ------------------------------------------------------ #
    def start(self):
        ready = threading.Event()
        self._loop = asyncio.new_event_loop()

        def run():
            asyncio.set_event_loop(self._loop)
            self._loop.run_until_complete(self._open())
            ready.set()
            self._loop.run_forever()

        self._thread = threading.Thread(target=run, name="wiretap", daemon=True)
        self._thread.start()
        if not ready.wait(5):
            raise RuntimeError("wire tap failed to start")
        return self

    async def _open(self):
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    def stop(self):
        if self._loop is None:
            return
        async def close():
            self._server.close()
            for w in list(self._writers):
                w.close()
            tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        asyncio.run_coroutine_threadsafe(close(), self._loop).result(5)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)
        self._loop.close()
        self._loop = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # -- proxying ------------------------------------------------------- #
    async def _handle(self, client_r, client_w):
        conn = next(self._conn_ids)
        try:
            up_r, up_w = await asyncio.open_connection(*self.upstream)
        except OSError:                     # robot down: klein sees a refused connection
            client_w.close()
            return
        self._writers |= {client_w, up_w}
        req = _ZmtpParser(lambda frames: self._record(conn, "req", frames))
        rep = _ZmtpParser(lambda frames: self._record(conn, "rep", frames))
        await asyncio.gather(self._pipe(client_r, up_w, req), self._pipe(up_r, client_w, rep))
        self._writers -= {client_w, up_w}

    @staticmethod
    async def _pipe(reader, writer, parser):
        try:
            while data := await reader.read(65536):
                parser.feed(data)
                writer.write(data)
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()

    def _record(self, conn, direction, frames):
        rec = decode_message(direction, frames)
        rec.update(t=time.monotonic(), wall=time.time(), conn=conn)
        with self._lock:
            self._messages.append(rec)
            pending = self._pending.setdefault(conn, [])
            if direction == "req":
                pending.append(rec)
            elif pending:                   # REQ/REP strictly alternates per connection
                pending.pop(0)["reply"] = rec

    # -- reading -------------------------------------------------------- #
    def messages(self):
        with self._lock:
            return list(self._messages)

    def requests(self, types=None):
        """Request records in order (optionally only these letters)."""
        return [m for m in self.messages()
                if m["dir"] == "req" and (types is None or m["type"] in types)]

    def request_sequence(self, ignore=""):
        """The request letters in order, e.g. ``"TSSBSS"``; ``ignore`` drops
        letters (``"B"`` hides the 2 Hz blackboard poll)."""
        return "".join(m["type"] for m in self.requests() if m["type"] not in ignore)

    def transitions(self):
        """Every transition in every answered ``t``, as ``(offset_us, uid, status)``."""
        return [tr for m in self.requests("t") for tr in m.get("reply", {}).get("transitions", [])]

    def wait_for(self, predicate, timeout=10.0, interval=0.05):
        """Poll ``predicate(tap)`` until true; returns it, or False on timeout."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = predicate(self)
            if result:
                return result
            time.sleep(interval)
        return predicate(self)


# --------------------------------------------------------------------------- #
# GatewayProbe
# --------------------------------------------------------------------------- #
class GatewayProbe(Process):
    """klein's gateway as a subprocess (``python -m klein.cli``) on a free port.

    ``fetch(path)`` does HTTP; ``watch()`` holds a WebSocket open — which is
    also what makes a gateway with ``--record-buffer 0`` poll the robot at all
    — and collects the frames it receives. ``debug_state()`` reads ``GET
    /debug/state``, the read-only dump behind ``--debug`` (``debug=True``);
    without it the route 404s and this returns ``None`` (use
    ``require_debug_state()`` to skip instead). ``poll_interval`` (seconds)
    speeds up the status poll, and so the mock, which steps once per poll.
    ``static_dir`` serves the dashboard from another directory (a test's
    changed copy of ``klein/static``); ``restart(static_dir=)`` changes it.
    """

    # ``poll_interval`` runs the same CLI with the gateway's status poll
    # interval changed — a module setting, deliberately not a flag.
    _FAST_POLL = ("import sys; from klein import cli, gateway; "
                  "gateway.POLL_INTERVAL = float(sys.argv.pop(1)); cli.main_cli()")

    name = "gateway"

    def __init__(self, robot_port, debug=False, extra_args=(), poll_interval=None,
                 static_dir=None):
        super().__init__()
        self.static_dir = static_dir
        self.robot_port = robot_port
        self.args = (["--debug"] if debug else []) + list(extra_args)
        self.launcher = (["-m", "klein.cli"] if poll_interval is None
                         else ["-c", self._FAST_POLL, str(poll_interval)])

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout=10.0):
        self._start(free_port, timeout)
        return self

    def restart(self, timeout=10.0, static_dir=None):
        """A new gateway process on the *same* port (so no port retry),
        serving ``static_dir`` if given, else the same dashboard as before."""
        self.stop()
        self.static_dir = static_dir or self.static_dir
        self._start(None, timeout)
        return self

    def _launch_args(self):
        """``self.launcher``, with ``gateway.STATIC_DIR`` set first when
        ``static_dir`` is: a module setting, deliberately not a flag."""
        if self.static_dir is None:
            return self.launcher
        code = (self.launcher[1] if self.launcher[0] == "-c"
                else "from klein import cli; cli.main_cli()")
        return ["-c", f"from klein import gateway; gateway.STATIC_DIR = {str(self.static_dir)!r}; "
                + code, *self.launcher[2:]]

    def _start(self, pick_port, timeout):
        launcher = self._launch_args()
        argv = lambda port: [PYTHON, *launcher, "--robot-host", "127.0.0.1",
                             "--robot-port", str(self.robot_port), "--port", str(port),
                             "--no-browser", *self.args]

        def ready(port, proc):
            # Served by this gateway, which says so once it listens: one that
            # lost its port exits, while whatever took the port answers / too.
            seen = len(self.log())
            live = f"live on http://localhost:{port}"
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and proc.poll() is None:
                try:
                    if live in self.log()[seen:] and self.fetch("/", timeout=0.5)[0] == 200:
                        return
                except OSError:
                    pass
                time.sleep(0.05)
            raise RuntimeError(f"gateway never served / on port {port}\n{self.log()[-2000:]}")

        launch(self, argv, pick_port, ready=ready)

    def fetch(self, path, timeout=5.0):
        """``(status, headers, body_bytes)`` for a GET; HTTP errors are returned, not raised."""
        try:
            with urllib.request.urlopen(self.url + path, timeout=timeout) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def debug_state(self):
        status, _headers, body = self.fetch("/debug/state")
        if status == 404:
            return None
        if status != 200:
            raise RuntimeError(f"/debug/state answered {status}: {body[:200]!r}")
        return json.loads(body)

    def require_debug_state(self):
        state = self.debug_state()
        if state is None:
            raise unittest.SkipTest("gateway has no /debug/state (it is served "
                                    "only with --debug: GatewayProbe(debug=True))")
        return state

    def watch(self):
        """A context manager holding one WebSocket open; see ``DashboardSocket``."""
        return DashboardSocket(self.url.replace("http", "ws", 1) + "/ws")


class DashboardSocket:
    """A WebSocket to the gateway, collecting frames on a background thread.

    ``frames`` holds decoded JSON for text frames and raw ``bytes`` for binary
    ones, in arrival order. ``of_type("layout")`` filters text frames.
    """

    def __init__(self, url):
        self.url = url
        self.frames = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._error = None

    def __enter__(self):
        from websockets.sync.client import connect
        self._ws = connect(self.url, open_timeout=5, max_size=None)

        def run():
            while not self._stop.is_set():
                try:
                    msg = self._ws.recv(timeout=0.1)
                except TimeoutError:
                    continue
                except Exception as exc:        # closed by the server
                    self._error = exc
                    return
                frame = json.loads(msg) if isinstance(msg, str) else msg
                with self._lock:
                    self.frames.append(frame)

        self._thread = threading.Thread(target=run, name="dashboard-ws", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(2)
        self._ws.close()

    def of_type(self, kind):
        with self._lock:
            return [f for f in self.frames if isinstance(f, dict) and f.get("type") == kind]

    def wait_for(self, predicate, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = predicate(self)
            if result:
                return result
            time.sleep(0.05)
        return predicate(self)


# --------------------------------------------------------------------------- #
# BrowserProbe
# --------------------------------------------------------------------------- #
# Installed before the dashboard's own scripts: remembers the last status frame
# the page received, so a test can read the DOM and the frame it should show in
# one synchronous evaluate (JS runs one task at a time, so the two agree).
_CAPTURE_WS = """
(() => {
  const Native = window.WebSocket;
  const cap = window.__kleinProbe = { frames: 0, types: {}, lastStatus: null, statuses: [] };
  function Tapped(...args) {
    const ws = new Native(...args);
    ws.addEventListener("message", (ev) => {
      if (typeof ev.data !== "string") return;
      try {
        const m = JSON.parse(ev.data);
        cap.frames++;
        cap.types[m.type] = (cap.types[m.type] || 0) + 1;
        if (m.type === "status") {
          cap.lastStatus = m.data;
          cap.statuses.push(m.data);          // the last few, for lag-tolerant checks
          if (cap.statuses.length > 50) cap.statuses.shift();
        }
      } catch (e) { /* not JSON: not ours to judge */ }
    });
    return ws;
  }
  Tapped.prototype = Native.prototype;
  for (const k of ["CONNECTING", "OPEN", "CLOSING", "CLOSED"]) Tapped[k] = Native[k];
  window.WebSocket = Tapped;
})();
"""

# Every node card, straight from the DOM. The uid is read from the d3 datum the
# card is bound to; everything else is what the user sees: the name, the
# state the card is painted in (its data-status and data-from, which
# styles.css paints the outline and the cap by) with the words its cap says,
# and whether it wears the selection's ring (data-selected).
_READ_NODES = """
() => [...document.querySelectorAll("#canvas g.node")].map((g) => {
  const d = (g.__data__ && g.__data__.data) || {};
  const name = g.querySelector(".node-name"), cap = g.querySelector(".node-cap");
  return {
    uid: d.uid === undefined ? null : d.uid,
    id: d.id === undefined ? null : d.id,
    name: name ? name.textContent : null,
    status: g.dataset.status === undefined ? null : g.dataset.status,
    from: g.dataset.from === undefined ? null : g.dataset.from,
    label: cap ? cap.getAttribute("aria-label") : null,
    selected: g.hasAttribute("data-selected"),
    classes: g.getAttribute("class"),
  };
})
"""

# The search on each card: data-match, the card's opacity, its underlined
# characters, its +N's mark for hidden matches, the preview's outline.
_READ_CARD_SEARCH = """
() => [...document.querySelectorAll("#canvas g.node")].map((g) => {
  const hits = g.querySelector(".fold-toggle.folded .fold-hits");
  return { uid: g.__data__.data.uid, match: g.dataset.match ?? null,
           opacity: Number(getComputedStyle(g).opacity),
           underlined: Number(g.querySelector(".hit-u").dataset.chars || 0),
           hidesMatches: Boolean(hits) && getComputedStyle(hits).display !== "none",
           preview: g.hasAttribute("data-preview") };
})
"""

# The inspector as shown, or null while it is closed: what it shows
# (data-kind "node" or "key"), its name (a node's, or a key's) and what
# follows it ([text, tooltip]: a node's "#uid", a key's board and its full
# path), ‹ and › enabled, the other view's button ([view, tooltip]), its
# box and whether it shows all it holds (no scrolling inside); with a
# recording shown, its strip (else null): its kind (data-kind "node",
# "number", "enum", "object"), the window it spans (data-t0, data-t1), its
# box, each shape ([data-shape, its data-status or data-value or null]),
# whether a pin is current and the cursor's x (null when off it); and the
# facts under it: the lead, and a node's [✓, ✕] counts (null when none
# shown) or a key's count of changes. A node: its uid (data-uid), the words
# its status cap says, its path ([uid, name] per ancestor button), its type
# (null when it is its name) and each port ([name, the value shown for it or
# null, the row's text]). A key: its value as shown, the value's detail
# ([label or null, text] per entry) and the uids of its writers and
# readers, each a button, with the status each one's mark says.
_READ_INSPECTOR = """
() => {
  const p = document.getElementById("inspector");
  if (p.hidden) return null;
  const id = (i) => document.getElementById(i);
  const uids = (i) => [...id(i).querySelectorAll("button[data-uid]")].map((b) => Number(b.dataset.uid));
  const strip = id("insp-strip"), counts = id("insp-counts"), on = !id("insp-activity").hidden;
  const cursor = strip.querySelector("[data-shape=cursor]");
  const shown = {
    kind: p.dataset.kind, name: id("insp-name").textContent,
    sub: [id("insp-sub").textContent, id("insp-sub").title],
    steps: [!id("insp-prev").disabled, !id("insp-next").disabled],
    open: [id("insp-open").dataset.view, id("insp-open").title],
    box: p.getBoundingClientRect().toJSON(), fits: p.scrollHeight <= p.clientHeight,
    strip: on ? { kind: strip.dataset.kind, t0: Number(strip.dataset.t0), t1: Number(strip.dataset.t1),
                  box: strip.getBoundingClientRect().toJSON(),
                  shapes: [...strip.querySelectorAll("[data-shape]:not([data-shape=cursor])")]
                    .map((e) => [e.dataset.shape, e.dataset.status ?? e.dataset.value ?? null]),
                  current: Boolean(strip.querySelector("[data-current]")),
                  cursor: cursor ? parseFloat(cursor.style.left) : null } : null,
    facts: on ? { lead: id("insp-lead").textContent,
                  counts: p.dataset.kind === "key" ? counts.textContent
                    : "ok" in counts.dataset ? [Number(counts.dataset.ok), Number(counts.dataset.bad)] : null }
              : null,
  };
  if (p.dataset.kind === "key") {
    const marks = (i) => [...id(i).querySelectorAll("button[data-uid] [aria-label]")]
      .map((m) => m.getAttribute("aria-label"));
    return { ...shown, value: id("insp-value").textContent,
      detail: [...id("insp-detail").querySelectorAll("dd")].map((d) =>
        [d.previousElementSibling?.tagName === "DT" ? d.previousElementSibling.textContent : null,
         d.textContent]),
      writers: uids("insp-writers"), readers: uids("insp-readers"),
      marks: [...marks("insp-writers"), ...marks("insp-readers")] };
  }
  return { ...shown, uid: Number(p.dataset.uid),
    status: p.querySelector("#insp-cap [aria-label]").getAttribute("aria-label"),
    path: [...p.querySelectorAll("#insp-path button[data-uid]")]
      .map((b) => [Number(b.dataset.uid), b.textContent]),
    type: id("insp-type").hidden ? null : id("insp-type").textContent,
    ports: [...p.querySelectorAll("#insp-port-list [data-port]")]
      .map((d) => [d.dataset.port, d.dataset.value ?? null, d.textContent]) };
}
"""

# The Blackboard panel as shown, from its data hooks, in one task: its
# header's title and count; per board (data-board) its count and per key
# (data-key) the value shown; the keys marked as just changed (data-mark
# "changed"), the rows fading (data-fresh), the selected key ([board, key],
# aria-current), the boards open (aria-expanded) and the empty line (null
# while hidden). Also a part of other one-task reads.
BOARDS = """() => {
  const boards = {}, counts = {}, open = {}, marked = [];
  let selected = null;
  for (const g of document.querySelectorAll("#bb-groups [data-board]")) {
    const name = g.dataset.board;
    boards[name] = {};
    counts[name] = g.querySelector('[data-part="count"]').textContent;
    open[name] = g.querySelector("[aria-expanded]").getAttribute("aria-expanded") === "true";
    for (const r of g.querySelectorAll("[data-key]")) {
      boards[name][r.dataset.key] = r.querySelector('[data-part="value"]').textContent;
      if (r.dataset.mark === "changed") marked.push([name, r.dataset.key]);
      if (r.hasAttribute("aria-current")) selected = [name, r.dataset.key];
    }
  }
  const empty = document.getElementById("bb-empty");
  return { title: document.querySelector('#sidebar [data-part="title"]').textContent,
           count: document.getElementById("bb-count").textContent,
           boards, counts, open, marked, selected,
           fading: document.querySelectorAll("#bb-groups [data-fresh]").length,
           empty: empty.hidden ? null : empty.textContent };
}"""

# The screen box of a uid's card (its body, data-part="card").
_CARD_BOX = """(u) => [...document.querySelectorAll("#canvas g.node")]
  .find((g) => g.__data__.data.uid === u).querySelector('[data-part="card"]')
  .getBoundingClientRect().toJSON()"""

# No card or edge has a d3 transition left: d3 deletes ``__transition`` from
# an element when its last one ends (the enter ones run 250 ms).
CARDS_SETTLED = ("![...document.querySelectorAll('#canvas g.node, #canvas path.link')]"
                 ".some(el => el.__transition)")
# The canvas is still: the cards and edges, and the camera, whose every move
# is a d3 transition on ``#canvas``. A JS expression, for a test that waits
# for it together with something else (``BrowserProbe.settle`` alone).
SETTLED = f"!document.getElementById('canvas').__transition && {CARDS_SETTLED}"

# The bar's mode ("live", "past", "offline", "file") and its live box's
# tooltip.
_READ_CONNECTION = """
() => {
  const box = document.getElementById("tr-live");
  return { mode: box ? box.dataset.mode : null, detail: box ? box.title : null };
}
"""
# The bar's mode as a JS expression.
MODE = "document.getElementById('tr-live').dataset.mode"
# Whether the live box is a button (Go live, Go to end), as a JS expression.
GO_SHOWN = "['go-live', 'go-end'].includes(document.getElementById('tr-live').dataset.state)"


# The Timeline's rows as listed, from their data hooks: a node's (uid) or a
# key's (board, key), its id, whether it is a section's header, kept only
# for the rows under it (the filter), folded, a container (its chevron), its
# +N and that ring's status, selected, and a selected key's link to it.
_TIMELINE_ROWS = """() => [...document.querySelectorAll('#tl-rows .tl-row')].map(r => {
  const fold = r.querySelector('[data-part=fold]');
  return { id: r.dataset.id, uid: r.dataset.uid === undefined ? null : Number(r.dataset.uid),
           board: r.dataset.board ?? null, key: r.dataset.key ?? null,
           header: r.hasAttribute('data-header'), context: r.hasAttribute('data-context'),
           folded: r.hasAttribute('data-folded'), expandable: !!r.querySelector('[data-part=chevron]'),
           fold: fold ? fold.textContent : null, worst: fold ? fold.dataset.worst : null,
           selected: r.hasAttribute('data-selected'), link: r.dataset.link ?? null,
           hover: r.hasAttribute('data-hover') };
})"""

# Every Timeline row's shapes on screen, from their data hooks: its uid, id,
# whether it heads a section, its tint, its row's middle (y), and per kind
# (bars, caps, marks: data-shape) [left, right, status], the changes below
# a folded row (kids) and a header's failures inside it (fails) [left, right].
_TIMELINE_SHAPES = """() => [...document.querySelectorAll('#tl-rows [data-id]')].map(r => {
  const shapes = (kind) => [...r.querySelectorAll(`[data-shape="${kind}"]`)].map(e => {
    const b = e.getBoundingClientRect();
    return [b.left, b.right, e.dataset.status === undefined ? null : Number(e.dataset.status)]; });
  const box = r.getBoundingClientRect();
  return { uid: r.dataset.uid === undefined ? null : Number(r.dataset.uid), name: r.dataset.id,
           header: r.hasAttribute('data-header'), tint: r.dataset.tint, y: box.top + box.height / 2,
           bars: shapes('bar'), caps: shapes('cap'), marks: shapes('mark'), kids: shapes('kid'),
           fails: shapes('fail') };
})"""

# The Log's rows in view, top to bottom, from their data hooks: record (seg,
# seq), node uid, time text, the selected node's fill, the cursor's bar, and
# whether the row shows whole below the sticky head; and how many Timeline
# rows show whole below the axis.
_ROWS_IN_VIEW = """() => {
  const whole = (b, box) => b.top >= box.top - 0.5 && b.bottom <= box.bottom + 0.5;
  const body = document.getElementById('log-body').getBoundingClientRect();
  const logBox = { top: document.querySelector('.log-head').getBoundingClientRect().bottom,
                   bottom: body.bottom };
  const log = [...document.querySelectorAll('#log-rows .log-row:not([hidden])')].map(r => {
    const b = r.getBoundingClientRect();
    return { seg: Number(r.dataset.seg), seq: Number(r.dataset.seq), uid: Number(r.dataset.uid),
             time: r.querySelector('.log-time').textContent, selected: r.hasAttribute('data-selected'),
             cursor: r.hasAttribute('data-cursor'), top: b.top, whole: whole(b, logBox) };
  }).filter(r => r.top < body.bottom && r.top + 1 > body.top).sort((a, b) => a.top - b.top);
  const tlBox = { top: document.querySelector('.tl-head').getBoundingClientRect().bottom,
                  bottom: document.getElementById('tl-panel').getBoundingClientRect().bottom };
  const timeline = [...document.querySelectorAll('#tl-rows .tl-row')]
    .filter(r => whole(r.getBoundingClientRect(), tlBox)).length;
  return { log, timeline };
}"""

# The two overview strips as drawn, in one task, and the Timeline's debug
# (its window, the cursor): per strip ("bar", the bar's; "zoomed", the
# zoomed-in one) its own debug (place and range), the box's and the cursor
# line's boxes (null when hidden), every gap's, offline hatch's, run tab's,
# pin's and start mark's [left, right], the run tabs' numbers, the current
# pin's, every pin's box, and the ticks' labels. From the strips' data hooks (data-part, data-mark).
OVERVIEW = """() => {
  const strip = (id, name) => {
    const el = document.getElementById(id);
    const box = (part) => { const e = el.querySelector(`[data-part="${part}"]`);
                            return !e || e.hidden ? null : e.getBoundingClientRect().toJSON(); };
    const marks = (sel) => [...el.querySelectorAll(sel)].map(e => {
      const b = e.getBoundingClientRect(); return [b.left, b.right]; });
    return { ov: strips[name].debug(), box: box('box'), cursor: box('cursor'),
             gaps: marks('[data-mark="gap"]'), offline: marks('[data-mark="offline"]'),
             runs: marks('[data-mark="run"]'),
             numbers: [...el.querySelectorAll('[data-mark="run"]')].map(e => e.dataset.run),
             pins: marks('[data-mark="pin"]'), current: marks('[data-mark="pin"][data-current]'),
             start: marks('[data-mark="start"]'),
             pinBoxes: [...el.querySelectorAll('[data-mark="pin"]')].map(e => e.getBoundingClientRect().toJSON()),
             ticks: [...el.querySelectorAll('[data-part="tick"]')].map(t => t.textContent) };
  };
  return { bar: strip('overview', 'bar'), zoomed: strip('zoomed', 'zoomed'),
           tl: KleinTimeline.debug() };
}"""
# The overview strips' elements, by the name the probes use.
STRIPS = {"bar": "overview", "zoomed": "zoomed"}

# The cursor flag of the view shown (data-time: the zoomed-in strip's in the
# Tree view, the Timeline ruler's in the Timeline view), as a JS expression.
_FLAG = ("document.querySelector(document.body.dataset.view === 'timeline'"
         " ? '#tl-flag' : '#zoomed [data-time]')")
# The time shown for the cursor (the flag's text, "" while it is hidden: live,
# offline) and its tooltip (the wall clock), as JS expressions: tests read the
# shown time only through these, ``bar()``'s ``time`` / ``timeTip`` and
# ``flag()``.
SHOWN_TIME = f"({_FLAG}.hidden ? '' : {_FLAG}.textContent)"
SHOWN_TIME_TIP = f"({_FLAG}.hidden ? '' : {_FLAG}.title)"

# The cursor flag as shown: null while hidden, else its text, its tooltip,
# the side of the cursor it runs to (data-side: "right", or "left" flipped
# at the row's end), the view it is in, its box, the box of the row it sits
# in (its strip, or the Timeline's ruler track) and the boxes of the tick
# labels it leaves shown.
FLAG = f"""() => {{
  const f = {_FLAG};
  if (f.hidden) return null;
  const tl = f.id === 'tl-flag';
  const row = document.querySelector(tl ? '#tl-ruler-track' : '#zoomed [data-part="strip"]');
  const ticks = [...document.querySelectorAll(tl ? '#tl-ruler-track [data-part="tick"]'
                                                 : '#zoomed [data-part="tick"]')];
  return {{ text: f.textContent, title: f.title, side: f.dataset.side, view: tl ? 'timeline' : 'tree',
           box: f.getBoundingClientRect().toJSON(), row: row.getBoundingClientRect().toJSON(),
           ticks: ticks.filter(t => !t.hasAttribute('data-covered'))
                       .map(t => t.getBoundingClientRect().toJSON()) }};
}}"""

# The long strip's scrollbar as drawn (``BrowserProbe.scrollbar``).
SCROLLBAR = """() => {
  const el = document.getElementById('overview');
  const box = (sel) => { const e = el.querySelector(sel);
                         return e.hidden ? null : e.getBoundingClientRect().toJSON(); };
  return { shown: getComputedStyle(el.querySelector('[data-part="scrollbar"]')).opacity === '1',
           track: box('[data-part="scrollbar"]'), thumb: box('[data-part="thumb"]'),
           ov: strips.bar.debug() }; }"""

# The canvas's zoom buttons as drawn (``BrowserProbe.zoom_buttons``): the
# group's box (null when hidden), each button's tooltip and disabled state,
# and the boxes of what it must stay clear of (null while not shown).
ZOOM_BUTTONS = """() => {
  const shown = (e) => e && !e.closest('[hidden]') && getComputedStyle(e).visibility !== 'hidden';
  const box = (e) => shown(e) ? e.getBoundingClientRect().toJSON() : null;
  const group = document.querySelector('[data-part="zoom"]');
  const button = (name) => { const b = group.querySelector(`[data-part="zoom-${name}"]`);
                             return { title: b.title, disabled: b.disabled }; };
  const id = (i) => document.getElementById(i);
  return { box: box(group), out: button('out'), fit: button('fit'), in: button('in'),
           clear: { inspector: box(id('inspector')), zoomed: box(id('zoomed')), bar: box(id('bar')) } };
}"""

# The bar as shown: its mode (data-mode), the live box (its data-state:
# "live", "go-live", "offline", "end", "go-end"; its word and tooltip), the
# time shown and its tooltip (the cursor flag's), whether the live box is a button (Go live, Go
# to end), the window's length in − 30 s + ("" without a recording), the
# failure buttons in the transport (each one's disabled state, tooltip and
# whether its icon is failure-red), and the boxes of the bar and its parts
# in order.
_READ_BAR = f"""() => {{
  const id = (i) => document.getElementById(i);
  const box = (e) => e.getBoundingClientRect().toJSON();
  const live = id('tr-live'), span = id('tr-span');
  const red = document.createElement('span');
  red.style.color = 'var(--color-FAILURE)';
  id('bar').append(red);
  const failure = getComputedStyle(red).color;
  red.remove();
  const fail = (i) => {{ const b = id(i);
    return {{ disabled: b.disabled, title: b.title, red: getComputedStyle(b).color === failure }}; }};
  return {{
    mode: live.dataset.mode,
    live: {{ state: live.dataset.state, word: id('tr-live-word').textContent, title: live.title }},
    time: {SHOWN_TIME}, timeTip: {SHOWN_TIME_TIP}, goLive: {GO_SHOWN},
    span: span.hasAttribute('data-empty') ? '' : id('tr-span-value').value,
    failures: {{ prev: fail('tr-fail-prev'), next: fail('tr-fail-next') }},
    pastEdge: getComputedStyle(id('past-edge')).display !== 'none',
    box: box(id('bar')),
    parts: Object.fromEntries([['transport', 'transport'], ['live', 'tr-live'], ['span', 'tr-span'],
                               ['overview', 'overview']].map(([name, i]) => [name, box(id(i))])),
  }};
}}"""

# The rail's recorder as shown: its state (data-state), its mark
# (data-mark, or "icon" for an opened file's icon), whether the mark is the
# recorder's red (--rec), its tooltip, Save, the heights of its two rows and
# the boxes of the recorder, Save and the rail.
_READ_RECORDER = """() => {
  const id = (i) => document.getElementById(i);
  const r = id('recorder'), save = id('rec-save');
  const mark = id('rec-mark');
  const box = (e) => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.width, b.height]; };
  const red = document.createElement('span');
  red.style.color = 'var(--rec)';
  r.append(red);
  const rec = getComputedStyle(red).color;
  red.remove();
  const svg = mark.querySelector('svg');
  return {
    state: r.dataset.state,
    mark: mark.querySelector('[data-mark]')?.dataset.mark ?? (svg ? 'icon' : null),
    red: Boolean(svg) && getComputedStyle(svg).color === rec,
    title: id('rec-info').title,
    save: { shown: save.getClientRects().length > 0, disabled: save.disabled, hidden: save.hidden,
            title: save.title },
    rows: ['rec-mark', 'rec-save-slot'].map(i => id(i).getBoundingClientRect().height),
    boxes: [r, save, id('rail')].map(box),
  };
}"""

# Resolves once the next frame has been painted (the first rAF reaches the
# frame, the second runs after it rendered).
NEXT_FRAME = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"

# The bar's live box: Go live in the past.
BACK_TO_LIVE = "#tr-live"
# The bar's − and + (a shorter, a longer window).
SHORTER, LONGER = "#tr-shorter", "#tr-longer"
# The transport's previous and next failure buttons, and how they read
# (``BrowserProbe.bar``'s ``failures``) without a failure: both disabled,
# their tooltips name and key only.
PREV_FAILURE, NEXT_FAILURE = "#tr-fail-prev", "#tr-fail-next"
NO_FAILURES = {"prev": {"disabled": True, "title": "Previous failure Shift+←", "red": False},
               "next": {"disabled": True, "title": "Next failure Shift+→", "red": False}}

# Recording frames handed straight to the page's store, then one render.
_FEED = """(frames) => { for (const f of frames) {
    if (f.text) { recordingStore.ingest(JSON.parse(f.text)); continue; }
    recordingStore.ingest(Uint8Array.from(atob(f.b64), c => c.charCodeAt(0)).buffer); }
    requestRender({ boards: true }); }"""

# What the blackboard panel prints for each value: the dashboard's own
# renderer (its formatting is tested elsewhere; callers check which value).
_SUMMARIES = """(boards) => Object.fromEntries(Object.entries(boards).map(([name, entries]) =>
  [name, Object.fromEntries(Object.entries(entries).map(([k, v]) =>
    [k, KleinRenderers.renderValue(v).summary]))]))"""


# Open every folded node of the tree on the canvas, with one relayout; how
# many were folded.
UNFOLD_ALL = "() => KleinTree.unfoldAll()"


def label_to_state(label):
    """A card cap's words as ``{"status", "from"}``: "Running" is RUNNING,
    "was Success" is IDLE-from-SUCCESS."""
    if label and label.startswith("was "):
        return {"status": "IDLE", "from": label[4:].upper()}
    return {"status": label.upper() if label else label, "from": None}


def card_state(node):
    """A card's state as painted (``nodes()``'s ``status`` and ``from``), or,
    when its cap's words say otherwise, a status naming the disagreement, so
    no oracle can pass it."""
    painted = {"status": node["status"], "from": node["from"]}
    if label_to_state(node["label"]) != painted:
        return {"status": f"cap says {node['label']!r}, painted {painted}", "from": None}
    return painted


class BrowserProbe:
    """The dashboard in a real headless browser, via Playwright's sync API.

    Uses the installed Google Chrome (``channel="chrome"``) and falls back to
    Playwright's own Chromium; raises ``unittest.SkipTest`` when Playwright or
    any browser is unavailable, so UI checks skip rather than fail.
    """

    def __init__(self, base_url, viewport=(1400, 900)):
        self.base_url = base_url
        self.viewport = {"width": viewport[0], "height": viewport[1]}
        self._pw = self.browser = self.page = None
        self.console = []                   # console messages + page errors

    def start(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest("Playwright not installed (pip install -e '.[dev]')") from None
        self._pw = sync_playwright().start()
        errors = []
        for kwargs in ({"channel": "chrome"}, {}):
            try:
                self.browser = self._pw.chromium.launch(headless=True, **kwargs)
                break
            except Exception as exc:
                errors.append(f"{kwargs or 'bundled chromium'}: {str(exc).splitlines()[0]}")
        if self.browser is None:
            self._pw.stop()
            raise unittest.SkipTest("no browser Playwright can launch: " + "; ".join(errors))
        self._new_page(COLOR_SCHEME)
        return self

    def _new_page(self, color_scheme, init_script=None):
        """A page of the browser for this probe, the WebSocket tapped, its
        console and errors kept; ``init_script`` runs before the page's own."""
        self.page = self.browser.new_page(viewport=self.viewport, color_scheme=color_scheme)
        self.page.add_init_script(_CAPTURE_WS)
        if init_script:
            self.page.add_init_script(init_script)
        self.page.on("console", lambda m: self.console.append(f"{m.type}: {m.text}"))
        self.page.on("pageerror", lambda e: self.console.append(f"pageerror: {e}"))

    def new_page(self, init_script=None, color_scheme=COLOR_SCHEME):
        """Another page of this browser, as a probe of its own (same base
        URL and viewport), with ``init_script`` run before the page's own
        (storage that throws, say). End it with ``close()``, not ``stop()``,
        which would close the shared browser."""
        other = BrowserProbe(self.base_url, (self.viewport["width"], self.viewport["height"]))
        other.browser = self.browser
        other._new_page(color_scheme, init_script)
        return other

    def close(self):
        """Close this probe's page (one from ``new_page``)."""
        self.page.close()

    def stop(self):
        if self.browser is not None:
            self.browser.close()
            self.browser = None
        if self._pw is not None:
            self._pw.stop()
            self._pw = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    # -- navigation ------------------------------------------------------ #
    def open(self, path="/", wait_nodes=1, timeout=10.0, fresh=False, unfold=False):
        """Load the dashboard and wait for ``wait_nodes`` settled cards (0:
        don't wait). ``fresh`` clears its localStorage first (panel sizes,
        the view, the settings), so it opens as on a first visit. A tree opens with
        its SubTree cards folded; ``unfold`` keeps opening every fold while
        it waits (``wait_for_nodes``), so ``wait_nodes`` can count every node."""
        if fresh:
            self.page.goto(self.base_url + path)
            self.page.evaluate("() => localStorage.clear()")
        self.page.goto(self.base_url + path)
        if wait_nodes:
            self.wait_for_nodes(wait_nodes, timeout, unfold=unfold)
        return self

    def unfold_all(self):
        """Open every fold on the canvas (``KleinTree.unfoldAll``), and
        wait for the cards to settle."""
        self.wait_for_nodes(1, unfold=True)

    def next_frame(self):
        """Wait until the page has painted its next frame."""
        self.page.evaluate(NEXT_FRAME)

    def go_live(self):
        """Back to live (what "Go live" and Esc do), unless already live."""
        self.page.evaluate("() => { if (clock.mode !== 'live') KleinBar.goLive(); }")
        self.page.wait_for_function("!document.body.classList.contains('viewing-past')")

    def feed(self, frames):
        """Hand recording frames (``bytes`` binary, ``str`` JSON, as
        ``klein.streaming`` makes them) straight to the page's store, then
        wait for the render they ask for."""
        self.page.evaluate(_FEED, [{"b64": base64.b64encode(f).decode()} if isinstance(f, bytes)
                                   else {"text": f} for f in frames])
        self.next_frame()

    def page_errors(self):
        """The uncaught page errors since the last call (and clears them)."""
        errors = [m for m in self.console if m.startswith("pageerror")]
        self.console.clear()
        return errors

    def wait_for_nodes(self, count=1, timeout=10.0, unfold=False):
        """Wait until at least ``count`` node cards exist and have settled: no
        card or link has a d3 transition left (d3 deletes ``__transition``
        from an element when its last one ends; the enter ones run 250 ms).
        ``unfold``: and no fold left, opening each one it finds on the way
        (a tree drawn while it waits, a swap say, opens folded)."""
        self.page.wait_for_function(
            (f"({UNFOLD_ALL})() === 0 && " if unfold else "")
            + f"document.querySelectorAll('#canvas g.node').length >= {int(count)}"
            f" && {CARDS_SETTLED}",
            timeout=timeout * 1000)

    def wait_connected(self, timeout=10.0):
        """Wait until the bar says Live: klein and the robot reachable."""
        self.page.wait_for_function(f"{MODE} === 'live'", timeout=timeout * 1000)

    def wait_for_status_frames(self, count=1, timeout=10.0):
        self.page.wait_for_function(
            f"(window.__kleinProbe.types.status || 0) >= {int(count)}", timeout=timeout * 1000)

    # -- reading --------------------------------------------------------- #
    def nodes(self):
        return self.page.evaluate(_READ_NODES)

    def pulsed_cards(self):
        """The uids of the cards F's pulse is on, in the cards' order."""
        return self.page.evaluate(
            "() => [...document.querySelectorAll('#canvas g.node')]"
            ".filter(g => g.querySelector('.node-rect.focused')).map(g => g.__data__.data.uid)")

    def state(self, nodes=None):
        """``{uid: {"status", "from"}}`` as the cards show it (``card_state``)."""
        return {n["uid"]: card_state(n)
                for n in (nodes if nodes is not None else self.nodes()) if n["uid"] is not None}

    def snapshot(self, before_js=None, painted=False):
        """The cards, the last status frame the page received, and the bar's
        mode (``connection``: ``{"mode", "detail"}``) — read
        in one evaluate, so they are mutually consistent. ``before_js`` (a
        statement) runs first in the same task, e.g. to tamper with the DOM.

        Also ``displayed``/``displaySource`` (what ``window.kleinDebug`` says the
        page last painted, ``None`` without it) and ``statusCount`` (status
        frames received so far; see ``status_frames``).

        The page paints on the next animation frame, so ``displayed`` can be
        several frames older than ``statusCount`` (a 10 ms poll, a loaded
        machine). ``painted=True`` reads at a moment the page has painted
        every frame it received (no render queued), so the two agree."""
        script = ("() => {" + (before_js or "") + "; const d = window.kleinDebug;"
                  " const dbg = typeof d === 'function' ? d() : null;"
                  " return { nodes: (" + _READ_NODES + ")(),"
                  " lastStatus: window.__kleinProbe.lastStatus,"
                  " statusCount: window.__kleinProbe.types.status || 0,"
                  " displayed: dbg && dbg.displayed, displaySource: dbg && dbg.displaySource,"
                  " frames: window.__kleinProbe.types,"
                  " connection: (" + _READ_CONNECTION + ")() }; }")
        if painted:
            snap = self.page.wait_for_function(
                f"() => !renderQueued && ({script})()", polling="raf", timeout=10000).json_value()
        else:
            snap = self.page.evaluate(script)
        snap["state"] = self.state(snap["nodes"])
        last = snap.get("lastStatus") or {}
        snap["lastStatus"] = {int(k): v for k, v in last.items()}
        if snap["displayed"] is not None:
            snap["displayed"] = {int(k): v for k, v in snap["displayed"].items()}
        return snap

    def status_frames(self, first, last):
        """Status frames number ``first..last`` (1-based, as ``statusCount``
        counts them), waiting for ``last`` to arrive; the page keeps the latest 50."""
        self.page.wait_for_function(
            f"(window.__kleinProbe.types.status || 0) >= {int(last)}", timeout=10000)
        frames, count = self.page.evaluate(
            "() => [window.__kleinProbe.statuses, window.__kleinProbe.types.status]")
        frames = frames[len(frames) - (count - first + 1):][:last - first + 1]
        return [{int(k): v for k, v in f.items()} for f in frames]

    def value_summaries(self, boards):
        """``{board: {key: summary}}``: how the blackboard panel prints each
        value of ``boards``, by the dashboard's own renderer."""
        return self.page.evaluate(_SUMMARIES, boards)

    def selection(self):
        """The dashboard's one selection: ``None``, ``{"kind": "node", "uid"}``
        or ``{"kind": "key", "board", "key"}``."""
        return self.page.evaluate("() => selection")

    def select(self, uid):
        """Select the node ``uid`` as the inspector's path does (it is
        revealed: unfolded, brought into view)."""
        self.page.evaluate("(u) => selectNode(u)", uid)

    def clear_selection(self):
        self.page.evaluate("() => clearSelection()")

    def inspector(self):
        """The inspector as shown (``_READ_INSPECTOR``), or ``None`` while closed."""
        return self.page.evaluate(_READ_INSPECTOR)

    def blackboard(self):
        """The Blackboard panel as shown (``BOARDS``)."""
        return self.page.evaluate(BOARDS)

    def board_row(self, board, key):
        """A locator for the Blackboard panel's row of ``key`` on ``board``."""
        return self.page.locator(f'#bb-groups [data-board="{board}"] [data-key="{key}"]')

    def click_log_row(self, seq, seg=None):
        """Click the Log's row of record ``seq`` (of segment ``seg``, or
        any), in view, with the mouse."""
        where = "" if seg is None else f'[data-seg="{seg}"]'
        self.page.click(f'#log-rows [data-seq="{seq}"]{where}:not([hidden])')

    def click_log_row_in_view(self, nth):
        """Click the ``nth`` Log row shown whole (or the last), found and
        clicked in one task: the rows in view are reused as records arrive,
        so a row found first may be another record when clicked. Returns its
        ``(seg, seq, uid)``."""
        return tuple(self.page.evaluate("""(nth) => {
          const body = document.getElementById('log-body').getBoundingClientRect();
          const head = document.querySelector('.log-head').getBoundingClientRect().bottom;
          const rows = [...document.querySelectorAll('#log-rows [data-seq]:not([hidden])')]
            .filter(r => { const b = r.getBoundingClientRect(); return b.top >= head && b.bottom <= body.bottom; })
            .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
          const pick = rows[Math.min(nth, rows.length - 1)];
          pick.click();
          return [Number(pick.dataset.seg), Number(pick.dataset.seq), Number(pick.dataset.uid)];
        }""", nth))

    def board_row_in_view(self, board, key):
        """Whether the Blackboard panel shows the row of ``key`` on
        ``board`` whole, inside its scrolled list."""
        return self.page.evaluate("""([board, key]) => {
          const row = document.querySelector(`#bb-groups [data-board="${board}"] [data-key="${key}"]`);
          const list = document.getElementById("bb-panel").getBoundingClientRect();
          const b = row && row.getBoundingClientRect();
          return !!row && row.offsetParent !== null && b.top >= list.top - 0.5 && b.bottom <= list.bottom + 0.5;
        }""", [board, key])

    def toggle_board(self, board):
        """Click ``board``'s group header in the Blackboard panel (it folds)."""
        self.page.click(f'#bb-groups [data-board="{board}"] [aria-expanded]')
        self.next_frame()

    def click_key(self, board, key):
        """Click the row of ``key`` on ``board`` with the mouse, its board
        open, and wait for the frame that paints the selection."""
        self.board_row(board, key).click()
        self.next_frame()

    def timeline_rows(self):
        """The Timeline's rows as listed, in order (``_TIMELINE_ROWS``)."""
        return self.page.evaluate(_TIMELINE_ROWS)

    def short_timeline(self, px):
        """The top made tall, so the Timeline is ``px`` high, then the next
        frame; returns a function that puts the top's height back."""
        old = self.page.evaluate(
            "(px) => { const s = document.documentElement.style, old = s.getPropertyValue('--split-top');"
            " s.setProperty('--split-top', (document.getElementById('timeline-view').clientHeight"
            " - px) + 'px'); return old; }", px)
        self.next_frame()
        return lambda: self.page.evaluate(
            "(h) => document.documentElement.style.setProperty('--split-top', h)", old)

    def timeline_row_box(self, uid):
        """``uid``'s Timeline row on screen (top, bottom), the axis's bottom
        (below) and height (head), the panel's bottom (end) and how far it
        is scrolled."""
        return self.page.evaluate("""(uid) => {
          const p = document.getElementById('tl-panel');
          const r = document.querySelector(`#tl-rows [data-uid="${uid}"]`).getBoundingClientRect();
          const head = p.querySelector('.tl-head').getBoundingClientRect();
          return { top: r.top, bottom: r.bottom, below: head.bottom, head: head.bottom - p.getBoundingClientRect().top,
                   end: p.getBoundingClientRect().top + p.clientHeight, scrolled: p.scrollTop };
        }""", uid)

    def scroll_timeline(self, by):
        """Scroll the Timeline's rows ``by`` px (``None``: to the end), then
        the next frame."""
        self.page.evaluate("(by) => { const p = document.getElementById('tl-panel');"
                           " p.scrollTop = by === null ? p.scrollHeight : p.scrollTop + by; }", by)
        self.next_frame()

    def timeline_on_top(self, uid):
        """The uid of the row drawn just under the Timeline's axis, at the
        label of ``uid``'s row (a sticky section header covers others)."""
        return self.page.evaluate("""(uid) => {
          const top = document.querySelector('#tl-panel .tl-head').getBoundingClientRect().bottom;
          const left = document.querySelector(`#tl-rows [data-uid="${uid}"]`).getBoundingClientRect().left;
          const row = document.elementFromPoint(left + 120, top + 8)?.closest('[data-id]');
          return row && row.dataset.uid !== undefined ? Number(row.dataset.uid) : null;
        }""", uid)

    def timeline_shapes(self):
        """Every Timeline row's shapes on screen (``_TIMELINE_SHAPES``)."""
        return self.page.evaluate(_TIMELINE_SHAPES)

    def timeline_row(self, row):
        """A locator for the Timeline's row of a node (``row`` its uid) or a
        key (``(board, key)``)."""
        if isinstance(row, tuple):
            return self.page.locator(f'#tl-rows .tl-row[data-board="{row[0]}"][data-key="{row[1]}"]')
        return self.page.locator(f'#tl-rows .tl-row[data-uid="{row}"]')

    def click_row(self, row, part="label", double=False):
        """Click a Timeline row (``timeline_row``) with the mouse: its label
        (``"label"``: the name or key), its chevron (``"chevron"``) or its
        folded +N (``"fold"``); then wait for the next frame."""
        target = self.timeline_row(row).locator(
            {"label": ".tl-name, .tl-key", "chevron": "[data-part=chevron]", "fold": "[data-part=fold]"}[part])
        (target.dblclick if double else target.click)()
        self.next_frame()

    def rows_in_view(self):
        """What the Timeline view shows of its rows (``_ROWS_IN_VIEW``):
        ``{"log": [the Log's rows in view, top to bottom], "timeline": how
        many Timeline rows show whole}``."""
        return self.page.evaluate(_ROWS_IN_VIEW)

    def hover_log_row(self, seg, seq):
        """Put the mouse on the Log's row of record ``(seg, seq)`` (in
        view), then wait for the next frame."""
        self.page.hover(f'#log-rows .log-row[data-seg="{seg}"][data-seq="{seq}"]')
        self.next_frame()

    def treemap(self):
        """The tree map as drawn (``KleinTreemap.debug``): every dot shown
        with its uid, place, status, "was" status, selected, link, hover and
        dim flags, the name shown beside it and its fold's +N (``fold``,
        ``None`` unfolded) and ring (``worst``); the lit edges; its box; and
        the box of the pane it fills (``pane``, the inspector docked at its
        right edge). ``None`` without one."""
        return self.page.evaluate("() => { const d = KleinTreemap.debug(); return d && { ...d,"
                                  " pane: document.getElementById('tl-map-pane').getBoundingClientRect().toJSON() }; }")

    def click_map(self, uid, part="dot"):
        """Click ``uid``'s dot on the tree map, or its fold's pill (``part``
        ``"fold"``), then wait for the next frame."""
        if part == "fold":
            self.page.click(f'#tl-map .tm-node[data-uid="{uid}"] [data-part="fold"]')
        else:
            dot = next(n for n in self.treemap()["nodes"] if n["uid"] == uid)
            self.page.mouse.click(dot["x"], dot["y"])
        self.next_frame()

    def hover_map(self, uid):
        """Put the mouse on ``uid``'s dot on the tree map, then wait for the
        next frame."""
        self.page.hover(f'#tl-map .tm-node[data-uid="{uid}"] .tm-hit')
        self.next_frame()

    def on_canvas_background(self, at):
        """Whether the point ``at`` (``(x, y)``) is on the canvas's bare
        background: no card, edge or panel over it."""
        return self.page.evaluate(
            "([x, y]) => document.elementFromPoint(x, y) === document.getElementById('canvas')",
            list(at))

    def card_box(self, uid):
        """The screen box (``getBoundingClientRect``) of ``uid``'s card."""
        return self.page.evaluate(_CARD_BOX, uid)

    def camera(self):
        """The canvas's zoom transform, ``{"x", "y", "k"}``."""
        return self.page.evaluate(
            "() => { const t = d3.zoomTransform(svg.node()); return {x: t.x, y: t.y, k: t.k}; }")

    def klein_debug(self):
        """``window.kleinDebug()`` (the dashboard's read-only debug accessor), or
        ``None`` on a page that does not define it."""
        return self.page.evaluate(
            "() => { const d = window.kleinDebug;"
            " return d === undefined ? null : typeof d === 'function' ? d() : d; }")

    # -- acting ---------------------------------------------------------- #
    def card(self, uid):
        """A locator for the node card bound to ``uid``."""
        index = next((i for i, n in enumerate(self.nodes()) if n["uid"] == uid), None)
        if index is None:
            raise LookupError(f"no card for uid {uid}")
        return self.page.locator("#canvas g.node").nth(index)

    def click(self, selector=None, uid=None, **kwargs):
        target = self.card(uid) if uid is not None else self.page.locator(selector)
        target.click(**kwargs)

    def click_card(self, uid, double=False):
        """Click (or double-click) the middle of ``uid``'s card with the mouse."""
        box = self.card_box(uid)
        at = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        (self.page.mouse.dblclick if double else self.page.mouse.click)(*at)

    def click_inspector_path(self, uid):
        """Click the ancestor ``uid`` in the inspector's path."""
        self.page.click(f'#insp-path button[data-uid="{int(uid)}"]')

    def click_inspector_link(self, uid):
        """Click the writer or reader ``uid`` in a key's inspector, and wait
        for the frame that paints the selection."""
        self.page.click(f'#insp-links button[data-uid="{int(uid)}"]')
        self.next_frame()

    def click_inspector_open(self):
        """Click the inspector's other-view button (``inspector()["open"]``:
        the view it opens and its tooltip), and wait for the frame that
        paints that view."""
        self.page.click("#insp-open")
        self.next_frame()

    def click_inspector_strip(self, t):
        """Press the inspector's strip where time ``t`` (µs) is on it, by the
        window it spans (``inspector()["strip"]``), and wait for the frame
        that paints the cursor there."""
        strip = self.inspector()["strip"]
        box = strip["box"]
        x = box["x"] + (t - strip["t0"]) * box["width"] / (strip["t1"] - strip["t0"])
        self.page.mouse.click(x, box["y"] + box["height"] / 2)
        self.next_frame()

    def click_inspector_step(self, direction):
        """Click the inspector's ‹ (``direction`` < 0) or ›, and wait for the
        frame that paints the cursor where it went."""
        self.page.click("#insp-prev" if direction < 0 else "#insp-next")
        self.next_frame()

    def wheel(self, at, dx=0, dy=0, modifier=None):
        """Turn the wheel by ``(dx, dy)`` with the pointer at ``at`` (``(x,
        y)``), holding ``modifier`` ("Control", "Shift") if given."""
        self.page.mouse.move(*at)
        if modifier:
            self.page.keyboard.down(modifier)
        try:
            self.page.mouse.wheel(dx, dy)
        finally:
            if modifier:
                self.page.keyboard.up(modifier)

    def drag(self, start, end, steps=10):
        """Mouse-drag from ``(x, y)`` to ``(x, y)`` in viewport pixels."""
        mouse = self.page.mouse
        mouse.move(*start)
        mouse.down()
        mouse.move(*end, steps=steps)
        mouse.up()

    def key(self, key):
        self.page.keyboard.press(key)

    def key_acted(self, key, shift=False):
        """Press ``key`` (an ``event.key`` value; with Shift held, if
        ``shift``) with the focus on the page and say whether the dashboard
        acted on it: a key with nothing to do is left to the browser, not
        ``preventDefault``-ed."""
        return self.page.evaluate(
            "([key, shiftKey]) => !document.body.dispatchEvent(new KeyboardEvent('keydown',"
            " { key, shiftKey, bubbles: true, cancelable: true }))", [key, shift])

    # The panes' controls that can hold the focus, by what they are: the keys
    # work, or the control keeps them, wherever the focus is. Each is a
    # selector to focus or click as a person does, the popover it is in
    # (opened first), if any, and the view it is in (shown first), if only
    # one. The setting is the theme's chosen segment; the filter is the
    # search field in the Timeline view, the search the same field in the
    # Tree view.
    CONTROLS = {
        "transport button": ("#tr-play", None, None),
        "rail button": ("#rail-tree", None, None),
        "setting": ('#popover [data-setting="theme"] [aria-checked="true"]', "settings", None),
        "board disclosure": ("#bb-groups button[aria-expanded]", None, None),
        "filter": ("#find-input", None, "timeline"),
        "search": ("#find-input", None, "tree"),
    }

    def _reach(self, name):
        """The control ``name``'s locator, its view shown and popover open."""
        selector, popover, view = self.CONTROLS[name]
        if view:
            self.view(view)
        if popover and self.popover() != popover:
            self.toggle_popover(popover)
        return self.page.locator(selector).first

    def focus_control(self, name):
        """Give the keyboard focus to the pane control ``name`` (``CONTROLS``)."""
        self._reach(name).focus()

    def click_control(self, name):
        """Click the pane control ``name`` (``CONTROLS``) with the mouse."""
        self._reach(name).click()

    def waiting_line(self):
        """The canvas's line until a tree is drawn (what it waits for, and
        where), or ``None`` while it is hidden."""
        return self.page.evaluate(
            "() => { const w = document.getElementById('canvas-waiting');"
            " return w.hidden ? null : w.textContent; }")

    # -- the search field --------------------------------------------------- #
    def search(self, text):
        """Type ``text`` into the search field (the view shown's Search or
        Filter), replacing what it held, as a person does, and wait for the
        frame that paints it."""
        self.page.fill("#find-input", text)
        self.next_frame()

    def find(self):
        """The search field as shown (``KleinFind.debug``): the query, the
        list (open, its rows by uid or board and key, the active one), the
        count, whether a search is committed, the key chip, the placeholder,
        whether it has the focus; and its box."""
        return self.page.evaluate(
            "() => ({ ...KleinFind.debug(),"
            " box: document.getElementById('find-field').getBoundingClientRect().toJSON() })")

    def card_search(self):
        """Per drawn card's uid, the search on it: whether it matches
        (data-match: "yes", "no" or None), its opacity, how many characters
        its name underlines, whether its +N says it hides matches, and
        whether it is the previewed match."""
        return {c["uid"]: c for c in self.page.evaluate(_READ_CARD_SEARCH)}

    # -- views and the rail ------------------------------------------------ #
    def shown_view(self):
        """The view shown, ``"tree"`` or ``"timeline"``."""
        return self.page.evaluate("() => document.body.dataset.view")

    def view(self, name):
        """Show the view ``name`` (``"tree"`` or ``"timeline"``) by its rail
        icon, as a person does, and wait for the frame that paints it."""
        if self.shown_view() != name:
            self.page.click(f'#rail [data-view="{name}"]')
        self.next_frame()

    def toggle_panel(self, panel="sidebar"):
        """Fold or unfold a panel, its view shown first: the Tree view's
        side panel (``"sidebar"``) by its rail icon, again; the Timeline
        view's top (``"top"``) by a double-click on its splitter."""
        if panel == "top":
            self.view("timeline")
            self.page.dblclick("#split-top")
            self.next_frame()
            return
        self.view("tree")
        self.page.click('#rail [data-view="tree"]')

    def panel_size(self, panel):
        """A panel's size as shown, px: the side panel's width
        (``"sidebar"``), the Log's width beside the map (``"side"``), the
        Timeline view's top's height (``"top"``)."""
        return self.page.evaluate(
            "(p) => p === 'top' ? document.getElementById('tl-top').offsetHeight"
            " : document.getElementById(p === 'side' ? 'log-panel' : 'sidebar').offsetWidth", panel)

    def tree_layout(self):
        """The tree's layout as the canvas lays it out, ``"vertical"`` or
        ``"horizontal"``."""
        return self.page.evaluate("() => KleinSettings.treeLayout()")

    def popover(self):
        """The rail popover open, ``"keys"`` or ``"settings"``, or ``None``."""
        return self.page.evaluate(
            "() => document.getElementById('popover').dataset.popover || null")

    def toggle_popover(self, name):
        """Open or close the rail popover ``name`` by its rail button."""
        self.page.click(f'#rail [data-popover="{name}"]')

    def popover_boxes(self):
        """The open popover's box and its rail button's, ``{"popover",
        "button"}``, or ``None`` with none open."""
        return self.page.evaluate("""() => {
          const p = document.getElementById('popover');
          if (p.hidden) return null;
          const b = document.querySelector(`#rail [data-popover="${p.dataset.popover}"]`);
          return { popover: p.getBoundingClientRect().toJSON(),
                   button: b.getBoundingClientRect().toJSON() }; }""")

    # -- the bar and the strips -------------------------------------------- #
    def bar(self):
        """The bar as shown (``_READ_BAR``): ``mode``, ``live`` (the live
        box: ``{"state", "word", "title"}``), ``time``, ``timeTip`` (the time
        the cursor flag shows, ``SHOWN_TIME``), ``goLive`` (the live box is a button),
        ``span`` (the window's length), ``failures`` (the transport's
        failure buttons, ``{"prev", "next"}``, each ``{"disabled", "title",
        "red"}``: the tooltip names the failure it goes to, "Previous
        failure, 2 of 3 Shift+←"; ``NO_FAILURES`` without one),
        ``pastEdge`` (the past's frame round the view), and the boxes of the
        bar (``box``) and of its ``parts`` (transport, live, span,
        overview)."""
        return self.page.evaluate(_READ_BAR)

    def flag(self):
        """The cursor flag of the view shown (``FLAG``): ``None`` while it is
        hidden (live, offline), else ``text``, ``title`` (the wall clock),
        ``side`` ("right", or "left" flipped at the end), ``view`` ("tree":
        the zoomed-in strip's tick row; "timeline": the ruler), and the
        boxes of the flag (``box``), its row (``row``) and the ``ticks`` it
        leaves shown."""
        return self.page.evaluate(FLAG)

    def scrollbar(self, shown=False):
        """The long strip's scrollbar as drawn: ``shown`` (opacity 1: the
        pointer is over the strip), ``track`` and ``thumb`` (``None``
        without one) boxes, and the strip's debug (``ov``). With ``shown``,
        once it has faded in."""
        if shown:
            self.page.wait_for_function(f"({SCROLLBAR})().shown", timeout=3000)
        return self.page.evaluate(SCROLLBAR)

    def zoom_buttons(self):
        """The Tree canvas's − ⤢ + as drawn (``ZOOM_BUTTONS``): ``box``,
        ``out``, ``fit`` and ``in`` (``{"title", "disabled"}``), and the
        boxes it stays ``clear`` of (``inspector``, ``zoomed``, ``bar``)."""
        return self.page.evaluate(ZOOM_BUTTONS)

    def click_zoom(self, name):
        """Click the canvas's zoom button ``name`` ("out", "fit", "in")."""
        self.page.click(f'[data-part="zoom-{name}"]')

    def wait_live_title_change(self, title):
        """Until the live box's tooltip is no longer ``title`` (offline it
        counts the seconds since last seen on); the bar then."""
        self.page.wait_for_function(f"(c) => ({_READ_BAR})().live.title !== c", arg=title, timeout=3000)
        return self.bar()

    def type_span(self, text, key="Enter"):
        """Type ``text`` into the bar's window length, as a person does
        (click, type over it), then press ``key``; the bar afterwards."""
        self.page.click("#tr-span-value")
        self.page.keyboard.press("Control+a")
        self.page.keyboard.type(text)
        self.page.keyboard.press(key)
        return self.bar()

    def recorder(self):
        """The rail's recorder as shown (``_READ_RECORDER``): ``state``,
        ``mark``, ``red`` (the mark in the recorder's red), ``title`` (its
        tooltip), ``save`` (``{"shown", "disabled", "hidden", "title"}``),
        the heights of its ``rows`` and the ``boxes`` of the recorder, Save
        and the rail."""
        return self.page.evaluate(_READ_RECORDER)

    def overview(self):
        """Both overview strips as drawn, and the Timeline's debug
        (``OVERVIEW``)."""
        return self.page.evaluate(OVERVIEW)

    def strip_box(self, where):
        """The screen box of the bar's strip (``where="bar"``) or the
        zoomed-in one (``"zoomed"``), and its middle height ``y``."""
        box = self.page.locator(f'#{STRIPS[where]} [data-part="strip"]').bounding_box()
        return {**box, "y_mid": box["y"] + box["height"] / 2}

    def hover_strip(self, where, x):
        """The pointer over a strip at ``x`` (its middle height), until its
        tooltip shows (after its delay)."""
        self.page.mouse.move(x, self.strip_box(where)["y_mid"])
        self.page.wait_for_function(
            f"!document.querySelector('#{STRIPS[where]} [data-part=\"tip\"]').hidden", timeout=3000)

    def strip_tip(self, where, x=None):
        """A strip's tooltip, ``{"text", "ov"}``: its words (``None`` while
        hidden) with the strip's debug, read in one task. With ``x``, the
        pointer moves there first, in the same task (offline the strip moves
        on every second, so the words and the strip they were worded from
        are read together)."""
        return self.page.evaluate("""([id, x, y]) => {
          const el = document.getElementById(id), tip = el.querySelector('[data-part="tip"]');
          if (x !== null) el.dispatchEvent(new PointerEvent('pointermove',
                                           {clientX: x, clientY: y, bubbles: true}));
          return { text: tip.hidden ? null : tip.textContent,
                   ov: strips[id === 'overview' ? 'bar' : 'zoomed'].debug() }; }""",
            [STRIPS[where], x, self.strip_box(where)["y_mid"] if x is not None else 0])

    def strips_bare(self):
        """Whether both strips are empty: ``[[empty, marks drawn]]`` per strip
        (bar, zoomed) and each one's debug (``None`` with nothing shown)."""
        return self.page.evaluate("""() => ['overview', 'zoomed'].map(id => {
          const e = document.getElementById(id);
          return [e.hasAttribute('data-empty'), e.querySelectorAll('[data-mark]').length]; })
          .concat([strips.bar.debug(), strips.zoomed.debug()])""")

    def banners(self):
        """The banners shown, in order: ``[{"key", "text", "fades"}]``,
        ``fades`` whether it will clear itself."""
        return self.page.evaluate(
            "() => [...banners].map(([key, b]) => ({ key, text: b.text.textContent,"
            " fades: b.timers.length > 0 }))")

    def rail_icon(self, view):
        """A view's rail icon as shown: ``{"title", "label", "pressed"}``,
        its tooltip, its aria-label and whether it is pressed."""
        return self.page.evaluate("""(v) => {
          const b = document.querySelector(`#rail [data-view="${v}"]`);
          return { title: b.title, label: b.getAttribute('aria-label'),
                   pressed: b.getAttribute('aria-pressed') === 'true' }; }""", view)

    def setting(self, setting):
        """The value chosen for ``setting`` (``"theme"``, ``"layout"``), as
        the settings popover shows it (opened for the read if it was not).
        """
        was = self.popover()
        if was != "settings":
            self.toggle_popover("settings")
        value = self.page.get_attribute(
            f'#popover [data-setting="{setting}"] [aria-checked="true"]', "data-value")
        if was != "settings":
            self.toggle_popover("settings")
        return value

    def set_setting(self, setting, value):
        """Choose ``value`` for ``setting`` (``"theme"``, ``"layout"``) in the
        settings popover, as a person does, and close it again."""
        if self.popover() != "settings":
            self.toggle_popover("settings")
        self.page.click(f'#popover [data-setting="{setting}"] [data-value="{value}"]')
        self.toggle_popover("settings")

    def set_layout(self, value):
        """The tree's layout, ``"vertical"`` or ``"horizontal"``
        (``set_setting``), the cards settled."""
        self.set_setting("layout", value)
        self.settle()

    def focus_released(self):
        """Whether no element holds the keyboard focus (it is on the page)."""
        return self.page.evaluate("document.activeElement === document.body")

    def settle(self, timeout=5.0):
        """Wait until at least one card is drawn and no card, link or camera
        transition is left (``SETTLED``; cheaper than ``wait_settled``'s two
        reads 150 ms apart)."""
        self.page.wait_for_function(
            f"document.querySelectorAll('#canvas g.node').length >= 1 && {SETTLED}",
            timeout=timeout * 1000)

    def wait_settled(self, timeout=5.0):
        """Wait until the camera stops moving: the canvas group's transform is
        unchanged across two reads 150 ms apart (zoom/pan transitions run 250+ ms)."""
        read = "() => document.querySelector('#canvas g.draw-group').getAttribute('transform')"
        deadline = time.monotonic() + timeout
        last = self.page.evaluate(read)
        while time.monotonic() < deadline:
            self.page.wait_for_timeout(150)
            now = self.page.evaluate(read)
            if now == last:
                return
            last = now
        raise TimeoutError("the canvas never stopped moving")

    def screenshot(self, group, name):
        """With ``KLEIN_SHOTS=1``, save a full-page PNG to
        ``tests/ui/artifacts/<group>/<name>.png`` once the camera has settled and
        return the path (``<name>-light.png`` under ``KLEIN_COLOR_SCHEME=light``);
        otherwise do nothing and return ``None``. The shots are for looking at
        a change (a person or an agent), never for an assertion."""
        if not SHOTS:
            return None
        self.wait_settled()
        suffix = "-light" if COLOR_SCHEME == "light" else ""
        path = ARTIFACTS_DIR / group / f"{name}{suffix}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(path), full_page=True)
        return path


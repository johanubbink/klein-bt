"""``WireTap``: a transparent TCP proxy between klein and a robot that decodes
every Groot2 message, with its own ZMTP parser.
"""
import asyncio
import itertools
import struct
import threading
import time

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

"""klein.robot_link — the one ZeroMQ REQ socket to a Groot2 publisher.

Every request goes through ``RobotLink.request``, serialised on one lock
since REQ/REP is strictly send→recv. Callers see a ``Reply``, ``RobotTimeout``
(no answer: evidence of an outage) or ``RobotRefused`` (an answer without a
payload).
"""

import asyncio
import collections
import random
import struct

import zmq
import zmq.asyncio

from .groot2_protocol import HEADER_FORMAT, PROTOCOL_ID, decode_tree_uuid

REQUEST_TIMEOUT = 2.0           # seconds

# tree_uuid is None when the reply header is too short to hold one.
Reply = collections.namedtuple("Reply", "tree_uuid body")


def tree_changed(loaded, uuid):
    """True when a reply's tree ``uuid`` differs from ``loaded``: a different
    publisher's. ``None`` on either side is never a change.

    Pure: only the gateway's ``fetch_layout`` writes the loaded UUID, so a
    failed re-handshake keeps mismatching rather than adopt a tree never loaded.
    """
    return uuid is not None and loaded is not None and uuid != loaded


class RobotTimeout(Exception):
    """No reply within the timeout, or the REQ socket faulted."""


class RobotRefused(Exception):
    """The robot answered without a payload: an error frame (a request it
    can't serve, such as ``r`` on BehaviorTree.CPP < 4.3.3) or a reply
    missing frame 1."""


class RobotLink:
    """One REQ socket to a Groot2 publisher: serialised, timed out, re-created after a fault.

    Without a ``ctx`` the link makes its own on first use and ``close``
    terminates it.
    """

    def __init__(self, endpoint, timeout=REQUEST_TIMEOUT, ctx=None):
        self.endpoint = endpoint
        self.timeout = timeout
        self._ctx = ctx
        self._owns_ctx = ctx is None
        self._socket = None
        # Made on first use: on Python 3.9 asyncio.Lock() needs a running loop.
        self._lock = None

    async def request(self, kind, payload=None):
        """Send one request and return its ``Reply``.

        ``payload`` is the argument frame some requests carry after the header
        (BLACKBOARD, TOGGLE_RECORDING).
        """
        if self._lock is None:
            # No await between the check and the assignment, so concurrent
            # callers on the one event loop cannot both make a lock.
            self._lock = asyncio.Lock()
        async with self._lock:
            frames = await self._exchange(kind, payload)
        if frames[0] == b"error":
            message = frames[1].decode("utf-8", errors="replace") if len(frames) > 1 else ""
            raise RobotRefused(f"robot replied with an error frame {message!r}")
        if len(frames) < 2:
            raise RobotRefused("reply missing its payload frame")
        return Reply(decode_tree_uuid(frames[0]), frames[1])

    async def _exchange(self, kind, payload):
        """One send→recv on the socket: the reply's frames."""
        if self._socket is None:
            self._open()
        header = struct.pack(HEADER_FORMAT, PROTOCOL_ID, kind, random.randint(1, 0xFFFFFFFF))
        frames = [header] if payload is None else [header, payload]
        try:
            await self._socket.send_multipart(frames)
            return await asyncio.wait_for(self._socket.recv_multipart(), timeout=self.timeout)
        except asyncio.TimeoutError as exc:
            self._open()
            raise RobotTimeout(f"no reply within {self.timeout:g}s") from exc
        except zmq.ZMQError as exc:
            self._open()
            raise RobotTimeout(str(exc) or "socket error") from exc

    def _open(self):
        """(Re)create the REQ socket: a timed-out one is stuck mid-exchange
        and cannot be reused."""
        if self._socket is not None:
            self._socket.close(linger=0)
        if self._ctx is None:
            self._ctx = zmq.asyncio.Context()
        self._socket = self._ctx.socket(zmq.REQ)
        self._socket.setsockopt(zmq.LINGER, 0)
        self._socket.connect(self.endpoint)

    def close(self):
        """Close the socket, and the context if the link made it."""
        if self._socket is not None:
            self._socket.close(linger=0)
            self._socket = None
        if self._owns_ctx and self._ctx is not None:
            self._ctx.term()
            self._ctx = None

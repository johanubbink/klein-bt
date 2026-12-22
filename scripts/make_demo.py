"""Build the "Try it" demo: the dashboard as a static site, playing a recorded
session of the barista mock with no server. See docs/architecture.md, "The
demo".

    .venv/bin/python scripts/make_demo.py --out site    # then serve site/ anywhere

It runs the mock robot and the gateway in this process, with no sockets and
on a made-up clock: the mock answers through ``mock_robot.handle``, the
gateway polls it ``--warm`` seconds before a dashboard connects (so the demo
opens with history to rewind) and ``--seconds`` after, and every frame that
dashboard is sent is kept with its time (``klein.streaming.encode_stream``),
but for the 10 Hz ``status`` frames: a dashboard that shows a recording
never reads them, and they would be 95 % of the file.
The site is ``klein/static/`` as it is, the stream beside it as
``stream.bin``, and ``index.html`` naming the stream in its ``klein-stream``
meta: the dashboard then plays the file, in a loop, in place of a WebSocket
(``static/replay.js``).

Two runs write the same bytes: the clock, the robot's wall time and the
gateway's session id are fixed. ``.github/workflows/pages.yml`` publishes
the site to GitHub Pages on every push to ``main``.
"""
import argparse
import asyncio
import contextlib
import io
import json
import shutil
import struct
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from klein import mock_robot                                        # noqa: E402
from klein.gateway import BLACKBOARD_POLL_INTERVAL, POLL_INTERVAL, KleinGateway  # noqa: E402
from klein.groot2_protocol import HEADER_FORMAT, PROTOCOL_ID, decode_tree_uuid  # noqa: E402
from klein.recording import Recording                               # noqa: E402
from klein.robot_link import Reply, RobotTimeout                     # noqa: E402
from klein.routes import STATIC_DIR                                 # noqa: E402
from klein.streaming import encode_stream                           # noqa: E402

STREAM_NAME = "stream.bin"
# index.html's placeholder for the stream to play: empty under klein-bt.
STREAM_META = '<meta name="klein-stream" content="">'
# What the page says in place of the robot it would be connected to: the
# live box's tooltip, and the tab's title.
DEMO_DETAIL = "Demo"
TITLE = "<title>klein — BT viewer</title>"
ROBOT_EPOCH = 1_767_261_600         # the robot's wall clock when the clock reads 0: 2026-01-01 10:00 UTC
REQUEST_TIME = 0.001                # a request's round trip on the made-up clock, s


class _Clock:
    """The one clock of the run, in seconds: klein's and the robot's."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class _MockLink:
    """The mock robot as the gateway's link: each request answered by
    ``mock_robot.handle``, its round trip ``REQUEST_TIME`` on ``clock`` (the
    robot reads its clock half way, so what it records in answering one poll
    is before the time klein has the answer). During ``outages`` (``[(from,
    to)]`` s on ``clock``) every request times out."""

    def __init__(self, publisher, clock, outages=()):
        self._publisher, self._clock, self._outages = publisher, clock, outages

    async def request(self, kind, payload=None):
        if any(start <= self._clock.t < end for start, end in self._outages):
            raise RobotTimeout("an outage")
        header = struct.pack(HEADER_FORMAT, PROTOCOL_ID, kind, 1)
        self._clock.t += REQUEST_TIME / 2
        frames = mock_robot.handle(self._publisher,
                                   [header] if payload is None else [header, payload])
        self._clock.t += REQUEST_TIME / 2
        return Reply(decode_tree_uuid(frames[0]), frames[1])


class _Dashboard:
    """A dashboard's connection, as ``KleinGateway.ws_handler`` uses one: it
    keeps what it is sent, and stays open until ``closed`` is set."""

    def __init__(self, keep):
        self._keep = keep
        self.closed = asyncio.Event()

    async def send(self, frame):
        self._keep(frame)

    def __aiter__(self):
        return self

    async def __anext__(self):
        await self.closed.wait()
        raise StopAsyncIteration


def _publisher(clock, tree, switch_every, replay):
    """The mock robot on ``clock``, started: ``tree`` swapped every
    ``switch_every`` polls, or a ``.btlog``'s bytes to ``replay``."""
    robot = {"say": lambda _text: None, "clock": clock, "wall_clock": lambda: ROBOT_EPOCH + clock.t}
    publisher = (mock_robot.ScriptedPublisher(tree, switch_every, **robot) if replay is None
                 else mock_robot.ReplayPublisher(replay, **robot))
    publisher.start()
    return publisher


async def _capture(seconds, warm, tree=mock_robot.BARISTA, switch_every=0, replay=None,
                   recording=None, outages=()):
    clock = _Clock()
    frames = []                     # [(seconds since the dashboard connected, frame)]
    connected = None

    def keep(frame):
        if isinstance(frame, str):
            message = json.loads(frame)
            if message["type"] == "status":
                return
            if message["type"] == "robot":
                frame = json.dumps({**message, "detail": DEMO_DETAIL, "endpoint": "demo"})
        frames.append((clock.t - connected, frame))

    publisher = _publisher(clock, tree, switch_every, replay)
    gateway = KleinGateway("127.0.0.1", 1667, 8080,
                           recording=Recording() if recording is None else recording,
                           link=_MockLink(publisher, clock, outages), clock=clock,
                           broadcast=lambda _clients, frame: keep(frame))
    gateway.streamer.session = "demo"       # random otherwise

    async def poll(until):
        """The gateway's two pollers, at their rates, until the clock reads ``until``."""
        every = round(BLACKBOARD_POLL_INTERVAL / POLL_INTERVAL)
        for tick in range(round(clock.t / POLL_INTERVAL), round(until / POLL_INTERVAL)):
            clock.t = tick * POLL_INTERVAL
            await gateway.poll_status()
            if tick % every == 0:
                await gateway.poll_blackboard()
        clock.t = until

    await gateway.fetch_layout()
    await poll(warm)
    connected = clock.t
    dashboard = _Dashboard(keep)
    handler = asyncio.create_task(gateway.ws_handler(dashboard))
    while dashboard not in gateway.streamer.clients:
        await asyncio.sleep(0)      # it sends the backfill, then waits
    await poll(warm + seconds)
    dashboard.closed.set()
    await handler
    return frames


def capture(seconds, warm, **scenario):
    """What a dashboard is sent from the moment it connects to a gateway
    that has watched the barista mock for ``warm`` seconds, over the
    ``seconds`` after, without the ``status`` frames: ``[(seconds since it
    connected, frame)]``. The ``scenario`` (the UI tests' sessions): another
    ``tree``, swapped every ``switch_every`` polls, or a ``.btlog``'s bytes
    to ``replay`` (as ``mock_robot --replay``); the gateway's
    ``recording`` (a ``Recording``, kept by the caller); and ``outages``,
    ``[(from, to)]`` s where the robot answers nothing."""
    with contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):      # the gateway's console lines
        return asyncio.run(_capture(seconds, warm, **scenario))


def build(out, seconds, warm, **scenario):
    """Write the demo site to the directory ``out`` (made, or its files
    replaced), of the barista or another ``scenario`` (``capture``).
    Returns the stream's size in bytes."""
    return write_site(out, capture(seconds, warm, **scenario))


def write_site(out, frames):
    """Write the dashboard to the directory ``out``, playing ``frames``
    (``[(s, frame)]``, ``capture``'s). Returns the stream's size in bytes."""
    out = Path(out)
    shutil.copytree(STATIC_DIR, out, dirs_exist_ok=True)
    index = (out / "index.html").read_text(encoding="utf-8")
    for needed in (STREAM_META, TITLE):
        if needed not in index:
            raise SystemExit(f"index.html has no {needed}")
    index = index.replace(STREAM_META, STREAM_META.replace('""', f'"{STREAM_NAME}"'))
    (out / "index.html").write_text(index.replace(TITLE, "<title>klein demo</title>"),
                                    encoding="utf-8")
    stream = encode_stream(frames)
    (out / STREAM_NAME).write_bytes(stream)
    return len(stream)


def main():
    parser = argparse.ArgumentParser(description="Build klein's static demo site.")
    parser.add_argument("--out", required=True, type=Path, help="the directory to write")
    parser.add_argument("--seconds", type=float, default=120.0,
                        help="how long the recorded session plays before it loops (default: 120)")
    parser.add_argument("--warm", type=float, default=100.0,
                        help="how much the gateway has recorded when the demo opens (default: 100)")
    args = parser.parse_args()
    size = build(args.out, args.seconds, args.warm)
    print(f"wrote {args.out} ({STREAM_NAME}: {size / 1e6:.2f} MB, {args.seconds:g} s)")


if __name__ == "__main__":
    main()

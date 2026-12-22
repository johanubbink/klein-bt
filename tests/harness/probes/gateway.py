"""``GatewayProbe`` runs klein's gateway as a subprocess and talks HTTP to it;
``DashboardSocket`` is a WebSocket to it.
"""
import json
import shutil
import signal
import subprocess
import threading
import time
import unittest
import urllib.error
import urllib.request

from pathlib import Path

from tests.harness.targets import PYTHON, REPO_ROOT, Process, free_port, launch, repo_env, terminate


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

    ``profiler="py-spy"`` (CPU, speedscope JSON) or ``"memray"`` (allocations;
    ``memray flamegraph FILE``) runs the gateway under it, written to
    ``profile_path`` (default: the work directory) when it stops; it must
    launch the process, since attaching to one is often refused (ptrace).
    ``asyncio_debug=True`` logs every callback that blocks the event loop
    over 100 ms to ``log()``. ``checkout`` runs another checkout's gateway
    (a directory holding its ``klein/``, as ``git archive`` writes one), to
    compare two versions. Measurement only: none of this is for a test.
    """

    # ``poll_interval`` runs the same CLI with the gateway's status poll
    # interval changed — a module setting, deliberately not a flag.
    _FAST_POLL = ("import sys; from klein import cli, gateway; "
                  "gateway.POLL_INTERVAL = float(sys.argv.pop(1)); cli.main_cli()")

    name = "gateway"

    def __init__(self, robot_port, debug=False, extra_args=(), poll_interval=None,
                 static_dir=None, profiler=None, profile_path=None, asyncio_debug=False,
                 checkout=None):
        super().__init__()
        self.checkout = Path(checkout or REPO_ROOT)
        if profiler not in (None, "py-spy", "memray"):
            raise ValueError(f"unknown profiler {profiler!r}")
        self.profiler = profiler
        suffix = {"py-spy": "speedscope.json", "memray": "memray.bin"}.get(profiler, "")
        self.profile_path = Path(profile_path or self.workdir / f"gateway.{suffix}")
        self.asyncio_debug = asyncio_debug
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

    def _profiled(self, argv):
        if self.profiler == "py-spy":
            spy = shutil.which("py-spy", path=str(Path(PYTHON).parent)) or shutil.which("py-spy")
            if spy is None:
                raise unittest.SkipTest("py-spy not installed (pip install -e '.[dev]')")
            return [spy, "record", "--format", "speedscope", "-o", str(self.profile_path),
                    "--", *argv]
        if self.profiler == "memray":
            return [PYTHON, "-m", "memray", "run", "--force", "-o", str(self.profile_path),
                    *argv[1:]]
        return argv

    def stop(self):
        """Stop the gateway; under a profiler, with SIGINT, so it writes its file."""
        if self.proc is not None and self.profiler and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                pass
            terminate(self.proc)
            self.proc = None
        super().stop()

    def _start(self, pick_port, timeout):
        launcher = self._launch_args()
        argv = lambda port: self._profiled(
            [PYTHON, *launcher, "--robot-host", "127.0.0.1", "--robot-port", str(self.robot_port),
             "--port", str(port), "--no-browser", *self.args])
        env = repo_env(self.checkout)
        if self.asyncio_debug:
            env["PYTHONASYNCIODEBUG"] = "1"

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

        launch(self, argv, pick_port, cwd=self.checkout, env=env, ready=ready)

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

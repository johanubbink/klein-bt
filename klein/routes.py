"""klein.routes — the plain-HTTP side of the gateway's one port.

``Routes.handle`` answers each request before any WebSocket handshake, or
lets ``/ws`` upgrade. See docs/architecture.md, "Browser side: one port".
"""

import asyncio
import gzip
import hashlib
import io
import ipaddress
import json
import re
import sys
import time
import zipfile
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from websockets.datastructures import Headers
from websockets.http11 import Response

from .btlog import export_blackboard, export_run
from .recording import snapshot_run

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Every file under static/ with one of these types is served, so a new script
# needs no list; only those are answered, so no path leaves static/.
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}
RENDER_CRITICAL = ("index.html", "d3.klein.min.js", "app.js")
INDEX_FALLBACK = b"<!doctype html><h1>klein: index.html missing from package</h1>"
BUILD_META = b'<meta name="klein-build" content="">'
# A /b/<build>/ URL names one build's bytes, so a browser keeps them for good.
IMMUTABLE = "public, max-age=31536000, immutable"
_TEXT = "text/plain; charset=utf-8"

# A run's download suffixes; None is all of them in one zip.
_LOG_SUFFIXES = (".btlog", ".bb.jsonl")
_LOG_TYPES = {".btlog": "application/octet-stream", ".bb.jsonl": "application/x-ndjson",
              None: "application/zip"}
_LOG_ROUTES = ("/log/runs", "/log.zip", *(f"/log{suffix}" for suffix in _LOG_SUFFIXES))


def is_loopback(host):
    """Whether ``host`` (a ``--host`` value) only reaches this machine."""
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _host_name(host_header):
    """``Host: name[:port]`` (or ``[v6]:port``) -> the bare, lower-case name."""
    name = host_header.strip().lower()
    if name.startswith("["):
        return name[1:name.find("]")]
    return name.rsplit(":", 1)[0] if name.count(":") == 1 else name


def known_host(headers, names):
    """Whether the request's ``Host`` is localhost, an IP address or one of
    ``names``. Stops DNS rebinding (a site's domain pointed at 127.0.0.1),
    which the Origin check can't see: Origin and Host then match."""
    host = headers.get("Host")
    if host is None:
        return True
    name = _host_name(host).rstrip(".")
    if name == "localhost" or name.endswith(".localhost") or name in names:
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def same_origin(headers):
    """Whether a ``/ws`` upgrade comes from the dashboard's own page: any
    page may open a WebSocket to localhost. No ``Origin`` is not a browser,
    which no web page can impersonate."""
    origin = headers.get("Origin")
    if origin is None:
        return True
    host = headers.get("Host")
    url = urlsplit(origin)
    return (host is not None and url.scheme in ("http", "https")
            and url.netloc.lower() == host.lower())


def http_response(status, body, content_type, attachment=None, cache="no-store"):
    """A whole HTTP response, by default never cached. ``attachment`` is a
    filename to save under."""
    headers = Headers()
    headers["Content-Type"] = content_type
    headers["Content-Length"] = str(len(body))
    headers["Cache-Control"] = cache
    if attachment is not None:
        headers["Content-Disposition"] = f'attachment; filename="{attachment}"'
    return Response(status, HTTPStatus(status).phrase, headers, body)


def run_entries(runs):
    """The ``GET /log/runs`` entry of each tree run (``Recording.runs()``).

    Run indices shift when eviction drops a run. Without a blackboard sample
    the run's ``.bb.jsonl`` 404s rather than reopen as empty boards. Runs
    starting in the same second get ``_2``, ``_3``… so zip entries stay unique.
    """
    entries = []
    used = set()
    for i, run in enumerate(runs):
        start = run[0].t_start
        tree_id = run[0].layout.tree["root_tree_id"]
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(start / 1e6))
        stem = base = f"{tree_id}_{stamp}"
        n = 1
        while stem in used:
            n += 1
            stem = f"{base}_{n}"
        used.add(stem)
        entries.append({"run": i, "tree_id": tree_id, "t_begin": start,
                        "t_end": run[-1].t_end, "filename": f"{stem}.btlog",
                        "blackboard": any(s.blackboard.t_start is not None for s in run)})
    return entries


def _log_files(run, entry, suffixes=_LOG_SUFFIXES):
    """Run ``run``'s downloads among ``suffixes``, ``{suffix: (filename, bytes)}``."""
    stem = entry["filename"].removesuffix(".btlog")
    files = {}
    if ".btlog" in suffixes:
        files[".btlog"] = (entry["filename"], export_run(run, run[0].layout.xml))
    if ".bb.jsonl" in suffixes and entry["blackboard"]:
        files[".bb.jsonl"] = (stem + ".bb.jsonl", export_blackboard(run, entry["tree_id"]))
    return files


async def _download(runs, suffix, name=None):
    """Export ``runs`` (``[(run, entry)]``, snapshots) in a worker thread:
    the one run's ``suffix`` file, or with ``suffix`` None a ``.zip`` of all."""
    def build():
        if suffix is not None:
            (run, entry), = runs
            return _log_files(run, entry, (suffix,))[suffix]
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for run, entry in runs:
                for filename, data in _log_files(run, entry).values():
                    archive.writestr(filename, data)
        return name, buffer.getvalue()
    filename, body = await asyncio.to_thread(build)
    return http_response(200, body, _LOG_TYPES[suffix], filename)


def _log_response(recording, path, query):
    """The ``/log`` routes. The runs are snapshotted with no await, so
    eviction can't change them halfway through an export."""
    runs = recording.runs()
    entries = run_entries(runs)
    if path == "/log/runs":
        return http_response(200, json.dumps(entries).encode(), "application/json")
    if path == "/log.zip":
        name = time.strftime("klein_%Y-%m-%d_%H-%M-%S.zip")
        return _download([(snapshot_run(run), entry) for run, entry in zip(runs, entries)],
                         None, name)
    index = parse_qs(query).get("run", [""])[0]
    if not index.isdigit() or int(index) >= len(runs):
        return http_response(404, b"no such run", _TEXT)
    run, entry = runs[int(index)], entries[int(index)]
    suffix = path.removeprefix("/log")
    if suffix == ".bb.jsonl" and not entry["blackboard"]:
        return http_response(404, b"no blackboard in this run", _TEXT)
    return _download([(snapshot_run(run), entry)], suffix)


def _takes_gzip(headers):
    """Whether the request's ``Accept-Encoding`` names gzip."""
    accepted = "" if headers is None else headers.get("Accept-Encoding", "")
    return "gzip" in (part.split(";")[0].strip() for part in accepted.split(","))


def _served_page(page, build, static):
    """index.html as served: ``build`` filled in, its relative URLs under
    ``/b/<build>/``, and every ES module (each ``.js`` in ``static`` but
    the page's classic scripts) preloaded, so the browser fetches the whole
    module graph at once rather than import by import."""
    classic = {f"/{src.decode()}" for src in re.findall(rb'<script src="([^"]+)"', page)}
    links = b"".join(b'<link rel="modulepreload" href="%s">' % path[1:].encode()
                     for path in static if path.endswith(".js") and path not in classic)
    return (page.replace(BUILD_META, b'<meta name="klein-build" content="%s">' % build.encode())
            .replace(b"<head>", b'<head><base href="/b/%s/">' % build.encode(), 1)
            .replace(b"</head>", links + b"</head>", 1))


def build_id(static):
    """A hash of the static files' names and bytes: the same files give the
    same id wherever they are."""
    digest = hashlib.sha256()
    for path, (body, _) in sorted(static.items()):
        digest.update(f"{path}\0{len(body)}\0".encode())
        digest.update(body)
    return digest.hexdigest()[:12]


class Routes:
    """Answers the one port's HTTP requests.

    ``recording()`` is asked on every request, since opening a file replaces
    the gateway's; None makes the ``/log`` routes 404.
    """

    def __init__(self, static_dir, recording=lambda: None, debug_state=None, names=()):
        self.static_dir = Path(static_dir)
        self._names = {name.lower() for name in names}
        self._recording = recording
        self._debug_state = debug_state
        self._static = {}                   # request path -> (body, gzipped, content type)
        self.build = ""

    def load(self):
        """Read the static files into memory once, keyed by URL path, and
        gzip each once.

        ``build`` goes into index.html and ``/ping`` so an open page knows when
        klein serves another dashboard (the version can't tell: an editable
        install keeps it).
        """
        try:
            files = sorted(f for f in self.static_dir.rglob("*") if f.suffix in CONTENT_TYPES)
        except OSError:
            files = []
        static = {}
        for f in files:
            try:
                static[f"/{f.relative_to(self.static_dir).as_posix()}"] = (
                    f.read_bytes(), CONTENT_TYPES[f.suffix])
            except OSError:
                pass
        self.build = build_id(static)
        if "/index.html" in static:
            body, kind = static["/index.html"]
            static["/index.html"] = (_served_page(body, self.build, static), kind)
        for name in RENDER_CRITICAL:
            if f"/{name}" not in static:
                print(f"[klein] warning: {name} not bundled; dashboard will not render.",
                      file=sys.stderr)
        static.setdefault("/index.html", (INDEX_FALLBACK, CONTENT_TYPES[".html"]))
        self._static = {path: (body, gzip.compress(body, mtime=0), kind)
                        for path, (body, kind) in static.items()}

    def _static_response(self, path, headers):
        """A static file: at its path, never cached, or under ``/b/<build>/``,
        cached for good; gzipped to a browser that takes it."""
        cache = "no-store"
        if path == "/":
            path = "/index.html"
        elif path.startswith("/b/"):
            build, _, path = path.removeprefix("/b/").partition("/")
            path, cache = (f"/{path}" if build == self.build else None), IMMUTABLE
        asset = self._static.get(path)
        if asset is None:
            return http_response(404, b"not found", _TEXT)
        body, packed, kind = asset
        packing = _takes_gzip(headers)
        response = http_response(200, packed if packing else body, kind, cache=cache)
        response.headers["Vary"] = "Accept-Encoding"
        if packing:
            response.headers["Content-Encoding"] = "gzip"
        return response

    def handle(self, target, headers=None):
        """The answer to ``GET target``: a ``Response``, an awaitable of one
        (a download), or None for ``/ws`` to upgrade. The tests leave out
        ``headers`` to ask for a path alone."""
        url = urlsplit(target)
        path = url.path
        if headers is not None and not known_host(headers, self._names):
            return http_response(403, b"unknown Host refused", _TEXT)
        if path == "/ping":
            return http_response(200, f"klein {self.build}".encode(), _TEXT)
        if path == "/ws":
            if headers is not None and not same_origin(headers):
                return http_response(403, b"cross-origin WebSocket refused", _TEXT)
            return None
        if path == "/debug/state" and self._debug_state is not None:
            return http_response(200, json.dumps(self._debug_state()).encode(),
                                 "application/json")
        recording = self._recording()
        if path in _LOG_ROUTES and recording is not None:
            return _log_response(recording, path, url.query)
        return self._static_response(path, headers)

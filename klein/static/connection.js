// connection.js — the two links the dashboard depends on: browser <-> klein,
// a source of klein's frames (open: the WebSocket, which reconnects whenever
// klein answers again, or a recorded stream played back, replay.js), and
// klein <-> robot (the `robot` frame, with the robot's address: robot).
// Either down is the bar's Offline (KleinView.frame's mode, from online()),
// the mode word's tooltip saying which (detail), its clock counting the
// time since (offlineFor), and the RUNNING pulse frozen
// (body.telemetry-stale in canvas.css). Until a tree is drawn, the canvas's
// one muted line says what it waits for, and where (paintWaiting;
// docs/ui-rules.md §8.1). app.js connects a hook to hear of a change
// (connect) and hands open() what to do with klein's frames.
// See docs/architecture.md, "Browser side: one port".

import * as KleinReplay from "./replay.js";

let gatewayUp = false;
let robotUp = false;
let robotDetail = "Connecting to klein gateway…";
let robotEndpoint = "";
let offlineSince = performance.now();

// app.js: a link changed (a render follows, for the bar and the recorder).
let hooks = { changed() {} };

// Whether telemetry arrives: klein and the robot both reachable.
function online() {
    return gatewayUp && robotUp;
}

// After either link changed: when it went down (the offline clock counts
// from then), and the stale styling while telemetry has stopped arriving.
function changed() {
    const stale = !online();
    if (stale && !document.body.classList.contains("telemetry-stale")) {
        offlineSince = performance.now();
    }
    document.body.classList.toggle("telemetry-stale", stale);
    hooks.changed();
}

// A connection to klein began (up) or ended: with klein gone the robot is
// unknown too.
function gateway(up) {
    gatewayUp = up;
    if (!up) robotUp = false;
    changed();
}

// ------------------------------------------------------------------ //
// Where klein's frames come from
// ------------------------------------------------------------------ //
// A source is a function handed a sink: it calls opened() each time a
// connection begins (klein sends everything right after), records(buffer)
// and message(json) for each frame, and closed() when the connection ends.
// There are two, picked once: the WebSocket to klein (socket), or, on a
// page that names a recorded stream (the demo's; scripts/make_demo.py fills
// the meta in), that stream played back (replay.js). Nothing else in the
// dashboard knows which, but Save, which asks klein for the file (saves).
const STREAM = document.querySelector('meta[name="klein-stream"]')?.content;
const source = STREAM ? (sink) => KleinReplay.play(STREAM, sink) : socket;
// The build of the dashboard this page is (klein/routes.py fills it in).
const BUILD = document.querySelector('meta[name="klein-build"]')?.content ?? "";
// What to do with klein's frames (open).
let handlers = { opened() {}, records() {}, message() {} };

// Start the source once the page is parsed. Each connection calls opened()
// (klein re-sends everything right after), then records(buffer) for each
// binary frame (the recording's records) and message(json) for each JSON
// one.
function open(h) {
    handlers = { ...handlers, ...h };
    window.addEventListener("DOMContentLoaded", () => source({
        opened() {
            gateway(true);          // klein sends the robot's state right after
            handlers.opened();
        },
        closed: () => gateway(false),
        records: (buffer) => handlers.records(buffer),
        message: (json) => handlers.message(json),
    }));
}

// Whether there is a klein to ask for the recording's file (Save).
function saves() {
    return !STREAM;
}

// The WebSocket to klein, as a source: connected now, and again whenever
// klein answers after a close.
function socket(sink) {
    // Same origin as this page — klein serves HTTP + WebSocket on one port.
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.binaryType = "arraybuffer";  // the recording's records frames
    ws.onopen = () => sink.opened();
    ws.onclose = () => {
        sink.closed();
        reconnectWhenUp(sink);
    };
    ws.onerror = () => ws.close();
    ws.onmessage = (event) => {
        if (typeof event.data !== "string") sink.records(event.data);
        else sink.message(JSON.parse(event.data));
    };
}

// Firefox delays a WebSocket to an endpoint that has failed, for up to a
// minute, and the delay applies to new tabs too; failed HTTP requests don't
// count. So wait for klein over HTTP before opening a WebSocket again: only
// an answer of "klein <this page's build>" (not another app on the port, nor
// a 403). A klein serving another build has a changed dashboard: reload,
// rather than run this page's old code against it.
function reconnectWhenUp(sink) {
    const again = () => reconnectWhenUp(sink);
    setTimeout(() => fetch("/ping", { cache: "no-store", signal: AbortSignal.timeout(3000) })
        .then(r => r.ok ? r.text() : "")
        .then((body) => {
            if (body === `klein ${BUILD}`) socket(sink);
            // Only a page that knows its build: one without it would reload forever.
            else if (BUILD && body.startsWith("klein ")) location.reload();
            else again();
        }, again), 2000);
}

// ------------------------------------------------------------------ //
// What the links say
// ------------------------------------------------------------------ //
// klein's `robot` frame: whether the robot is reachable, the connection in
// words and the robot's address.
function robot({ connected, detail, endpoint }) {
    robotUp = connected;
    robotDetail = detail;
    robotEndpoint = endpoint || "";
    changed();
}

// The connection in words: the mode word's tooltip.
function detail() {
    return gatewayUp ? robotDetail : "klein gateway offline — reconnecting…";
}

// How long telemetry has been away, in µs as the recording counts (the
// offline clock, and how far the strips run on past the head).
function offlineFor() {
    return (performance.now() - offlineSince) * 1e3;
}

// The canvas's waiting line, shown until a tree is drawn (treeDrawn), and
// never for an opened file.
const waiting = document.getElementById("canvas-waiting");
function paintWaiting(treeDrawn, rec) {
    waiting.hidden = treeDrawn || rec?.source === "file";
    if (waiting.hidden) return;
    const text = !gatewayUp ? `Waiting for klein · ${location.host}`
        : robotEndpoint ? `Waiting for robot · ${robotEndpoint}` : "Waiting for robot";
    if (waiting.textContent !== text) waiting.textContent = text;
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { open, online, saves, robot, detail, offlineFor, paintWaiting, connect };

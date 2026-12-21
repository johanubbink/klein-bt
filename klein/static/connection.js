// connection.js — the two links the dashboard depends on: browser <-> klein
// (the WebSocket, or a recorded stream played back, replay.js) and klein <->
// robot (the `robot` frame). Either down is the bar's Offline.
// See docs/architecture.md, "Browser side: one port".

import * as KleinReplay from "./replay.js";

let gatewayUp = false;
let robotUp = false;
let robotDetail = "Connecting to klein gateway…";
let robotEndpoint = "";
let offlineSince = performance.now();

let hooks = { changed() {} };

function online() {
    return gatewayUp && robotUp;
}

function changed() {
    const stale = !online();
    if (stale && !document.body.classList.contains("telemetry-stale")) {
        offlineSince = performance.now();
    }
    document.body.classList.toggle("telemetry-stale", stale);
    hooks.changed();
}

// With klein gone the robot is unknown too.
function gateway(up) {
    gatewayUp = up;
    if (!up) robotUp = false;
    changed();
}

// A source is handed a sink: opened() each time a connection begins (klein
// sends everything right after), records(buffer) and message(json) per
// frame, closed() when it ends. The demo's page names a recorded stream
// (scripts/make_demo.py fills the meta in). Nothing else knows which source
// it is, but Save, which asks klein for the file.
const STREAM = document.querySelector('meta[name="klein-stream"]')?.content;
const source = STREAM ? (sink) => KleinReplay.play(STREAM, sink) : socket;
// klein/routes.py fills it in.
const BUILD = document.querySelector('meta[name="klein-build"]')?.content ?? "";
let handlers = { opened() {}, records() {}, message() {} };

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
// minute and in new tabs too; failed HTTP requests don't count. So wait for
// "klein <this page's build>" over HTTP first (not another app on the
// port, nor a 403). A klein serving another build
// has a changed dashboard: reload rather than run old code against it.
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

// klein's `robot` frame.
function robot({ connected, detail, endpoint }) {
    robotUp = connected;
    robotDetail = detail;
    robotEndpoint = endpoint || "";
    changed();
}

// The mode word's tooltip.
function detail() {
    return gatewayUp ? robotDetail : "klein gateway offline — reconnecting…";
}

// How long telemetry has been away, in µs as the recording counts (the
// offline clock, and how far the strips run on past the head).
function offlineFor() {
    return (performance.now() - offlineSince) * 1e3;
}

const waiting = document.getElementById("canvas-waiting");
function paintWaiting(treeDrawn, rec) {
    waiting.hidden = treeDrawn || rec?.source === "file";
    if (waiting.hidden) return;
    const text = !gatewayUp ? `Waiting for klein · ${location.host}`
        : robotEndpoint ? `Waiting for robot · ${robotEndpoint}` : "Waiting for robot";
    if (waiting.textContent !== text) waiting.textContent = text;
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { open, online, saves, robot, detail, offlineFor, paintWaiting, connect };

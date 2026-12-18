// window.js — the Timeline's window: the stretch of the recording it shows,
// (t1 - span, t1] in robot µs. The Timeline draws its axis and bars for it,
// and the overview shows it as its box and its scrollbar's thumb; both move
// it as the reader asks (set, zoomBy, step, setSpan, fit), and redraw on
// onMove; the bar's − 30 s + steps it and reads a typed length (parseSpan).
// The bar's long strip lies where longStrip says, its scrollbar's thumb
// moving the window through stripWindow.
// app.js calls KleinWindow.sync on every render, whichever tab is shown,
// before either paints. Pure: no DOM, no d3.
// See docs/architecture.md, "The Timeline view".

import * as C from "./cursor.js";

// Window lengths the − and + buttons step through, in µs: 200 µs (a burst of
// transitions a few µs apart) to 1 h (beyond the default 10 min kept).
const LADDER = [200, 500, 1e3, 2e3, 5e3, 1e4, 2e4, 5e4, 1e5, 2e5, 5e5, 1e6, 2e6, 5e6, 1e7,
                2e7, 3e7, 6e7, 1.2e8, 3e8, 6e8, 1.2e9, 1.8e9, 3.6e9];
const DEFAULT_SPAN = 3e7;           // 30 s: a few CrossDoor laps

// A window length within LADDER's.
function onLadder(length) {
    return Math.min(Math.max(length, LADDER[0]), LADDER[LADDER.length - 1]);
}

// A typed window length (the bar's − 30 s +), in µs within LADDER's, or null
// for text that names none: a number in seconds, or with a unit ("500ms",
// "45 s", "2m", "2 min", "1h", "200 µs"; a decimal comma too), or a clock
// ("1:30", "1:02:03"). formatWindow's own words read back as they say.
const UNITS = { "µs": 1, us: 1, ms: 1e3, s: 1e6, sec: 1e6, m: 6e7, min: 6e7, h: 3.6e9 };
function parseSpan(text) {
    const t = String(text).trim().toLowerCase().replace(",", ".");
    const clock = /^(\d+):([0-5]\d)(?::([0-5]\d))?$/.exec(t);
    let us = null;
    if (clock) {
        const [h, m, s] = clock[3] === undefined ? [0, clock[1], clock[2]] : clock.slice(1);
        us = ((Number(h) * 60 + Number(m)) * 60 + Number(s)) * 1e6;
    } else {
        const m = /^(\d*\.?\d+)\s*([a-zµ]*)$/.exec(t);
        const unit = m && UNITS[m[2] || "s"];
        if (unit) us = Number(m[1]) * unit;
    }
    return us > 0 ? Math.round(onLadder(us)) : null;
}

// The bar's long strip (docs/architecture.md, "The bar and strips"): this
// many of the window's lengths.
const ZOOM = 8;

// Where the bar's long strip lies, {r0, r1, fits}: the whole recording, tMin
// to now (end), while that is at most ZOOM windows long, and always for an
// opened file; longer, a stretch ZOOM windows long that the window (from
// t0, span long) sweeps as a minimap's box does: its place on the strip is
// its place in the recording. A scrub holds the strip still: held, the
// strip it started on, comes back as it is.
function longStrip({ tMin, end, t0, span, file = false, held = null }) {
    if (held) return held;
    const length = end - tMin, S = ZOOM * span;
    if (file || length <= S) return { r0: tMin, r1: Math.max(end, tMin + 1), fits: true };
    const r0 = tMin + Math.min(Math.max((t0 - tMin) / (length - span), 0), 1) * (length - S);
    return { r0, r1: r0 + S, fits: false };
}

// The window's right end that puts the long strip (scrolling) at r0:
// longStrip read backwards, held to the recording. The scrollbar's thumb.
function stripWindow({ tMin, end, span }, r0) {
    const length = end - tMin;
    const f = Math.min(Math.max((r0 - tMin) / (length - ZOOM * span), 0), 1);
    return tMin + f * (length - span) + span;
}

// A window of its own: the dashboard's is the one this module exports, the
// tests make fresh ones.
function create() {
    let rec = null;                 // what sync() was last given
    let pos = null;
    let span = DEFAULT_SPAN;        // the window: (t1 - span, t1], robot µs
    let t1 = null;
    let follow = true;              // while live, the window's right edge is the head
    let lastPos = null;             // the cursor's position at the last sync
    let held = false;               // a scrub: the window holds still
    let pauseEnd = null;            // paused: the window's right end at the pause
    let fitted = null;              // the opened file fitFile last fitted
    const listeners = [];           // onMove's

    // The window's right end live (KleinCursor.headTime).
    function head() {
        return C.headTime(rec);
    }

    // Keep the window on the recording: never past the head (or the cursor,
    // paused on a blackboard sample newer than the head: a tree swap's
    // segment, with no sample yet, can start before it), and never
    // before the oldest record once there is more than a window of it. A
    // window longer than everything kept ends no earlier than the head live,
    // so now is at the right edge from the first second, and no earlier than
    // where the pause left it while paused, so it holds still as records
    // arrive off its right edge; the time before the oldest record is empty,
    // its start edge marked (timeline.js).
    function clamp() {
        const end = pos.live ? head() : Math.max(head(), pos.t);
        span = onLadder(span);
        const least = Math.min(end, rec.tMin + span, pauseEnd ?? Infinity);
        t1 = Math.max(Math.min(t1, end), least);
    }

    // The rules of every sync: back to live, the window follows the head
    // again; live and following, it ends at the head; paused, it remembers
    // where its right end was (the head it followed, else the head) as the
    // least a window longer than the recording ends at; a cursor moved
    // elsewhere (a Log row, a step, a failure) is brought into view two
    // thirds along, so what led up to it shows and a stepped-to failure's
    // pin is not on the edge; playing, centred, so as much lies ahead as
    // behind. A scrub holds the window still.
    function rules() {
        fitFile();
        if (pos.live && lastPos && !lastPos.live) follow = true;
        if (t1 === null || (pos.live && follow)) t1 = head();
        notePause();
        const moved = cursorMoved();
        lastPos = pos;
        if (moved && !pos.live && !held && (pos.t < t1 - span || pos.t > t1)) {
            t1 = Math.round(pos.t + span / (pos.mode === "playing" ? 2 : 3));
        }
        if (!held) clamp();
    }

    // An opened file shorter than the window opens fitted to it, once (it
    // is all there once its backfill is done), so a length the reader sets
    // later stays.
    function fitFile() {
        if (rec.source !== "file" || !rec.backfillDone || fitted === rec) return;
        fitted = rec;
        const length = head() - rec.tMin;
        if (length > 0 && length < span) span = onLadder(length);
    }

    // Paused, remember the window's right end at the pause; live, forget it.
    function notePause() {
        if (pos.live) pauseEnd = null;
        else if (pauseEnd === null) pauseEnd = follow ? t1 : head();
    }

    // Whether the cursor moved since the last sync.
    function cursorMoved() {
        return !lastPos || lastPos.seg !== pos.seg || lastPos.seq !== pos.seq || lastPos.t !== pos.t;
    }

    // {t0, t1, span, follow}, or null without a recording to show.
    function get() {
        return pos ? { t0: t1 - span, t1, span, follow } : null;
    }

    // What the dashboard shows, from app.js's render(): the recording (null
    // without one) and the cursor's position.
    function sync(recording, position) {
        rec = recording || null;
        pos = rec ? position : null;
        if (pos) rules();
    }

    function notify() {
        for (const fn of listeners) fn();
    }

    // After the reader moved the window: follow the head again only if they
    // brought it back there.
    function readerMoved() {
        clamp();
        follow = pos.live && t1 >= head();
        notify();
    }

    // Move the window to (right - length, right], as the reader's own move
    // (a lane drag, a sideways wheel, the overview's box and scrollbar).
    // Clamped as always.
    function set(right, length = span) {
        if (!pos) return;
        t1 = right;
        span = length;
        readerMoved();
    }

    // Change the window's length, keeping the time at anchor where it is
    // on screen; within LADDER's limits.
    function zoomTo(length, anchor) {
        const next = onLadder(length);
        if (!pos || next === span) return;
        const fraction = (anchor - (t1 - span)) / span;
        span = next;
        t1 = anchor + (1 - fraction) * span;
        readerMoved();
    }

    // Ctrl+wheel, over the Timeline and the overview: deltaY scales the
    // window around anchor, held inside it.
    function zoomBy(deltaY, anchor) {
        if (!pos) return;
        zoomTo(span * Math.exp(deltaY * 0.002), Math.min(Math.max(anchor, t1 - span), t1));
    }

    // Where the bar's − 30 s + zooms around: the head while following live,
    // else the cursor when it is in view, else the middle.
    function anchor() {
        const inView = pos.t >= t1 - span && pos.t <= t1;
        return pos.live && follow ? t1 : inView ? pos.t : t1 - span / 2;
    }

    // The − (dir -1) and + (dir 1) buttons step along LADDER.
    function step(dir) {
        const next = dir < 0 ? [...LADDER].reverse().find((s) => s < span * 0.999)
                             : LADDER.find((s) => s > span * 1.001);
        if (!pos || next === undefined) return;
        zoomTo(next, anchor());
    }

    // A typed length (parseSpan's), within LADDER's limits.
    function setSpan(length) {
        if (pos) zoomTo(length, anchor());
    }

    // Zoom to fit (⤢, and R in the Timeline view): the window is everything
    // kept, the oldest record to the head, within LADDER's limits; it
    // follows the head again while live. False without a recording.
    function fit() {
        if (!pos) return false;
        t1 = head();
        span = t1 - rec.tMin;
        readerMoved();
        return true;
    }

    // A scrub holds the window still while it lasts. Releasing the
    // Timeline's playhead just lets go; releasing the overview's strip
    // reveals the cursor too.
    function hold(on) {
        held = on;
    }

    // Count the cursor as moved, so one outside the window is brought into
    // view (two thirds along); the views redraw.
    function reveal() {
        lastPos = null;
        if (pos) rules();
        notify();
    }

    // fn() after each of the reader's moves (not after sync, which the views
    // follow by painting on every render).
    function onMove(fn) {
        listeners.push(fn);
    }

    return { sync, get, set, zoomBy, step, setSpan, fit, hold, reveal, onMove };
}

// The dashboard's window; create() makes another.
export const { sync, get, set, zoomBy, step, setSpan, fit, hold, reveal, onMove } = create();
export { create, parseSpan, longStrip, stripWindow };

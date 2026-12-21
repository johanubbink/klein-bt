// window.js — the Timeline's window: the stretch of the recording it shows,
// (t1 - span, t1] in robot µs. The Timeline, the overview's box and the
// scrollbar's thumb all show it. app.js calls sync on every render, whichever
// view is shown, before either paints. Pure: no DOM, no d3.

import * as C from "./cursor.js";

// µs: 200 µs shows a burst of transitions a few µs apart.
const LADDER = [200, 500, 1e3, 2e3, 5e3, 1e4, 2e4, 5e4, 1e5, 2e5, 5e5, 1e6, 2e6, 5e6, 1e7,
                2e7, 3e7, 6e7, 1.2e8, 3e8, 6e8, 1.2e9, 1.8e9, 3.6e9];
const DEFAULT_SPAN = 3e7;           // 30 s: a few CrossDoor laps

function onLadder(length) {
    return Math.min(Math.max(length, LADDER[0]), LADDER[LADDER.length - 1]);
}

// A typed window length: seconds, a unit ("500ms", "2 min") or a clock
// ("1:30"); formatWindow's own words read back as they say.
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

// The bar's long strip's length in windows (docs/ui-rules.md §7.8).
const ZOOM = 8;

// Longer than ZOOM windows, the strip is a stretch the window sweeps as a
// minimap's box does: its place on the strip is its place in the recording.
// A scrub holds the strip still (held).
function longStrip({ tMin, end, t0, span, file = false, held = null }) {
    if (held) return held;
    const length = end - tMin, S = ZOOM * span;
    if (file || length <= S) return { r0: tMin, r1: Math.max(end, tMin + 1), fits: true };
    const r0 = tMin + Math.min(Math.max((t0 - tMin) / (length - span), 0), 1) * (length - S);
    return { r0, r1: r0 + S, fits: false };
}

// longStrip read backwards: the window's right end that puts the strip at r0.
function stripWindow({ tMin, end, span }, r0) {
    const length = end - tMin;
    const f = Math.min(Math.max((r0 - tMin) / (length - ZOOM * span), 0), 1);
    return tMin + f * (length - span) + span;
}

function create() {
    let rec = null;
    let pos = null;
    let span = DEFAULT_SPAN;
    let t1 = null;
    let follow = true;              // while live, the window's right edge is the head
    let lastPos = null;
    let held = false;               // a scrub: the window holds still
    let pauseEnd = null;            // paused: the window's right end at the pause
    let fitted = null;
    const listeners = [];

    function head() {
        return C.headTime(rec);
    }

    // The cursor can be past the head: paused on a blackboard sample newer
    // than a tree swap's first record. A window longer than everything kept
    // ends at the head live, so now is at the right edge from the first
    // second, and at the pause's right end paused, so it holds still as
    // records arrive.
    function clamp() {
        const end = Math.max(head(), pos.t);
        span = onLadder(span);
        const least = Math.min(end, rec.tMin + span, pauseEnd ?? Infinity);
        t1 = Math.max(Math.min(t1, end), least);
    }

    // A cursor moved out of view comes in two thirds along, so what led up to
    // it shows and a failure's pin is not on the edge; playing, centred, so
    // as much lies ahead as behind.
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

    // Once, after the backfill, so a length the reader sets later stays.
    function fitFile() {
        if (rec.source !== "file" || !rec.backfillDone || fitted === rec) return;
        fitted = rec;
        const length = head() - rec.tMin;
        if (length > 0 && length < span) span = onLadder(length);
    }

    function notePause() {
        if (pos.live) pauseEnd = null;
        else if (pauseEnd === null) pauseEnd = follow ? t1 : head();
    }

    function cursorMoved() {
        return !lastPos || lastPos.seg !== pos.seg || lastPos.seq !== pos.seq || lastPos.t !== pos.t;
    }

    function get() {
        return pos ? { t0: t1 - span, t1, span, follow } : null;
    }

    function sync(recording, position) {
        rec = recording || null;
        pos = rec ? position : null;
        if (pos) rules();
    }

    function notify() {
        for (const fn of listeners) fn();
    }

    function readerMoved() {
        clamp();
        follow = pos.live && t1 >= head();
        notify();
    }

    function set(right, length = span) {
        if (!pos) return;
        t1 = right;
        span = length;
        readerMoved();
    }

    // Keeps the time at anchor where it is on screen.
    function zoomTo(length, anchor) {
        const next = onLadder(length);
        if (!pos || next === span) return;
        const fraction = (anchor - (t1 - span)) / span;
        span = next;
        t1 = anchor + (1 - fraction) * span;
        readerMoved();
    }

    function zoomBy(deltaY, anchor) {
        if (!pos) return;
        zoomTo(span * Math.exp(deltaY * 0.002), Math.min(Math.max(anchor, t1 - span), t1));
    }

    function anchor() {
        const inView = pos.t >= t1 - span && pos.t <= t1;
        return pos.live && follow ? t1 : inView ? pos.t : t1 - span / 2;
    }

    function step(dir) {
        const next = dir < 0 ? [...LADDER].reverse().find((s) => s < span * 0.999)
                             : LADDER.find((s) => s > span * 1.001);
        if (!pos || next === undefined) return;
        zoomTo(next, anchor());
    }

    function setSpan(length) {
        if (pos) zoomTo(length, anchor());
    }

    function fit() {
        if (!pos) return false;
        t1 = head();
        span = t1 - rec.tMin;
        readerMoved();
        return true;
    }

    function hold(on) {
        held = on;
    }

    function reveal() {
        lastPos = null;
        if (pos) rules();
        notify();
    }

    // Not after sync: the views paint on every render anyway.
    function onMove(fn) {
        listeners.push(fn);
    }

    return { sync, get, set, zoomBy, step, setSpan, fit, hold, reveal, onMove };
}

export const { sync, get, set, zoomBy, step, setSpan, fit, hold, reveal, onMove } = create();
export { create, parseSpan, longStrip, stripWindow };

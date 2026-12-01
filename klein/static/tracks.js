// tracks.js — what the Timeline draws along its time axis for the window
// shown (KleinWindow, window.js): each row's track (lanes.js's markup),
// the hatched bands over every row (gaps, other trees), the root's runs as
// faint alternating bands numbered on the axis, the dashed edge where the
// recording starts, and the axis's ticks, elapsed from the session's
// start. What the window holds is KleinView.timelineWindow's (view.js);
// timeline.js asks for a paint on every paint of its own (paint), and asks
// where a time is on screen (timeAt, trackWidth) and whether a row has a
// bar under the pointer (onBar).
// See docs/architecture.md, "The Timeline view".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import * as W from "./window.js";
import * as V from "./view.js";
import * as F from "./format.js";
import * as L from "./lanes.js";
import { droppedNote } from "./words.js";

const TICK_GAP = 100;               // px between axis labels, at least
const HIT = 3;                      // px either side of a bar its click still selects
const RUN_LABEL = 36;               // px from one run number to the next, at least
// Following live, the pause between two rebuilds of the bars, in multiples
// of the last rebuild's script and layout time (painting it costs about half
// as much again): see rebuildNow.
const BUSY_FACTOR = 8;
// The most records a window's bars are drawn for (KleinView's, the
// inspector's strip's too). A wider window shows "Zoom in to see bars"
// instead; its axis, bands and playhead still work.
const { MAX_WINDOW_RECORDS } = V;

const rulerTrack = document.getElementById("tl-ruler-track");
const runsEl = document.getElementById("tl-runs");
const lanes = document.getElementById("tl-lanes");
const bandsEl = document.getElementById("tl-bands");
const ruler = document.getElementById("tl-ruler");
const tooManyEl = document.getElementById("tl-too-many");

let barsKey = null;
let nextBarsAt = 0;                 // following live: no rebuild before this (performance.now)
let barsTimer = null;
let barsT1 = null;                  // the window's right edge the bars were last drawn for
// The window the bars, bands and axis were last drawn for, {t0, span}: what
// the pointer is over, while a rebuild waits and the window moves on.
let painted = null;
let shownPer = new Map();           // the bars last drawn, per uid (onBar)
let edgeMark = null;                // the start edge's mark on the ruler (paintEdge)

// The axis: px from the track's left edge to µs and back, for the window shown.
function trackWidth() {
    return Math.max(1, rulerTrack.clientWidth);
}

// The axis's left edge on screen.
function trackLeft() {
    return rulerTrack.getBoundingClientRect().left;
}

// The time under clientX on the axis as last drawn (else the window's).
function timeAt(clientX) {
    const w = painted || W.get();
    return w.t0 + (clientX - trackLeft()) * w.span / trackWidth();
}

// The 1-2-5 step giving labels at least TICK_GAP px apart, for a window
// span µs long.
function tickStep(span) {
    const raw = span * TICK_GAP / trackWidth();
    const power = 10 ** Math.floor(Math.log10(raw));
    for (const m of [1, 2, 5, 10]) if (m * power >= raw) return Math.max(1, m * power);
    return raw;
}

// What the bars show: the window, the rows, and the recorded part inside
// the window (records, and blackboard samples). Paused on a still window,
// new records past its right edge change nothing on screen.
function barsKeyOf(rec, pos, rowsKey, w, width, dropped) {
    const kept = rec.segments.map((s) => `${s.id}:${R.seqAtTime(s, w.t0)}:${R.seqAtTime(s, w.t1)}`
        + `:${s.tEnd}:${s.bb.tLast !== null && s.bb.tLast <= w.t1 ? s.bb.tLast : ""}`);
    return [w.t0, w.span, width, rowsKey, pos.seg, kept.join(","), rec.gaps.length, rec.tMin,
            dropped, Math.min(w.t1, C.headTime(rec))].join(" ");
}

// Following live, the window moves on every drain, and a window holding
// a busy tree's records (100k+ at a few thousand per second) costs more
// than a frame to rebuild and paint. So leave BUSY_FACTOR times the last
// rebuild's cost between two rebuilds: at the MAX_WINDOW_RECORDS limit
// (~40 ms of script and layout) the bars and the axis then step about
// every 0.3 s instead of taking the whole main thread. A quiet tree's
// rebuild takes well under a millisecond, so it still moves with every
// drain (10 a second). True when the bars may be rebuilt now; else the
// timer calls `again` once the wait is over, in case nothing else asks.
function rebuildNow(following, again) {
    const wait = nextBarsAt - performance.now();
    if (!following || wait <= 0) return true;
    if (!barsTimer) barsTimer = setTimeout(() => { barsTimer = null; again(); }, wait);
    return false;
}

// Each row's track, or none and a note when the window holds too many
// records to draw (a key's lane is drawn either way).
function paintTracks(rec, pos, rows, view, w, width) {
    tooManyEl.hidden = !view.tooMany;
    if (view.tooMany) {
        tooManyEl.textContent = `Zoom in to see bars: ${F.formatCount(view.count)} `
            + `transitions in this window, bars are drawn for up to ${F.formatCount(MAX_WINDOW_RECORDS)}`;
    }
    shownPer = view.per;
    const k = width / w.span;
    const track = rec.segment(pos.seg).bb, headT = C.headTime(rec);
    for (const row of rows) {
        const { item } = row;
        row.track.innerHTML = item.key !== undefined
            ? L.keyTrack(track, item.board, item.key, w.t0, w.t1, width, headT)
            : L.nodeTrack(L.nodeShapes(item, row.header, view.per), w.t0, k);
    }
}

// The hatched bands over every row (gaps, other trees) and the root's runs
// (numbered by KleinRecording.runNumber in their segment), every other one
// faintly filled; cut to the track.
function paintBands(rec, view, k, t0, width) {
    const place = (from, to) => {
        const left = Math.max(0, (from - t0) * k), right = Math.min(width, (to - t0) * k);
        return `left:${left.toFixed(2)}px;width:${Math.max(1, right - left).toFixed(2)}px`;
    };
    const runs = view.runs.map((r) => ({ ...r, number: R.runNumber(rec.segment(r.seg), r.t0) }));
    bandsEl.innerHTML = runs.filter((r) => r.number % 2).map(
        (r) => `<div class="tl-run" style="${place(r.t0, r.t1)}"></div>`).join("")
        + view.bands.map((b) => `<div class="tl-band ${b.kind}" style="${place(b.from, b.to)}">`
                         + "<span></span></div>").join("");
    const offset = bandsEl.children.length - view.bands.length;
    view.bands.forEach((b, i) => {      // labels as text, never as HTML
        bandsEl.children[offset + i].firstChild.textContent = b.label;
        bandsEl.children[offset + i].title = b.title;
    });
    paintRunNumbers(runs, k, t0, width);
}

// Each run's number on the axis's top line, where there is room since the
// last number (rules §9.4: no "#"); none before the first run seen.
function paintRunNumbers(runs, k, t0, width) {
    const out = [];
    let last = -Infinity;
    for (const r of runs) {
        const left = Math.max(0, (r.t0 - t0) * k), right = Math.min(width, (r.t1 - t0) * k);
        if (!r.number || right <= left || left - last < RUN_LABEL) continue;
        out.push(`<span class="tl-run-number" data-part="run" style="left:${left.toFixed(2)}px">`
                 + `${r.number}</span>`);
        last = left;
    }
    runsEl.innerHTML = out.join("");
}

// Where the recording starts, when that is inside the window (a window
// longer than the recording, or panned back to its oldest record): a
// dashed edge over the rows and its mark on the ruler, each titled
// "Recording starts", or once eviction dropped history what was dropped
// (as the Log's dropped line says). After paintBands, whose container it
// shares.
function paintEdge(edge, dropped, k, t0) {
    edgeMark?.remove();
    edgeMark = null;
    if (edge === null) return;
    const note = dropped || "Recording starts";
    const left = `${((edge - t0) * k).toFixed(2)}px`;
    const mark = bandsEl.appendChild(document.createElement("div"));
    mark.className = "tl-dropped";
    mark.style.left = left;
    mark.title = note;
    edgeMark = ruler.appendChild(document.createElement("div"));
    edgeMark.className = "tl-edge";
    edgeMark.dataset.part = "edge";
    edgeMark.style.left = left;
    edgeMark.title = note;
}

// The axis: a tick and its label every tickStep, counted from the
// session's start (none before it), so the start is a tick (rules §7.6).
function paintAxis(rec, { t0, t1, span }, k) {
    const step = tickStep(span);
    const base = rec.tOrigin;
    const first = base + Math.ceil((Math.max(t0, base) - base) / step) * step;
    const ticks = [];
    for (let t = first; t <= t1; t += step) {
        const x = (t - t0) * k;
        const edge = x < 24 ? " start" : x > trackWidth() - 24 ? " end" : "";
        const label = F.elapsedTick(t - base, step);
        ticks.push(`<span class="tl-tick${edge}" data-part="tick" style="left:${x.toFixed(2)}px">`
                   + `${label}</span>`);
    }
    rulerTrack.innerHTML = ticks.join("");
}

// The tracks, the bands, the start edge and the axis for the window shown,
// the recording rec at the cursor pos, for these rows (rows.js: the list
// and its key), when any of them changed. Following live, a rebuild may
// wait (rebuildNow), and `again` is called once it may go.
function paint(rec, pos, rows, rowsKey, again) {
    const w = W.get();
    const width = trackWidth();
    const dropped = droppedNote(rec);
    const key = barsKeyOf(rec, pos, rowsKey, w, width, dropped);
    if (key === barsKey || !rebuildNow(pos.live && w.follow, again)) return;
    const started = performance.now();
    barsKey = key;
    barsT1 = w.t1;
    painted = { t0: w.t0, span: w.span };
    const k = width / w.span;
    const view = V.timelineWindow(rec, rec.segment(pos.seg), w.t0, w.t1, MAX_WINDOW_RECORDS);
    paintTracks(rec, pos, rows, view, w, width);
    paintBands(rec, view, k, w.t0, width);
    paintEdge(view.edge, dropped, k, w.t0);
    paintAxis(rec, w, k);
    void lanes.offsetHeight;        // lay the new bars out now, so that counts too
    const now = performance.now();
    nextBarsAt = now + BUSY_FACTOR * (now - started);
}

// The reader's own move of the window: the next paint rebuilds at once.
function noWait() {
    nextBarsAt = 0;
}

// The axis changed width: the next paint rebuilds, whatever else changed.
function redraw() {
    barsKey = null;
}

// Whether the time at clientX lies on one of a node row's bars or marks
// (HIT px either side), as last drawn.
function onBar(item, clientX) {
    const own = item.uid !== null && shownPer.get(item.uid);
    if (!own) return false;
    const t = timeAt(clientX), slack = HIT * (painted || W.get()).span / trackWidth();
    return own.bars.some((b) => t >= b.t0 - slack && t <= b.t1 + slack)
        || own.marks.some((m) => Math.abs(m.t - t) <= slack);
}

// For the tests: the axis's place on screen, and the right edge the bars
// were last drawn for.
function debug() {
    return { left: trackLeft(), width: trackWidth(), barsT1 };
}

export { trackWidth, trackLeft, timeAt, paint, noWait, redraw, onBar, debug };

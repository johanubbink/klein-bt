// timeline.js — the Timeline, the top of the Timeline view: one row per node
// of the tree on the canvas, in tree order, with a section per subtree, and
// each node's RUNNING spans as bars along a shared time axis; the shared
// cursor is its playhead.
//
// The rows follow the tree's own fold (a chevron folds the node on the canvas
// too) and the view's filter, in its header. What the
// window shows (bars, bands, the start edge) is decided from the browser's
// recording mirror by KleinView.timelineWindow (view.js), so dragging the
// playhead, stepping and playing only move the cursor (app.js seek hook) and
// never ask the gateway. The window shown is KleinWindow's (window.js); this
// module paints it. app.js calls KleinTimeline.update on every
// render and connects its hooks (KleinTimeline.connect).
// See docs/architecture.md, "The Timeline view".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import * as W from "./window.js";
import * as V from "./view.js";
import { catMark, icon } from "./icons.js";
import * as KleinRecorder from "./recorder.js";
import * as KleinRail from "./rail.js";
import { drag, blurOnClick } from "./ui.js";
import { formatClock, formatWindow } from "./format.js";

const TICK_SPACING = 100;           // px between axis labels, about
const MARK = 3;                     // px: an outcome cap or a single mark
// Following live, the pause between two rebuilds of the bars, in multiples
// of the last rebuild's script and layout time (painting it costs about half
// as much again): see rebuildNow.
const BUSY_FACTOR = 8;
// The most records a window's bars are drawn for, so that rebuilding them
// stays well inside a frame's budget (docs/testing.md). A wider window shows
// "Zoom in to see bars" instead; its axis, bands and playhead still work.
const MAX_WINDOW_RECORDS = 20_000;

// The panel scrolls its rows under the axis.
const panel = document.getElementById("tl-panel");
const filterInput = document.getElementById("tl-filter");
// The window's length, its zoom and fit, in the view's header.
const windowLabel = document.getElementById("tl-window");
const zoomGroup = document.getElementById("tl-zoom");
const zoomIn = document.getElementById("tl-zoom-in");
const zoomOut = document.getElementById("tl-zoom-out");
const fitButton = document.getElementById("tl-fit");
const ruler = document.getElementById("tl-ruler");
const rulerTrack = document.getElementById("tl-ruler-track");
const grip = document.getElementById("tl-grip");
const lanes = document.getElementById("tl-lanes");
const bandsEl = document.getElementById("tl-bands");
const rowsEl = document.getElementById("tl-rows");
const playhead = document.getElementById("tl-playhead");
const empty = document.getElementById("tl-empty");
const droppedNoteEl = document.getElementById("tl-dropped-note");
const tooManyEl = document.getElementById("tl-too-many");

// app.js: move the shared cursor, and fold the canvas (tree.js's).
let hooks = { seek() {}, toggleFold() {} };
let rec = null;                     // what update() was last given
let pos = null;
let root = null;                    // the canvas's d3 hierarchy (its fold state)
let rowsKey = null;
let barsKey = null;
let nextBarsAt = 0;                 // following live: no rebuild before this (performance.now)
let barsTimer = null;
let barsT1 = null;                  // the window's right edge the bars were last drawn for
let rowEls = [];                    // [{el, track, item}] in tree order

// The axis: px from the track's left edge to µs and back, for the window shown.
function trackWidth() {
    return Math.max(1, rulerTrack.clientWidth);
}

function timeAt(clientX) {
    const w = W.get();
    return w.t0 + (clientX - rulerTrack.getBoundingClientRect().left) * w.span / trackWidth();
}

// An axis label at robot time t for ticks `step` µs apart: the time of day,
// "14:03:22" for whole seconds, else "03:22.5" with as many decimals as the
// step needs, the µs grouped as in the Log ("03:22.201 030").
function formatTick(t, step) {
    if (step >= 1e6) return formatClock(t, 0);
    return formatClock(t, Math.min(6, Math.ceil(-Math.log10(step / 1e6) - 1e-9)), false);
}

// The 1-2-5 step giving labels about TICK_SPACING px apart, for a window
// span µs long.
function tickStep(span) {
    const raw = span * TICK_SPACING / trackWidth();
    const power = 10 ** Math.floor(Math.log10(raw));
    for (const m of [1, 2, 5, 10]) if (m * power >= raw) return Math.max(1, m * power);
    return raw;
}

// ------------------------------------------------------------------ //
// Rows: the tree in tree order, a section per subtree
// ------------------------------------------------------------------ //
function foldedIds() {
    const out = new Set();
    R.eachNode(root, (node) => {
        if (node._children) out.add(node.data.id);
    });
    return out;
}

function makeRow(item, header) {
    const el = document.createElement("div");
    el.className = "tl-row" + (header ? " tl-header" : "") + (item.context ? " context" : "");
    el.dataset.id = item.id;
    if (item.uid !== null) el.dataset.uid = item.uid;
    el.dataset.tint = item.tint;
    const label = el.appendChild(document.createElement("span"));
    label.className = "tl-label" + (item.category ? ` cat-${item.category}` : "");
    label.style.paddingLeft = `${16 + item.depth * 14}px`;
    label.title = `${item.type} "${item.name}"` + (item.uid !== null ? ` (uid ${item.uid})` : "");
    if (item.expandable) {
        const chevron = label.appendChild(document.createElement("button"));
        chevron.type = "button";
        chevron.className = "tl-chevron";
        chevron.textContent = item.folded ? "▸" : "▾";
        chevron.setAttribute("aria-expanded", String(!item.folded));
        chevron.setAttribute("aria-label", `${item.folded ? "Unfold" : "Fold"} ${item.label}`);
        chevron.title = item.folded ? "Unfold" : "Fold";
        chevron.addEventListener("click", (event) => {
            event.stopPropagation();
            hooks.toggleFold(item.id);
        });
    } else {
        label.appendChild(document.createElement("span")).className = "tl-chevron";
    }
    const glyph = label.appendChild(document.createElement("span"));
    glyph.className = "tl-glyph";
    glyph.innerHTML = catMark(item.category, item.type);
    label.appendChild(document.createElement("span")).className = "tl-name";
    label.lastChild.textContent = item.label;
    const meta = header ? `${item.count} nodes` : item.folded ? `+${item.hidden}` : "";
    if (meta) {
        const m = label.appendChild(document.createElement("span"));
        m.className = "tl-meta";
        m.textContent = meta;
    }
    const track = el.appendChild(document.createElement("div"));
    track.className = "tl-track";
    rowEls.push({ el, track, item });
    return el;
}

function buildSection(item, parent) {
    const section = parent.appendChild(document.createElement("div"));
    section.className = "tl-section";
    section.appendChild(makeRow(item, true));
    for (const child of item.items) {
        if (child.section) buildSection(child, section);
        else section.appendChild(makeRow(child, false));
    }
}

// A new tree, a fold or the filter: build the rows again. Cheap to call on
// every paint; it rebuilds only when one of those changed.
function refreshRows() {
    const folded = root ? foldedIds() : new Set();
    const key = (root ? root.data.id : "") + "|" + [...folded].join(",") + "|" + filterInput.value;
    if (key === rowsKey) return;
    rowsKey = key;
    barsKey = null;
    rowEls = [];
    rowsEl.textContent = "";
    const sections = root ? R.timelineSections(root.data, folded, filterInput.value) : null;
    if (sections) buildSection(sections, rowsEl);
}

// ------------------------------------------------------------------ //
// Bars
// ------------------------------------------------------------------ //
// One row's track as HTML: the node's bars, caps and marks, a header's
// failure marks from inside its section, a folded row's activity below it.
// Shapes landing on the same pixel are drawn once.
function trackHtml(item, header, per, k, t0) {
    const drawn = new Set();
    const out = [];
    const x = (t) => (t - t0) * k;
    const put = (cls, left, width) => {
        const key = `${cls}|${Math.round(left)}|${Math.round(width)}`;
        if (drawn.has(key)) return;
        drawn.add(key);
        out.push(`<i class="${cls}" style="left:${left.toFixed(2)}px`
                 + (width === null ? "" : `;width:${width.toFixed(2)}px`) + '"></i>');
    };
    const own = item.uid !== null && per.get(item.uid);
    if (own) {
        for (const bar of own.bars) {
            const x0 = x(bar.t0), x1 = x(bar.t1);
            put("tl-bar", x0, Math.max(2, x1 - x0 - (bar.end ? MARK : 0)));
            if (bar.end) put(`tl-cap s-${bar.end}`, x1 - MARK, null);
        }
        for (const mark of own.marks) put(`tl-mark s-${mark.status}`, x(mark.t) - MARK / 2, null);
    }
    if (item.folded) {
        for (const uid of item.inner) {
            for (const t of (per.get(uid) || { changes: [] }).changes) put("tl-sub kid", x(t) - 1, null);
        }
    }
    if (header) {
        for (const uid of item.inner) {
            for (const t of (per.get(uid) || { failures: [] }).failures) put("tl-sub s-3", x(t) - 1, null);
        }
    }
    return out.join("");
}

// What the bars show: the window, the rows, and the recorded part inside
// the window. Paused on a still window, new records past its right edge
// change nothing on screen.
function barsKeyOf(w, width, dropped) {
    const kept = rec.segments.map((s) => `${s.id}:${R.seqAtTime(s, w.t0)}:${R.seqAtTime(s, w.t1)}:${s.tEnd}`);
    return [w.t0, w.span, width, rowsKey, pos.seg, kept.join(","), rec.gaps.length, rec.tMin,
            dropped].join(" ");
}

// Following live, the window moves on every drain, and a window holding
// a busy tree's records (100k+ at a few thousand per second) costs more
// than a frame to rebuild and paint. So leave BUSY_FACTOR times the last
// rebuild's cost between two rebuilds: at the MAX_WINDOW_RECORDS limit
// (~40 ms of script and layout) the bars and the axis then step about
// every 0.3 s instead of taking the whole main thread. A quiet tree's
// rebuild takes well under a millisecond, so it still moves with every
// drain (10 a second). True when the bars may be rebuilt now; else the
// timer repaints once the wait is over, in case nothing else asks.
function rebuildNow(following) {
    const wait = nextBarsAt - performance.now();
    if (!following || wait <= 0) return true;
    if (!barsTimer) barsTimer = setTimeout(() => { barsTimer = null; paint(); }, wait);
    return false;
}

// Each row's track (trackHtml), or none and a note when the window holds
// too many records to draw.
function paintTracks(view, k, t0) {
    tooManyEl.hidden = !view.tooMany;
    if (view.tooMany) {
        tooManyEl.textContent = `Zoom in to see bars: ${view.count.toLocaleString("en-US")} `
            + `transitions in this window, bars are drawn for up to `
            + `${MAX_WINDOW_RECORDS.toLocaleString("en-US")}`;
    }
    for (const { track, item, el } of rowEls) {
        track.innerHTML = trackHtml(item, el.classList.contains("tl-header"), view.per, k, t0);
    }
}

// The hatched bands over every row, cut to the track.
function paintBands(bands, k, t0, width) {
    bandsEl.innerHTML = bands.map((b) => {
        const left = Math.max(0, (b.from - t0) * k);
        const right = Math.min(width, (b.to - t0) * k);
        return `<div class="tl-band ${b.kind}" style="left:${left.toFixed(2)}px;`
            + `width:${Math.max(1, right - left).toFixed(2)}px"><span></span></div>`;
    }).join("");
    bands.forEach((b, i) => {      // labels as text, never as HTML
        bandsEl.children[i].firstChild.textContent = b.label;
        bandsEl.children[i].title = b.title;
    });
}

// Where the recording starts, when that is inside the window (a window
// longer than the recording, or panned back to its oldest record): a
// dashed edge over the rows, its note in the name column beside the axis.
// Once eviction dropped history, the note says what was dropped. After
// paintBands, whose container it shares.
function paintEdge(edge, dropped, k, t0) {
    const note = dropped || "Recording starts";
    if (edge !== null) {
        const mark = bandsEl.appendChild(document.createElement("div"));
        mark.className = "tl-dropped";
        mark.style.left = `${((edge - t0) * k).toFixed(2)}px`;
        mark.title = note;
    }
    droppedNoteEl.hidden = edge === null;
    droppedNoteEl.textContent = edge !== null ? `⇤ ${note}` : "";
    droppedNoteEl.title = edge !== null ? note : "";        // cut to fit the name column
}

// The axis: a tick and its label every tickStep.
function paintAxis({ t0, t1, span }, k) {
    const step = tickStep(span);
    const ticks = [];
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) {
        ticks.push(`<span class="tl-tick" style="left:${((t - t0) * k).toFixed(2)}px"></span>`);
    }
    rulerTrack.innerHTML = ticks.join("");
    let t = Math.ceil(t0 / step) * step;
    for (const el of rulerTrack.children) {
        el.textContent = formatTick(t, step);
        t += step;
    }
}

// The bars, the bands, the start edge and the axis for the window shown
// (KleinView.timelineWindow), when any of them changed.
function paintBars() {
    const w = W.get();
    const width = trackWidth();
    const dropped = KleinRecorder.droppedNote(rec);
    const key = barsKeyOf(w, width, dropped);
    if (key === barsKey || !rebuildNow(pos.live && w.follow)) return;
    const started = performance.now();
    barsKey = key;
    barsT1 = w.t1;
    const k = width / w.span;
    const view = V.timelineWindow(rec, rec.segment(pos.seg), w.t0, w.t1, MAX_WINDOW_RECORDS);
    paintTracks(view, k, w.t0);
    paintBands(view.bands, k, w.t0, width);
    paintEdge(view.edge, dropped, k, w.t0);
    paintAxis(w, k);
    void lanes.offsetHeight;        // lay the new bars out now, so that counts too
    const now = performance.now();
    nextBarsAt = now + BUSY_FACTOR * (now - started);
}

// ------------------------------------------------------------------ //
// Painting
// ------------------------------------------------------------------ //
// The Timeline is shown in its view. Nothing is painted otherwise; showing
// it renders, which paints again.
function shown() {
    return KleinRail.view() === "timeline";
}

function paint() {
    if (!shown()) return;
    refreshRows();
    const ready = Boolean(pos && rowEls.length);
    lanes.hidden = !ready;
    empty.hidden = ready;
    if (!ready) {
        const filter = filterInput.value.trim();
        empty.textContent = filter && pos ? `No nodes match “${filter}”.`
                                          : rec ? "No transitions recorded yet." : "Nothing recorded.";
        return;
    }
    paintBars();

    const w = W.get();
    const x = (C.shownTime(pos, rec) - w.t0) * trackWidth() / w.span;     // live: at the head
    const visible = x >= -1 && x <= trackWidth() + 1;
    playhead.hidden = grip.hidden = !visible;
    playhead.style.left = grip.style.left = `${x.toFixed(2)}px`;
    playhead.classList.toggle("live", pos.live);
}

// What the dashboard shows, from app.js's render(), after KleinWindow.sync:
// the recording (null without one), the cursor's position and the canvas's
// hierarchy.
function update(recording, position, hierarchy) {
    rec = recording || null;
    pos = rec ? position : null;
    root = hierarchy || null;
    paintZoom();
    paint();
}

// The zoom (− window +) and fit, with something recorded: the window's
// length, whatever the bars show.
function paintZoom() {
    zoomGroup.hidden = fitButton.hidden = !pos;
    const label = pos ? formatWindow(W.get().span) : "";
    if (windowLabel.textContent !== label) windowLabel.textContent = label;
}

function seekTime(t) {
    hooks.seek(C.pauseAt(rec, t));
}

// A scrub, from a press on the ruler or on the playhead in the lanes: the
// cursor pauses at the time under the pointer and follows it while the
// window holds still. el keeps the pointer (the playhead moves, and hides
// once outside the window).
function scrub(el, event) {
    event.preventDefault();
    W.hold(true);
    seekTime(timeAt(event.clientX));
    drag(el, event, (e) => seekTime(timeAt(e.clientX)), () => W.hold(false));
}

// The ruler: press to put the playhead there, drag to scrub.
ruler.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !pos) return;
    scrub(ruler, event);
});

// The lanes: grab the playhead to scrub; elsewhere, drag to pan the time
// axis, and a click without a drag puts the playhead there. The name column
// only folds (its chevrons).
lanes.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !pos || event.target.closest(".tl-label")) return;
    if (event.target === playhead) {
        scrub(lanes, event);
        return;
    }
    const startX = event.clientX;
    const startT1 = W.get().t1;
    let panned = false;
    drag(lanes, event, (e) => {
        if (!panned && Math.abs(e.clientX - startX) < 3) return;
        panned = true;
        W.set(startT1 - (e.clientX - startX) * W.get().span / trackWidth());
    }, (e) => {
        if (!panned && e.type === "pointerup"
            && e.clientX >= rulerTrack.getBoundingClientRect().left) seekTime(timeAt(e.clientX));
    });
});

// Ctrl+wheel zooms around the pointer; a sideways wheel (or Shift+wheel)
// pans. A plain wheel scrolls the rows.
panel.addEventListener("wheel", (event) => {
    if (!pos) return;
    if (event.ctrlKey) {
        event.preventDefault();
        W.zoomBy(event.deltaY, timeAt(event.clientX));
    } else if (event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
        event.preventDefault();
        const w = W.get();
        W.set(w.t1 + (event.shiftKey ? event.deltaY : event.deltaX) * w.span / trackWidth());
    }
}, { passive: false });

// A mouse click on the header's buttons lets go of the focus, so the keys
// work at once.
blurOnClick(document.getElementById("tl-header"));
zoomIn.innerHTML = icon("minus");
zoomOut.innerHTML = icon("plus");
fitButton.innerHTML = icon("fit");
zoomIn.addEventListener("click", () => W.step(-1));
zoomOut.addEventListener("click", () => W.step(1));
fitButton.addEventListener("click", () => W.fit());
// The reader's own move: rebuild the bars at once.
W.onMove(() => {
    nextBarsAt = 0;
    paintZoom();
    paint();
});
filterInput.addEventListener("input", paint);
// The axis changed width (the window, the inspector opening beside the
// view): its bars and ticks again, after the render that caused it.
new ResizeObserver(() => {
    barsKey = null;
    paint();
}).observe(rulerTrack);

// F, and opening the view on a selection: scroll the first of these nodes'
// rows (the running frontier, tree.js; the selected node) into view, under
// the sticky axis and section header, only if it is out of view (rules
// §5.3).
function revealRows(ids) {
    if (!shown()) return;
    refreshRows();
    const wanted = new Set(ids);
    const row = rowEls.find((r) => wanted.has(r.item.id));
    if (!row) return;
    const box = panel.getBoundingClientRect();
    const r = row.el.getBoundingClientRect();
    // Under its section's sticky header, unless it is that header.
    const header = row.el.classList.contains("tl-header") ? 0
        : row.el.parentElement.firstElementChild.offsetHeight;
    const covered = panel.querySelector(".tl-head").offsetHeight + header;
    if (r.top >= box.top + covered && r.bottom <= box.top + panel.clientHeight) return;
    panel.scrollTop = Math.max(0, r.top - box.top + panel.scrollTop - covered);
}

// For the tests: the window (KleinWindow.get), the axis's place on screen,
// the cursor, and the right edge the bars were last drawn for.
function debug() {
    return { ...W.get(), left: rulerTrack.getBoundingClientRect().left, width: trackWidth(), pos, barsT1 };
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, revealRows, debug, connect };

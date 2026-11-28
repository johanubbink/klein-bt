// timeline.js — the Timeline, the top of the Timeline view: one row per node
// of the drawn tree, in tree order, with a section per subtree, and each
// node's RUNNING spans as soft bars capped in their outcome along a shared
// time axis, its ticks relative to now; the shared cursor is its playhead.
// Blackboard keys are rows too, under the node that opens their board: a
// step line with a dot per change. The root's runs are faint alternating
// bands, numbered on the axis.
//
// The rows have folds of their own (a chevron, a double-click, V in this
// view), first set from the canvas's first folds for each new tree; folded,
// a row shows the ringed +N after its name. Selecting a node or a key
// whose row a fold hides unfolds its row ancestors (reveal), once. A
// label's click selects; a bar's click selects and moves the cursor there;
// a click on an empty lane only moves the cursor. The search field's filter
// (app.js passes its query) keeps the rows whose node or subtree name
// matches. What the window shows (bars, bands, the start edge) is decided
// from the browser's recording mirror by KleinView.timelineWindow
// (view.js), so dragging the playhead, stepping and playing only move the
// cursor (app.js seek hook) and never ask the gateway. The window shown is
// KleinWindow's (window.js); this module paints it, and its − 30 s + zoom
// in the corner. app.js calls KleinTimeline.update on every render and
// connects its hooks.
// See docs/architecture.md, "The Timeline view".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import * as W from "./window.js";
import * as V from "./view.js";
import * as F from "./format.js";
import { catMark, icon } from "./icons.js";
import { renderValue } from "./renderers.js";
import { droppedNote } from "./words.js";
import * as KleinRail from "./rail.js";
import { drag, blurOnClick } from "./ui.js";

const TICK_GAP = 100;               // px between axis labels, at least
const MARK = 3;                     // px: an outcome cap or a single mark
const HIT = 3;                      // px either side of a bar its click still selects
const ROW = 22;                     // px, as .tl-row
const RUN_LABEL = 36;               // px from one run number to the next, at least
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
// The window's length and its zoom, in the corner left of the axis.
const windowLabel = document.getElementById("tl-window");
const zoomGroup = document.getElementById("tl-zoom");
const zoomIn = document.getElementById("tl-zoom-in");
const zoomOut = document.getElementById("tl-zoom-out");
const ruler = document.getElementById("tl-ruler");
const rulerTrack = document.getElementById("tl-ruler-track");
const runsEl = document.getElementById("tl-runs");
const grip = document.getElementById("tl-grip");
const lanes = document.getElementById("tl-lanes");
const bandsEl = document.getElementById("tl-bands");
const rowsEl = document.getElementById("tl-rows");
const playhead = document.getElementById("tl-playhead");
const empty = document.getElementById("tl-empty");
const droppedNoteEl = document.getElementById("tl-dropped-note");
const tooManyEl = document.getElementById("tl-too-many");

// app.js: move the shared cursor; select a node or a key (`click`: a
// label's click, which a double-click undoes); put back the selection a
// double-click's first click replaced; a row hovered (its uid, or null).
let hooks = { seek() {}, select() {}, restoreSelection() {}, hover() {} };
let rec = null;                     // what update() was last given
let pos = null;
let root = null;                    // the canvas's d3 hierarchy (its tree)
let ctx = { status: {}, statusKey: "", selection: null, links: null, query: "" };
let rowFolds = new Set();           // the rows' own folds: node ids
let foldsTree = null;               // the tree they belong to (its root's id)
let rowsKey = null;
let barsKey = null;
let stateKey = null;
let valuesKey = null;
let nextBarsAt = 0;                 // following live: no rebuild before this (performance.now)
let barsTimer = null;
let barsT1 = null;                  // the window's right edge the bars were last drawn for
let rowEls = [];                    // [{el, track, item, badge, value}] in tree order
let shownPer = new Map();           // the bars last drawn, per uid (a bar's click)

// The axis: px from the track's left edge to µs and back, for the window shown.
function trackWidth() {
    return Math.max(1, rulerTrack.clientWidth);
}

function timeAt(clientX) {
    const w = W.get();
    return w.t0 + (clientX - rulerTrack.getBoundingClientRect().left) * w.span / trackWidth();
}

// The 1-2-5 step giving labels at least TICK_GAP px apart, for a window
// span µs long.
function tickStep(span) {
    const raw = span * TICK_GAP / trackWidth();
    const power = 10 ** Math.floor(Math.log10(raw));
    for (const m of [1, 2, 5, 10]) if (m * power >= raw) return Math.max(1, m * power);
    return raw;
}

// Where the axis counts from: now (the head's time), or an opened file's start.
function axisBase() {
    return rec.source === "file" ? rec.tMin : C.headTime(rec);
}

// ------------------------------------------------------------------ //
// Rows: the tree in tree order, a section per subtree, its keys
// ------------------------------------------------------------------ //
// The first hierarchy node whose layout node passes `test`, or null.
function nodeWith(test) {
    let found = null;
    if (root) R.eachNode(root, (node) => { if (!found && test(node.data)) found = node; });
    return found;
}

// A new tree: the rows start from the canvas's folds (its first folds).
function seedFolds() {
    if (!root || root.data.id === foldsTree) return;
    foldsTree = root.data.id;
    rowFolds = new Set();
    R.eachNode(root, (node) => { if (node._children) rowFolds.add(node.data.id); });
}

// The keys the segment shown has recorded, by board: {board: [key, …]}.
function keysOf() {
    const seg = pos && rec.segment(pos.seg);
    const out = {};
    if (!seg) return out;
    for (const { board, key } of seg.bb.keys.values()) (out[board] ||= []).push(key);
    for (const keys of Object.values(out)) keys.sort();
    return out;
}

function rowLabel(item) {
    const label = document.createElement("span");
    label.className = "tl-label";
    label.style.paddingLeft = `${8 + item.depth * 14}px`;
    return label;
}

// A container's chevron (a fold of the rows' own), or its empty place.
function chevron(item, label) {
    if (!item.expandable) {
        label.appendChild(document.createElement("span")).className = "tl-chevron";
        return;
    }
    const button = label.appendChild(document.createElement("button"));
    button.type = "button";
    button.className = "tl-chevron";
    button.dataset.part = "chevron";
    button.innerHTML = icon(item.folded ? "chevronRight" : "chevronDown");
    button.setAttribute("aria-expanded", String(!item.folded));
    button.setAttribute("aria-label", `${item.folded ? "Unfold" : "Fold"} ${item.label}`);
    button.title = item.folded ? "Unfold" : "Fold";
}

// A node's row label: chevron, category glyph, name, and folded the ringed
// +N it hides.
function nodeLabel(item, row) {
    const label = rowLabel(item);
    label.title = `${item.type} "${item.name}"` + (item.uid !== null ? ` #${item.uid}` : "");
    chevron(item, label);
    label.appendChild(document.createElement("span")).className = "tl-glyph";
    label.lastChild.innerHTML = catMark(item.category, item.type);
    label.appendChild(document.createElement("span")).className = "tl-name";
    label.lastChild.textContent = item.label;
    if (item.folded) {
        row.badge = label.appendChild(document.createElement("span"));
        row.badge.className = "tl-fold";
        row.badge.dataset.part = "fold";
        row.badge.textContent = V.foldCount(item.hidden);
        row.badge.title = `${V.foldCount(item.hidden)} hidden`;
    }
    return label;
}

// A key's row label: its name, and its value at the cursor on the right.
function keyLabel(item, row) {
    const label = rowLabel(item);
    label.title = `${item.key} · ${item.board}`;
    label.appendChild(document.createElement("span")).className = "tl-chevron";
    label.appendChild(document.createElement("span")).className = "tl-key";
    label.lastChild.textContent = item.key;
    row.value = label.appendChild(document.createElement("span"));
    row.value.className = "tl-value";
    return label;
}

function makeRow(item, header) {
    const el = document.createElement("div");
    el.className = "tl-row" + (header ? " tl-header" : "") + (item.context ? " context" : "");
    el.dataset.id = item.id;
    el.dataset.tint = item.tint;
    const row = { el, item };
    if (item.key !== undefined) {
        el.dataset.board = item.board;
        el.dataset.key = item.key;
        el.appendChild(keyLabel(item, row));
    } else {
        if (item.uid !== null) el.dataset.uid = item.uid;
        if (item.folded) el.dataset.folded = "";
        if (item.context) el.dataset.context = "";
        el.appendChild(nodeLabel(item, row));
    }
    row.track = el.appendChild(document.createElement("div"));
    row.track.className = "tl-track";
    rowEls.push(row);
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

// A new tree, a fold, the filter or a newly recorded key: build the rows
// again. Cheap to call on every paint; it rebuilds only when one of those
// changed.
function refreshRows() {
    seedFolds();
    const seg = pos && rec.segment(pos.seg);
    const key = [root ? root.data.id : "", [...rowFolds].join(","), ctx.query,
                 seg ? `${seg.id}:${seg.bb.keys.size}` : ""].join("|");
    if (key === rowsKey) return;
    rowsKey = key;
    barsKey = stateKey = valuesKey = null;
    rowEls = [];
    rowsEl.textContent = "";
    const sections = root ? R.timelineSections(root.data, rowFolds, ctx.query, keysOf()) : null;
    if (sections) buildSection(sections, rowsEl);
}

// ------------------------------------------------------------------ //
// What the rows show at the cursor: selection, links, rings, values
// ------------------------------------------------------------------ //
function isSelected(item) {
    const sel = ctx.selection;
    if (!sel) return false;
    return item.key !== undefined ? sel.kind === "key" && sel.board === item.board && sel.key === item.key
        : sel.kind === "node" && sel.uid === item.uid;
}

// A selected key's writers (solid) and readers (dashed), outlined.
function linkOf(item) {
    const links = ctx.links;
    if (!links || item.uid === null || item.uid === undefined) return null;
    return links.writers.has(item.uid) ? "writer" : links.readers.has(item.uid) ? "reader" : null;
}

// The selected row, the outlined ones and each folded row's ring, when
// the selection, the links or the status changed.
function paintRowState() {
    const { selection, links } = ctx;
    const key = JSON.stringify([selection, links && [...links.writers], links && [...links.readers]])
        + rowsKey + ctx.statusKey;
    if (key === stateKey) return;
    stateKey = key;
    for (const { el, item, badge } of rowEls) {
        el.toggleAttribute("data-selected", isSelected(item));
        const link = linkOf(item);
        if (link) el.dataset.link = link;
        else delete el.dataset.link;
        if (badge) badge.dataset.worst = V.foldWorst(item.inner, ctx.status);
    }
}

// Each key row's value at the moment shown.
function paintValues() {
    const keyRows = rowEls.filter((r) => r.value);
    const t = keyRows.length ? C.shownTime(pos, rec) : null;
    const key = `${rowsKey}|${pos.seg}|${t}`;
    if (key === valuesKey) return;
    valuesKey = key;
    const boards = keyRows.length ? R.bbAt(rec.segment(pos.seg), t) : null;
    for (const { value, item } of keyRows) {
        const v = boards?.[item.board]?.[item.key];
        const text = v === undefined ? "–" : renderValue(v).summary;
        if (value.textContent !== text) value.textContent = text;
    }
}

// ------------------------------------------------------------------ //
// Bars
// ------------------------------------------------------------------ //
// Shapes for a row's track as HTML, each drawn once per pixel.
function shapes() {
    const drawn = new Set();
    const out = [];
    const put = (cls, left, width = null) => {
        const key = `${cls}|${Math.round(left)}|${Math.round(width ?? 0)}`;
        if (drawn.has(key)) return;
        drawn.add(key);
        out.push(`<i class="${cls}" style="left:${left.toFixed(2)}px`
                 + (width === null ? "" : `;width:${width.toFixed(2)}px`) + '"></i>');
    };
    return { put, html: () => out.join("") };
}

// A node's bars, soft in the colour of the outcome that ended them (an
// open one Running's) with that outcome's cap, and its single marks.
function barShapes(put, own, x) {
    for (const bar of own.bars) {
        const x0 = x(bar.t0), x1 = x(bar.t1);
        put(`tl-bar s-${bar.end ?? 1}`, x0, Math.max(2, x1 - x0));
        if (bar.end) put(`tl-cap s-${bar.end}`, Math.max(x0, x1 - MARK));
    }
    for (const mark of own.marks) put(`tl-mark s-${mark.status}`, x(mark.t) - MARK / 2);
}

// Marks under a row for the nodes it holds: each change below a folded
// row, each failure inside a section's header.
function subShapes(put, uids, per, field, cls, x) {
    for (const uid of uids) {
        for (const t of per.get(uid)?.[field] || []) put(cls, x(t) - 1);
    }
}

// One node row's track as HTML: its bars, caps and marks, a header's
// failure marks from inside its section, a folded row's activity below it.
function trackHtml(item, header, per, x) {
    const { put, html } = shapes();
    const own = item.uid !== null && per.get(item.uid);
    if (own) barShapes(put, own, x);
    if (item.folded) subShapes(put, item.inner, per, "changes", "tl-sub kid", x);
    if (header) subShapes(put, item.inner, per, "failures", "tl-sub s-3", x);
    return html();
}

function escapeHtml(text) {
    return text.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

// A change's dot on a key's lane (hollow where the key was unset), and on
// a flat line its value beside it where there is room before the next.
function keyDot(p, x0, y, x1, levels) {
    const unset = p.value === null ? " unset" : "";
    let out = `<circle class="tl-dot${unset}" cx="${x0.toFixed(1)}" cy="${y}" r="2.5"/>`;
    const text = p.value === null ? "" : renderValue(p.value).summary.slice(0, 16);
    if (!levels && text && x1 - x0 > 12 + 6.6 * text.length) {
        out += `<text class="tl-vtext" x="${(x0 + 5).toFixed(1)}" y="8">${escapeHtml(text)}</text>`;
    }
    return out;
}

// A key's lane as SVG: its value as a step line (numbers at their level,
// anything else flat), unset left blank, a dot at each change (unless
// there are more than one per 4 px).
function keyTrackSvg(item, w, x, width) {
    const seg = rec.segment(pos.seg);
    const lane = R.keyLane(seg.bb, item.board, item.key, w.t0, w.t1);
    const points = [{ t: w.t0, value: lane.start }, ...lane.changes];
    const levels = V.keyLevels(points.map((p) => p.value));
    const y = (i) => (levels ? 16 - levels[i] * 10 : 11);
    const end = Math.min(w.t1, C.headTime(rec));
    const dotted = lane.changes.length <= width / 4;
    const path = [], dots = [];
    points.forEach((p, i) => {
        const x0 = Math.max(0, x(p.t)), x1 = Math.max(x0, x(i + 1 < points.length ? points[i + 1].t : end));
        if (p.value !== null) path.push(`M${x0.toFixed(1)} ${y(i)}H${x1.toFixed(1)}`);
        if (p.value !== null && i > 0 && points[i - 1].value !== null) {
            path.push(`M${x0.toFixed(1)} ${y(i - 1)}V${y(i)}`);
        }
        if (i > 0 && dotted) dots.push(keyDot(p, x0, y(i), x1, levels));
    });
    return `<svg class="tl-steps" width="${width}" height="${ROW}"><path class="tl-step" `
        + `d="${path.join("")}"/>${dots.join("")}</svg>`;
}

// What the bars show: the window, the rows, and the recorded part inside
// the window (records, and blackboard samples). Paused on a still window,
// new records past its right edge change nothing on screen.
function barsKeyOf(w, width, dropped) {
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
// timer repaints once the wait is over, in case nothing else asks.
function rebuildNow(following) {
    const wait = nextBarsAt - performance.now();
    if (!following || wait <= 0) return true;
    if (!barsTimer) barsTimer = setTimeout(() => { barsTimer = null; paint(); }, wait);
    return false;
}

// Each row's track, or none and a note when the window holds too many
// records to draw (a key's lane is drawn either way).
function paintTracks(view, w, k, width) {
    tooManyEl.hidden = !view.tooMany;
    if (view.tooMany) {
        tooManyEl.textContent = `Zoom in to see bars: ${F.formatCount(view.count)} `
            + `transitions in this window, bars are drawn for up to ${F.formatCount(MAX_WINDOW_RECORDS)}`;
    }
    shownPer = view.per;
    const x = (t) => (t - w.t0) * k;
    for (const { track, item, el } of rowEls) {
        track.innerHTML = item.key !== undefined ? keyTrackSvg(item, w, x, width)
            : trackHtml(item, el.classList.contains("tl-header"), view.per, x);
    }
}

// The root's runs in the window, numbered (KleinRecording.runNumber):
// [{t0, t1, number}].
function runBands(view) {
    const rootUid = root?.data.uid;
    const own = rootUid == null ? null : view.per.get(rootUid);
    if (!own) return [];
    return own.bars.map((bar) => {
        const seg = rec.segments.findLast((s) => s.tBegin <= bar.t0) || rec.segments[0];
        return { t0: bar.t0, t1: bar.t1, number: R.runNumber(seg, bar.t0) };
    });
}

// The hatched bands over every row (gaps, other trees) and the root's runs,
// every other one faintly filled; cut to the track.
function paintBands(view, k, t0, width) {
    const place = (from, to) => {
        const left = Math.max(0, (from - t0) * k), right = Math.min(width, (to - t0) * k);
        return `left:${left.toFixed(2)}px;width:${Math.max(1, right - left).toFixed(2)}px`;
    };
    const runs = runBands(view);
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
// dashed edge over the rows, its note in the corner beside the axis.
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
    droppedNoteEl.title = edge !== null ? note : "";        // cut to fit the corner
}

// The axis: a tick and its label every tickStep, counted from now (a
// file: from its start), so now (the start) is a tick (rules §7.6).
function paintAxis({ t0, t1, span }, k) {
    const step = tickStep(span);
    const base = axisBase(), file = rec.source === "file";
    const first = base + Math.ceil(((file ? Math.max(t0, base) : t0) - base) / step) * step;
    const ticks = [];
    for (let t = first; t <= t1; t += step) {
        const x = (t - t0) * k;
        const edge = x < 24 ? " start" : x > trackWidth() - 24 ? " end" : "";
        const label = file ? F.fileTick(t - base, step) : F.tick(t - base, step);
        ticks.push(`<span class="tl-tick${edge}" data-part="tick" style="left:${x.toFixed(2)}px">`
                   + `${label}</span>`);
    }
    rulerTrack.innerHTML = ticks.join("");
}

// The bars, the bands, the start edge and the axis for the window shown
// (KleinView.timelineWindow), when any of them changed.
function paintBars() {
    const w = W.get();
    const width = trackWidth();
    const dropped = droppedNote(rec);
    const key = barsKeyOf(w, width, dropped);
    if (key === barsKey || !rebuildNow(pos.live && w.follow)) return;
    const started = performance.now();
    barsKey = key;
    barsT1 = w.t1;
    const k = width / w.span;
    const view = V.timelineWindow(rec, rec.segment(pos.seg), w.t0, w.t1, MAX_WINDOW_RECORDS);
    paintTracks(view, w, k, width);
    paintBands(view, k, w.t0, width);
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

function paintEmpty(ready) {
    lanes.hidden = !ready;
    empty.hidden = ready;
    if (!ready) empty.textContent = ctx.query && pos ? "No matches" : "Nothing recorded";
}

function paint() {
    if (!shown()) return;
    seedFolds();
    const revealed = applyPending();
    refreshRows();
    const ready = Boolean(pos && rowEls.length);
    paintEmpty(ready);
    if (!ready) return;
    paintBars();
    paintRowState();
    paintValues();
    if (revealed) scrollToRow(revealed);

    const w = W.get();
    const x = (C.shownTime(pos, rec) - w.t0) * trackWidth() / w.span;     // live: at the head
    const visible = x >= -1 && x <= trackWidth() + 1;
    playhead.hidden = grip.hidden = !visible;
    playhead.style.left = grip.style.left = `${x.toFixed(2)}px`;
    playhead.classList.toggle("live", pos.live);
}

// What the dashboard shows, from app.js's render(), after KleinWindow.sync:
// the recording (null without one), the cursor's position, the canvas's
// hierarchy, and {status (the state shown), statusKey (it in a word),
// selection, links (a selected key's {writers, readers} uid sets),
// query (the search field's filter)}.
function update(recording, position, hierarchy, context) {
    rec = recording || null;
    pos = rec ? position : null;
    root = hierarchy || null;
    ctx = { ...ctx, ...context };
    paintZoom();
    paint();
}

// The zoom (− window +), with something recorded: the window's length,
// whatever the bars show.
function paintZoom() {
    zoomGroup.hidden = !pos;
    const label = pos ? F.formatWindow(W.get().span) : "";
    if (windowLabel.textContent !== label) windowLabel.textContent = label;
}

// ------------------------------------------------------------------ //
// Folds and reveal
// ------------------------------------------------------------------ //
function toggleFold(id) {
    if (rowFolds.has(id)) rowFolds.delete(id);
    else rowFolds.add(id);
    paint();
}

// Unfold the rows above these hierarchy nodes.
function unfoldAbove(nodes) {
    for (const node of nodes) {
        for (const a of node.ancestors().slice(1)) rowFolds.delete(a.data.id);
    }
}

// Scroll the first row with one of these ids into view, under the sticky
// axis and section header, only if it is out of view (rules §5.3).
function scrollToRow(ids) {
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

// The rows to unfold to and scroll into view at the next paint: {ids} (F)
// or {sel} (a selection). Applied there, after a new tree's folds are set.
let pending = null;

// F (the running frontier, tree.js): these nodes' rows (layout ids)
// unfolded and scrolled into view, now.
function revealRows(ids) {
    pending = { ids };
    paint();
}

// The selection's row, once (rules §5.2), at the next paint: the render
// the selection asks for, which has drawn its tree.
function reveal(sel) {
    if (sel) pending = { sel };
}

// Unfold the rows above the pending target: a node's row ancestors, or for
// a key its board's node and that node's ancestors (a key's row lies under
// its board's node). Returns the ids of the rows to scroll to, or null.
function applyPending() {
    const target = pending;
    pending = null;
    if (!target || !root) return null;
    if (target.ids) {
        unfoldAbove(target.ids.map((id) => nodeWith((d) => d.id === id)).filter(Boolean));
        return target.ids;
    }
    const { sel } = target;
    if (sel.kind === "node") {
        const node = nodeWith((d) => d.uid === sel.uid);
        if (node) unfoldAbove([node]);
        return node ? [node.data.id] : null;
    }
    const opener = nodeWith((d) => d.board === sel.board);
    if (!opener) return null;
    rowFolds.delete(opener.data.id);
    unfoldAbove([opener]);
    return [`${opener.data.id}#${sel.key}`];
}

// V in the Timeline view: the rows folded down to the nodes in `ran` (uids)
// and their ancestors (KleinView.foldsToRan). True if it acted.
function whatRan(ran) {
    if (!root) return false;
    rowFolds = V.foldsToRan(root.data, ran);
    paint();
    return true;
}

// ------------------------------------------------------------------ //
// Gestures
// ------------------------------------------------------------------ //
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

function rowOf(el) {
    const rowEl = el.closest(".tl-row");
    return rowEl && rowEls.find((r) => r.el === rowEl);
}

// What a row selects: its node or its key.
function selectionOf(item) {
    return item.key !== undefined ? { kind: "key", board: item.board, key: item.key }
        : item.uid !== null ? { kind: "node", uid: item.uid } : null;
}

// Whether the time at clientX lies on one of a node row's bars or marks
// (HIT px either side).
function onBar(item, clientX) {
    const own = item.uid !== null && shownPer.get(item.uid);
    if (!own) return false;
    const t = timeAt(clientX), slack = HIT * W.get().span / trackWidth();
    return own.bars.some((b) => t >= b.t0 - slack && t <= b.t1 + slack)
        || own.marks.some((m) => Math.abs(m.t - t) <= slack);
}

// A click on a lane without a drag: on a bar (or a key's lane) select its
// row's node (key) and move the cursor there; elsewhere only the cursor.
function laneClick(event) {
    if (event.clientX < rulerTrack.getBoundingClientRect().left) return;
    const row = rowOf(event.target);
    if (row && (row.item.key !== undefined || onBar(row.item, event.clientX))) {
        const sel = selectionOf(row.item);
        if (sel) hooks.select(sel);
    }
    seekTime(timeAt(event.clientX));
}

// The lanes: grab the playhead to scrub; elsewhere, drag to pan the time
// axis, and a click without a drag selects or seeks (laneClick). The label
// column selects and folds (below).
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
        if (!panned && e.type === "pointerup") laneClick(e);
    });
});

// A label's click selects its node or key; its chevron (or +N) folds the
// rows and never selects.
rowsEl.addEventListener("click", (event) => {
    const row = rowOf(event.target);
    if (!row || !event.target.closest(".tl-label")) return;
    if (event.target.closest(".tl-chevron, .tl-fold")) {
        if (row.item.expandable) toggleFold(row.item.id);
        return;
    }
    const sel = selectionOf(row.item);
    if (sel && event.detail < 2) hooks.select(sel, { click: true });
});

// A double-click on a container's row folds it, keeping the selection the
// first click changed (rules §4, "Double-click").
rowsEl.addEventListener("dblclick", (event) => {
    const row = rowOf(event.target);
    if (!row || !row.item.expandable || event.target.closest(".tl-chevron, .tl-fold")) return;
    if (event.target.closest(".tl-label")) hooks.restoreSelection();
    toggleFold(row.item.id);
});

// A node hovered elsewhere (a Log row, a row here; its uid, or null): its
// row outlined (data-hover), as a selected key's writers are.
function hover(uid) {
    for (const { el, item } of rowEls) el.toggleAttribute("data-hover", uid !== null && item.uid === uid);
}

// A row hovered outlines its node on the tree map.
rowsEl.addEventListener("mouseover", (event) => {
    const row = rowOf(event.target);
    hooks.hover(row?.item.uid ?? null);
});
rowsEl.addEventListener("mouseleave", () => hooks.hover(null));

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

// A mouse click on the zoom's buttons lets go of the focus, so the keys
// work at once.
blurOnClick(zoomGroup);
zoomIn.innerHTML = icon("minus");
zoomOut.innerHTML = icon("plus");
zoomIn.addEventListener("click", () => W.step(-1));
zoomOut.addEventListener("click", () => W.step(1));
// The reader's own move: rebuild the bars at once.
W.onMove(() => {
    nextBarsAt = 0;
    paintZoom();
    paint();
});
// The axis changed width (the window resized): its bars and ticks again,
// after the render that caused it.
new ResizeObserver(() => {
    barsKey = null;
    paint();
}).observe(rulerTrack);

// For the tests: the window (KleinWindow.get), the axis's place on screen,
// the cursor, the right edge the bars were last drawn for, and the rows'
// own folds (layout ids).
function debug() {
    return { ...W.get(), left: rulerTrack.getBoundingClientRect().left, width: trackWidth(), pos, barsT1,
             folds: [...rowFolds] };
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, revealRows, reveal, whatRan, hover, debug, connect };

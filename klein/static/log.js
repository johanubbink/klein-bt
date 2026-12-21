// log.js — the Log, the Timeline view's top left pane (its size is
// splits.js's): a virtual list of the recording's transitions in the
// Timeline's window, under the search field's filter, leaving out the rows
// of nodes hidden in the drawn tree. It follows the newest row while live,
// keeps the cursor's row in view, and paints only while on screen.

import * as R from "./recording.js";
import * as V from "./view.js";
import * as W from "./window.js";
import { droppedNote, changeWords } from "./words.js";
import * as KleinViews from "./views.js";
import * as KleinIcons from "./icons.js";
import { setText } from "./ui.js";
import { abs, logElapsed, formatCount } from "./format.js";

// Only the rows in view (plus OVERSCAN) exist: a pool placed by index over a
// spacer as tall as all of them. Past MAX_SPACER the spacer stops growing
// and the scroll range maps linearly onto the rows instead (scale > 1).
const ROW_HEIGHT = 22;              // px, as .log-row (rules §2: --row)
const OVERSCAN = 4;
// Browsers cap an element's height (Chrome near 3.3e7 px, Firefox near 1.8e7 px).
const MAX_SPACER = 1e7;

const logBody = document.getElementById("log-body");
const logCount = document.getElementById("log-count");
const logRowsEl = document.getElementById("log-rows");
const logEmpty = document.getElementById("log-empty");
const logDropped = document.getElementById("log-dropped");
const logHidden = document.getElementById("log-hidden");

let rec = null;
let pos = null;
// app.js: select, hover (uid, seg; null, null: none), pick(segId, seq):
// pause just after that record, and menu ({uid, seg}).
let hooks = { select() {}, hover() {}, pick() {}, menu() {} };
let query = "";
let filtering = false;              // whether it keeps any row out
let selectedUid = null;
// {layout, uids}: the uids the drawn tree's pills hide, left out of that
// layout's segments only; null for none.
let hidden = null;
let all = R.logRows(null);          // the whole filtered list
let unhidden = null;                // the same with nothing hidden, while some is
let allRec = null;
let allKey = null;
let rows = V.windowRows(all, 0, 0); // all's, in the window
let rowsKey = null;
let follow = true;                  // scrolled to the newest row: stay there while live
let wasLive = true;
let revealed = null;                // the cursor's record last scrolled into view, "seg:seq"
let paintKey = null;
let lead = 0;                       // 1 while #log-dropped takes the first line
let topRow = null;                  // {seg, seq, index} of the row last painted at the top
const pool = [];

// The list in "virtual" px: every line ROW_HEIGHT tall, as if no browser
// limit applied. The scroll range maps linearly onto it.
function virtualHeight() {
    return (rows.count + lead) * ROW_HEIGHT;
}

// Virtual px per scrolled px: 1 unless the list outgrew MAX_SPACER.
function scale() {
    const range = logBody.scrollHeight - logBody.clientHeight;
    const spacer = Math.min(virtualHeight(), MAX_SPACER);
    return range > 0 ? (range + virtualHeight() - spacer) / range : 1;
}

// (A scrollTop can read a fraction past its range, which scaled would
// leave the newest row a few px short of the bottom.)
function virtualTop() {
    const range = Math.max(0, logBody.scrollHeight - logBody.clientHeight);
    return Math.min(logBody.scrollTop, range) * scale();
}

function setVirtualTop(v) {
    logBody.scrollTop = v / scale();
}

// The record a cursor at `position` is on: the one it was paused just after.
function recordOf(position) {
    return position && !position.live ? { seg: position.seg, seq: position.seq - 1 } : null;
}

function cursorRecord() {
    return recordOf(pos);
}

// The cursor's row: its record's, or live the newest row (rules §5, "Live").
function markedRecord() {
    if (!pos?.live) return cursorRecord();
    const row = all.at(all.count - 1);
    return row && { seg: row.seg, seq: row.seq };
}

function isRow(index, record) {
    const row = all.at(index);
    return Boolean(row && record && row.seg === record.seg && row.seq === record.seq);
}

function makeRow() {
    const el = document.createElement("div");
    el.className = "log-row";
    el.innerHTML = '<span class="log-time"></span><span class="log-mark"></span>'
        + '<span class="log-node"></span><span class="log-change"></span>';
    const q = (sel) => el.querySelector(sel);
    el.cells = { time: q(".log-time"), mark: q(".log-mark"), node: q(".log-node"),
                 change: q(".log-change") };
    logRowsEl.appendChild(el);
    return el;
}

// Why the recording starts again at a segment's first row after another:
// a new tree, or the same one picked up again; null on any other row.
function boundary(row, prev) {
    if (prev === null || prev.seg === row.seg) return null;
    return R.sameTree(rec.segment(row.seg), rec.segment(prev.seg)) ? "resumed" : "new tree";
}

function fillChange(cell, row, note) {
    const words = changeWords(row.from, row.to);
    const key = `${words}|${note}`;
    if (cell.dataset.key === key) return;
    cell.dataset.key = key;
    cell.textContent = words;
    if (!note) return;
    const span = cell.appendChild(document.createElement("span"));
    span.className = "log-note";
    span.textContent = note;
    span.title = note === "new tree" ? "The robot loaded a different tree"
        : "Recording picked up again after an outage or an overflow";
}

// `tree`: the drawn tree's layout id, as another tree's uid is another node.
function fillRow(el, index, row, prev, { cursor, base, shift, tree }) {
    const c = el.cells;
    el.hidden = false;
    el.style.transform = `translateY(${(index + lead) * ROW_HEIGHT - shift}px)`;
    el.dataset.seg = row.seg;
    el.dataset.seq = row.seq;
    el.dataset.uid = row.uid;
    setText(c.time, logElapsed(row.t - base));
    c.time.title = abs(row.t);
    if (c.mark.dataset.status !== row.to) {
        c.mark.dataset.status = row.to;
        c.mark.innerHTML = KleinIcons.statusMark(row.to);
    }
    setText(c.node, row.name);
    c.node.title = `${row.name} · ${row.subtree} · #${row.uid}`;
    const note = boundary(row, prev);
    fillChange(c.change, row, note);
    el.classList.toggle("seg-start", note !== null);
    el.toggleAttribute("data-cursor", cursor !== null && row.seg === cursor.seg && row.seq === cursor.seq);
    el.toggleAttribute("data-selected", row.uid === selectedUid && rec.segment(row.seg).layoutId === tree);
}

function logShown() {
    return KleinViews.view() === "timeline" && logBody.clientHeight > 0;
}

// Bring the cursor's row into view (the next row, when the filter hides its own).
function revealCursor() {
    const record = cursorRecord();
    const recordKey = record && `${record.seg}:${record.seq}`;
    if (recordKey === revealed) return;
    revealed = recordKey;
    if (record && rows.count) {
        follow = false;
        reveal(Math.min(rows.indexOf(record.seg, record.seq), rows.count - 1));
    }
}

// Noted while painting, while rows matches the store: by the next refresh,
// eviction may have changed the segments it indexes.
function noteTopRow(index) {
    if (topRow && topRow.index === index) return;
    const row = rows.at(index);
    topRow = row && { seg: row.seg, seq: row.seq, index };
}

function placeRows(first, last, at) {
    logDropped.style.transform = `translateY(${-at.shift}px)`;
    while (pool.length < last - first) pool.push(makeRow());
    let prev = first > 0 ? rows.at(first - 1) : null;
    for (let i = 0; i < pool.length; i++) {
        if (first + i >= last) {
            pool[i].hidden = true;
            continue;
        }
        const row = rows.at(first + i);
        fillRow(pool[i], first + i, row, prev, at);
        prev = row;
    }
}

// Cheap when nothing moved: it runs on every render.
function paint() {
    if (!logShown()) return;
    refreshRows();
    revealCursor();
    // Rows are placed in virtual px less `shift`, which is 0 at scale 1; when
    // scaled, the rows follow every scrolled px.
    const top = virtualTop();
    const shift = Math.round(top - logBody.scrollTop);
    const topIndex = Math.floor(top / ROW_HEIGHT) - lead;
    noteTopRow(topIndex);
    const first = Math.max(0, topIndex - OVERSCAN);
    const last = Math.min(rows.count,
                          Math.ceil((top + logBody.clientHeight) / ROW_HEIGHT) - lead + OVERSCAN);
    const cursor = markedRecord();
    const base = rec && rows.count ? rec.tOrigin : 0;
    const tree = pos ? rec.segment(pos.seg)?.layoutId : null;
    const key = [first, last, shift, rowsKey, cursor && `${cursor.seg}:${cursor.seq}`, base,
                 selectedUid, tree].join(" ");
    if (key === paintKey) return;
    paintKey = key;
    placeRows(first, last, { cursor, base, shift, tree });
}

function reveal(index) {
    const y = (index + lead) * ROW_HEIGHT;
    const top = virtualTop();
    const view = logBody.clientHeight - logRowsEl.offsetTop;
    if (y < top) setVirtualTop(index === 0 ? 0 : y);
    else if (y + ROW_HEIGHT > top + view) setVirtualTop(y + ROW_HEIGHT - view);
}

function scrollToNewest() {
    logBody.scrollTop = logBody.scrollHeight;
}

// Scrolled away from the newest row: the row at the top, to keep there when
// the rows are listed again, and the px scrolled into it; else null.
function topAnchor() {
    if (follow || !logShown() || !topRow) return null;
    return { ...topRow, within: virtualTop() - (topRow.index + lead) * ROW_HEIGHT };
}

function paintEmpty() {
    setText(logEmpty, filtering ? "No matches" : "Nothing recorded");
    logEmpty.hidden = rows.count > 0;
}

// While nodes are hidden, the list without them too, for their count. Each
// carries the last one on, so new records cost only themselves.
function listAll() {
    const key = query + "|" + hiddenKey(hidden) + "|"
        + (rec ? rec.segments.map((s) => `${s.id}:${s.startSeq}:${s.headSeq}`).join(",") : "");
    if (rec === allRec && key === allKey) return;
    allRec = rec;
    allKey = key;
    all = R.logRows(rec, query, hidden, all);
    unhidden = hidden ? R.logRows(rec, query, null, unhidden) : null;
}

function hiddenKey(h) {
    return h ? `${h.layout}:${[...h.uids].join(",")}` : "";
}

function paintHidden(w, t1, shown) {
    const left = unhidden && w ? V.windowRows(unhidden, w.t0, t1).count - shown.count : 0;
    setText(logHidden, left > 0 ? `${formatCount(left)} hidden` : "");
}

// The store and the window change between frames, so painting checks this
// too. Scrolled away from the newest row, the row at the top stays there.
function refreshRows() {
    listAll();
    const w = pos ? W.get() : null;
    // Live and following, the window ends at the head: the newest row, even
    // one that came in after the window last synced (a paint between renders).
    const t1 = w && pos.live && w.follow ? Infinity : w?.t1;
    const shown = w ? V.windowRows(all, w.t0, t1) : V.windowRows(R.logRows(null), 0, 0);
    const dropped = droppedNote(rec);
    paintHidden(w, t1, shown);
    const key = `${allKey}|${dropped}|${shown.first}:${shown.count}`;
    if (key === rowsKey) return;
    const anchor = topAnchor();
    topRow = null;
    rowsKey = key;
    rows = shown;
    lead = dropped && rows.count && rows.first === 0 ? 1 : 0;
    logDropped.hidden = !lead;
    if (lead) setText(logDropped, dropped);
    logRowsEl.style.height = `${Math.min(virtualHeight(), MAX_SPACER)}px`;
    if (anchor) {
        const index = V.anchorAfter(rows, anchor);
        setVirtualTop(index === null ? 0 : (index + lead) * ROW_HEIGHT + anchor.within);
    }
    paintKey = null;
    setText(logCount, rows.count ? formatCount(rows.count) : "");
    paintEmpty();
}

function hiddenIn(uids) {
    const layout = pos && uids.size ? rec.segment(pos.seg)?.layoutId : null;
    return layout == null ? null : { layout, uids };
}

// From app.js's render(); `hide`: the uids the drawn tree's pills hide.
let hiddenUids = new Set();

function update(recording, position, selected = selectedUid, hide = hiddenUids) {
    rec = recording || null;
    pos = rec ? position : null;
    selectedUid = selected;
    hiddenUids = hide;
    hidden = hiddenIn(hide);
    if (pos && pos.live && !wasLive) follow = true;    // back to live, however
    wasLive = !pos || pos.live;
    if (!logShown()) return;
    refreshRows();
    if (pos && pos.live && follow) scrollToNewest();
    paint();
}

// The row one up (-1) or down (+1) the whole filtered Log (not only the
// window's), whichever view is shown. Returns it; null at either end, where
// the cursor stays put; false when the step does nothing here.
function step(position, dir) {
    listAll();
    if (!all.count) return false;
    let index;
    if (position.live) {
        if (dir > 0) return false;
        index = all.count - 1;
    } else {
        const record = recordOf(position);
        const at = all.indexOf(record.seg, record.seq);
        index = dir < 0 ? at - 1 : isRow(at, record) ? at + 1 : at;
        if (index < 0 || index >= all.count) return null;
    }
    return all.at(index);
}

function setFollow(on) {
    follow = on;
}

// `filters`: whether the query keeps any row out (a status prefix alone keeps all).
function setFilter(text, filters) {
    query = text;
    filtering = filters;
    update(rec, pos);
    if (!logShown()) return;            // listed again once shown
    refreshRows();
    if (!pos) return;
    if (pos.live) {
        follow = true;
        scrollToNewest();
    } else {
        const record = cursorRecord();
        const at = rows.indexOf(record.seg, record.seq);
        const row = rows.at(at);
        if (row && row.seg === record.seg && row.seq === record.seq) reveal(at);
    }
    paint();
}

logRowsEl.addEventListener("click", (event) => {
    const el = event.target.closest(".log-row");
    if (!el) return;
    hooks.select({ kind: "node", uid: Number(el.dataset.uid), seg: Number(el.dataset.seg) });
    hooks.pick(Number(el.dataset.seg), Number(el.dataset.seq));
});
logRowsEl.addEventListener("mouseover", (event) => {
    const el = event.target.closest(".log-row");
    if (el) hooks.hover(Number(el.dataset.uid), Number(el.dataset.seg));
});
logRowsEl.addEventListener("mouseleave", () => hooks.hover(null));
logRowsEl.addEventListener("contextmenu", (event) => {
    const el = event.target.closest(".log-row");
    if (el) hooks.menu(event, { uid: Number(el.dataset.uid), seg: Number(el.dataset.seg) });
});
logBody.addEventListener("scroll", () => {
    if (!logShown()) return;
    follow = logBody.scrollTop + logBody.clientHeight >= logBody.scrollHeight - ROW_HEIGHT / 2;
    paint();
});

// The rows were not kept current while hidden, and the cursor may have moved.
function shownAgain() {
    paintKey = null;
    revealed = null;
}
KleinViews.onView(shownAgain);
// The window moved (a pan, a zoom, R): its rows at once, with no frame to
// wait for (an opened file, a paused robot gone quiet).
W.onMove(() => update(rec, pos));
let wasShown = false;
new ResizeObserver(() => {
    const now = logShown();
    if (now && !wasShown) shownAgain();
    wasShown = now;
    update(rec, pos);
}).observe(logBody);

function debugRows() {
    refreshRows();
    const keys = [], uids = [];
    for (let i = 0; i < all.count; i++) {
        const row = all.at(i);
        keys.push([row.seg, row.seq]);
        uids.push(row.uid);
    }
    return { count: all.count, keys, uids, filter: query, window: { first: rows.first, count: rows.count },
             hidden: logHidden.textContent };
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, step, setFollow, setFilter, connect, debugRows };

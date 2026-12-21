// timeline.js — the Timeline, the top of the Timeline view: one row per node
// of the drawn tree, in tree order, with its RUNNING spans as bars along a
// shared time axis, and a row per blackboard key. The rows are rows.js's, the
// axis's bars, bands and ticks tracks.js's; this module paints both and the
// playhead, and holds the gestures. It reads only the browser's recording
// mirror, so scrubbing and stepping never ask the gateway.

import * as C from "./cursor.js";
import * as W from "./window.js";
import * as Rows from "./rows.js";
import * as Tracks from "./tracks.js";
import * as F from "./format.js";
import * as V from "./view.js";
import * as KleinViews from "./views.js";
import { drag } from "./ui.js";
import { paintFlag } from "./flag.js";

const panel = document.getElementById("tl-panel");
const ruler = document.getElementById("tl-ruler");
const grip = document.getElementById("tl-grip");
const flag = document.getElementById("tl-flag");
const rulerTrack = document.getElementById("tl-ruler-track");
const lanes = document.getElementById("tl-lanes");
const rowsEl = document.getElementById("tl-rows");
const playhead = document.getElementById("tl-playhead");
const empty = document.getElementById("tl-empty");

// app.js: select(sel, {click: true}) is a click its double-click undoes
// (restoreSelection); menu gets a node's {uid} or a pill's {pill}.
let hooks = { seek() {}, select() {}, restoreSelection() {}, hover() {}, fold() {}, showHidden() {},
              menu() {} };
let rec = null;
let pos = null;
let root = null;                    // the shown tree (focus.js's)
let ctx = { mode: "live", status: {}, statusKey: "", selection: null, links: null, query: "" };

// Nothing is painted while hidden; showing the view renders, which paints again.
function shown() {
    return KleinViews.view() === "timeline";
}

function paintEmpty(ready) {
    lanes.hidden = !ready;
    empty.hidden = ready;
    if (!ready) empty.textContent = ctx.query && pos ? "No matches" : "Nothing recorded";
    if (!ready) paintFlag(flag, rulerTrack, null, "", null);
}

function paint() {
    if (!shown()) return;
    const scroll = Rows.takePending(root);
    const seg = pos && rec.segment(pos.seg);
    const rowsKey = Rows.refresh(root, seg, ctx.query);
    const rows = Rows.list();
    const ready = Boolean(pos && rows.length);
    paintEmpty(ready);
    if (!ready) return;
    Tracks.paint(rec, pos, rows, rowsKey, paint);
    Rows.paintState(ctx);
    Rows.paintValues(rec, pos);
    if (scroll) Rows.scrollTo(scroll);
    paintPlayhead();
}

function paintPlayhead() {
    const w = W.get(), t = C.shownTime(pos, rec), width = Tracks.trackWidth();
    const x = (t - w.t0) * width / w.span;
    const visible = x >= -1 && x <= width + 1;
    playhead.hidden = grip.hidden = !visible;
    playhead.style.left = grip.style.left = `${x.toFixed(2)}px`;
    playhead.classList.toggle("live", pos.live);
    const on = (ctx.mode === "past" || ctx.mode === "file") && x >= 0 && x <= width;
    paintFlag(flag, rulerTrack, on ? F.elapsed(t - rec.tOrigin) : null, on ? F.abs(t) : "",
              (fw) => V.flagPlace(x, fw, width));
}

// From app.js's render(), after KleinWindow.sync.
function update(recording, position, tree, context) {
    rec = recording || null;
    pos = rec ? position : null;
    root = tree || null;
    ctx = { ...ctx, ...context };
    paint();
}

function toggleFold(id) {
    hooks.fold(id);
}

// F (tree.js): these nodes' rows (layout ids) scrolled into view, now.
function revealRows(ids) {
    Rows.revealIds(ids);
    paint();
}

// Once (rules §5.2), at the next paint: the render the selection asks for,
// which has drawn its tree.
function reveal(sel) {
    Rows.reveal(sel);
}

function hover(uid) {
    Rows.hover(uid);
}

function seekTime(t) {
    hooks.seek(C.pauseAt(rec, t));
}

// The window holds still. el keeps the pointer, as the playhead moves (and
// hides once outside the window).
function scrub(el, event) {
    event.preventDefault();
    W.hold(true);
    seekTime(Tracks.timeAt(event.clientX));
    drag(el, event, (e) => seekTime(Tracks.timeAt(e.clientX)), () => W.hold(false));
}

ruler.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !pos) return;
    scrub(ruler, event);
});

// The release's target is the lanes, which hold the pointer, so the press
// notes its row; pressSelected: the last click selected, for its double-click.
let press = null;
let pressSelected = false;

lanes.addEventListener("pointerdown", (event) => {
    press = null;
    if (event.button !== 0 || !pos || event.target.closest(".tl-label")) return;
    if (event.target === playhead) {
        scrub(lanes, event);
        return;
    }
    const startX = event.clientX;
    const startT1 = W.get().t1;
    const pressed = press = { row: Rows.rowOf(event.target), panned: false };
    drag(lanes, event, (e) => {
        if (!pressed.panned && Math.abs(e.clientX - startX) < 3) return;
        pressed.panned = true;
        W.set(startT1 - (e.clientX - startX) * W.get().span / Tracks.trackWidth());
    }, (e) => {
        if (!pressed.panned && e.type === "pointerup" && e.clientX >= Tracks.trackLeft()) {
            seekTime(Tracks.timeAt(e.clientX));
        }
    });
});

// A double-click's second click puts back the selection its first one
// replaced (rules §4). The press's capture keeps the clicks on the lanes, so
// the rows' dblclick below never folds a bar's row a second time.
lanes.addEventListener("click", (event) => {
    const pressed = press;
    press = null;
    if (!pressed || pressed.panned || event.clientX < Tracks.trackLeft()) return;
    const { row } = pressed;
    const on = row && (row.item.key !== undefined || Tracks.onBar(row.item, event.clientX));
    const sel = on ? Rows.selectionOf(row.item) : null;
    if (event.detail < 2) {
        pressSelected = Boolean(sel);
        if (sel) hooks.select(sel, { click: true });
        return;
    }
    if (event.detail > 2) return;
    if (pressSelected) hooks.restoreSelection();
    pressSelected = false;
    if (on && row.item.expandable) toggleFold(row.item.id);
});

// A pill's row is a container (rules §4.8): its click shows the nodes it hides.
rowsEl.addEventListener("click", (event) => {
    const row = Rows.rowOf(event.target);
    if (!row || !event.target.closest(".tl-label")) return;
    if (row.item.pill) {
        if (event.detail < 2) hooks.showHidden(Rows.membersOf(row.item));
        return;
    }
    if (event.target.closest(".tl-chevron, .tl-fold")) {
        if (row.item.expandable) toggleFold(row.item.id);
        return;
    }
    const sel = Rows.selectionOf(row.item);
    if (sel && event.detail < 2) hooks.select(sel, { click: true });
});

rowsEl.addEventListener("dblclick", (event) => {
    const row = Rows.rowOf(event.target);
    if (!row || !row.item.expandable || event.target.closest(".tl-chevron, .tl-fold")) return;
    if (event.target.closest(".tl-label")) hooks.restoreSelection();
    toggleFold(row.item.id);
});

// A pill's row hovers a node it hides, which outlines the map's pill.
rowsEl.addEventListener("mouseover", (event) => {
    const item = Rows.rowOf(event.target)?.item;
    hooks.hover((item?.pill ? item.inner[0] : item?.uid) ?? null);
});
rowsEl.addEventListener("mouseleave", () => hooks.hover(null));

rowsEl.addEventListener("contextmenu", (event) => {
    const item = event.target.closest(".tl-label") && Rows.rowOf(event.target)?.item;
    if (item?.pill) hooks.menu(event, { pill: item.id });
    else if (item && item.key === undefined && item.uid !== null) hooks.menu(event, { uid: item.uid });
});

panel.addEventListener("wheel", (event) => {
    if (!pos) return;
    if (event.ctrlKey) {
        event.preventDefault();
        W.zoomBy(event.deltaY, Tracks.timeAt(event.clientX));
    } else if (event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
        event.preventDefault();
        const w = W.get();
        W.set(w.t1 + (event.shiftKey ? event.deltaY : event.deltaX) * w.span / Tracks.trackWidth());
    }
}, { passive: false });

// The reader's own move: rebuild the bars at once.
W.onMove(() => {
    Tracks.noWait();
    paint();
});
// The axis changed width: its bars and ticks again, after the render that caused it.
new ResizeObserver(() => {
    Tracks.redraw();
    paint();
}).observe(document.getElementById("tl-ruler-track"));

function debug() {
    return { ...W.get(), ...Tracks.debug(), pos, folds: Rows.folds() };
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, revealRows, reveal, hover, debug, connect };

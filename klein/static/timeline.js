// timeline.js — the Timeline, the top of the Timeline view: one row per node
// of the drawn tree, in tree order, with a section per subtree, and each
// node's RUNNING spans as soft bars capped in their outcome along a shared
// time axis, its ticks elapsed from the session's start; the shared cursor
// is its playhead.
// Blackboard keys are rows too, under the node that opens their board: a
// step line with a dot per change. The root's runs are faint alternating
// bands, numbered on the axis.
//
// Three parts: the rows, with their own folds and the selection's reveal
// (rows.js); what is drawn along the axis for the window, tracks, bands
// and ticks (tracks.js, with lanes.js's markup); and this module, which
// paints both on every update, the playhead and the − 30 s + zoom in the
// corner, and holds the gestures. A label's click selects; a bar's click
// selects and moves the cursor there; a click on an empty lane only moves
// the cursor; a drag pans, Ctrl+wheel zooms. The search field's filter
// (app.js passes its query) keeps the rows whose node or subtree name
// matches. What the window shows is decided from the browser's recording
// mirror by KleinView.timelineWindow (view.js), so dragging the playhead,
// stepping and playing only move the cursor (app.js seek hook) and never
// ask the gateway. The window shown is KleinWindow's (window.js). app.js
// calls KleinTimeline.update on every render and connects its hooks.
// See docs/architecture.md, "The Timeline view".

import * as C from "./cursor.js";
import * as W from "./window.js";
import * as F from "./format.js";
import * as Rows from "./rows.js";
import * as Tracks from "./tracks.js";
import { icon } from "./icons.js";
import * as KleinViews from "./views.js";
import { drag, blurOnClick } from "./ui.js";

// The panel scrolls its rows under the axis.
const panel = document.getElementById("tl-panel");
// The window's length and its zoom, in the corner left of the axis.
const windowLabel = document.getElementById("tl-window");
const zoomGroup = document.getElementById("tl-zoom");
const zoomIn = document.getElementById("tl-zoom-in");
const zoomOut = document.getElementById("tl-zoom-out");
const ruler = document.getElementById("tl-ruler");
const grip = document.getElementById("tl-grip");
const lanes = document.getElementById("tl-lanes");
const rowsEl = document.getElementById("tl-rows");
const playhead = document.getElementById("tl-playhead");
const empty = document.getElementById("tl-empty");

// app.js: move the shared cursor; select a node or a key (`click`: a
// label's click, which a double-click undoes); put back the selection a
// double-click's first click replaced; a row hovered (its uid, or null).
let hooks = { seek() {}, select() {}, restoreSelection() {}, hover() {} };
let rec = null;                     // what update() was last given
let pos = null;
let root = null;                    // the canvas's d3 hierarchy (its tree)
let ctx = { status: {}, statusKey: "", selection: null, links: null, query: "" };

// ------------------------------------------------------------------ //
// Painting
// ------------------------------------------------------------------ //
// The Timeline is shown in its view. Nothing is painted otherwise; showing
// it renders, which paints again.
function shown() {
    return KleinViews.view() === "timeline";
}

function paintEmpty(ready) {
    lanes.hidden = !ready;
    empty.hidden = ready;
    if (!ready) empty.textContent = ctx.query && pos ? "No matches" : "Nothing recorded";
}

function paint() {
    if (!shown()) return;
    const revealed = Rows.applyPending(root);
    const seg = pos && rec.segment(pos.seg);
    const rowsKey = Rows.refresh(root, seg, ctx.query);
    const rows = Rows.list();
    const ready = Boolean(pos && rows.length);
    paintEmpty(ready);
    if (!ready) return;
    Tracks.paint(rec, pos, rows, rowsKey, paint);
    Rows.paintState(ctx);
    Rows.paintValues(rec, pos);
    if (revealed) Rows.scrollTo(revealed);
    paintPlayhead();
}

// The playhead and its grip on the axis at the moment shown (live: at the
// head), hidden outside the window.
function paintPlayhead() {
    const w = W.get();
    const x = (C.shownTime(pos, rec) - w.t0) * Tracks.trackWidth() / w.span;
    const visible = x >= -1 && x <= Tracks.trackWidth() + 1;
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
// Folds and reveal (rows.js)
// ------------------------------------------------------------------ //
function toggleFold(id) {
    Rows.toggleFold(id);
    paint();
}

// F (the running frontier, tree.js): these nodes' rows (layout ids)
// unfolded and scrolled into view, now.
function revealRows(ids) {
    Rows.revealIds(ids);
    paint();
}

// The selection's row, once (rules §5.2), at the next paint: the render
// the selection asks for, which has drawn its tree.
function reveal(sel) {
    Rows.reveal(sel);
}

// V in the Timeline view: the rows folded down to the nodes in `ran` (uids)
// and their ancestors. True if it acted.
function whatRan(ran) {
    if (!Rows.foldToRan(ran)) return false;
    paint();
    return true;
}

// A node hovered elsewhere (a Log row; its uid, or null): its row outlined.
function hover(uid) {
    Rows.hover(uid);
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
    seekTime(Tracks.timeAt(event.clientX));
    drag(el, event, (e) => seekTime(Tracks.timeAt(e.clientX)), () => W.hold(false));
}

// The ruler: press to put the playhead there, drag to scrub.
ruler.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !pos) return;
    scrub(ruler, event);
});

// The press on the lanes that a click ends: the row pressed (the release's
// target is the lanes, which hold the pointer) and whether it panned; and
// whether the last click selected (its double-click undoes that).
let press = null;
let pressSelected = false;

// The lanes: grab the playhead to scrub; elsewhere, drag to pan the time
// axis, and a release without a drag moves the cursor there. The label
// column selects and folds (below).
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

// A click on a lane without a drag: on a bar (or a key's lane) it selects
// its row's node (key), as a click its double-click undoes; a double-click's
// second click puts back the selection its first one replaced (rules §4).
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
    } else if (pressSelected) {
        pressSelected = false;
        hooks.restoreSelection();
    }
});

// A label's click selects its node or key; its chevron (or +N) folds the
// rows and never selects.
rowsEl.addEventListener("click", (event) => {
    const row = Rows.rowOf(event.target);
    if (!row || !event.target.closest(".tl-label")) return;
    if (event.target.closest(".tl-chevron, .tl-fold")) {
        if (row.item.expandable) toggleFold(row.item.id);
        return;
    }
    const sel = Rows.selectionOf(row.item);
    if (sel && event.detail < 2) hooks.select(sel, { click: true });
});

// A double-click on a container's row folds it, keeping the selection the
// first click changed (rules §4, "Double-click").
rowsEl.addEventListener("dblclick", (event) => {
    const row = Rows.rowOf(event.target);
    if (!row || !row.item.expandable || event.target.closest(".tl-chevron, .tl-fold")) return;
    if (event.target.closest(".tl-label")) hooks.restoreSelection();
    toggleFold(row.item.id);
});

// A row hovered outlines its node on the tree map.
rowsEl.addEventListener("mouseover", (event) => {
    const row = Rows.rowOf(event.target);
    hooks.hover(row?.item.uid ?? null);
});
rowsEl.addEventListener("mouseleave", () => hooks.hover(null));

// Ctrl+wheel zooms around the pointer; a sideways wheel (or Shift+wheel)
// pans. A plain wheel scrolls the rows.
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

// A mouse click on the zoom's buttons lets go of the focus, so the keys
// work at once.
blurOnClick(zoomGroup);
zoomIn.innerHTML = icon("minus");
zoomOut.innerHTML = icon("plus");
zoomIn.addEventListener("click", () => W.step(-1));
zoomOut.addEventListener("click", () => W.step(1));
// The reader's own move: rebuild the bars at once.
W.onMove(() => {
    Tracks.noWait();
    paintZoom();
    paint();
});
// The axis changed width (the window resized): its bars and ticks again,
// after the render that caused it.
new ResizeObserver(() => {
    Tracks.redraw();
    paint();
}).observe(document.getElementById("tl-ruler-track"));

// For the tests: the window (KleinWindow.get), the axis's place on screen,
// the cursor, the right edge the bars were last drawn for, and the rows'
// own folds (layout ids).
function debug() {
    return { ...W.get(), ...Tracks.debug(), pos, folds: Rows.folds() };
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, revealRows, reveal, whatRan, hover, debug, connect };

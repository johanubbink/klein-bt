// timeline.js — the Timeline, the top of the Timeline view: one row per node
// of the drawn tree, in tree order, with a section per subtree, and each
// node's RUNNING spans as soft bars capped in their outcome along a shared
// time axis, its ticks elapsed from the session's start; the shared cursor
// is its playhead.
// Blackboard keys are rows too, under the node that opens their board: a
// step line with a dot per change. The root's runs are faint alternating
// bands, numbered on the axis.
//
// Three parts: the rows and the selection's reveal (rows.js), drawn from
// the shown tree (focus.js: one shape, its folds and its pills; a fold or
// a pill's click asked for here goes to app.js's fold and showHidden
// hooks); what is drawn along the axis for the window, tracks, bands and
// ticks (tracks.js, with lanes.js's markup); and this module, which paints
// both on every update and the playhead, and holds the gestures. A label's
// click selects (a pill's shows its nodes); a bar's click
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
import * as Rows from "./rows.js";
import * as Tracks from "./tracks.js";
import * as F from "./format.js";
import * as V from "./view.js";
import * as KleinViews from "./views.js";
import { drag } from "./ui.js";
import { paintFlag } from "./flag.js";

// The panel scrolls its rows under the axis.
const panel = document.getElementById("tl-panel");
const ruler = document.getElementById("tl-ruler");
const grip = document.getElementById("tl-grip");
const flag = document.getElementById("tl-flag");
const rulerTrack = document.getElementById("tl-ruler-track");
const lanes = document.getElementById("tl-lanes");
const rowsEl = document.getElementById("tl-rows");
const playhead = document.getElementById("tl-playhead");
const empty = document.getElementById("tl-empty");

// app.js: move the shared cursor; select a node or a key (`click`: a
// label's click, which a double-click undoes); put back the selection a
// double-click's first click replaced; a row hovered (its uid, or null);
// fold or unfold a node (its layout id); show the nodes a pill hides
// (their layout ids); open a row's menu ({uid}, or a pill's {pill}: its id).
let hooks = { seek() {}, select() {}, restoreSelection() {}, hover() {}, fold() {}, showHidden() {},
              menu() {} };
let rec = null;                     // what update() was last given
let pos = null;
let root = null;                    // the shown tree (focus.js's)
let ctx = { mode: "live", status: {}, statusKey: "", selection: null, links: null, query: "" };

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

// The playhead and its grip on the axis at the moment shown (live: at the
// head), hidden outside the window; in the past and a file, the cursor
// flag over the grip, among the ticks (rules §7.3).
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

// What the dashboard shows, from app.js's render(), after KleinWindow.sync:
// the recording (null without one), the cursor's position, the shown tree
// (focus.js's, null before one), and {mode (the bar's), status (the state shown), statusKey (it in a word),
// selection, links (a selected key's {writers, readers} uid sets),
// query (the search field's filter)}.
function update(recording, position, tree, context) {
    rec = recording || null;
    pos = rec ? position : null;
    root = tree || null;
    ctx = { ...ctx, ...context };
    paint();
}

// ------------------------------------------------------------------ //
// Folds and reveal (rows.js)
// ------------------------------------------------------------------ //
// A fold asked for here (a chevron, a +N, a double-click): the shared
// fold, through app.js, which renders it.
function toggleFold(id) {
    hooks.fold(id);
}

// F (the running frontier's rows shown, tree.js): these nodes' rows
// (layout ids) scrolled into view, now. None is under a fold.
function revealRows(ids) {
    Rows.revealIds(ids);
    paint();
}

// The selection's row, once (rules §5.2), at the next paint: the render
// the selection asks for, which has drawn its tree.
function reveal(sel) {
    Rows.reveal(sel);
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
// second click puts back the selection its first one replaced and, on a
// container's bar, folds its row, as a label's double-click does (rules §4).
// The press's capture (drag) keeps the clicks on the lanes, so the rows'
// dblclick below never folds a bar's row a second time.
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

// A label's click selects its node or key; its chevron (or +N) folds the
// rows and never selects; a pill's row is a container (rules §4.8): its
// click shows the nodes it hides, and never selects.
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

// A double-click on a container's row folds it, keeping the selection the
// first click changed (rules §4, "Double-click").
rowsEl.addEventListener("dblclick", (event) => {
    const row = Rows.rowOf(event.target);
    if (!row || !row.item.expandable || event.target.closest(".tl-chevron, .tl-fold")) return;
    if (event.target.closest(".tl-label")) hooks.restoreSelection();
    toggleFold(row.item.id);
});

// A row hovered outlines its node on the tree map (a pill's row: a node it
// hides, which outlines the map's pill).
rowsEl.addEventListener("mouseover", (event) => {
    const item = Rows.rowOf(event.target)?.item;
    hooks.hover((item?.pill ? item.inner[0] : item?.uid) ?? null);
});
rowsEl.addEventListener("mouseleave", () => hooks.hover(null));

// A node's or a pill's label right-clicked: its menu (a key's keeps the
// browser's).
rowsEl.addEventListener("contextmenu", (event) => {
    const item = event.target.closest(".tl-label") && Rows.rowOf(event.target)?.item;
    if (item?.pill) hooks.menu(event, { pill: item.id });
    else if (item && item.key === undefined && item.uid !== null) hooks.menu(event, { uid: item.uid });
});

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

// The reader's own move: rebuild the bars at once.
W.onMove(() => {
    Tracks.noWait();
    paint();
});
// The axis changed width (the window resized): its bars and ticks again,
// after the render that caused it.
new ResizeObserver(() => {
    Tracks.redraw();
    paint();
}).observe(document.getElementById("tl-ruler-track"));

// For the tests: the window (KleinWindow.get), the axis's place on screen,
// the cursor, the right edge the bars were last drawn for, and the folds
// the rows show (layout ids: the shown tree's).
function debug() {
    return { ...W.get(), ...Tracks.debug(), pos, folds: Rows.folds() };
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, revealRows, reveal, hover, debug, connect };

// app.js — the dashboard's entry point and composition root: index.html loads
// it as a module, and it imports the rest and connects their hooks. It hands
// klein's frames to the recording's mirror and the latest frames, and holds
// the one render path (KleinView.frame decides what a render shows; the
// tree canvas, the blackboard panel, the inspector, the bar, the recorder,
// the Timeline and the two overview strips paint it), the shared cursor,
// the one selection (selection.js) and how it is revealed, the sidebar's
// pane, the one key listener (keys.js names a press's action), and the page
// globals the tests and scripts use. The WebSocket, the links' state and the
// waiting line are connection.js's; the banners banners.js's.
// See docs/architecture.md.

import * as KleinRenderers from "./renderers.js";
import * as KleinRecording from "./recording.js";
import * as KleinCursor from "./cursor.js";
import * as KleinWindow from "./window.js";
import * as KleinView from "./view.js";
import * as KleinFacts from "./facts.js";
import * as KleinUI from "./ui.js";
import * as KleinFormat from "./format.js";
import * as KleinRecorder from "./recorder.js";
import * as KleinWords from "./words.js";
import * as KleinLog from "./log.js";
import * as KleinBar from "./bar.js";
import * as KleinTimeline from "./timeline.js";
import * as KleinTreemap from "./treemap.js";
import * as KleinOverview from "./overview.js";
import * as KleinTree from "./tree.js";
import * as KleinCamera from "./camera.js";
import * as KleinBlackboard from "./blackboard.js";
import * as KleinKeys from "./keys.js";
import * as KleinSelection from "./selection.js";
import * as KleinInspector from "./inspector.js";
import * as KleinRail from "./rail.js";
import * as KleinSettings from "./settings.js";
import * as KleinConnection from "./connection.js";
import * as KleinBanners from "./banners.js";
import * as KleinFrames from "./frames.js";
import * as KleinIcons from "./icons.js";
import * as KleinFind from "./find.js";
import * as KleinSplits from "./splits.js";

// Whether klein records this robot ("on", "off", "unsupported"), or shows an
// opened file with no robot ("file"), from the `robot`
// frame: the recorder says so, and an ended segment gives way to the
// status frames once klein says the robot is back but can't record. Null
// until klein has said.
let recordingSupport = null;

// ------------------------------------------------------------------ //
// Sidebar — the Tree view's side panel, resizable and foldable to 0 px
// ------------------------------------------------------------------ //
// Right of the rail, above the bar. The shown width lives in
// --sidebar-width on <html>, so the banner stack's centre and the past's
// edge follow it in CSS alone (--side); the camera reads sidebarWidth()
// (KleinCamera.viewport).
// The active Tree icon in the rail folds it to nothing and back (rules
// §6.5), as do the Blackboard panel's header button and a double-click on
// its edge. See docs/architecture.md, "The sidebar".
const sidebar = document.getElementById("sidebar");
const SIDEBAR_DEFAULT = 320;                // px
const SIDEBAR_MIN = 200;                    // px; at most half the window

// The rail's width (--rail), left of everything.
const RAIL = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--rail"));

// The Blackboard panel's header button folds it too (folded, the button
// is gone with the panel, so only its "Collapse" label is ever seen).
const collapseButton = document.getElementById("bb-collapse");
collapseButton.innerHTML = KleinIcons.icon("panelLeft");

// Right is wider. Resized or folded, the canvas changed width with it, so
// a render follows.
const sidebarPane = KleinUI.pane({
    el: sidebar, handle: document.getElementById("sidebar-handle"), button: collapseButton,
    labels: ["Collapse Blackboard", "Expand Blackboard"], ariaLabel: true,
    key: "klein.sidebar", sizeName: "width", cssVar: "--sidebar-width", axis: "x", grow: 1,
    initial: SIDEBAR_DEFAULT, strip: () => 0,
    clamp: (w) => Math.round(Math.max(SIDEBAR_MIN, Math.min(w, window.innerWidth / 2))),
    onResize: () => requestRender(),
    // Folded or unfolded: nudge the view by half the change, so the tree
    // stays centred in the space that is actually visible.
    onFold: (before) => {
        if (KleinTree.hierarchy()) KleinCamera.nudge((sidebarPane.shown() - before) / 2);
    },
});

// How much of the viewport's left edge the rail and the pane cover. The
// canvas spans the whole window, so this is what keeps the tree out from
// under them.
function sidebarWidth() {
    return RAIL + sidebarPane.shown();
}
// A mouse click on any of its buttons, disclosures or choices lets go of
// the focus, so the keys work at once.
KleinUI.blurOnClick(sidebar);

// ------------------------------------------------------------------ //
// One render path — what the cursor shows, painted on the next frame
// ------------------------------------------------------------------ //
// Messages only store what they carry and ask for a frame; render() decides
// what to show. While klein records, that is its recording at the cursor, and
// live is the head of the last segment. Without a recording (--record-buffer
// 0, or a robot older than BehaviorTree.CPP 4.3.3) it is the latest `layout`,
// `status` and `blackboard` frames. Either way the same painters draw it
// (KleinTree.paintStatus, KleinBlackboard.render); only the source differs.
//
// The browser's mirror of the gateway's recording (recording.js), filled from
// the WebSocket.
const recordingStore = KleinRecording.createStore();
// The one recording klein streams: the robot's or an opened file's.
function shownRecording() {
    return recordingStore.recording;
}
// The shared cursor: live, paused where the Log or the Timeline put it, or
// playing at 1x.
let clock = KleinCursor.live();
function seek(next) {
    clock = next;
    requestRender({ boards: true });
}
// Arrows, so a render or requestRender a test swaps in reaches them too.
KleinRecorder.connect({ showBanner: KleinBanners.show });
KleinConnection.connect({ changed: () => requestRender() });
KleinRail.connect({ togglePanel: () => sidebarPane.toggle() });
KleinSettings.connect({ layout: (v) => KleinTree.setOrientation(v) });
KleinTree.setOrientation(KleinSettings.treeLayout());
// A view shown is painted at once (a render already asked for stays
// queued, so playing still renders once a frame), with the selection
// brought into it: the Timeline's row as it paints, the canvas's card
// once painted.
KleinRail.onView((v) => {
    if (v === "timeline") revealSelection(v);
    render();
    if (v === "tree") revealSelection(v);
});
// The two overview strips (overview.js): the bar's, zoomed out to
// everything kept, and the zoomed-in one above it in the Tree view. A
// pin's click goes to its failure as Shift+arrows do.
const strips = {
    bar: KleinOverview.create(document.getElementById("overview")),
    zoomed: KleinOverview.create(document.getElementById("zoomed"), { zoomed: true }),
};
for (const strip of Object.values(strips)) {
    strip.connect({ seek, failure: (f) => KleinBar.goToFailure(f) });
}
KleinBar.connect({ seek, selectFailing: (f) => selectIn(f.segId, f.uid), stepRow: KleinLog.step,
                   follow: KleinLog.setFollow });
// Every view that selects gets the selection's gestures (gestures): the
// Timeline (a label, a bar), the tree map (a dot), the Log (a row), the
// canvas (a card), the Blackboard panel (a key row) and the inspector (a
// writer, a reader, its path). The folds are one set, the canvas's: the
// Timeline's rows and the tree map fold through it (fold, by layout id),
// and the Timeline's reveal unfolds it without moving the camera.
const fold = (id) => KleinTree.toggleFold(KleinTree.nodeById(id));
KleinTimeline.connect({ seek, ...gestures("timeline"), fold, unfold: KleinTree.unfold });
KleinTreemap.connect({ ...gestures("treemap"), fold });
KleinLog.connect({ ...gestures("log"), pick: KleinBar.goTo });
// The canvas asks for a render after a fold, whether it is the view shown
// (F moves its camera only then), scrolls the Timeline on F, tells
// the blackboard panel when its cards move or are hovered (the panel's
// outlines are on them), asks what the drawn tree has run in the recording
// (V), and hands over the selection's gestures. The camera keeps right of
// the sidebar and left of the inspector; its ⤢ button is R's fit.
KleinCamera.connect({
    sidebarWidth, rightInset: () => (selection.get() ? KleinInspector.width() : 0),
    fit: KleinTree.actions.fit,
});
KleinTree.connect({
    requestRender: () => requestRender(), canvasShown: () => KleinRail.view() === "tree",
    revealRows: KleinTimeline.revealRows,
    cardsMoved: KleinBlackboard.cardsMoved, cardHovered: KleinBlackboard.linkCardRows,
    ran: () => ranInWindow(), ...gestures("tree"),
});
KleinBlackboard.connect({ ...gestures("blackboard"), cards: KleinTree.cards, shownCard: KleinTree.shownCard });
// The search field: a match previewed from its list is outlined (a card
// brought into view on ↑ / ↓, nothing unfolded); a committed one is
// selected and revealed: a node's card, a key's row (its board opened); a
// new query filters the Log and renders (the canvas's dimming, the
// Timeline's rows).
KleinFind.connect({
    preview: (item, { camera }) => {
        KleinTree.preview(item?.kind === "node" ? item.uid : null, camera);
        KleinBlackboard.previewKey(item?.kind === "key" ? item : null);
    },
    commit: (item) => {
        if (item.kind === "node") return selectNode(item.uid, { reveal: true });
        selectKey(item.board, item.key);
        KleinBlackboard.revealKey(item.board, item.key);
    },
    changed: (query) => {
        KleinLog.setFilter(query, KleinFind.filtering());
        requestRender();
    },
});
KleinInspector.connect({
    ...gestures("inspector"), step: (dir) => stepChange(dir),
    seekTo: (t) => shownRecording() && seek(KleinCursor.pauseAt(shownRecording(), t)),
    openView: KleinRail.setView, view: KleinRail.view,
});

// ------------------------------------------------------------------ //
// The selection — one, shared by every view (selection.js)
// ------------------------------------------------------------------ //
// Nothing, a node or a key. A card's click selects its node, a key row's
// its key; a click on the background, ✕ or Esc clears it, a double-click
// puts back what its first click replaced; a new tree drops it (showTree).
// Selecting a node reveals it: its folded ancestors unfold and the camera
// moves only if its card is out of view (KleinTree.reveal), with the
// inspector's inset already counted. Every change asks for a render, which
// paints it (paintSelection). See docs/architecture.md, "Selection".
const selection = KleinSelection.create();

function nodeSelection(uid) {
    return { kind: "node", uid };
}

function selectedUid() {
    const sel = selection.get();
    return sel?.kind === "node" ? sel.uid : null;
}

// After a change (changed: whether it changed anything): render it.
function selected(changed) {
    if (changed) requestRender();
    return changed;
}

// A view opened (a rail icon, the inspector's other-view button, 1 and 2)
// keeps the selection and the cursor, and brings the selection into it:
// a node's card, or its row or a key's (docs/ui-rules.md §5.8).
function revealSelection(v) {
    const sel = selection.get();
    if (v === "timeline") KleinTimeline.reveal(sel);
    else if (sel?.kind === "node") KleinTree.reveal(sel.uid);
}

// Select a node and, if that changed the selection, reveal it, once, in
// the view shown: its folded ancestors (cards or rows) unfold. A click
// (`click`: a card's, a row label's) remembers what it replaced, for its
// double-click; a search's commit (`reveal`) reveals it even when it was
// selected.
function selectNode(uid, { click = false, reveal = false } = {}) {
    const sel = nodeSelection(uid);
    if (selected(click ? selection.click(sel) : selection.select(sel)) || reveal) {
        revealSelection(KleinRail.view());
    }
}

// Select a key; in the Timeline view its row is revealed (its board's node
// unfolded), while on the canvas nothing unfolds (rules §5.3).
function selectKey(board, key, { click = false } = {}) {
    const sel = { kind: "key", board, key };
    const changed = selected(click ? selection.click(sel) : selection.select(sel));
    if (changed && KleinRail.view() === "timeline") KleinTimeline.reveal(sel);
    return changed;
}

// A selection from a view: a node (with `seg`, a node of that segment's
// tree: selectIn) or a key.
function select(sel, opts) {
    if (sel.kind === "key") selectKey(sel.board, sel.key, opts);
    else if (sel.seg !== undefined) selectIn(sel.seg, sel.uid);
    else selectNode(sel.uid, opts);
}

// The selection's gestures, one set for every view that selects (`from`
// names it): select a node or a key (select; `click`: a click, which its
// double-click undoes), put back what that click replaced, clear the
// selection, and a node hovered (its uid, with the segment whose tree it
// belongs to if not the drawn one's; null for none): outlined on the tree
// map and on its Timeline row, where the pointer isn't (rules §4,
// "Hover"). Another tree's node outlines nothing.
function gestures(from) {
    return {
        select: (sel, opts) => select(sel, opts),
        restoreSelection: () => selected(selection.restore()),
        clearSelection: () => clearSelection(),
        hover: (uid, segId) => {
            const seg = segId === undefined ? null : shownRecording()?.segment(segId);
            const ours = segId === undefined || Boolean(seg && seg.layout.id === drawnTree?.id);
            const shown = ours ? uid ?? null : null;
            if (from !== "treemap") KleinTreemap.hover(shown);
            if (from !== "timeline") KleinTimeline.hover(shown);
        },
    };
}

// A selected key's writers and readers, as uid sets; null for a node or
// none.
function keyLinks(sel) {
    if (sel?.kind !== "key") return null;
    const { writers, readers } = KleinBlackboard.keyInfo(sel.board, sel.key);
    return { writers: new Set(writers.map((n) => n.uid)), readers: new Set(readers.map((n) => n.uid)) };
}

function clearSelection() {
    return selected(selection.clear());
}

// A node of a segment's tree (a failure's, Shift+arrows or a pin; a Log
// row's): selected now, or, when that segment runs another tree than the
// one drawn, once the next render has drawn its tree (a new tree drops the
// selection).
function selectIn(segId, uid) {
    const seg = shownRecording()?.segment(segId);
    if (seg && seg.layout.id !== drawnTree?.id) selection.defer(nodeSelection(uid));
    else selectNode(uid);
}

// [ and ]: the cursor to the selection's previous (dir -1) or next (+1)
// change in the shown segment, paused there. Nothing to do without a
// selection or a recording shown, or with no change that way.
function stepChange(dir) {
    const rec = shownRecording();
    const pos = rec && displaySource === "recording"
        && KleinCursor.cursorPos(clock, performance.now(), rec);
    const target = KleinCursor.changeSteps(rec, selection.get(), pos)[dir < 0 ? 0 : 1];
    if (!target) return false;
    seek(target);
    return true;
}

// ------------------------------------------------------------------ //
// Keys — one table (keys.js), one listener, wherever the focus is
// ------------------------------------------------------------------ //
// keys.js names a press's action; its handler here says whether it acted,
// and only a press that acted is preventDefaulted: a key with nothing to do
// is left to the browser. See docs/architecture.md, "Keys".
//
// Esc steps back one thing a press, the first step that acts: close the open
// popover or sheet (rail.js) or the search list; clear the search and leave
// its field (find.js); clear the selection; go live.
const escapeSteps = [
    () => KleinRail.closePopover() || KleinFind.closeList(),
    KleinFind.clear,
    clearSelection,
    KleinBar.actions.live,
];

// R shows everything in the view shown: the whole tree, or the whole
// recording in the Timeline.
function fitAll() {
    return KleinRail.view() === "timeline" ? KleinWindow.fit() : KleinTree.actions.fit();
}

const keyActions = {
    ...KleinBar.actions, ...KleinTree.actions, ...KleinFind.actions, fit: fitAll,
    back: () => escapeSteps.some((step) => step()),
    previousChange: () => stepChange(-1), nextChange: () => stepChange(1),
    treeView: () => KleinRail.setView("tree"), timelineView: () => KleinRail.setView("timeline"),
    keySheet: () => KleinRail.togglePopover("keys"),
};

// Where the focus is, as keys.js reads it: a text field keeps every key
// (the search field all but its own and Esc), a choice (a radio, a
// settings segment, a checkbox) its arrows and Space, a button or
// disclosure its Space.
function focusKind(target) {
    if (!target.closest) return null;           // the window, for a dispatched event
    if (target.id === "find-input") return "search";
    if (target.closest("textarea, select, [contenteditable]")) return "text";
    if (target.closest('[role="radio"]')) return "choice";
    const input = target.closest("input");
    if (input) return input.type === "radio" || input.type === "checkbox" ? "choice" : "text";
    return target.closest("button, summary") ? "button" : null;
}

window.addEventListener("keydown", (event) => {
    const action = KleinKeys.resolve(
        { key: event.key, shift: event.shiftKey, ctrl: event.ctrlKey, meta: event.metaKey,
          alt: event.altKey, altGraph: event.getModifierState("AltGraph") },
        { focus: focusKind(event.target) });
    if (action && keyActions[action]()) event.preventDefault();
});

// The latest frames, for when there is no recording to show (frames.js).
const { frames } = KleinFrames;

// The canvas's painter, as a binding a test can swap (Page globals).
let paintStatus = KleinTree.paintStatus;

// The tree on the canvas, and its JSON. Node ids are generation-prefixed (see
// tree.js, updateNodes), so within one klein an equal root id is the same tree:
// a `segment` and a `layout` frame for one tree draw it once, and a same-tree
// robot restart not at all. A restarted klein counts generations from 1 again,
// so a reconnect also compares the JSON (sameTree).
let drawnTree = null;
let drawnTreeJson = null;
let displaySource = "frames";
let renderQueued = false;
let boardsDirty = false;
let boardsLive = true;          // the board panel last showed live values
let boardsPainted = null;       // the board panel's last paint: {t, marked} (KleinView.marksAgeOut)
let boardPaints = 0;            // the board panel's paints so far (for the tests)
let offlineTick = null;         // offline, the next render

// V's nodes: the uids of the drawn tree that ran in the zoomed-in strip's
// window (live the last window, else the one round the cursor; offline
// shifted on to now as the strip is). Null without a recording shown: the
// canvas then uses what its cards have shown running.
function ranInWindow() {
    const win = displaySource === "recording" ? strips.zoomed.range() : null;
    return win && KleinRecording.ranInTree(shownRecording(), drawnTree?.id, win[0], win[1]);
}

function requestRender({ boards = false } = {}) {
    boardsDirty = boardsDirty || boards;
    if (renderQueued) return;
    renderQueued = true;
    // A hidden tab gets no animation frames; a (throttled) timer still keeps
    // the displayed state, and so where F goes, current.
    (document.hidden ? setTimeout : requestAnimationFrame)(() => {
        renderQueued = false;
        render();
    });
}

// What the search field searches of the drawn tree: its nodes in tree
// order (KleinRecording.searchNodes).
let searchNodes = [];

// A new tree: rebuild the hierarchy, then the board list and the key links
// on it, then the cards and the camera. The selection goes: its node
// belonged to the old tree.
function showTree(treeData) {
    drawnTree = treeData;
    drawnTreeJson = JSON.stringify(treeData);
    selection.clear();
    const root = KleinTree.show(treeData);
    searchNodes = KleinRecording.searchNodes(treeData);
    KleinBlackboard.show(root);
    KleinTree.draw();
    boardsDirty = true;
    boardsPainted = null;       // its rows are gone, and their marks with them
}

// Whether tree is the one on the canvas: the same object, or (a reconnect
// re-sends everything, maybe from a restarted klein) the same id and JSON,
// which keeps the reader's folds and camera.
function sameTree(tree) {
    if (tree === drawnTree) return true;
    if (tree.id !== drawnTree?.id || JSON.stringify(tree) !== drawnTreeJson) return false;
    drawnTree = tree;           // the same tree, sent again
    return true;
}

// Also run at once on a change of view (KleinRail.onView). What is shown is
// decided by KleinView.frame (view.js); this applies it.
function render() {
    const rec = shownRecording();
    const online = KleinConnection.online();
    KleinRecorder.show(rec, recordingSupport, online);
    const view = KleinView.frame({ rec, clock, nowMs: performance.now(), frames,
                                   support: recordingSupport, online });
    clock = view.clock;
    if (view.evicted) {             // say so, rather than jump silently
        KleinBanners.show("evicted", KleinWords.evictedNote(rec), { kind: "info", timeout: 6000 });
    }
    if (view.playing) requestRender({ boards: true });     // playing moves on every frame
    if (view.source !== displaySource) boardsDirty = true;
    displaySource = view.source;
    // The bar's mode: the past's accent edge (styles.css). Away from live
    // (the past, an opened file) nothing spins. An opened file has no robot
    // by design: offline, but not stale.
    document.body.dataset.mode = view.mode;
    document.body.classList.toggle("viewing-past", view.viewingPast);
    document.body.classList.toggle("viewing-file", rec?.source === "file");
    document.body.classList.toggle("no-blackboard", view.noBoards);
    const context = barContext(view);
    // The window first: the bar shows its length, the views paint it.
    const shownRec = view.source === "recording" ? rec : null;
    KleinWindow.sync(shownRec, view.pos);
    KleinBar.update(view.pos && rec, view.pos, view.mode,
                    { detail: KleinConnection.detail(), ...context });
    const sel = selection.get(), links = keyLinks(sel);
    KleinLog.update(view.pos && rec, view.pos, selectedUid());
    drawTree(view.tree);
    KleinConnection.paintWaiting(Boolean(KleinTree.hierarchy()), rec);
    // What the Timeline's window shows, and the strips.
    KleinTimeline.update(shownRec, view.pos, KleinTree.hierarchy(), {
        mode: view.mode, status: view.status, statusKey: view.pos ? `${view.pos.seg}:${view.pos.seq}` : "",
        selection: sel, links, query: KleinFind.query(),
    });
    for (const strip of Object.values(strips)) strip.update(shownRec, view.pos, context);
    if (!KleinTree.hierarchy()) return;

    KleinTreemap.update(KleinTree.hierarchy(), {
        status: view.status, selected: selectedUid(), links, query: KleinFind.query(),
        orientation: KleinSettings.treeLayout(),
    });
    paintStatus(view.status);
    paintSearch(view);
    paintSelection(view);
    if (boardsDirty || KleinView.marksAgeOut(boardsPainted, view.t)) paintBoards(view);
}

// What the bar and the strips show besides the cursor: {mode, offline,
// fails, at}. The bar's mode (the cursor flag shows in the past and a
// file). Offline, the time since the robot was last seen (µs): the live
// box's tooltip counts it and both strips run on to now, so a render
// follows every second. The failures and the one the cursor is on are the
// frame's.
function barContext(view) {
    const offline = view.mode === "offline";
    clearTimeout(offlineTick);
    offlineTick = offline ? setTimeout(() => requestRender(), 1000) : null;
    return { mode: view.mode, offline: offline ? KleinConnection.offlineFor() : 0, fails: view.fails,
             at: view.failAt };
}

// The frame's tree, drawn if it is not the one on the canvas; then a
// failure's node that waited for it is selected (selection.defer). A
// deferred selection lasts one render.
function drawTree(tree) {
    const deferred = selection.takeDeferred();
    if (!tree || sameTree(tree)) return;
    showTree(tree);
    if (deferred) selectNode(deferred.uid);
}

// The selection on the canvas, in the Blackboard panel and in the
// inspector, at the frame's state and boards, with whether its ◀ and ▶
// have a change to step to. A window the reader moves (a pan, a zoom, R,
// a typed length) repaints the inspector's strip and facts at once, with
// no frame to wait for (an opened file, a paused robot gone quiet).
let selectionView = null;
KleinWindow.onMove(() => selectionView && KleinInspector.show(inspected(selection.get(), selectionView)));
function paintSelection(view) {
    selectionView = view;
    const sel = selection.get();
    KleinTree.paintSelection(selectedUid());
    KleinBlackboard.paintSelection(sel);
    KleinInspector.show(inspected(sel, view));
}

// The search at a frame: what it searches (the drawn tree's nodes, the
// boards shown, the state at the cursor's record), then its matches on the
// cards and the key rows.
function paintSearch(view) {
    KleinFind.update({
        nodes: searchNodes, boards: KleinView.boardsAt(view, frames),
        boardLabel: (board) => KleinBlackboard.keyInfo(board, "").label,
        state: view.status,
        stateKey: view.source === "recording" ? `${view.pos.seg}:${view.pos.seq}` : view.status,
    });
    KleinTree.paintSearch(KleinFind.hits());
    KleinBlackboard.paintSearch(KleinFind.keyHits());
}

// What the inspector shows of the selection at a frame, or null; with a
// recording shown, its activity over the window (KleinFacts' nodeActivity,
// keyActivity).
function inspected(sel, view) {
    const node = sel?.kind === "node" && KleinTree.nodeByUid(sel.uid);
    if (!node && sel?.kind !== "key") return null;
    const rec = shownRecording();
    const pos = view.source === "recording" ? view.pos : null;
    const { t0, t1 } = pos ? KleinWindow.get() : {};
    const span = pos && { t0, t1, t: pos.t };
    const subject = { boards: KleinView.boardsAt(view, frames),
                      steps: KleinCursor.changeSteps(rec, sel, pos).map((target) => target !== null) };
    if (node) {
        return { ...subject, kind: "node", node, entry: view.status[sel.uid],
                 activity: span && { ...span, ...KleinFacts.nodeActivity(rec, pos, sel.uid, t0, t1) } };
    }
    return { ...subject, kind: "key", board: sel.board, key: sel.key, status: view.status,
             ...KleinBlackboard.keyInfo(sel.board, sel.key),
             activity: span && { ...span, ...KleinFacts.keyActivity(rec, pos, sel.board, sel.key, t0, t1) } };
}

// The board panel, for a new input, or for its marks to age out.
function paintBoards(view) {
    boardsDirty = false;
    const panel = KleinView.panel(view, frames, boardsLive);
    if (panel) {
        boardsPainted = { t: panel.opts.t,
                          marked: KleinBlackboard.render(panel.boards, panel.opts) };
        boardPaints++;
    }
    boardsLive = !view.viewingPast;
}

// Read-only facts about the mirror and the display, for the test harness
// (BrowserProbe): `displayed` is the state last painted.
function kleinDebug() {
    const rec = shownRecording();
    return { ...(rec ? KleinRecording.describe(rec) : {}),
             displaySource, displayed: KleinTree.displayed() };
}

// ------------------------------------------------------------------ //
// Frames from klein
// ------------------------------------------------------------------ //
// Whether a recording frame can change the boards shown. A head or a gap
// can't; nor can eviction while live, which keeps each key's newest value,
// but in the past it may move the blackboard's start past the cursor.
function changesBoards(type) {
    if (type === "head" || type === "gap") return false;
    return type !== "evict" || clock.mode !== "live";
}

// An opened file opens at its start, paused, ▶ ready (docs/ui-rules.md
// §7.10). Once per page: a reconnect keeps the moment shown.
let fileOpened = false;
function openFileAtStart() {
    const rec = shownRecording();
    if (fileOpened || rec?.source !== "file" || rec.head === null || rec.tMin === null) return;
    fileOpened = true;
    KleinLog.setFollow(false);
    seek(KleinCursor.pauseAt(rec, rec.tMin));
}

// One JSON frame from klein (docs/protocol.md lists them).
function onGatewayMessage(message) {
    if (recordingStore.ingest(message)) {
        if (message.type === "backfill_done") openFileAtStart();
        requestRender({ boards: changesBoards(message.type) });
        return;
    }

    const taken = KleinFrames.take(message);
    if (taken) requestRender(taken);

    else if (message.type === "notice") {
        KleinBanners.show("notice", message.text, { kind: "info", timeout: 4000 });
    }

    else if (message.type === "robot") {
        recordingSupport = message.recording;
        KleinConnection.robot(message);     // and a render: the bar and the recorder
    }
}

// The WebSocket to klein (connection.js): binary frames are the
// recording's records; a reconnect re-sends everything, and the first tree
// it names redraws the canvas only if it is another tree (sameTree).
KleinConnection.open({
    opened: () => KleinFrames.clear(),
    records: (buffer) => {
        recordingStore.ingest(buffer);
        requestRender();
    },
    message: (message) => onGatewayMessage(message),
});

// ------------------------------------------------------------------ //
// Page globals, for the tests and scripts
// ------------------------------------------------------------------ //
// The modules share nothing through window. The UI tests, BrowserProbe
// (tests/harness/probes.py) and scripts/ run code in the page that reads and
// drives the dashboard by name, so those names go on window here, and only
// here: the modules as app.js imports them, and app.js's own state and
// functions. Variables are accessors, so a read is current. A test can set
// recordingSupport and swap render, requestRender, showTree or paintStatus:
// app.js's own calls use the new one from then on. A few names the tests
// knew from app.js are now the canvas's (tree.js), its camera's (camera.js)
// or the blackboard panel's (blackboard.js), the banners' (banners.js);
// frames and frameTrack are frames.js's.
// KleinRail is the rail: the view shown and the popovers; KleinSettings its
// settings; KleinRecorder its recorder; KleinBar the bar; strips the two
// overview strips (bar, zoomed), each with its debug().
Object.assign(window, {
    KleinRenderers, KleinRecording, KleinCursor, KleinWindow, KleinView, KleinUI, KleinTree,
    KleinBlackboard, KleinLog, KleinBar, KleinTimeline, KleinTreemap, KleinRail, KleinSettings,
    KleinRecorder, KleinFormat, KleinFind, KleinSplits,
    kleinDebug, recordingStore, shownRecording, seek, frames, frameTrack: KleinFrames.track,
    onGatewayMessage, strips,
    selectNode: (uid) => selectNode(uid), clearSelection,
    banners: KleinBanners.banners, showBanner: KleinBanners.show, hideBanner: KleinBanners.hide,
    sidebarWidth,
    svg: KleinCamera.svg, zoomBehavior: KleinCamera.zoomBehavior,
    visibleViewport: KleinCamera.viewport, runningFrontier: KleinTree.runningFrontier,
    bbGroupEls: KleinBlackboard.bbGroupEls, bbGroupOpen: KleinBlackboard.bbGroupOpen,
    renderBlackboards: KleinBlackboard.render, resetBlackboards: KleinBlackboard.reset,
});
Object.defineProperties(window, {
    clock: { get: () => clock },
    selection: { get: () => selection.get() },
    rootNodeSnapshot: { get: () => KleinTree.hierarchy() },
    renderQueued: { get: () => renderQueued },
    boardPaints: { get: () => boardPaints },
    recordingSupport: { get: () => recordingSupport, set: (v) => { recordingSupport = v; } },
    render: { get: () => render, set: (f) => { render = f; } },
    requestRender: { get: () => requestRender, set: (f) => { requestRender = f; } },
    showTree: { get: () => showTree, set: (f) => { showTree = f; } },
    paintStatus: { get: () => paintStatus, set: (f) => { paintStatus = f; } },
});

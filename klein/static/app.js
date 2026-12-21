// app.js — the dashboard's entry point and composition root: it imports the
// rest and connects their hooks. It holds the one render path (KleinView.frame
// decides what a render shows), the shared cursor, the one selection, what
// the tree shows (focus.js) with its undo, the node menu, the one key
// listener and the page globals the tests use.
// See docs/architecture.md.

import * as KleinRenderers from "./renderers.js";
import * as KleinRecording from "./recording.js";
import * as KleinCursor from "./cursor.js";
import * as KleinWindow from "./window.js";
import * as KleinView from "./view.js";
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
import * as KleinFind from "./find.js";
import * as KleinSplits from "./splits.js";
import * as KleinFocusbar from "./focusbar.js";
import * as KleinMenu from "./menu.js";
import * as Focus from "./focus.js";
import * as History from "./history.js";

// Whether klein records this robot ("on", "off", "unsupported"), or "file"
// for an opened file; null until klein says (the `robot` frame).
let recordingSupport = null;

// Messages only store what they carry and ask for a frame; render() decides
// what to show (docs/architecture.md, "Rendering").
const recordingStore = KleinRecording.createStore();
function shownRecording() {
    return recordingStore.recording;
}
// The shared cursor: live, paused, or playing at 1x.
let clock = KleinCursor.live();
function seek(next) {
    clock = next;
    requestRender({ boards: true });
}
// Arrows, so a render or requestRender a test swaps in reaches them too.
KleinRecorder.connect({ showBanner: KleinBanners.show });
KleinConnection.connect({ changed: () => requestRender() });
KleinRail.connect({ togglePanel: KleinSplits.toggleSidebar, panelOpen: KleinSplits.sidebarOpen });
KleinSplits.connect({
    resized: () => requestRender(),
    folded: (delta) => {
        KleinRail.paintPanel();
        if (KleinTree.hierarchy()) KleinCamera.nudge(delta / 2);
    },
});
KleinSettings.connect({ layout: (v) => KleinTree.setOrientation(v) });
KleinTree.setOrientation(KleinSettings.treeLayout());
// A view shown is painted at once (a queued render stays queued, so playing
// still renders once a frame); the Timeline reveals the selection as it
// paints, the canvas once painted.
KleinRail.onView((v) => {
    if (v === "timeline") revealSelection(v);
    render();
    if (v === "tree") revealSelection(v);
});
const strips = {
    bar: KleinOverview.create(document.getElementById("overview")),
    zoomed: KleinOverview.create(document.getElementById("zoomed"), { zoomed: true }),
};
for (const strip of Object.values(strips)) {
    strip.connect({ seek, failure: (f) => KleinBar.goToFailure(f) });
}
KleinBar.connect({ seek, selectFailing: (f) => selectIn(f.segId, f.uid), stepRow: KleinLog.step,
                   follow: KleinLog.setFollow });
const fold = (id) => commitShape(Focus.fold(state.shape, drawnTree, id));
const showHidden = (ids) => commitShape(Focus.show(state.shape, ids), { bring: ids });
const showAll = (camera = { fit: true }) => (
    drawnTree && commit(Focus.withShape(state, Focus.all(state.shape, drawnTree), null), camera));
KleinTimeline.connect({ seek, ...gestures("timeline"), fold, showHidden, menu: nodeMenu });
KleinTreemap.connect({ ...gestures("treemap"), fold, showHidden, menu: nodeMenu });
KleinLog.connect({ ...gestures("log"), pick: KleinBar.goTo, menu: nodeMenu });
KleinCamera.connect({
    sidebarWidth: KleinSplits.sidebarWidth, rightInset: () => (selection.get() ? KleinInspector.width() : 0),
    fit: KleinTree.actions.fit,
});
KleinTree.connect({
    canvasShown: () => KleinRail.view() === "tree", revealRows: KleinTimeline.revealRows,
    cardsMoved: KleinBlackboard.cardsMoved, cardHovered: KleinBlackboard.linkCardRows,
    ran: () => ranInWindow(), fold, showHidden, menu: nodeMenu,
    whatRan: (ran) => commitShape(Focus.whatRan(state.shape, drawnTree, ran), { fit: true }),
    ...gestures("tree"),
});
KleinBlackboard.connect({ ...gestures("blackboard"), cards: KleinTree.cards, shownCard: KleinTree.shownCard,
                          frameTrack: KleinFrames.track });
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
    menu: nodeMenu,
});
KleinInspector.connect({
    ...gestures("inspector"), step: (dir) => stepChange(dir),
    seekTo: (t) => shownRecording() && seek(KleinCursor.pauseAt(shownRecording(), t)),
    openView: KleinRail.setView, view: KleinRail.view, solo: soloNode, hide: hideNode,
});

// The shape (folds and hides) and the saved views of the drawn main tree.
// Every action that changes it is one commit(): one undo step, drawn at
// once, stored, and a selected node it hides is selected no more. The
// selection, the time and the camera are not in the steps. A tree arriving
// live starts afresh (arrived); the cursor on an older segment keeps them.
// See docs/architecture.md, "What the tree shows".
let state = { shape: Focus.empty(), views: [], active: null };
const shapeHistory = History.create();     // {key, state}: the main tree's key the views were of
let shownTree = null;           // Focus.shown(drawnTree, state.shape): what every view draws
let hiddenUids = new Set();     // the uids its pills hide: the Log leaves their rows out
let viewsKey = null;            // the drawn tree's main tree, which the views are saved for
let drawnFirstFolds = [];

// One undo step, unless it is the state already (a fold that is open, V
// twice). `camera`: KleinTree.setShown's ({fit, bring}).
function commit(next, camera) {
    if (!drawnTree || next === state) return false;
    shapeHistory.record({ key: viewsKey, state });
    setState(next, camera);
    return true;
}

function commitShape(next, camera) {
    return commit(Focus.withShape(state, next), camera);
}

// A step taken while another main tree was drawn (the cursor on an older
// segment) puts back its views in that tree's store, and only its shape here.
function stepShape(step) {
    const entry = drawnTree && shapeHistory[step]({ key: viewsKey, state });
    if (!entry) return false;
    if (entry.key !== viewsKey) {
        KleinUI.store(storeKey(entry.key), Focus.toStorage(entry.state, null, readViews(entry.key)));
    }
    setState(entry.key === viewsKey ? entry.state : Focus.withShape(state, entry.state.shape));
    return true;
}

function setState(next, camera) {
    state = next;
    KleinBanners.hide("deleted");       // its Undo is for the step before this one
    drawShape(camera);
    KleinUI.store(storeKey(viewsKey), Focus.toStorage(state, drawnTree, readViews(viewsKey)));
    const uid = selectedUid();
    if (uid !== null && !Focus.isShown(shownTree, uid)) clearSelection();
    requestRender();
}

// A tree the shape meets for the first time gets the stored shape's state,
// else its first folds.
function drawShape(camera) {
    if (!Focus.knows(state.shape, drawnTree)) {
        const stored = readViews(viewsKey)?.shape;
        state = { ...state, shape: Focus.meet(state.shape, drawnTree, drawnFirstFolds, stored) };
    }
    shownTree = Focus.shown(drawnTree, state.shape);
    hiddenUids = new Set(Focus.hiddenUids(shownTree));
    KleinTree.setShown(shownTree, camera);
    KleinFocusbar.paint({
        key: viewsKey, views: state.views.map((v) => v.name), active: state.active,
        edited: Focus.edited(state, drawnTree, drawnFirstFolds),
        sameAs: Focus.sameAs(state, drawnTree, drawnFirstFolds),
        all: state.active === null && Focus.showsAll(state.shape, drawnTree),
    });
}

// `klein.views.<main tree ID>`: the views, the one chosen and the shape, by
// name path, written on every change. A Delete's banner Undo is Ctrl+Z's.
const storeKey = (key) => `klein.views.${key}`;
const readViews = (key) => Focus.fromStorage(KleinUI.stored(storeKey(key)));
let saved = null;               // the state a Save committed, while its name field is open

// A tree of the same main tree keeps the views.
function drawViews(tree) {
    viewsKey = KleinRecording.treeName(tree);
    const stored = readViews(viewsKey);
    state = { ...state, views: stored?.views || [], active: stored?.active ?? null };
}

const viewActions = {
    choose: (i) => commit(Focus.choose(state, drawnTree, i, drawnFirstFolds), { fit: true }),
    save: () => {
        if (!commit(Focus.save(state, drawnTree))) return;
        saved = state;
        KleinFocusbar.rename(state.active);
    },
    // The name typed after a Save is part of its step.
    rename: (i, name) => {
        const next = Focus.rename(state, i, name);
        if (state !== saved || next === state) commit(next);
        else setState(next);
        saved = null;
    },
    update: () => commit(Focus.update(state, drawnTree)),
    remove: (i) => {
        const name = state.views[i]?.name;
        if (!commit(Focus.remove(state, i, drawnTree))) return;
        KleinBanners.show("deleted", `Deleted ${name}`,
                          { timeout: 6000, action: { label: "Undo", run: () => stepShape("undo") } });
    },
};
KleinFocusbar.connect({ all: showAll, ...viewActions });

const idWhere = (test) => KleinRecording.findNode(drawnTree, test)?.id ?? null;
const idOf = (uid) => idWhere((node) => node.uid === uid);

// S and H: one step each, none on the root. S fits the camera to what is
// left.
function soloNode(uid) {
    const id = idOf(uid);
    return id !== null && commitShape(Focus.solo(state.shape, drawnTree, id), { fit: true });
}

function hideNode(uid) {
    const id = idOf(uid);
    return id !== null && commitShape(Focus.hide(state.shape, drawnTree, id));
}

// In the Timeline view a key's board's node opens too, as the key's row lies
// under it.
function revealNode(uid) {
    const id = idOf(uid);
    if (id !== null) commitShape(Focus.reveal(state.shape, drawnTree, id));
}

function revealBoard(board) {
    const id = idWhere((node) => node.board === board);
    if (id !== null) commitShape(Focus.unfold(Focus.reveal(state.shape, drawnTree, id), [id]));
}

// The same items everywhere, each one step on that node, never the
// selection's; an item that would change nothing is greyed. Another tree's
// node (a Log row of an older tree) keeps the browser's menu.
function nodeMenu(event, { uid = null, seg, pill }) {
    const theirs = seg !== undefined && shownRecording()?.segment(seg)?.layout.id !== drawnTree?.id;
    const group = pill ? KleinRecording.findNode(shownTree, (node) => node.id === pill) : null;
    const id = uid === null || theirs ? null : idOf(uid);
    if (!drawnTree || (group === null && id === null)) return;
    event.preventDefault();
    KleinRail.closePopover();
    KleinFind.closeList();
    const title = id === drawnTree.id ? "The whole tree" : "";
    const changes = (next) => id !== null && next(state.shape, drawnTree, id) !== state.shape;
    KleinMenu.open(event, [
        { label: "Solo", key: "S", title, enabled: changes(Focus.solo), action: () => soloNode(uid) },
        { label: "Hide", key: "H", title, enabled: changes(Focus.hide), action: () => hideNode(uid) },
        ...(group ? [{ label: `Show ${group.count}`, action: () => showHidden(group.members.map((m) => m.id)) }]
            : []),
        { label: "All", rule: true, enabled: !Focus.showsAll(state.shape, drawnTree), action: showAll },
    ]);
}

// See docs/architecture.md, "Selection".
const selection = KleinSelection.create();

function nodeSelection(uid) {
    return { kind: "node", uid };
}

function selectedUid() {
    const sel = selection.get();
    return sel?.kind === "node" ? sel.uid : null;
}

function selected(changed) {
    if (changed) requestRender();
    return changed;
}

// A view opened keeps the selection and brings it into view
// (docs/ui-rules.md §5.8).
function revealSelection(v) {
    const sel = selection.get();
    if (v === "timeline") KleinTimeline.reveal(sel);
    else if (sel?.kind === "node") KleinTree.reveal(sel.uid);
}

// A click remembers what it replaced, for its double-click; a search's
// commit (`reveal`) reveals it even when it was already selected.
function selectNode(uid, { click = false, reveal = false } = {}) {
    const sel = nodeSelection(uid);
    if (selected(click ? selection.click(sel) : selection.select(sel)) || reveal) {
        revealNode(uid);
        revealSelection(KleinRail.view());
    }
}

// In the Timeline view its row is revealed (its board's node unfolded); on
// the canvas nothing unfolds (rules §5.3).
function selectKey(board, key, { click = false } = {}) {
    const sel = { kind: "key", board, key };
    const changed = selected(click ? selection.click(sel) : selection.select(sel));
    if (changed && KleinRail.view() === "timeline") {
        revealBoard(board);
        KleinTimeline.reveal(sel);
    }
    return changed;
}

// `seg`: a node of that segment's tree (selectIn).
function select(sel, opts) {
    if (sel.kind === "key") selectKey(sel.board, sel.key, opts);
    else if (sel.seg !== undefined) selectIn(sel.seg, sel.uid);
    else selectNode(sel.uid, opts);
}

// One set for every view that selects (`from` names it). A hover outlines
// the node where the pointer isn't (rules §4, "Hover"); another tree's node
// outlines nothing.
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

function keyLinks(sel) {
    if (sel?.kind !== "key") return null;
    const { writers, readers } = KleinBlackboard.keyInfo(sel.board, sel.key);
    return { writers: new Set(writers.map((n) => n.uid)), readers: new Set(readers.map((n) => n.uid)) };
}

function clearSelection() {
    return selected(selection.clear());
}

// When that segment runs another tree than the one drawn, the selection
// waits for the next render to draw it (a new tree drops the selection).
function selectIn(segId, uid) {
    const seg = shownRecording()?.segment(segId);
    if (seg && seg.layout.id !== drawnTree?.id) selection.defer(nodeSelection(uid));
    else selectNode(uid);
}

// [ and ]: paused at the selection's previous or next change in the shown
// segment.
function stepChange(dir) {
    const rec = shownRecording();
    const pos = rec && displaySource === "recording"
        && KleinCursor.cursorPos(clock, performance.now(), rec);
    const target = KleinCursor.changeSteps(rec, selection.get(), pos)[dir < 0 ? 0 : 1];
    if (!target) return false;
    seek(target);
    return true;
}

// Only a press that acted is preventDefaulted: a key with nothing to do is
// left to the browser. Esc steps back one thing a press, the first that acts.
const escapeSteps = [
    () => KleinMenu.close() || KleinRail.closePopover() || KleinFind.closeList(),
    KleinFind.clear,
    clearSelection,
    KleinBar.actions.live,
];

function fitAll() {
    return KleinRail.view() === "timeline" ? KleinWindow.fit() : KleinTree.actions.fit();
}

const keyActions = {
    ...KleinBar.actions, ...KleinTree.actions, ...KleinFind.actions, fit: fitAll,
    back: () => escapeSteps.some((step) => step()),
    previousChange: () => stepChange(-1), nextChange: () => stepChange(1),
    treeView: () => KleinRail.setView("tree"), timelineView: () => KleinRail.setView("timeline"),
    keySheet: () => KleinRail.togglePopover("keys"), blackboard: KleinRail.togglePanel,
    undo: () => stepShape("undo"), redo: () => stepShape("redo"),
    solo: () => selectedUid() !== null && soloNode(selectedUid()),
    hide: () => selectedUid() !== null && hideNode(selectedUid()),
};

window.addEventListener("keydown", (event) => {
    if (KleinMenu.key(event)) {
        event.preventDefault();
        return;
    }
    const action = KleinKeys.resolve(
        { key: event.key, shift: event.shiftKey, ctrl: event.ctrlKey, meta: event.metaKey,
          alt: event.altKey, altGraph: event.getModifierState("AltGraph") },
        { focus: KleinUI.focusKind(event.target) });
    if (action && keyActions[action]()) event.preventDefault();
});

const { frames } = KleinFrames;

// The canvas's painter, as a binding a test can swap (Page globals).
let paintStatus = KleinTree.paintStatus;

// Node ids are generation-prefixed, so within one klein an equal root id is
// the same tree. A restarted klein counts generations from 1 again, so a
// reconnect also compares the JSON (sameTree).
let drawnTree = null;
let drawnTreeJson = null;
let displaySource = "frames";
let renderQueued = false;
let boardsDirty = false;
let boardsLive = true;          // the board panel last showed live values
let boardsPainted = null;       // the board panel's last paint: {t, marked} (KleinView.marksAgeOut)
let boardPaints = 0;            // the board panel's paints so far (for the tests)
let offlineTick = null;

// V's nodes in the zoomed-in strip's window. Null without a recording: the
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

let searchNodes = [];

function showTree(treeData) {
    drawnTree = treeData;
    drawnTreeJson = JSON.stringify(treeData);
    selection.clear();
    KleinBanners.hide("deleted");
    const root = KleinTree.show(treeData);
    searchNodes = KleinRecording.searchNodes(treeData);
    KleinBlackboard.show(root);
    drawnFirstFolds = KleinTree.firstFolds(treeData);
    drawViews(treeData);
    drawShape({ fit: true });
    boardsDirty = true;
    boardsPainted = null;       // its rows are gone, and their marks with them
}

// Another tree drawn live (a robot that loaded it, or a restarted klein's)
// starts the shape and its undo steps afresh; the cursor drawing an older
// segment's tree changes neither.
let liveTreeJson = null;
function arrived(tree) {
    const json = JSON.stringify(tree);
    if (json === liveTreeJson) return;
    liveTreeJson = json;
    state = { ...state, shape: Focus.empty() };
    shapeHistory.clear();
}

// A reconnect re-sends everything, maybe from a restarted klein: the same id
// and JSON keeps the reader's folds and camera.
function sameTree(tree) {
    if (tree === drawnTree) return true;
    if (tree.id !== drawnTree?.id || JSON.stringify(tree) !== drawnTreeJson) return false;
    drawnTree = tree;           // the same tree, sent again
    return true;
}

// Also run at once on a change of view (KleinRail.onView).
function render() {
    const rec = shownRecording();
    const online = KleinConnection.online();
    KleinRecorder.show(rec, recordingSupport, online, KleinConnection.saves());
    const view = KleinView.frame({ rec, clock, nowMs: performance.now(), frames,
                                   support: recordingSupport, online });
    clock = view.clock;
    if (view.evicted) {             // say so, rather than jump silently
        KleinBanners.show("evicted", KleinWords.evictedNote(rec), { kind: "info", timeout: 6000 });
    }
    if (view.playing) requestRender({ boards: true });     // playing moves on every frame
    if (view.source !== displaySource) boardsDirty = true;
    displaySource = view.source;
    // Away from live nothing spins; an opened file has no robot by design:
    // offline, but not stale.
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
    drawTree(view);
    KleinLog.update(view.pos && rec, view.pos, selectedUid(), hiddenUids);
    KleinConnection.paintWaiting(Boolean(shownTree), rec);
    KleinTimeline.update(shownRec, view.pos, shownTree, {
        mode: view.mode, status: view.status, statusKey: view.pos ? `${view.pos.seg}:${view.pos.seq}` : "",
        selection: sel, links, query: KleinFind.query(),
    });
    for (const strip of Object.values(strips)) strip.update(shownRec, view.pos, context);
    if (!shownTree) return;

    KleinTreemap.update(shownTree, {
        status: view.status, selected: selectedUid(), links, query: KleinFind.query(),
        orientation: KleinSettings.treeLayout(),
    });
    paintStatus(view.status);
    paintSearch(view);
    paintSelection(view);
    if (boardsDirty || KleinView.marksAgeOut(boardsPainted, view.t)) paintBoards(view);
}

// Offline, the time since the robot was last seen (µs): both strips run on
// to now, so a render follows every second.
function barContext(view) {
    const offline = view.mode === "offline";
    clearTimeout(offlineTick);
    offlineTick = offline ? setTimeout(() => requestRender(), 1000) : null;
    return { mode: view.mode, offline: offline ? KleinConnection.offlineFor() : 0, fails: view.fails,
             at: view.failAt };
}

// A failure's node that waited for its tree is selected once it is drawn;
// a deferred selection lasts one render.
function drawTree({ tree, viewingPast }) {
    const deferred = selection.takeDeferred();
    if (!tree || sameTree(tree)) return;
    if (!viewingPast) arrived(tree);
    showTree(tree);
    if (deferred) selectNode(deferred.uid);
}

// A window the reader moves repaints the inspector at once, with no frame to
// wait for (an opened file, a paused robot gone quiet).
let selectionView = null;
KleinWindow.onMove(() => selectionView && KleinInspector.show(inspected(selection.get(), selectionView)));
function paintSelection(view) {
    selectionView = view;
    const sel = selection.get();
    KleinTree.paintSelection(selectedUid());
    KleinBlackboard.paintSelection(sel);
    KleinInspector.show(inspected(sel, view));
}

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

function inspected(sel, view) {
    const node = sel?.kind === "node" && KleinTree.nodeByUid(sel.uid);
    if (!node && sel?.kind !== "key") return null;
    const rec = shownRecording();
    const pos = view.source === "recording" ? view.pos : null;
    const { t0, t1 } = pos ? KleinWindow.get() : {};
    const world = { rec, pos, t0, t1, boards: KleinView.boardsAt(view, frames), status: view.status };
    const steps = KleinCursor.changeSteps(rec, sel, pos).map((target) => target !== null);
    const subject = node
        ? { kind: "node", data: node.data, steps,
            path: node.ancestors().slice(1).reverse().map((a) => ({ uid: a.data.uid, name: a.data.name })) }
        : { kind: "key", board: sel.board, key: sel.key, steps, ...KleinBlackboard.keyInfo(sel.board, sel.key) };
    return { world, subject };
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

// For the test harness (BrowserProbe): `displayed` is the state last painted.
function kleinDebug() {
    const rec = shownRecording();
    return { ...(rec ? KleinRecording.describe(rec) : {}),
             displaySource, displayed: KleinTree.displayed() };
}

// Whether a recording frame can change the boards shown. A head or a gap
// can't; nor can eviction while live, which keeps each key's newest value,
// but in the past it may move the blackboard's start past the cursor.
function changesBoards(type) {
    if (type === "head" || type === "gap") return false;
    return type !== "evict" || clock.mode !== "live";
}

// An opened file opens at its start, paused, ▶ ready (docs/ui-rules.md
// §7.10). Once per session (joinSession): a reconnect keeps the moment shown.
let fileOpened = false;
function openFileAtStart() {
    const rec = shownRecording();
    if (fileOpened || rec?.source !== "file" || rec.head === null || rec.tMin === null) return;
    fileOpened = true;
    KleinLog.setFollow(false);
    seek(KleinCursor.pauseAt(rec, rec.tMin));
}

// The gateway session the cursor belongs to (a `rec` frame's): a
// restarted gateway's starts over, so a paused cursor would name another
// event there. It goes live, and an opened file opens at its start again.
let session = null;
function joinSession(id) {
    if (id === session) return;
    if (session !== null) {
        KleinLog.setFollow(true);
        clock = KleinCursor.live();
        fileOpened = false;
    }
    session = id;
}

// One JSON frame from klein (docs/protocol.md lists them).
function onGatewayMessage(message) {
    if (recordingStore.ingest(message)) {
        if (message.type === "rec") joinSession(message.session);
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

// A reconnect drops the old copy and klein re-sends everything; the first
// tree redraws the canvas only if it is another tree (sameTree).
KleinConnection.open({
    opened: () => {
        KleinFrames.clear();
        recordingStore.reset();
    },
    records: (buffer) => {
        recordingStore.ingest(buffer);
        requestRender();
    },
    message: (message) => onGatewayMessage(message),
});

// All with the camera left as it is; how many folds there were. The tests
// open a tree with it.
function unfoldAll() {
    const folded = KleinRecording.foldedIds(shownTree);
    showAll({});
    return folded.length;
}

// The UI tests and BrowserProbe (tests/harness/probes/) drive the page by
// name, so those names go on window here, and only here. Variables are
// accessors, so a read is current; a test can swap render, requestRender,
// showTree or paintStatus, and app.js's own calls use the new one.
Object.assign(window, {
    KleinRenderers, KleinRecording, KleinCursor, KleinWindow, KleinView, KleinUI, KleinTree,
    KleinBlackboard, KleinLog, KleinBar, KleinTimeline, KleinTreemap, KleinRail, KleinSettings,
    KleinRecorder, KleinFormat, KleinFind, KleinSplits,
    kleinDebug, recordingStore, shownRecording, seek, frames, frameTrack: KleinFrames.track,
    onGatewayMessage, strips,
    selectNode: (uid) => selectNode(uid), clearSelection, fold, unfoldAll,
    banners: KleinBanners.banners, showBanner: KleinBanners.show, hideBanner: KleinBanners.hide,
    sidebarWidth: KleinSplits.sidebarWidth,
    svg: KleinCamera.svg, zoomBehavior: KleinCamera.zoomBehavior,
    visibleViewport: KleinCamera.viewport, runningFrontier: KleinTree.runningFrontier,
    bbGroupEls: KleinBlackboard.bbGroupEls, bbGroupOpen: KleinBlackboard.bbGroupOpen,
    renderBlackboards: KleinBlackboard.render, resetBlackboards: KleinBlackboard.reset,
});
Object.defineProperties(window, {
    clock: { get: () => clock },
    selection: { get: () => selection.get() },
    rootNodeSnapshot: { get: () => KleinTree.hierarchy() },
    shownTree: { get: () => shownTree },
    renderQueued: { get: () => renderQueued },
    boardPaints: { get: () => boardPaints },
    recordingSupport: { get: () => recordingSupport, set: (v) => { recordingSupport = v; } },
    render: { get: () => render, set: (f) => { render = f; } },
    requestRender: { get: () => requestRender, set: (f) => { requestRender = f; } },
    showTree: { get: () => showTree, set: (f) => { showTree = f; } },
    paintStatus: { get: () => paintStatus, set: (f) => { paintStatus = f; } },
});

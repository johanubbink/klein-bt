// app.js — the dashboard's entry point and composition root: index.html loads
// it as a module, and it imports the rest and connects their hooks. It hands
// klein's frames to the recording's mirror and the latest frames, and holds
// the one render path (KleinView.frame decides what a render shows; the
// tree canvas, the blackboard panel, the inspector, the bar, the recorder,
// the Timeline and the two overview strips paint it), the shared cursor,
// the one selection (selection.js) and how it is revealed, what the tree
// shows (focus.js's shape: the folds and the hides) with its undo
// (history.js) and the actions that change it, the node menu (menu.js),
// the one key listener (keys.js names a press's action), and the page
// globals the tests use. Where the frames come from (the WebSocket, or a recorded stream), the
// links' state and the waiting line are connection.js's; the banners
// banners.js's; the sidebar's pane splits.js's.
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
import * as KleinFind from "./find.js";
import * as KleinSplits from "./splits.js";
import * as KleinFocusbar from "./focusbar.js";
import * as KleinMenu from "./menu.js";
import * as Focus from "./focus.js";
import * as History from "./history.js";

// Whether klein records this robot ("on", "off", "unsupported"), or shows an
// opened file with no robot ("file"), from the `robot`
// frame: the recorder says so, and an ended segment gives way to the
// status frames once klein says the robot is back but can't record. Null
// until klein has said.
let recordingSupport = null;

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
KleinRail.connect({ togglePanel: KleinSplits.toggleSidebar });
// The sidebar resized or folded: the canvas changed width with it. A fold
// nudges the view by half the change, so the tree stays centred in the
// space that is actually visible.
KleinSplits.connect({
    resized: () => requestRender(),
    folded: (delta) => KleinTree.hierarchy() && KleinCamera.nudge(delta / 2),
});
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
// writer, a reader, its path). What the tree shows is one shape (below):
// the canvas, the Timeline's rows and the tree map fold through it (fold,
// by layout id), and their pills show what they hide through it
// (showHidden, the layout ids), each one step. Each of them, and the
// search's results, opens a node's or a pill's menu on a right-click
// (nodeMenu).
const fold = (id) => commitShape(Focus.fold(state.shape, drawnTree, id));
const showHidden = (ids) => commitShape(Focus.show(state.shape, ids), { bring: ids });
const showAll = () => commit(Focus.withShape(state, Focus.all(state.shape, drawnTree), null), { fit: true });
const menu = nodeMenu;
KleinTimeline.connect({ seek, ...gestures("timeline"), fold, showHidden, menu });
KleinTreemap.connect({ ...gestures("treemap"), fold, showHidden, menu });
KleinLog.connect({ ...gestures("log"), pick: KleinBar.goTo, menu });
// The canvas asks whether it is the view shown (F moves its camera only
// then), scrolls the Timeline on F, tells the blackboard panel when its
// cards move or are hovered (the panel's outlines are on them), asks what
// the drawn tree has run in the recording, folds (a toggle, a
// double-click), folds to what ran (V: one step, the camera refit once)
// and shows a pill's nodes (the camera brings them in if they are out of
// view), and hands over the selection's gestures. The camera keeps right
// of the sidebar and left of the inspector; its ⤢ button is R's fit.
KleinCamera.connect({
    sidebarWidth: KleinSplits.sidebarWidth, rightInset: () => (selection.get() ? KleinInspector.width() : 0),
    fit: KleinTree.actions.fit,
});
KleinTree.connect({
    canvasShown: () => KleinRail.view() === "tree", revealRows: KleinTimeline.revealRows,
    cardsMoved: KleinBlackboard.cardsMoved, cardHovered: KleinBlackboard.linkCardRows,
    ran: () => ranInWindow(), fold, showHidden, menu,
    whatRan: (ran) => commitShape(Focus.whatRan(state.shape, drawnTree, ran), { fit: true }),
    ...gestures("tree"),
});
KleinBlackboard.connect({ ...gestures("blackboard"), cards: KleinTree.cards, shownCard: KleinTree.shownCard,
                          frameTrack: KleinFrames.track });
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
    menu,
});
KleinInspector.connect({
    ...gestures("inspector"), step: (dir) => stepChange(dir),
    seekTo: (t) => shownRecording() && seek(KleinCursor.pauseAt(shownRecording(), t)),
    openView: KleinRail.setView, view: KleinRail.view, solo: soloNode, hide: hideNode,
});

// ------------------------------------------------------------------ //
// What the tree shows — one state (focus.js), held like the selection
// ------------------------------------------------------------------ //
// The shape (which nodes are folded and which hidden) and the saved views
// of the drawn tree's main tree, with the one chosen: the canvas, the
// Timeline's rows and the tree map draw the shown tree made from the shape
// (Focus.shown), and the Log leaves out the rows of the nodes its pills
// hide, in the drawn tree's segments. Every action that changes the state
// is one commit(): one undo step (none when it changes nothing), drawn at
// once, stored, and a selected node it folds away or hides is selected no
// more. Undo and redo step through those; the selection, the time and the
// camera are not in them. A different tree arriving live starts afresh
// (drawTree); the cursor drawing an older segment's tree keeps the steps,
// and each tree's nodes their state.
// See docs/architecture.md, "What the tree shows" and "Saved views".
let state = { shape: Focus.empty(), views: [], active: null };
const shapeHistory = History.create();     // {key, state}: the main tree's key the views were of
let shownTree = null;           // Focus.shown(drawnTree, state.shape): what every view draws
let hiddenUids = new Set();     // the uids its pills hide: the Log leaves their rows out
let viewsKey = null;            // the drawn tree's main tree, which the views are saved for
let drawnFirstFolds = [];       // the drawn tree's first folds (KleinTree.firstFolds)

// An action's new state: one undo step, unless it is the state already (a
// fold that is open, V twice, S twice, a reveal of a shown node).
// `camera`: KleinTree.setShown's ({fit, bring}).
function commit(next, camera) {
    if (!drawnTree || next === state) return false;
    shapeHistory.record({ key: viewsKey, state });
    setState(next, camera);
    return true;
}

// An action's new shape, the views as they are.
function commitShape(next, camera) {
    return commit(Focus.withShape(state, next), camera);
}

// Ctrl+Z ("undo") and Shift+Ctrl+Z or Ctrl+Y ("redo"): the state a step
// back or forth; whether there was one. A step taken while another main
// tree was drawn (the cursor on an older segment) puts back its views
// there, in that tree's store, and only its shape here.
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

// The drawn tree as the shape shows it, onto the canvas and the strip
// (the Timeline view draws it on the next render). A tree the shape meets for
// the first time gets the stored shape's state, else its first folds.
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

// ------------------------------------------------------------------ //
// Saved views — per main tree, in localStorage
// ------------------------------------------------------------------ //
// `klein.views.<main tree ID>`: the views, the one chosen and the shape,
// by name path (Focus.toStorage), written on every change, read when a
// tree is drawn (live or by the cursor, which only reads). A view is chosen
// as one step; Save and the name typed in its field are one step; Delete
// says so in a banner whose Undo is Ctrl+Z's, until the next change or tree.
const storeKey = (key) => `klein.views.${key}`;
const readViews = (key) => Focus.fromStorage(KleinUI.stored(storeKey(key)));
let saved = null;               // the state a Save committed, while its name field is open

// The drawn tree's main tree, its views read (a tree of the same one keeps
// them).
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
// The views strip: All (every node shown, every fold open), a saved view
// chosen, Save, a view renamed, updated or deleted, each one step.
KleinFocusbar.connect({ all: showAll, ...viewActions });

// The first node of `tree` (the drawn tree, or the shown one) that passes
// `test`, or null.
function nodeWhere(tree, test) {
    let found = null;
    if (tree) KleinRecording.eachNode(tree, (node) => { if (found === null && test(node)) found = node; });
    return found;
}

// The layout id of the drawn tree's first node that passes `test`, or null.
const idWhere = (test) => nodeWhere(drawnTree, test)?.id ?? null;
const idOf = (uid) => idWhere((node) => node.uid === uid);

// S and H (the keys, the inspector's buttons) on the node `uid`: one step
// each, none on the root; whether it changed anything. S fits the camera
// to what is left.
function soloNode(uid) {
    const id = idOf(uid);
    return id !== null && commitShape(Focus.solo(state.shape, drawnTree, id), { fit: true });
}

function hideNode(uid) {
    const id = idOf(uid);
    return id !== null && commitShape(Focus.hide(state.shape, drawnTree, id));
}

// Selecting a node shows it and opens the folds above it; in the Timeline
// view a key's board's node opens too, as the key's row lies under it. One
// step.
function revealNode(uid) {
    const id = idOf(uid);
    if (id !== null) commitShape(Focus.reveal(state.shape, drawnTree, id));
}

function revealBoard(board) {
    const id = idWhere((node) => node.board === board);
    if (id !== null) commitShape(Focus.unfold(Focus.reveal(state.shape, drawnTree, id), [id]));
}

// The node menu (menu.js): a right-click on a node ({uid}: its card, its
// Timeline row, its dot on the tree map, its Log row, with `seg`, or its
// search result) or on a pill ({pill}: its id; on the canvas, its Timeline
// row, the tree map). The same items everywhere, each one step on that
// node, never the selection's: Solo (S), Hide (H), a pill's Show N (its
// click), then All; an item that would change nothing is greyed (Solo and
// Hide on the root, "The whole tree"; on a pill; Solo on a node soloed
// already). While it is open S and H are its rows'. Another tree's node (a
// Log row of an older tree) keeps the browser's menu.
function nodeMenu(event, { uid = null, seg, pill }) {
    const theirs = seg !== undefined && shownRecording()?.segment(seg)?.layout.id !== drawnTree?.id;
    const group = pill ? nodeWhere(shownTree, (node) => node.id === pill) : null;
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

// ------------------------------------------------------------------ //
// The selection — one, shared by every view (selection.js)
// ------------------------------------------------------------------ //
// Nothing, a node or a key. A card's click selects its node, a key row's
// its key; a click on the background, ✕ or Esc clears it, a double-click
// puts back what its first click replaced; a new tree drops it (showTree),
// and so does a fold or a hide that hides its node (setShape). Selecting a
// node reveals it: it shows, its folded ancestors unfold (revealNode, one
// step) and the camera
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
// keeps the selection, the cursor and the folds, and brings the selection
// into it: a node's card, or its row or a key's (docs/ui-rules.md §5.8).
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
        revealNode(uid);
        revealSelection(KleinRail.view());
    }
}

// Select a key; in the Timeline view its row is revealed (its board's node
// unfolded), while on the canvas nothing unfolds (rules §5.3).
function selectKey(board, key, { click = false } = {}) {
    const sel = { kind: "key", board, key };
    const changed = selected(click ? selection.click(sel) : selection.select(sel));
    if (changed && KleinRail.view() === "timeline") {
        revealBoard(board);
        KleinTimeline.reveal(sel);
    }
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
// Esc steps back one thing a press, the first step that acts: close the
// node menu (menu.js), the open popover or sheet (rail.js) or the search
// list; clear the search and leave its field (find.js); clear the
// selection; go live.
const escapeSteps = [
    () => KleinMenu.close() || KleinRail.closePopover() || KleinFind.closeList(),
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
    undo: () => stepShape("undo"), redo: () => stepShape("redo"),
    solo: () => selectedUid() !== null && soloNode(selectedUid()),
    hide: () => selectedUid() !== null && hideNode(selectedUid()),
};

// The node menu open, its keys are its own (S and H act on its node), and
// any other key closes it first (KleinMenu.key).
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
// on it, then the cards as the shape shows them, and the camera. The
// selection goes: its node belonged to the old tree.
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

// The last tree drawn live, as JSON. Another one drawn live is a tree that
// arrived (a robot that loaded it, or a restarted klein's): the shape and
// its undo steps start afresh, as they named the trees before it (the
// stored shape gives its nodes theirs). The cursor on an older segment
// draws its tree in the past, and changes neither.
let liveTreeJson = null;
function arrived(tree) {
    const json = JSON.stringify(tree);
    if (json === liveTreeJson) return;
    liveTreeJson = json;
    state = { ...state, shape: Focus.empty() };
    shapeHistory.clear();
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
    // The bar's mode: the past's accent edge (canvas.css). Away from live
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
    drawTree(view);
    KleinLog.update(view.pos && rec, view.pos, selectedUid(), hiddenUids);
    KleinConnection.paintWaiting(Boolean(shownTree), rec);
    // What the Timeline's window shows, and the strips.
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

// The frame's tree, drawn if it is not the one on the canvas (live, maybe
// one that arrived); then a failure's node that waited for it is selected
// (selection.defer). A deferred selection lasts one render.
function drawTree({ tree, viewingPast }) {
    const deferred = selection.takeDeferred();
    if (!tree || sameTree(tree)) return;
    if (!viewingPast) arrived(tree);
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

// klein's frames (connection.js): binary frames are the
// recording's records; a reconnect drops the old copy and re-sends
// everything, and the first tree it names redraws the canvas only if it is
// another tree (sameTree).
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

// Every node of the drawn tree shown and every fold opened, nested ones
// included, as one step (All); how many folds there were. The tests open a
// tree with it (Page globals).
function unfoldAll() {
    const folded = KleinRecording.foldedIds(shownTree);
    if (drawnTree) commit(Focus.withShape(state, Focus.all(state.shape, drawnTree), null));
    return folded.length;
}

// ------------------------------------------------------------------ //
// Page globals, for the tests
// ------------------------------------------------------------------ //
// The modules share nothing through window. The UI tests, BrowserProbe
// (tests/harness/probes/) run code in the page that reads and
// drives the dashboard by name, so those names go on window here, and only
// here: the modules as app.js imports them, a few of their functions, and
// app.js's own state and functions. Variables are accessors, so a read is
// current. A test can set recordingSupport and swap render, requestRender,
// showTree or paintStatus: app.js's own calls use the new one from then on.
// strips are the two overview strips (bar, zoomed), each with its debug().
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

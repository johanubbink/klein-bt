// app.js — the dashboard's entry point and composition root: index.html loads
// it as a module, and it imports the rest and connects their hooks. It holds
// the WebSocket, the one render path (KleinView.frame decides what a render
// shows; the tree canvas, the blackboard panel, the inspector, the bar,
// the recorder, the Timeline and the two overview strips paint it), the
// failures it passes them, the one selection,
// the two links' state, the canvas's waiting line and the banners, the
// sidebar's pane, the views (rail.js
// keeps which one is shown; opening one keeps the selection in view), the
// one key listener (keys.js names a press's action), and the page globals
// the tests and scripts use.
// See docs/architecture.md.

import * as KleinRenderers from "./renderers.js";
import * as KleinRecording from "./recording.js";
import * as KleinCursor from "./cursor.js";
import * as KleinWindow from "./window.js";
import * as KleinView from "./view.js";
import * as KleinUI from "./ui.js";
import * as KleinFormat from "./format.js";
import * as KleinRecorder from "./recorder.js";
import * as KleinIcons from "./icons.js";
import * as KleinLog from "./log.js";
import * as KleinTransport from "./transport.js";
import * as KleinTimeline from "./timeline.js";
import * as KleinOverview from "./overview.js";
import * as KleinTree from "./tree.js";
import * as KleinCamera from "./camera.js";
import * as KleinBlackboard from "./blackboard.js";
import * as KleinKeys from "./keys.js";
import * as KleinSelection from "./selection.js";
import * as KleinInspector from "./inspector.js";
import * as KleinRail from "./rail.js";

// The dashboard depends on two links: browser <-> klein (this WebSocket)
// and klein <-> robot (reported by klein, with the robot's address). Either
// down is the bar's Offline (KleinView.frame's mode), its word's tooltip
// saying which, and its clock counting from offlineSince.
let gatewayConnected = false;
let robotConnected = false;
let robotDetail = "Connecting to klein gateway…";
let robotEndpoint = "";
let offlineSince = performance.now();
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
// §6.5), as does a double-click on its edge. See docs/architecture.md,
// "The sidebar".
const sidebar = document.getElementById("sidebar");
const SIDEBAR_DEFAULT = 320;                // px
const SIDEBAR_MIN = 200;                    // px; at most half the window

// The rail's width (--rail), left of everything.
const RAIL = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--rail"));

// Right is wider. Resized or folded, the canvas changed width with it, so
// a render follows.
const sidebarPane = KleinUI.pane({
    el: sidebar, handle: document.getElementById("sidebar-handle"),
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
// Banners — one stack along the top of the canvas
// ------------------------------------------------------------------ //
// Only for a one-off event that needs a reaction (docs/ui-rules.md §8.3):
// a persistent state, such as a link down, is the bar's mode. One line
// each, with a dismiss ✕. A banner is addressed by a stable `key`, so
// repeated news about the same thing replaces it instead of piling up, and
// any caller can take its own message down without knowing what else is on
// screen. `kind` picks the dot colour and the sort order (see .banner.* in
// styles.css); `timeout` makes it clear itself. A new kind of message costs
// one showBanner() call.
const bannerStack = document.getElementById("banner-stack");
const BANNER_FADE_MS = 450;     // must match the .banner.leaving transition
const banners = new Map();      // key -> { el, text, timers }

function showBanner(key, text, { kind = "info", timeout = 0 } = {}) {
    let entry = banners.get(key);
    if (!entry) {
        const el = bannerStack.appendChild(document.createElement("div"));
        el.dataset.key = key;
        const textEl = el.appendChild(document.createElement("span"));
        textEl.className = "banner-text";
        const dismiss = el.appendChild(document.createElement("button"));
        dismiss.type = "button";
        dismiss.className = "icon-button banner-dismiss";
        dismiss.setAttribute("aria-label", "Dismiss");
        dismiss.title = "Dismiss";
        dismiss.innerHTML = KleinIcons.icon("x");
        dismiss.addEventListener("click", () => hideBanner(key));
        entry = { el, text: textEl, timers: [] };
        banners.set(key, entry);
    }
    entry.timers.forEach(clearTimeout);     // a repeat restarts the clock
    entry.timers = [];
    // Assigning the same className is a no-op, so a banner that is merely
    // re-asserted does not replay its entry animation.
    const className = `banner ${kind}`;
    if (entry.el.className !== className) entry.el.className = className;
    if (entry.text.textContent !== text) entry.text.textContent = text;
    entry.text.title = text;                // the whole of a line cut short
    if (timeout > 0) {
        // Removed in two steps: the element has to leave the flex stack to
        // avoid holding a gap open, and that cannot be transitioned — so it
        // fades under .leaving first, then goes.
        entry.timers.push(setTimeout(() => {
            entry.el.classList.add("leaving");
            entry.timers.push(setTimeout(() => hideBanner(key), BANNER_FADE_MS));
        }, timeout));
    }
}

function hideBanner(key) {
    const entry = banners.get(key);
    if (!entry) return;
    entry.timers.forEach(clearTimeout);
    entry.el.remove();
    banners.delete(key);
}

// Whether telemetry arrives: klein and the robot both reachable.
function online() {
    return gatewayConnected && robotConnected;
}

// After either link changed: when it went down (the offline clock counts
// from then), the RUNNING pulse frozen whenever telemetry has stopped
// arriving (body.telemetry-stale in styles.css), and a render for the bar.
function updateConnectionUI() {
    const stale = !online();
    if (stale && !document.body.classList.contains("telemetry-stale")) {
        offlineSince = performance.now();
    }
    document.body.classList.toggle("telemetry-stale", stale);
    requestRender();
}

// The connection in words, the mode word's tooltip.
function connectionDetail() {
    return gatewayConnected ? robotDetail : "klein gateway offline — reconnecting…";
}

// Until a tree is drawn, the canvas's one muted line (docs/ui-rules.md
// §8.1): what it waits for, and where.
const waiting = document.getElementById("canvas-waiting");
function paintWaiting(rec) {
    waiting.hidden = Boolean(KleinTree.hierarchy()) || rec?.source === "file";
    if (waiting.hidden) return;
    const text = !gatewayConnected ? `Waiting for klein · ${location.host}`
        : robotEndpoint ? `Waiting for robot · ${robotEndpoint}` : "Waiting for robot";
    if (waiting.textContent !== text) waiting.textContent = text;
}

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
KleinRecorder.connect({ showBanner });
KleinRail.connect({
    openView: (v) => openView(v), togglePanel: () => sidebarPane.toggle(),
    layout: (v) => KleinTree.setOrientation(v),
});
KleinTree.setOrientation(KleinRail.treeLayout());
// A view shown is painted at once: a render already asked for stays
// queued, so playing still renders once a frame.
KleinRail.onView(() => render());
// The two overview strips (overview.js): the bar's, zoomed out to
// everything kept, and the zoomed-in one above it in the Tree view. A
// pin's click goes to its failure as Shift+arrows do.
const strips = {
    bar: KleinOverview.create(document.getElementById("overview")),
    zoomed: KleinOverview.create(document.getElementById("zoomed"), { zoomed: true }),
};
for (const strip of Object.values(strips)) {
    strip.connect({ seek, failure: (f) => KleinTransport.goToFailure(f) });
}
KleinTransport.connect({ seek, selectFailing: (f) => selectFailing(f) });
KleinTimeline.connect({
    seek,
    toggleFold: (id) => { const d = KleinTree.nodeById(id); if (d) KleinTree.toggleFold(d); },
});
// The canvas asks for a render after a fold, whether it is the view shown
// (F moves its camera only then), scrolls the Timeline on F, tells
// the blackboard panel when its cards move or are hovered (the panel's
// outlines are on them), asks what the drawn tree has run in the recording
// (V), and hands over the selection's gestures. The camera keeps right of
// the sidebar and left of the inspector.
KleinCamera.connect({
    sidebarWidth, rightInset: () => (selection.get() ? KleinInspector.width() : 0),
});
KleinTree.connect({
    requestRender: () => requestRender(), canvasShown: () => KleinRail.view() === "tree",
    revealRows: KleinTimeline.revealRows,
    cardsMoved: KleinBlackboard.cardsMoved, cardHovered: KleinBlackboard.linkCardRows,
    ran: () => ranInWindow(),
    cardClicked: (uid) => selectNode(uid, { click: true }),
    restoreSelection: () => selected(selection.restore()),
    backgroundClicked: () => clearSelection(),
});
KleinInspector.connect({
    select: (uid) => selectNode(uid),
    close: () => clearSelection(), step: (dir) => stepChange(dir),
    openView: (v) => openView(v), view: () => KleinRail.view(),
});

// ------------------------------------------------------------------ //
// Views — Tree and Timeline (rail.js), each keeping the selection in view
// ------------------------------------------------------------------ //
// A rail icon, the inspector's other-view button and 1 / 2 open a view:
// the selection and the cursor stay, and the selected node is brought into
// the new view, its card or its row (docs/ui-rules.md §5.8). Says whether
// the view changed.
function openView(v) {
    if (!KleinRail.setView(v)) return false;
    const node = KleinTree.nodeByUid(selectedUid());
    if (node && v === "timeline") KleinTimeline.revealRows([node.data.id]);
    else if (node) KleinTree.reveal(node.data.uid);
    return true;
}

// ------------------------------------------------------------------ //
// The selection — one, shared by every view (selection.js)
// ------------------------------------------------------------------ //
// Nothing, a node or (later) a key. A card's click selects its node, a
// click on the background, ✕ or Esc clears it, a double-click puts back
// what its first click replaced; a new tree drops it (showTree). Selecting
// a node reveals it: its folded ancestors unfold and the camera moves only
// if its card is out of view (KleinTree.reveal), with the inspector's inset
// already counted. Every change asks for a render, which paints it
// (paintSelection). See docs/architecture.md, "Selection".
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

// Select a node and, if that changed the selection, reveal it, once. A
// card's click (`click`) remembers what it replaced, for its double-click.
function selectNode(uid, { click = false } = {}) {
    const sel = nodeSelection(uid);
    if (selected(click ? selection.click(sel) : selection.select(sel))) KleinTree.reveal(uid);
}

function clearSelection() {
    return selected(selection.clear());
}

// A failure's node (Shift+arrows, a pin): selected now, or, when the
// failure is in another tree run than the one drawn, once the next render
// has drawn its tree (a new tree drops the selection).
let selectAfterTree = null;
function selectFailing(f) {
    const seg = shownRecording()?.segment(f.segId);
    if (seg && seg.layout.id !== drawnTree?.id) selectAfterTree = f.uid;
    else selectNode(f.uid);
}

// [ and ]: the cursor to the selected node's previous (dir -1) or next (+1)
// change in the shown segment, paused there. Nothing to do without a
// selected node or a recording shown, or with no change that way.
function stepChange(dir) {
    const rec = shownRecording();
    const pos = rec && displaySource === "recording"
        && KleinCursor.cursorPos(clock, performance.now(), rec);
    const seq = changeSeq(selectedUid(), pos, dir);
    if (seq === null) return false;
    seek(KleinCursor.pause(pos.seg, seq));
    return true;
}

// The seq of node uid's previous (dir -1) or next (+1) change from pos in
// its segment, or null: no node, no position or no change that way. The
// inspector asks on every render whether either way has one, so the last
// answers are kept for their position.
let changeAsked = { key: null, seqs: {} };
function changeSeq(uid, pos, dir) {
    if (uid === null || !pos) return null;
    const seg = shownRecording().segment(pos.seg);
    const key = `${uid} ${pos.seg} ${pos.seq} ${seg.startSeq} ${seg.headSeq}`;
    if (changeAsked.key !== key) changeAsked = { key, seqs: {} };
    changeAsked.seqs[dir] ??= KleinRecording.nodeChange(seg, uid, pos.seq, dir);
    return changeAsked.seqs[dir];
}

// ------------------------------------------------------------------ //
// Keys — one table (keys.js), one listener, wherever the focus is
// ------------------------------------------------------------------ //
// keys.js names a press's action; its handler here says whether it acted,
// and only a press that acted is preventDefaulted: a key with nothing to do
// is left to the browser. See docs/architecture.md, "Keys".
//
// Esc steps back one thing a press, the first step that acts: close the open
// popover or sheet (rail.js); clear the search (none yet); clear the
// selection; go live.
const escapeSteps = [
    KleinRail.closePopover,
    () => false,                    // search
    clearSelection,
    KleinTransport.actions.live,
];

// R shows everything in the view shown: the whole tree, or the whole
// recording in the Timeline.
function fitAll() {
    return KleinRail.view() === "timeline" ? KleinWindow.fit() : KleinTree.actions.fit();
}

const keyActions = {
    ...KleinTransport.actions, ...KleinTree.actions, fit: fitAll,
    back: () => escapeSteps.some((step) => step()),
    previousChange: () => stepChange(-1), nextChange: () => stepChange(1),
    treeView: () => openView("tree"), timelineView: () => openView("timeline"),
    keySheet: () => KleinRail.togglePopover("keys"),
};

// Where the focus is, as keys.js reads it: a text field keeps every key, a
// choice (a radio, a settings segment, a checkbox) its arrows and Space, a
// button or disclosure its Space.
function focusKind(target) {
    if (!target.closest) return null;           // the window, for a dispatched event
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

// The latest frames, for when there is no recording to show: the layout and
// status frames' data, the blackboard (a snapshot, changes applied), and its
// changes over the last BB_RECENT, timed by the gateway (`t`): the blackboard
// panel's track.
const frameTrack = KleinBlackboard.frameTrack;
const frames = { tree: null, status: {}, boards: null, track: frameTrack };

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

// V's nodes: the uids that ran in the zoomed-in strip's window (live the
// last window, else the one round the cursor; offline shifted on to now as
// the strip is), over the drawn tree's segments in it (an equal root id is
// the same tree, see drawnTree). Null without a recording shown: the canvas
// then uses what its cards have shown running.
function ranInWindow() {
    const rec = shownRecording();
    const win = displaySource === "recording" ? strips.zoomed.range() : null;
    if (!win) return null;
    const ran = new Set();
    for (const seg of rec.segments) {
        if (seg.layout.id !== drawnTree?.id || (seg.tEnd !== null && seg.tEnd < win[0])) continue;
        for (const uid of KleinRecording.ranIn(rec, seg, win[0], win[1])) ran.add(uid);
    }
    return ran;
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

// A new tree: rebuild the hierarchy, then the board list and the key links
// on it, then the cards and the camera. The selection goes: its node
// belonged to the old tree.
function showTree(treeData) {
    drawnTree = treeData;
    drawnTreeJson = JSON.stringify(treeData);
    selection.clear();
    KleinBlackboard.show(KleinTree.show(treeData));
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
    KleinRecorder.show(rec, recordingSupport, online());
    const view = KleinView.frame({ rec, clock, nowMs: performance.now(), frames,
                                   support: recordingSupport, online: online() });
    clock = view.clock;
    if (view.evicted) {             // say so, rather than jump silently
        showBanner("evicted", `Older than the kept ${KleinRecorder.keptSpan(rec)}: `
                   + "moved to the oldest kept transition", { kind: "info", timeout: 6000 });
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
    // The failures, for the stepper and the strips' pins, and the one the
    // cursor is on.
    const shownRec = view.source === "recording" ? rec : null;
    const fails = shownRec ? KleinRecording.failures(shownRec) : [];
    const failing = { fails, at: KleinView.failureAt(fails, view.pos) };
    KleinTransport.update(view.pos && rec, view.pos, view.mode,
                          { detail: connectionDetail(), offlineSince, ...failing });
    KleinLog.update(view.pos && rec, view.pos);

    if (view.tree && !sameTree(view.tree)) {
        showTree(view.tree);
        if (selectAfterTree !== null) selectNode(selectAfterTree);
    }
    selectAfterTree = null;
    paintWaiting(rec);
    // What the Timeline's window and its views show.
    KleinWindow.sync(shownRec, view.pos);
    KleinTimeline.update(shownRec, view.pos, KleinTree.hierarchy());
    paintStrips(view, shownRec, failing);
    if (!KleinTree.hierarchy()) return;

    paintStatus(view.status);
    paintSelection(view);
    if (boardsDirty || KleinView.marksAgeOut(boardsPainted, view.t)) paintBoards(view);
}

// The two overview strips. Offline they run on to now, the time since the
// robot was last seen, so a render follows every second.
let stripsTicking = null;
function paintStrips(view, shownRec, failing) {
    const offline = view.mode === "offline" ? (performance.now() - offlineSince) * 1e3 : 0;
    for (const strip of Object.values(strips)) strip.update(shownRec, view.pos, { offline, ...failing });
    clearTimeout(stripsTicking);
    stripsTicking = view.mode === "offline" && shownRec ? setTimeout(() => requestRender(), 1000) : null;
}

// The selection on the canvas and in the inspector, at the frame's state and
// boards, with whether its ◀ and ▶ have a change to step to.
function paintSelection(view) {
    const uid = selectedUid();
    KleinTree.paintSelection(uid);
    const node = KleinTree.nodeByUid(uid);
    const pos = view.source === "recording" ? view.pos : null;
    KleinInspector.show(node && { node, entry: view.status[uid],
                                  boards: KleinView.boardsAt(view, frames),
                                  steps: [-1, 1].map((dir) => changeSeq(uid, pos, dir) !== null) });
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
// Gateway WebSocket connection
// ------------------------------------------------------------------ //
// Whether a recording frame can change the boards shown. A head or a gap
// can't; nor can eviction while live, which keeps each key's newest value,
// but in the past it may move the blackboard's start past the cursor.
function changesBoards(type) {
    if (type === "head" || type === "gap") return false;
    return type !== "evict" || clock.mode !== "live";
}

// The build of the dashboard this page is (klein/routes.py fills it in).
const BUILD = document.querySelector('meta[name="klein-build"]')?.content ?? "";

// Firefox delays a WebSocket to an endpoint that has failed, for up to a
// minute, and the delay applies to new tabs too; failed HTTP requests don't
// count. So wait for klein over HTTP before opening a WebSocket again: only
// an answer of "klein <this page's build>" (not another app on the port, nor
// a 403). A klein serving another build has a changed dashboard: reload,
// rather than run this page's old code against it.
function reconnectWhenUp() {
    setTimeout(() => fetch("/ping", { cache: "no-store", signal: AbortSignal.timeout(3000) })
        .then(r => r.ok ? r.text() : "")
        .then(onPing, reconnectWhenUp), 2000);
}

function onPing(body) {
    if (body === `klein ${BUILD}`) connectGatewayPipeline();
    // Only a page that knows its build: one without it would reload forever.
    else if (BUILD && body.startsWith("klein ")) location.reload();
    else reconnectWhenUp();
}

function connectGatewayPipeline() {
    // Same origin as this page — klein serves HTTP + WebSocket on one port.
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.binaryType = "arraybuffer";  // the recording's records frames

    ws.onopen = () => {
        gatewayConnected = true;
        updateConnectionUI();       // klein sends the robot's state right after
        // klein re-sends everything; the first tree it names redraws the
        // canvas only if it is another tree (sameTree).
        frames.tree = null;
        frames.status = {};
        frames.boards = null;
        frameTrack.clear();
    };

    ws.onclose = () => {
        gatewayConnected = false;
        robotConnected = false;     // with klein gone we no longer know the robot
        updateConnectionUI();
        reconnectWhenUp();
    };

    ws.onerror = () => ws.close();

    ws.onmessage = (event) => {
        if (typeof event.data !== "string") {   // binary: the recording's records
            recordingStore.ingest(event.data);
            requestRender();
            return;
        }
        onGatewayMessage(JSON.parse(event.data));
    };
}

// The live blackboard: a full snapshot (on connect, and first for each tree)...
function takeBoards(message) {
    frames.boards = message.data || {};
    frameTrack.addBoards(message.t, frames.boards);
    frameTrack.evictBefore(message.t - KleinRecording.BB_RECENT);
    requestRender({ boards: true });
}

// ...then only what a poll changed. Changes before this tree's snapshot have
// nothing to apply to (it is on its way, and holds them): ignored.
function takeBoardChanges({ t, changes, removed, boards }) {
    if (!frames.boards) return;
    for (const board of boards) frames.boards[board] ??= {};
    for (const [board, key, value] of changes) frames.boards[board][key] = value;
    for (const [board, key] of removed) delete frames.boards[board]?.[key];
    frameTrack.add(t, changes, removed, boards);
    frameTrack.evictBefore(t - KleinRecording.BB_RECENT);
    // An empty frame still moves the panel's time: a render repaints it only
    // if its marks may have aged out.
    requestRender({ boards: changes.length + removed.length + boards.length > 0 });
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

    if (message.type === "layout") {
        if (!message.data) return;
        frames.tree = message.data;
        frames.status = {};      // its uids indexed the previous tree
        frames.boards = null;
        requestRender({ boards: true });
    }

    else if (message.type === "status") {
        frames.status = message.data;
        requestRender();
    }

    else if (message.type === "blackboard") takeBoards(message);

    else if (message.type === "blackboard_changes") takeBoardChanges(message);

    else if (message.type === "notice") {
        showBanner("notice", message.text, { kind: "info", timeout: 4000 });
    }

    else if (message.type === "robot") {
        robotConnected = message.connected;
        robotDetail = message.detail;
        robotEndpoint = message.endpoint || "";
        recordingSupport = message.recording;
        updateConnectionUI();   // and a render: the bar and the recorder
    }
}

window.addEventListener("DOMContentLoaded", connectGatewayPipeline);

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
// or the blackboard panel's (blackboard.js). KleinRail is the rail: the
// view shown and the popovers; KleinRecorder its recorder; strips the two
// overview strips (bar, zoomed), each with its debug().
Object.assign(window, {
    KleinRenderers, KleinRecording, KleinCursor, KleinWindow, KleinView, KleinUI, KleinTree,
    KleinBlackboard, KleinLog, KleinTransport, KleinTimeline, KleinOverview, KleinRail,
    KleinRecorder, KleinFormat,
    kleinDebug, recordingStore, shownRecording, seek, frames, frameTrack, onGatewayMessage, strips,
    selectNode: (uid) => selectNode(uid), clearSelection,
    banners, showBanner, hideBanner,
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

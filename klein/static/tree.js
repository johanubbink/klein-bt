// tree.js — the tree canvas: a card per node of the tree shown (as wide as
// its name), the edges between them lit along the running path, a fold
// toggle on each container and a pill for each run of hidden siblings; its
// gestures (docs/ui-rules.md §4) and what the camera is shown. It draws the
// shown tree it is given (setShown): the folds and hides are app.js's.
// See docs/architecture.md, "Rendering" and "Selection".

import * as KleinRecording from "./recording.js";
import * as KleinView from "./view.js";
import * as KleinIcons from "./icons.js";
import * as KleinFormat from "./format.js";
import * as KleinCamera from "./camera.js";
import { restartClass, reducedMotion, onReducedMotion } from "./ui.js";
import { measureText, paintMatches } from "./cardtext.js";

let hooks = { canvasShown: () => true, revealRows() {}, cardsMoved() {}, cardHovered() {},
              ran: () => null, fold() {}, whatRan() {}, showHidden() {}, menu() {}, select() {},
              restoreSelection() {}, clearSelection() {} };

// d3's hierarchy of the shown tree, built afresh on every change: its nodes
// and their caches (_statusKey, _foldKey) are new each time, so a change
// repaints every card once. A folded node keeps its children in _children.
let rootNodeSnapshot = null;
const byId = new Map();
const byUid = new Map();
const pillById = new Map();
const pillByUid = new Map();

// Card geometry in px (docs/ui-rules.md §3, "Node"). Cards are drawn round
// their layout point, so nothing depends on the orientation.
const NODE_H = 28;
const CAP_W = 26;
const GLYPH_X = 32;
const GLYPH = 12;
const RADIUS = 6;

// Vertical: the 28 px gap between levels holds the fold toggle on the
// connector. Horizontal: columns as wide as their widest card
// (KleinView.columnLefts).
const LEVEL = 56;
const SIBLING_GAP = 16;
const COUSIN_GAP = 24;
const ROW = 36;

// The fold toggle (docs/ui-rules.md §3, "Fold toggle"); horizontally its
// stub starts STUB_GAP out, clear of a SubTree card's ring.
const TOGGLE_OUT = 14;
const KNOB_R = 7.5;
const PILL_H = 18;
const PILL_PAD = 14;
const STUB_GAP = KleinView.COLUMN.stub;
// How far a folded card's pill reaches past its outgoing edge, for framing.
const FOLD_REACH = { vertical: TOGGLE_OUT + PILL_H / 2, horizontal: STUB_GAP + 44 };

let orientation = "horizontal";

// BehaviorTree.CPP writes name="Inverter" on an unnamed <Inverter>, so an
// unnamed node reads as its type. Measured once per name; d.below is what
// its +N says (focus.js).
const geometries = new Map();
function sizeCards(root) {
    KleinRecording.eachNode(root, (node) => {
        node.below = node.data.below ?? 0;
        if (node.data.pill) {
            node.w = hiddenWidth(node.data.count);
            return;
        }
        const name = node.data.name;
        if (!geometries.has(name)) geometries.set(name, KleinView.cardGeometry(name, (t) => measureText(t)));
        const geometry = geometries.get(name);
        node.w = geometry.width;
        node.label = geometry.label;
        node.truncated = geometry.truncated;
    });
}

// The node's category, as the robot declared it. The gateway stamps exactly one
// on every node; "Undefined" is its "the robot never said".
function categoryOf(node) {
    return node.category && node.category !== "Undefined" ? node.category : null;
}

// "node" stays first so every selectAll("g.node") matches. The state is the
// card's data-status, not a class (paintCards).
function nodeClasses(d) {
    if (d.data.pill) return "node pill";
    const category = categoryOf(d.data);
    return "node" + (category ? ` cat-${category}` : "")
        + (d.data.is_subtree_root ? " subtree" : "");
}

// The edges first, so they sit under the cards.
const gLinks = KleinCamera.stage.append("g").attr("class", "links");
const gNodes = KleinCamera.stage.append("g").attr("class", "nodes");
const svg = KleinCamera.svg;

// A double-click folds the card its first click hit (even if the camera
// moved off it since: revealing the selection can) and puts back the
// selection that click replaced. The fold toggle stops its own clicks.
let clickedCard = null;

function cardClick(event, d) {
    event.stopPropagation();
    if (event.detail > 1) return;
    if (d.data.pill) {
        clickedCard = null;
        hooks.showHidden(d.data.members.map((m) => m.id));
        return;
    }
    clickedCard = d;
    if (d.data.uid != null) hooks.select({ kind: "node", uid: d.data.uid }, { click: true });
}

svg.on("click.select", (event) => {
    if (event.detail > 1) return;
    clickedCard = null;
    hooks.clearSelection();
});

svg.on("dblclick.fold", () => {
    const d = clickedCard;
    clickedCard = null;
    if (!d || !(d.children || d._children)) return;
    hooks.restoreSelection();
    toggleFold(d);
});

// Above this many cards a relayout jumps rather than animating its 250 ms:
// hundreds of moving cards cost more frames than the motion is worth.
const MANY_CARDS = 300;

function animate(sel, ms) {
    return ms ? sel.transition().duration(ms) : sel;
}

// Layout coords keep x = sibling axis, y = depth axis regardless of
// orientation; the swap to screen coords happens only here at render time.
const nodeTransform = (x, y) =>
    orientation === "vertical" ? `translate(${x}, ${y})` : `translate(${y}, ${x})`;

function layOut(root) {
    if (orientation === "vertical") {
        d3.tree().nodeSize([1, LEVEL])
            .separation((a, b) => (a.w + b.w) / 2 + (a.parent === b.parent ? SIBLING_GAP : COUSIN_GAP))(root);
        return;
    }
    d3.tree().nodeSize([ROW, 1]).separation((a, b) => (a.parent === b.parent ? 1 : 1.3))(root);
    const left = KleinView.columnLefts(root.descendants().map((d) => (
        { depth: d.depth, width: d.w, pill: d._children ? pillWidth(d.below) : 0 })));
    root.each((d) => { d.y = left[d.depth] + d.w / 2; });
}

let placed = new Map();

function anchorIn(places) {
    return (d) => {
        for (let a = d.parent; a; a = a.parent) {
            const place = places.get(a.data.id);
            if (place) return place;
        }
        return places.get(rootNodeSnapshot.data.id) || { x: 0, y: 0, w: rootNodeSnapshot.w };
    };
}

// New cards grow out of their ancestor's old place; gone ones shrink into
// its new one.
function updateTreeLayout() {
    layOut(rootNodeSnapshot);
    const nodesList = rootNodeSnapshot.descendants();
    const ms = nodesList.length > MANY_CARDS ? 0 : 250;
    const before = placed;
    placed = new Map(nodesList.map(d => [d.data.id, { x: d.x, y: d.y, w: d.w }]));
    const motion = { from: anchorIn(before), to: anchorIn(placed), ms };
    updateLinks(rootNodeSnapshot.links(), motion);
    updateNodes(nodesList, motion);

    // Cards that just (re)appeared, e.g. by unfolding, show the displayed state
    // now rather than IDLE until the next frame; and a fold moves an outline
    // to the card that now stands for its node.
    paintCards(lastStatusMap);
    paintSearchMarks();
    hooks.cardsMoved();
}

function updateLinks(linksList, { from, to, ms }) {
    const linkSelection = gLinks.selectAll("path.link")
        .data(linksList, d => d.target.data.id);
    const collapsed = (o) => diagonalCurve({ source: o, target: o });

    const linkEnter = linkSelection.enter().append("path")
        .attr("class", d => (d.target.data.pill ? "link to-pill" : "link"))
        .attr("d", d => collapsed(from(d.target)));

    animate(linkEnter.merge(linkSelection), ms)
        .attr("d", diagonalCurve);

    animate(linkSelection.exit(), ms)
        .attr("d", d => collapsed(to(d.target)))
        .remove();
    litKey = null;              // the lit edges are painted afresh (paintRunningPath)
}

// Keyed on the stable layout id: uid may be null.
function updateNodes(nodesList, { from, to, ms }) {
    const nodeSelection = gNodes.selectAll("g.node")
        .data(nodesList, d => d.data.id);
    const at = (place) => nodeTransform(place.x, place.y);

    const nodeEnter = nodeSelection.enter().append("g")
        .attr("transform", d => at(from(d)))
        .on("click", cardClick)
        .on("contextmenu", (event, d) => hooks.menu(event, d.data.pill ? { pill: d.data.id } : { uid: d.data.uid }))
        .on("mouseenter", (event, d) => hooks.cardHovered(d, true))
        .on("mouseleave", (event, d) => hooks.cardHovered(d, false));
    appendCards(nodeEnter);

    // Enter sets only what the key alone decides (a new tree starts with no
    // cards, so an id names one node). What can change for the same key is
    // set on the merge: the classes, the fold toggle (a nested join), a
    // pill's count and width (a run that grows keeps its key).
    const nodeUpdate = nodeEnter.merge(nodeSelection);
    nodeUpdate.attr("class", nodeClasses).attr("data-selected", selectedAttr);
    joinFoldToggles(nodeUpdate.filter(d => !d.data.pill));
    placePills(nodeUpdate.filter(d => d.data.pill));

    animate(nodeUpdate, ms)
        .attr("transform", d => nodeTransform(d.x, d.y));

    animate(nodeSelection.exit(), ms)
        .attr("transform", d => at(to(d)))
        .remove();
}

function appendCards(nodeEnter) {
    appendPills(nodeEnter.filter(d => d.data.pill));
    const cards = nodeEnter.filter(d => !d.data.pill);
    // A truncated name in full, as a native tooltip (the card's first child,
    // as SVG wants <title> to be). Everything else is in the inspector.
    cards.filter(d => d.truncated).append("title")
        .text(d => d.data.name);
    appendRings(cards);
    appendCard(cards);
}

// A pill (docs/ui-rules.md §3, "Hidden pill"): a run of hidden siblings,
// shaped like the fold toggle's +N pill and ringed by the same rule
// (paintFolds).
const HIDDEN_H = 22;
const DOTS = 12;
const DOTS_X = 8;               // from the pill's left edge
const COUNT_GAP = 3;            // between the dots and the count
const PILL_RIGHT = 9;           // after the count
const PILL_LINK = 3;            // the outline's gap round the pill

function appendPills(pills) {
    pills.append("title");
    pills.append("rect").attr("class", "node-link").attr("height", HIDDEN_H + 2 * PILL_LINK)
        .attr("rx", HIDDEN_H / 2 + PILL_LINK);
    pills.append("rect").attr("class", "fold-pill").attr("height", HIDDEN_H).attr("rx", HIDDEN_H / 2);
    pills.append("g").attr("class", "pill-dots").html(KleinIcons.icon("ellipsis"));
    pills.append("text").attr("class", "fold-count");
    pills.append("rect").attr("class", "fold-hits").attr("height", 2);     // paintSearch
}

function placePills(pills) {
    const left = (d) => -d.w / 2;
    const countX = (d) => left(d) + DOTS_X + DOTS + COUNT_GAP;
    pills.select(".fold-pill").attr("x", left).attr("y", -HIDDEN_H / 2).attr("width", d => d.w);
    pills.select(".node-link").attr("x", d => left(d) - PILL_LINK).attr("y", -HIDDEN_H / 2 - PILL_LINK)
        .attr("width", d => d.w + 2 * PILL_LINK);
    pills.select(".pill-dots svg").attr("x", d => left(d) + DOTS_X).attr("y", -DOTS / 2)
        .attr("width", DOTS).attr("height", DOTS);
    pills.select(".fold-count").attr("x", countX).attr("y", 0.5)
        .text(d => KleinFormat.formatCount(d.data.count));
    pills.select(".fold-hits").attr("x", countX).attr("y", 7)
        .attr("width", d => d.w / 2 - PILL_RIGHT - countX(d));
}

function ring(sel, cls, out) {
    return sel.append("rect")
        .attr("class", cls)
        .attr("x", d => -d.w / 2 - out)
        .attr("y", -NODE_H / 2 - out)
        .attr("width", d => d.w + 2 * out)
        .attr("height", NODE_H + 2 * out)
        .attr("rx", RADIUS + out);
}

// Behind the card, so the status outline stays readable; each ring in its
// own band so none overlaps another (on a SubTree card the link sits between
// the pink ring and the selection).
function appendRings(nodeEnter) {
    const subtree = (d) => d.data.is_subtree_root;
    ring(nodeEnter.filter(subtree), "node-subtree-ring", 2.75);
    ring(nodeEnter.filter(d => !subtree(d)), "node-selected", 3.75);
    ring(nodeEnter.filter(d => !subtree(d)), "node-link", 5.75);
    ring(nodeEnter.filter(subtree), "node-link", 4.75);
    ring(nodeEnter.filter(subtree), "node-selected", 7);
}

// The tests measure the card by its data-part.
function appendCard(nodeEnter) {
    nodeEnter.append("rect")
        .attr("class", "node-rect")
        .attr("data-part", "card")
        .attr("x", d => -d.w / 2)
        .attr("y", -NODE_H / 2)
        .attr("width", d => d.w)
        .attr("height", NODE_H)
        .attr("rx", RADIUS);

    nodeEnter.attr("data-status", "IDLE")
        .append("g")
        .attr("class", "node-cap")
        .attr("role", "img")
        .attr("transform", d => `translate(${-d.w / 2}, ${-NODE_H / 2})`)
        .call(cap => paintCap(cap, "IDLE", null));

    nodeEnter.append("svg")
        .attr("class", "node-glyph")
        .attr("x", d => -d.w / 2 + GLYPH_X)
        .attr("y", -GLYPH / 2)
        .attr("width", GLYPH)
        .attr("height", GLYPH)
        .attr("viewBox", "0 0 14 14")
        .html(d => KleinIcons.catBody(KleinIcons.markFor(d.data.category, d.data.type)));

    nodeEnter.append("text")
        .attr("class", "node-name")
        .attr("x", d => -d.w / 2 + KleinView.CARD.nameX)
        .attr("y", 0)
        .text(d => d.label);
    nodeEnter.append("path").attr("class", "hit-u");       // paintSearch
}

// A finished status fills the cap: the card's left end, inside its outline.
const CAP_FILL = `M${CAP_W} .75H6A5.25 5.25 0 0 0 .75 6v16A5.25 5.25 0 0 0 6 27.25H${CAP_W}Z`;

function paintCap(cap, status, from) {
    const filled = !from && KleinIcons.isFinished(status);
    cap.attr("aria-label", KleinIcons.statusWord(status, from))
        .html((filled ? `<path class="cap-fill" d="${CAP_FILL}"/>` : "")
              + `<svg class="cap-mark" x="6" y="7" width="14" height="14" viewBox="0 0 14 14"`
              + ` overflow="visible">${KleinIcons.statusBody(status, from, filled)}</svg>`);
}

function joinFoldToggles(cards) {
    const toggles = cards.selectAll("g.fold-toggle").data(d => (d.below > 0 ? [d] : []));
    toggles.exit().remove();
    appendFoldToggles(toggles.enter());
    placeFoldToggles(cards.filter(d => d.below > 0));
}

function appendFoldToggles(enter) {
    const toggle = enter.append("g")
        .attr("class", "fold-toggle")
        .on("click", (event, d) => {
            event.stopPropagation();
            toggleFold(d);
        })
        .on("dblclick", (event) => event.stopPropagation());
    toggle.append("title");
    toggle.append("rect").attr("class", "tog-hit").attr("width", 20).attr("height", 20);
    toggle.append("circle").attr("class", "tog-knob").attr("r", KNOB_R);
    toggle.append("path").attr("class", "tog-minus");
    toggle.append("path").attr("class", "fold-stub");
    toggle.append("rect").attr("class", "fold-pill").attr("height", PILL_H).attr("rx", PILL_H / 2);
    toggle.append("text").attr("class", "fold-count");
    toggle.append("rect").attr("class", "fold-hits").attr("height", 2);    // paintSearch
}

// A fold's +N pill, as wide as its count (11 px, 600) and 7 px a side.
function pillWidth(count) {
    return Math.ceil(measureText(KleinView.foldCount(count), "600 11px")) + PILL_PAD;
}

// A pill of hidden nodes, as wide as its dots and count (12 px, 600).
function hiddenWidth(count) {
    return Math.ceil(measureText(KleinFormat.formatCount(count), "600 12px")) + DOTS_X + DOTS + COUNT_GAP
        + PILL_RIGHT;
}

// On every relayout, since the layout setting moves the same cards.
function placeFoldToggles(cards) {
    const vertical = orientation === "vertical";
    cards.select(".fold-toggle").each(function(d) {
        const edge = vertical ? NODE_H / 2 : d.w / 2;
        const [x, y] = vertical ? [0, edge + TOGGLE_OUT] : [edge + TOGGLE_OUT, 0];
        const pw = pillWidth(d.below);
        const [px, py] = vertical ? [x - pw / 2, y - PILL_H / 2] : [edge + STUB_GAP, -PILL_H / 2];
        const t = d3.select(this);
        t.select(".tog-hit").attr("x", x - 10).attr("y", y - 10);
        t.select(".tog-knob").attr("cx", x).attr("cy", y);
        t.select(".tog-minus").attr("d", `M${x - 3.5} ${y}H${x + 3.5}`);
        t.select(".fold-stub").attr("d", vertical ? `M0 ${edge}V${py}` : `M${edge} 0H${px}`);
        t.select(".fold-pill").attr("x", px).attr("y", py).attr("width", pw);
        t.select(".fold-count").attr("x", px + pw / 2).attr("y", 0.5 + (vertical ? y : 0))
            .text(KleinView.foldCount(d.below));
        const tw = pw - PILL_PAD;
        t.select(".fold-hits").attr("x", px + PILL_PAD / 2).attr("y", (vertical ? y : 0) + 5.5)
            .attr("width", tw);
    });
}

function toggleFold(d) {
    if (d && (d.children || d._children)) hooks.fold(d.data.id);
}

// A new tree's first folds (KleinView.defaultFolds), from its fit on the
// visible canvas.
function firstFolds(tree) {
    const root = d3.hierarchy(tree);
    sizeCards(root);
    layOut(root);
    const fit = KleinCamera.fitScale(cardBounds(root.descendants()));
    return KleinView.defaultFolds(tree, fit, orientation);
}

// Without a recording, what ran is what the cards have shown running since
// the tree was drawn.
function showWhatRan() {
    hooks.whatRan(hooks.ran() ?? shownRun);
}

function nodeByUid(uid) {
    return byUid.get(uid) || null;
}

function diagonalCurve({ source, target }) {
    if (orientation === "vertical") {
        const sY = source.y + NODE_H / 2;
        const tY = target.y - (target.data?.pill ? HIDDEN_H : NODE_H) / 2;
        return `M ${source.x} ${sY}
                C ${source.x} ${(sY + tY) / 2},
                  ${target.x} ${(sY + tY) / 2},
                  ${target.x} ${tY}`;
    }
    const sY = source.y + source.w / 2;
    const tY = target.y - target.w / 2;
    return `M ${sY} ${source.x}
            C ${(sY + tY) / 2} ${source.x},
              ${(sY + tY) / 2} ${target.x},
              ${tY} ${target.x}`;
}

// Returns the hierarchy, every node open, for the blackboard panel;
// setShown then puts it on the canvas.
function show(treeData) {
    // The old tree's cards go: a restarted klein numbers its trees from 1
    // again, so their ids may be this tree's, and d3 would keep their labels.
    KleinCamera.stage.selectAll("g.node, path.link").remove();
    rootNodeSnapshot = null;
    byId.clear();
    byUid.clear();
    placed = new Map();
    lastStatusMap = {};      // its uids indexed the tree we just dropped
    lastActiveStatusMap = {};
    shownRun = new Set();
    litKey = null;
    selectedUid = null;
    clickedCard = null;
    searchHits = null;
    previewed = null;
    return d3.hierarchy(treeData);
}

// focus.js's shown tree onto the canvas. `fit` fits the camera to it once;
// `bring` (layout ids) brings those cards into view when the canvas is shown.
function setShown(shownTree, { fit = false, bring = [] } = {}) {
    rootNodeSnapshot = d3.hierarchy(shownTree);
    sizeCards(rootNodeSnapshot);
    for (const map of [byId, byUid, pillById, pillByUid]) map.clear();
    KleinRecording.eachNode(rootNodeSnapshot, (node) => {
        byId.set(node.data.id, node);
        if (node.data.uid != null) byUid.set(node.data.uid, node);
        if (node.data.pill) indexPill(node);
        if (node.data.folded) {
            node._children = node.children;
            node.children = null;
        }
    });
    updateTreeLayout();
    if (fit) fitTree();
    const brought = bring.map((id) => byId.get(id)).filter(Boolean);
    if (brought.length && hooks.canvasShown()) KleinCamera.bringIntoView(cardBounds(brought));
}

// Every node a pill hides, its subtrees included, stands in it.
function indexPill(pill) {
    for (const member of pill.data.members) {
        KleinRecording.eachNode(member, (node) => {
            pillById.set(node.id, pill);
            if (node.uid != null) pillByUid.set(node.uid, pill);
        });
    }
}

function draw() {
    updateTreeLayout();
    fitTree();
}

function hierarchy() {
    return rootNodeSnapshot;
}

function cards() {
    return gNodes.selectAll("g.node");
}

// The displayed state, kept whole, by uid: the per-card _statusKey cache
// holds nothing for a collapsed subtree, which runningFrontier needs most.
let lastStatusMap = {};
// The last displayed state in which anything was RUNNING. Once the tree
// finishes, this is where the action last was, and so where F goes.
let lastActiveStatusMap = {};
// The uids shown in a status other than IDLE (or "was X") since the tree was
// drawn: what V knows to have run without a recording (--record-buffer 0).
let shownRun = new Set();
// The running path last painted (paintRunningPath), or null to repaint it.
let litKey = null;

// statusMap: {uid: {status, from}}; live: shown as it is now, with fresh
// data (the bar's Live), so the running caps tick.
function paintStatus(statusMap, live = false) {
    lastStatusMap = statusMap;
    for (const [uid, { status, from }] of Object.entries(statusMap)) {
        if (status !== "IDLE" || (from && from !== "IDLE")) shownRun.add(Number(uid));
    }
    const running = Object.values(lastStatusMap).some(entry => entry.status === "RUNNING");
    if (running) lastActiveStatusMap = lastStatusMap;
    paintCards(lastStatusMap);
    tickWanted = live && running && hooks.canvasShown();
    tickCaps();
}

// The running caps' arc ticks by one attribute on the canvas (canvas.css,
// data-tick; docs/ui-rules.md §3 row 9). Whatever runs, its root (always a
// card) runs too, so a Running status means a running cap shown.
let tickWanted = false;
let ticker = null;
let tick = 0;

function tickCaps() {
    const on = tickWanted && !reducedMotion() && document.visibilityState === "visible";
    if (on === (ticker !== null)) return;
    clearInterval(ticker);
    ticker = null;
    if (!on) {
        svg.attr("data-tick", null);
        return;
    }
    ticker = setInterval(() => svg.attr("data-tick", tick = (tick + 1) % 4), 250);
}
document.addEventListener("visibilitychange", tickCaps);
onReducedMotion(tickCaps);

// The state last shown (paintStatus), for the test harness (kleinDebug).
function displayed() {
    return lastStatusMap;
}

// A toggle or a pill is rewritten only when what it says changed (_foldKey;
// null on a card that (re)appears).
function paintFolds(statusMap) {
    gNodes.selectAll("g.node").filter(d => d.below > 0 || d.data.pill).each(function(d) {
        if (d.data.pill) {
            paintFold(d3.select(this), d, statusMap);
        } else if (d._children) {
            paintFold(d3.select(this).select(".fold-toggle").classed("folded", true), d, statusMap);
        } else if (d._foldKey !== "open") {
            d._foldKey = "open";
            d3.select(this).select(".fold-toggle").classed("folded", false)
                .attr("data-worst", null).classed("running", false)
                .select("title").text("Fold");
        }
    });
}

function paintFold(group, d, statusMap) {
    const { worst, running, title } = KleinView.foldSummary(d.data, statusMap);
    const key = worst + "|" + title;
    if (d._foldKey === key) return;
    d._foldKey = key;
    group.attr("data-worst", worst)
        .classed("running", running)
        .select("title").text(title);
}

// canvas.css paints the outline and cap by data-status (and data-from, "was X").
function paintCards(statusMap) {
    paintFolds(statusMap);
    gNodes.selectAll("g.node").each(function(d) {
        if (d.data.uid == null) return;
        const entry = statusMap[d.data.uid];
        if (!entry) return;
        const key = entry.from ? `IDLE:${entry.from}` : entry.status;
        if (d._statusKey === key) return;
        d._statusKey = key;
        const from = entry.from || null;
        const card = d3.select(this).attr("data-status", entry.status).attr("data-from", from);
        paintCap(card.select(".node-cap"), entry.status, from);
    });
    paintRunningPath(statusMap);
}

// Repainted only when it changed, or after a relayout redrew the edges (litKey).
function paintRunningPath(statusMap) {
    const folded = KleinRecording.foldedIds(rootNodeSnapshot.data);
    const lit = KleinView.runningPath(rootNodeSnapshot.data, statusMap, folded);
    const key = lit.edges.join() + "|" + lit.stubs.join();
    if (key === litKey) return;
    litKey = key;
    const edges = new Set(lit.edges), stubs = new Set(lit.stubs);
    gLinks.selectAll("path.link").classed("run", d => edges.has(d.target.data.id));
    gNodes.selectAll(".fold-toggle").classed("run", d => stubs.has(d.data.id));
}

let selectedUid = null;

function selectedAttr(d) {
    return d.data.uid != null && d.data.uid === selectedUid ? "" : null;
}

function paintSelection(uid) {
    if (uid === selectedUid) return;
    selectedUid = uid;
    gNodes.selectAll("g.node").attr("data-selected", selectedAttr);
}

// Selecting reveals, once (docs/ui-rules.md §5): app.js has opened the folds
// above it; the camera moves only if the card is not wholly in view.
function reveal(uid) {
    const node = nodeByUid(uid);
    if (node && shownCard(node) === node) KleinCamera.bringIntoView(cardBox(node));
}

// uid -> the matched positions in its name, or null. Typing never unfolds:
// only committing a match reveals it (app.js).
let searchHits = null;
let previewed = null;

function paintSearch(hits) {
    if (hits === searchHits || (!hits && !searchHits)) return;
    searchHits = hits;
    paintSearchMarks();
}

function paintSearchMarks() {
    paintMatches(gNodes.selectAll("g.node"), gLinks.selectAll("path.link"), rootNodeSnapshot.data, searchHits);
    paintPreview();
}

// Outlined on its card, or on the folded card or pill that hides it;
// nothing unfolds or shows.
function preview(uid, camera = false) {
    previewed = uid;
    const card = paintPreview();
    if (camera && card && hooks.canvasShown()) KleinCamera.bringIntoView(cardBox(card));
}

function paintPreview() {
    const node = previewed == null ? null : byUid.get(previewed) || pillByUid.get(previewed);
    const card = node ? standIn(node) : null;
    gNodes.selectAll("g.node").attr("data-preview", d => (d === card ? "" : null));
    return card;
}

// `node` may be an earlier hierarchy's (the blackboard panel keeps the one
// show() gave it). Null for a node not on the canvas.
function shownCard(node) {
    const card = byId.get(node.data.id) || pillById.get(node.data.id);
    return card ? standIn(card) : null;
}

function standIn(card) {
    for (let a = card.parent; a; a = a.parent) if (a._children) card = a;
    return card;
}

function screenPoint(node) {
    return orientation === "vertical" ? [node.x, node.y] : [node.y, node.x];
}

function cardBox(node) {
    const [x, y] = screenPoint(node);
    return { minX: x - node.w / 2, maxX: x + node.w / 2, minY: y - NODE_H / 2, maxY: y + NODE_H / 2 };
}

// The box round these cards, a folded card's +N included.
function cardBounds(nodes) {
    const vertical = orientation === "vertical";
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const node of nodes) {
        const box = cardBox(node);
        const reach = node._children ? FOLD_REACH[orientation] : 0;
        minX = Math.min(minX, box.minX);
        maxX = Math.max(maxX, box.maxX + (vertical ? 0 : reach));
        minY = Math.min(minY, box.minY);
        maxY = Math.max(maxY, box.maxY + (vertical ? reach : 0));
    }
    return { minX, maxX, minY, maxY };
}

function fitTree() {
    KleinCamera.fit(cardBounds(rootNodeSnapshot.descendants()), orientation);
}

// The tick's leading edge: every RUNNING node with no RUNNING node beneath
// it. A Sequence is RUNNING as long as the child it waits on, so only the
// leaves answer "what is the robot doing?". Walked over the hierarchy, not
// the canvas: a folded subtree has no cards, and is where a reader has lost
// track of the action.
function runningFrontier(statusMap = lastStatusMap) {
    if (!rootNodeSnapshot) return [];
    const frontier = [];
    (function walk(node) {
        if (node.data.pill) {               // a pill stands for what runs in it
            if (node.data.uids.some((uid) => statusMap[uid]?.status === "RUNNING")) frontier.push(node);
            return;
        }
        const entry = statusMap[node.data.uid];
        const before = frontier.length;
        for (const child of node.children || node._children || []) walk(child);
        if (entry && entry.status === "RUNNING" && frontier.length === before) {
            frontier.push(node);
        }
    })(rootNodeSnapshot);
    return frontier;
}

// F: no fold opens (V does that); a folded card or a pill stands for what
// runs inside it. A finished tree goes where it last ran, one that never ran
// shows whole; in the Timeline view the rows are scrolled instead.
function focusAction() {
    if (!rootNodeSnapshot) return;
    let frontier = runningFrontier();
    if (!frontier.length) frontier = runningFrontier(lastActiveStatusMap);
    const shown = [...new Set(frontier.map(standIn))];      // one card can stand for several
    if (!hooks.canvasShown()) {
        hooks.revealRows(shown.map(node => node.data.id));
        return;
    }
    if (!shown.length) {
        fitTree();
        return;
    }
    KleinCamera.frame(cardBounds(shown));
    pulseNodes(shown);
}

let pulseTimer = null;

function pulseNodes(nodes) {
    const wanted = new Set(nodes);
    gNodes.selectAll(".node-rect.focused").classed("focused", false);
    const rects = gNodes.selectAll("g.node").filter(d => wanted.has(d)).select(".node-rect");
    rects.each(function() { restartClass(this, "focused"); });
    clearTimeout(pulseTimer);
    pulseTimer = setTimeout(
        () => gNodes.selectAll(".node-rect.focused").classed("focused", false), 1100);
}

// The canvas's keys' actions (keys.js); each says whether it acted. Two
// camera keys, for the camera's only two questions: where is the action (F),
// and where is everything (R).
const actions = {
    followAction: () => onTree(focusAction),
    fit: () => onTree(fitTree),
    whatRan: () => onTree(showWhatRan),
};

function onTree(fn) {
    if (!rootNodeSnapshot) return false;
    fn();
    return true;
}

function setOrientation(value) {
    if (value === orientation) return;
    orientation = value;
    if (rootNodeSnapshot) draw();
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export {
    show, setShown, firstFolds, hierarchy, paintStatus, paintSelection, paintSearch, preview, reveal,
    displayed, nodeByUid, shownCard, cards, runningFrontier, actions, setOrientation, connect,
};

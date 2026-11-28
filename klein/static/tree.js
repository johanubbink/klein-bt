// tree.js — the tree canvas: a card per node of the tree shown (as wide as
// its name: status cap, category glyph, name) and the edges between them,
// lit along the running path; its gestures (docs/ui-rules.md §4: a card's
// click selects, a double-click folds and keeps the selection, a click on
// the background clears it; panning and zooming are camera.js's); folding,
// by a toggle on each container's outgoing connector that says +N while
// folded (a new tree opens unfolded when it fits with readable names, else
// with its SubTree cards folded; V folds it down to what ran in the
// zoomed-in strip's window); the
// displayed state and the selection on the cards (paintStatus,
// paintSelection); and what the camera (camera.js) is shown: the whole tree
// (R), the running frontier (F), the selection revealed.
// app.js shows a tree (show, then draw once the blackboard panel has its
// hierarchy), paints each render's state and selection, and connects the
// hooks below (KleinTree.connect). The blackboard panel (blackboard.js)
// paints its key outlines onto the cards (cards) and is told when they move
// or are hovered.
// See docs/architecture.md, "Rendering", "Selection" and "The camera".

import * as KleinRecording from "./recording.js";
import * as KleinView from "./view.js";
import * as KleinIcons from "./icons.js";
import * as KleinCamera from "./camera.js";
import { restartClass } from "./ui.js";

// app.js: ask for a render (the Timeline lists the fold), whether the
// canvas is the view shown, bring the Timeline's rows for these nodes into
// view (F), the blackboard panel's
// marks on the cards: put them on whichever cards stand for their nodes
// after a relayout, and a card hovered or left; the uids that ran in the
// zoomed-in strip's window, or null without a recording (V); and the
// selection's gestures: a card clicked
// (by uid), the double-click that click started (put back what it
// replaced), the background clicked.
let hooks = { requestRender() {}, canvasShown: () => true, revealRows() {}, cardsMoved() {},
              cardHovered() {}, ran: () => null, cardClicked() {}, restoreSelection() {}, backgroundClicked() {} };

// The tree on the canvas: d3's hierarchy of its layout, folds and all (a
// folded node keeps its children in _children). Null before the first tree.
let rootNodeSnapshot = null;

// ------------------------------------------------------------------ //
// Cards: geometry and labels
// ------------------------------------------------------------------ //
// A card is 28 px high and as wide as its name (KleinView.cardGeometry,
// measured in the name's own font): the status cap's 26 px on the left, the
// category glyph at 32, the name at 48 (docs/ui-rules.md §3, "Node"). Cards
// are drawn round their layout point, so nothing depends on the orientation.
const NODE_H = 28;
const CAP_W = 26;
const GLYPH_X = 32;
const GLYPH = 12;
const RADIUS = 6;

// The spacing between cards. Vertical: a level every 56 px, so the 28 px gap
// holds the fold toggle on the connector; siblings 16 px apart, cousins 24.
// Horizontal: rows 36 px apart, and the columns (KleinView.columnLefts:
// each as wide as its widest card) 48 px apart, or as far as a +N pill
// beside a card needs.
const LEVEL = 56;
const SIBLING_GAP = 16;
const COUSIN_GAP = 24;
const ROW = 36;

// The fold toggle (docs/ui-rules.md §3, "Fold toggle"): centred 14 px out
// from the card's outgoing edge (bottom centre vertical, right middle
// horizontal), a 16 px "−" knob while open, an 18 px +N pill while folded,
// a dashed stub leading to it (from 8 px out horizontally, clear of a
// SubTree card's ring).
const TOGGLE_OUT = 14;
const KNOB_R = 7.5;
const PILL_H = 18;
const PILL_PAD = 14;
const STUB_GAP = KleinView.COLUMN.stub;
// How far a folded card's pill reaches past its outgoing edge, for framing.
const FOLD_REACH = { vertical: TOGGLE_OUT + PILL_H / 2, horizontal: STUB_GAP + 44 };
// The fold's ring: its most urgent hidden status first (an all-idle fold is
// ringed like an idle card).
const FOLD_ORDER = ["FAILURE", "RUNNING", "SUCCESS", "SKIPPED"];
const foldNamesShown = 4;       // names per list in the fold's tooltip

// "vertical" is the standard BT convention: root at the top, children below,
// siblings ticked left-to-right. "horizontal" grows the tree rightward.
let orientation = "vertical";

// Text widths in a canvas font of --font-ui, the card name's (600 14px,
// styles.css .node-name) by default.
let measureContext = null;
function measureText(text, font = "600 14px") {
    if (!measureContext) {
        measureContext = document.createElement("canvas").getContext("2d");
        measureContext.family = getComputedStyle(document.documentElement).getPropertyValue("--font-ui");
    }
    const full = `${font} ${measureContext.family}`;
    if (measureContext.font !== full) measureContext.font = full;
    return measureContext.measureText(text).width;
}

// Each node's card geometry (d.w, d.label, d.truncated: BehaviorTree.CPP
// writes name="Inverter" on an unnamed <Inverter>, so an unnamed node reads
// as its type) and the number of nodes below it (d.below, what its +N
// says), folded or not.
function sizeCards(root) {
    KleinRecording.eachNode(root, (node) => {
        const geometry = KleinView.cardGeometry(node.data.name, (t) => measureText(t));
        node.w = geometry.width;
        node.label = geometry.label;
        node.truncated = geometry.truncated;
        node.below = 0;
    });
    KleinRecording.eachNode(root, (node) => {
        for (let a = node.parent; a; a = a.parent) a.below++;
    });
}

// The node's category, as the robot declared it. The gateway stamps exactly one
// on every node; "Undefined" is its "the robot never said".
function categoryOf(node) {
    return node.category && node.category !== "Undefined" ? node.category : null;
}

// The card's class list: its category (the glyph's ink) and whether it opens
// a subtree (the pink ring). "node" stays first so every selectAll("g.node")
// matches. The state is the card's data-status, not a class (paintCards).
function nodeClasses(d) {
    const category = categoryOf(d.data);
    return "node" + (category ? ` cat-${category}` : "")
        + (d.data.is_subtree_root ? " subtree" : "");
}

// ------------------------------------------------------------------ //
// The canvas: edges, nodes and cards, and folding
// ------------------------------------------------------------------ //
// The edges under the cards, in the group the camera moves.
const gLinks = KleinCamera.stage.append("g").attr("class", "links");
const gNodes = KleinCamera.stage.append("g").attr("class", "nodes");
const svg = KleinCamera.svg;

// The selection's gestures on the canvas. A card's click selects it (the
// second click of a double-click doesn't count again); a click on the
// background clears the selection; a double-click folds the card its first
// click hit (even if the camera moved off it since: revealing the
// selection can) and puts back the selection that click replaced. A leaf
// has nothing to fold, so its double-click is just its click. The fold
// toggle stops its own clicks, so they never select (appendFoldToggles).
let clickedCard = null;         // the card the last click selected

function cardClick(event, d) {
    event.stopPropagation();
    if (event.detail > 1) return;
    clickedCard = d;
    if (d.data.uid != null) hooks.cardClicked(d.data.uid);
}

svg.on("click.select", (event) => {
    if (event.detail > 1) return;
    clickedCard = null;
    hooks.backgroundClicked();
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

// sel moved over ms, or at once when ms is 0.
function animate(sel, ms) {
    return ms ? sel.transition().duration(ms) : sel;
}

// Layout coords keep x = sibling axis, y = depth axis regardless of
// orientation; the swap to screen coords happens only here at render time.
const nodeTransform = (x, y) =>
    orientation === "vertical" ? `translate(${x}, ${y})` : `translate(${y}, ${x})`;

// Place the cards shown (the hierarchy's open part), in layout coords.
// Vertical: d3's tree with siblings as far apart as their half widths and a
// gap. Horizontal: d3's rows, and a column per depth (KleinView.columnLefts),
// each card at its column's left edge.
function layOut(root) {
    if (orientation === "vertical") {
        d3.tree().nodeSize([1, LEVEL])
            .separation((a, b) => (a.w + b.w) / 2 + (a.parent === b.parent ? SIBLING_GAP : COUSIN_GAP))(root);
        return;
    }
    d3.tree().nodeSize([ROW, 1]).separation((a, b) => (a.parent === b.parent ? 1 : 1.3))(root);
    const left = KleinView.columnLefts(root.descendants().map((d) => (
        { depth: d.depth, width: d.w, pill: d._children ? pillWidth(d) : 0 })));
    root.each((d) => { d.y = left[d.depth] + d.w / 2; });
}

// Lay the tree out again and move everything to its place, from (and back
// into) sourceNode's old position: the edges, the nodes and, for the nodes
// that just appeared, their cards. Then the displayed state and the
// blackboard's marks go onto whichever cards stand for their nodes now.
function updateTreeLayout(sourceNode) {
    layOut(rootNodeSnapshot);
    const nodesList = rootNodeSnapshot.descendants();
    const ms = nodesList.length > MANY_CARDS ? 0 : 250;
    updateLinks(rootNodeSnapshot.links(), sourceNode, ms);
    updateNodes(nodesList, sourceNode, ms);

    // Cache positions for the next transition's origin
    nodesList.forEach(d => {
        d.x0 = d.x;
        d.y0 = d.y;
    });

    // Cards that just (re)appeared, e.g. by unfolding, show the displayed state
    // now rather than IDLE until the next frame; and a fold moves an outline
    // to the card that now stands for its node.
    paintCards(lastStatusMap);
    paintSearchMarks();
    hooks.cardsMoved();
}

// The edges (cubic Bézier curves), keyed on stable node id: entering from
// sourceNode's old position, leaving into its new one, over ms.
function updateLinks(linksList, sourceNode, ms) {
    const linkSelection = gLinks.selectAll("path.link")
        .data(linksList, d => d.target.data.id);
    const collapsed = (x, y) => {
        const o = { x, y, w: sourceNode.w };
        return diagonalCurve({ source: o, target: o });
    };

    const linkEnter = linkSelection.enter().append("path")
        .attr("class", "link")
        .attr("d", () => collapsed(sourceNode.x0 || 0, sourceNode.y0 || 0));

    animate(linkEnter.merge(linkSelection), ms)
        .attr("d", diagonalCurve);

    animate(linkSelection.exit(), ms)
        .attr("d", () => collapsed(sourceNode.x, sourceNode.y))
        .remove();
    litKey = null;              // the lit edges are painted afresh (paintRunningPath)
}

// The node groups, keyed on stable node id (uid may be null): a card for each
// one entering (appendCards), then all moved to their places over ms.
function updateNodes(nodesList, sourceNode, ms) {
    const nodeSelection = gNodes.selectAll("g.node")
        .data(nodesList, d => d.data.id);

    const nodeEnter = nodeSelection.enter().append("g")
        // (Re)appeared: force the status repaint (paintCards) and the fold
        // toggle's (paintFolds).
        .each(d => { d._statusKey = null; d._foldKey = null; })
        .attr("transform", nodeTransform(sourceNode.x0 || 0, sourceNode.y0 || 0))
        .on("click", cardClick)
        .on("mouseenter", (event, d) => hooks.cardHovered(d, true))
        .on("mouseleave", (event, d) => hooks.cardHovered(d, false));
    appendCards(nodeEnter);

    // The classes are set on the merge rather than on enter, so every
    // relayout writes them; nothing else puts a class on g.node. A card's
    // parts and labels stay on enter: a new tree starts with no cards
    // (show), so none of its ids can match an old card's.
    const nodeUpdate = nodeEnter.merge(nodeSelection);
    nodeUpdate.attr("class", nodeClasses).attr("data-selected", selectedAttr);
    placeFoldToggles(nodeUpdate.filter(d => d.below > 0));

    animate(nodeUpdate, ms)
        .attr("transform", d => nodeTransform(d.x, d.y));

    animate(nodeSelection.exit(), ms)
        .attr("transform", nodeTransform(sourceNode.x, sourceNode.y))
        .remove();
}

// The parts of each card entering, in paint order: its tooltip, the rings
// round it, the card itself, then the fold toggle of a container.
function appendCards(nodeEnter) {
    // A truncated name in full, as a native tooltip (the card's first child,
    // as SVG wants <title> to be). Everything else is in the inspector.
    nodeEnter.filter(d => d.truncated).append("title")
        .text(d => d.data.name);
    appendRings(nodeEnter);
    appendCard(nodeEnter);

    appendFoldToggles(nodeEnter.filter(d => d.below > 0));
}

// A rounded rect round the card, `out` px outside it, as each ring needs.
function ring(sel, cls, out) {
    return sel.append("rect")
        .attr("class", cls)
        .attr("x", d => -d.w / 2 - out)
        .attr("y", -NODE_H / 2 - out)
        .attr("width", d => d.w + 2 * out)
        .attr("height", NODE_H + 2 * out)
        .attr("rx", RADIUS + out);
}

// The rings outside the card, behind it, so the status outline stays
// readable: a SubTree card's pink ring; the selection's 2 px accent ring, a
// 2 px gap out, shown on the selected card (data-selected); and a hovered
// or selected key's writers (solid) and readers (dashed) in the accent,
// hidden until then. Each in its own band, so none overlaps another: on a
// card, the link just outside the selection; on a SubTree card, the link
// between the pink ring and the selection, which goes outside both.
function appendRings(nodeEnter) {
    const subtree = (d) => d.data.is_subtree_root;
    ring(nodeEnter.filter(subtree), "node-subtree-ring", 2.75);
    ring(nodeEnter.filter(d => !subtree(d)), "node-selected", 3.75);
    ring(nodeEnter.filter(d => !subtree(d)), "node-link", 5.75);
    ring(nodeEnter.filter(subtree), "node-link", 4.75);
    ring(nodeEnter.filter(subtree), "node-selected", 7);
}

// The card: its body (outlined in the status colour, styles.css; the tests
// measure the card by its data-part), the status cap on its left
// (paintCards fills it), the category glyph and the name.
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

// The cap for a status (and the "was X" it came from): its mark (icons.js),
// its fill when finished, and the words a screen reader says.
function paintCap(cap, status, from) {
    const filled = !from && KleinIcons.isFinished(status);
    cap.attr("aria-label", KleinIcons.statusWord(status, from))
        .html((filled ? `<path class="cap-fill" d="${CAP_FILL}"/>` : "")
              + `<svg class="cap-mark" x="6" y="7" width="14" height="14" viewBox="0 0 14 14"`
              + ` overflow="visible">${KleinIcons.statusBody(status, from, filled)}</svg>`);
}

// The fold toggle's parts (docs/ui-rules.md §3, "Fold toggle"), on every
// card with nodes below it: open, a "−" knob shown on hover; folded, a
// dashed stub to a +N pill, ringed in the most urgent status it hides
// (paintFolds). Its place depends on the orientation (placeFoldToggles). A
// click on it toggles the fold, and stops there, so it never reaches the
// card.
function appendFoldToggles(cards) {
    const toggle = cards.append("g")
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
    toggle.append("rect").attr("class", "fold-pill")
        .attr("width", d => pillWidth(d))
        .attr("height", PILL_H)
        .attr("rx", PILL_H / 2);
    toggle.append("text").attr("class", "fold-count").text(d => KleinView.foldCount(d.below));
    toggle.append("rect").attr("class", "fold-hits").attr("height", 2);    // paintSearch
}

// A +N pill as wide as its count (11 px, 600) and 7 px a side.
function pillWidth(d) {
    return Math.ceil(measureText(KleinView.foldCount(d.below), "600 11px")) + PILL_PAD;
}

// The toggle's parts at their places for the orientation, round the point
// TOGGLE_OUT past the card's outgoing edge: on every relayout, since the
// layout setting moves the same cards.
function placeFoldToggles(cards) {
    const vertical = orientation === "vertical";
    cards.select(".fold-toggle").each(function(d) {
        const edge = vertical ? NODE_H / 2 : d.w / 2;
        const [x, y] = vertical ? [0, edge + TOGGLE_OUT] : [edge + TOGGLE_OUT, 0];
        const pw = pillWidth(d);
        const [px, py] = vertical ? [x - pw / 2, y - PILL_H / 2] : [edge + STUB_GAP, -PILL_H / 2];
        const t = d3.select(this);
        t.select(".tog-hit").attr("x", x - 10).attr("y", y - 10);
        t.select(".tog-knob").attr("cx", x).attr("cy", y);
        t.select(".tog-minus").attr("d", `M${x - 3.5} ${y}H${x + 3.5}`);
        t.select(".fold-stub").attr("d", vertical ? `M0 ${edge}V${py}` : `M${edge} 0H${px}`);
        t.select(".fold-pill").attr("x", px).attr("y", py);
        t.select(".fold-count").attr("x", px + pw / 2).attr("y", 0.5 + (vertical ? y : 0));
        const tw = pw - PILL_PAD;
        t.select(".fold-hits").attr("x", px + PILL_PAD / 2).attr("y", (vertical ? y : 0) + 5.5)
            .attr("width", tw);
    });
}

// Fold a node (its children move to _children, so it has no cards below
// it) or open it, if it isn't so already; the caller lays the tree out.
function setFolded(node, folded) {
    const [from, to] = folded ? ["children", "_children"] : ["_children", "children"];
    if (!node[from]) return;
    node[to] = node[from];
    node[from] = null;
}

// Fold or unfold one node: its card's double-click, its fold toggle, and
// its Timeline row's chevron. The Timeline lists the canvas's own fold, so it
// follows on the next render.
function toggleFold(d) {
    setFolded(d, Boolean(d.children));
    updateTreeLayout(d);
    hooks.requestRender();
}

// Open every fold, nested ones included, with one relayout; how many there
// were. The test harness opens a tree with it (tests/harness/probes.py).
function unfoldAll() {
    let opened = 0;
    if (!rootNodeSnapshot) return opened;
    KleinRecording.eachNode(rootNodeSnapshot, (node) => {
        if (!node._children) return;
        setFolded(node, false);
        opened++;
    });
    if (opened) {
        updateTreeLayout(rootNodeSnapshot);
        hooks.requestRender();
    }
    return opened;
}

// A new tree's first folds (KleinView.defaultFolds): none when the whole
// tree fits the visible canvas with readable names, else its SubTree cards
// (in the horizontal layout only the innermost ones). Each keeps its own
// fold, so unfolding one shows the ones inside it still folded.
function foldAtFirst(root) {
    layOut(root);
    const fit = KleinCamera.fitScale(cardBounds(root.descendants()));
    const folds = new Set(KleinView.defaultFolds(root.data, fit, orientation));
    KleinRecording.eachNode(root, (node) => {
        if (folds.has(node.data.id)) setFolded(node, true);
    });
}

// V, "What ran": fold the tree down to what ran in the zoomed-in strip's
// window (hooks.ran, KleinRecording.ranIn's uids; without a recording,
// what the cards have shown running since the tree was drawn). Those nodes
// and their ancestors are open, every other container folded
// (KleinView.foldsToRan), and the camera refits once. It sets the folds
// exactly, so a second press with the same window changes nothing, the
// camera included.
function showWhatRan() {
    const folds = KleinView.foldsToRan(rootNodeSnapshot.data, hooks.ran() ?? shownRun);
    let changed = false;
    KleinRecording.eachNode(rootNodeSnapshot, (node) => {
        const fold = folds.has(node.data.id);
        if (!(node.children || node._children) || fold === Boolean(node._children)) return;
        setFolded(node, fold);
        changed = true;
    });
    if (!changed) return;
    draw();
    hooks.requestRender();
}

// The hierarchy node whose layout node has this `field` (its id or uid)
// equal to `value`, folded away or not, or null (also before the first tree).
function findNode(field, value) {
    let found = null;
    if (value == null || !rootNodeSnapshot) return found;
    KleinRecording.eachNode(rootNodeSnapshot, (node) => {
        if (node.data[field] === value) found = node;
    });
    return found;
}

const nodeById = (id) => findNode("id", id);
const nodeByUid = (uid) => findNode("uid", uid);

// The ids of the folded nodes, shown or not.
function foldedIds() {
    const ids = [];
    KleinRecording.eachNode(rootNodeSnapshot, (node) => {
        if (node._children) ids.push(node.data.id);
    });
    return ids;
}

// Cubic Bézier connector drawn card-edge to card-edge: parent bottom-center
// to child top-center when vertical, parent right to child left when
// horizontal. Coords are layout coords (x = sibling axis, y = depth axis).
function diagonalCurve({ source, target }) {
    if (orientation === "vertical") {
        const sY = source.y + NODE_H / 2;
        const tY = target.y - NODE_H / 2;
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

// ------------------------------------------------------------------ //
// A new tree
// ------------------------------------------------------------------ //
// A new tree: its hierarchy, its cards sized, its first folds, with no
// state shown on it yet. Returned for the blackboard panel
// (KleinBlackboard.show); draw() then puts it on the canvas.
function show(treeData) {
    // The old tree's cards go: a restarted klein numbers its trees from 1
    // again, so their ids may be this tree's, and d3 would keep their labels.
    KleinCamera.stage.selectAll("g.node, path.link").remove();
    rootNodeSnapshot = d3.hierarchy(treeData);
    rootNodeSnapshot.x0 = 0;
    rootNodeSnapshot.y0 = 0;
    sizeCards(rootNodeSnapshot);
    foldAtFirst(rootNodeSnapshot);
    lastStatusMap = {};      // its uids indexed the tree we just dropped
    lastActiveStatusMap = {};
    shownRun = new Set();
    litKey = null;
    selectedUid = null;
    clickedCard = null;
    searchHits = null;
    previewed = null;
    return rootNodeSnapshot;
}

// Lay the whole tree out afresh and fit the camera to it: a new tree, or the
// layout setting.
function draw() {
    updateTreeLayout(rootNodeSnapshot);
    fitTree();
}

// The hierarchy on the canvas, or null before the first tree: what the
// Timeline lists, with the canvas's fold.
function hierarchy() {
    return rootNodeSnapshot;
}

// The cards on the canvas: a d3 selection of g.node, each bound to its
// hierarchy node.
function cards() {
    return gNodes.selectAll("g.node");
}

// ------------------------------------------------------------------ //
// The state on the cards: caps, outlines, folds and the running path
// ------------------------------------------------------------------ //
// The displayed state (app.js's render()), kept whole. The per-node
// `_statusKey` cache below is a *DOM* cache — a collapsed subtree has no
// cards, so it holds nothing for exactly the nodes runningFrontier() most
// needs. This map is by uid and so covers the whole tree, folded away or not.
let lastStatusMap = {};
// The last displayed state in which anything was RUNNING. Once the tree
// finishes, this is where the action last was, and so where F goes.
let lastActiveStatusMap = {};
// The uids shown in a status other than IDLE (or "was X") since the tree was
// drawn: what V knows to have run without a recording (--record-buffer 0).
let shownRun = new Set();
// The running path last painted (paintRunningPath), or null to repaint it.
let litKey = null;

// Show statusMap, {uid: {status, from}}, on the cards: render()'s displayed
// state, kept for the cards a fold brings back and for F.
function paintStatus(statusMap) {
    lastStatusMap = statusMap;
    for (const [uid, { status, from }] of Object.entries(statusMap)) {
        if (status !== "IDLE" || (from && from !== "IDLE")) shownRun.add(Number(uid));
    }
    if (Object.values(lastStatusMap).some(entry => entry.status === "RUNNING")) {
        lastActiveStatusMap = lastStatusMap;
    }
    paintCards(lastStatusMap);
}

// The state last shown (paintStatus), for the test harness (kleinDebug).
function displayed() {
    return lastStatusMap;
}

// What a folded node hides, by statusMap: every node under it (nested folds
// included), the most urgent status among them (FOLD_ORDER, else IDLE: a
// "was X" counts as IDLE), whether one runs, the running frontier among them
// (runningFrontier's rule) and the failed ones, by name in tree order.
function foldSummary(d, statusMap) {
    const seen = new Set();
    const summary = { worst: "IDLE", running: [], failed: [] };
    // Whether node, or a node under it, is RUNNING.
    function walk(node) {
        const status = statusMap[node.data.uid]?.status || "IDLE";
        seen.add(status);
        if (status === "FAILURE") summary.failed.push(node.data.name);
        let below = false;
        for (const child of node.children || node._children || []) below = walk(child) || below;
        if (status === "RUNNING" && !below) summary.running.push(node.data.name);
        return below || status === "RUNNING";
    }
    for (const child of d._children || []) walk(child);
    summary.worst = FOLD_ORDER.find(s => seen.has(s)) || "IDLE";
    return summary;
}

// The fold's tooltip: how many it hides, what runs and what failed in there.
function foldTitle(d, summary) {
    const names = (list) => list.slice(0, foldNamesShown).join(", ")
        + (list.length > foldNamesShown ? ` +${list.length - foldNamesShown} more` : "");
    const parts = [`+${d.below} hidden`];
    if (summary.running.length) parts.push(`running: ${names(summary.running)}`);
    if (summary.failed.length) parts.push(`failed: ${names(summary.failed)}`);
    return parts.join(" · ");
}

// The fold toggles for a state: +N on the folded cards, the "−" knob on
// the open ones. Like the status, a toggle is rewritten only when what it
// says changed (_foldKey; null on a card that (re)appears).
function paintFolds(statusMap) {
    gNodes.selectAll("g.node").filter(d => d.below > 0).each(function(d) {
        if (d._children) {
            paintFold(d3.select(this).select(".fold-toggle"), d, statusMap);
        } else if (d._foldKey !== "open") {
            d._foldKey = "open";
            d3.select(this).select(".fold-toggle").classed("folded", false)
                .attr("data-worst", null).classed("running", false)
                .select("title").text("Fold");
        }
    });
}

// One folded card's toggle: its ring (data-worst, painted by styles.css),
// whether it pulses (a Running node inside) and its tooltip.
function paintFold(toggle, d, statusMap) {
    const summary = foldSummary(d, statusMap);
    const title = foldTitle(d, summary);
    const key = summary.worst + "|" + title;
    if (d._foldKey === key) return;
    d._foldKey = key;
    toggle.classed("folded", true)
        .attr("data-worst", summary.worst)
        .classed("running", summary.running.length > 0)
        .select("title").text(title);
}

// A state onto the cards there are, skipping the cards whose status is
// unchanged, and onto the fold toggles and the running path. The status is
// the card's data-status (and data-from, "was X"), which styles.css paints
// its outline and cap by, and the cap's mark and words.
function paintCards(statusMap) {
    paintFolds(statusMap);
    gNodes.selectAll("g.node").each(function(d) {
        if (d.data.uid == null) return;             // node has no UID to match
        const entry = statusMap[d.data.uid];        // { status, from }
        if (!entry) return;
        // Skip the DOM writes entirely when this node's status is unchanged.
        const key = entry.from ? `IDLE:${entry.from}` : entry.status;
        if (d._statusKey === key) return;
        d._statusKey = key;
        const from = entry.from || null;
        const card = d3.select(this).attr("data-status", entry.status).attr("data-from", from);
        paintCap(card.select(".node-cap"), entry.status, from);
    });
    paintRunningPath(statusMap);
}

// The running path (KleinView.runningPath): the edges into Running cards and
// the stubs into a +N hiding one, drawn lit (styles.css .run). Repainted only
// when it changed, or after a relayout redrew the edges (litKey).
function paintRunningPath(statusMap) {
    const lit = KleinView.runningPath(rootNodeSnapshot.data, statusMap, foldedIds());
    const key = lit.edges.join() + "|" + lit.stubs.join();
    if (key === litKey) return;
    litKey = key;
    const edges = new Set(lit.edges), stubs = new Set(lit.stubs);
    gLinks.selectAll("path.link").classed("run", d => edges.has(d.target.data.id));
    gNodes.selectAll(".fold-toggle").classed("run", d => stubs.has(d.data.id));
}

// ------------------------------------------------------------------ //
// The selection on the cards
// ------------------------------------------------------------------ //
// The selected node's uid (app.js's selection, a node's), or null: its card
// wears the accent ring and shows its fold toggle (data-selected,
// styles.css), also when a relayout or an unfold brings it back.
let selectedUid = null;

function selectedAttr(d) {
    return d.data.uid != null && d.data.uid === selectedUid ? "" : null;
}

function paintSelection(uid) {
    if (uid === selectedUid) return;
    selectedUid = uid;
    gNodes.selectAll("g.node").attr("data-selected", selectedAttr);
}

// Selecting reveals, once (docs/ui-rules.md §5): the node's folded
// ancestors unfold (and stay so), then the camera moves only if its card is
// not wholly in view (beside the panels, the inspector's inset included),
// and only as far as that takes, at the same zoom.
function reveal(uid) {
    const node = nodeByUid(uid);
    if (!node) return;
    if (revealAncestors([node])) {
        updateTreeLayout(rootNodeSnapshot);         // sets node.x/y
        hooks.requestRender();
    }
    KleinCamera.bringIntoView(cardBox(node));
}

// ------------------------------------------------------------------ //
// A search on the cards (find.js)
// ------------------------------------------------------------------ //
// The search's hits (uid -> the matched positions in its name), or null
// without a query: a card that doesn't match, and the edge into it, at
// 35 %; a matching card's matched characters underlined (those its
// truncated label still shows); a folded card hiding matches keeps full
// strength and underlines its +N (docs/ui-rules.md §3). Typing never
// unfolds: only committing a match reveals it (app.js). Painted again
// after every relayout, onto the cards there are.
let searchHits = null;
// The match previewed from the search list (its uid), outlined on the
// card that stands for it.
let previewed = null;

function paintSearch(hits) {
    if (hits === searchHits || (!hits && !searchHits)) return;
    searchHits = hits;
    paintSearchMarks();
}

function paintSearchMarks() {
    const hits = searchHits;
    gLinks.selectAll("path.link").classed("dim", d => Boolean(hits) && !hits.has(d.target.data.uid));
    gNodes.selectAll("g.node").each(function(d) {
        const own = hits ? hits.get(d.data.uid) : undefined;
        const hidden = Boolean(hits && d._children && hidesHit(d, hits));
        const key = !hits ? "" : `${own ? own.join(",") : "-"}|${hidden}`;
        if (this._hitKey === key) return;
        this._hitKey = key;
        const card = d3.select(this)
            .attr("data-match", !hits ? null : own || hidden ? "yes" : "no");
        card.select(".fold-toggle").attr("data-hits", hidden ? "" : null);
        const shown = own ? own.filter((p) => p < (d.truncated ? d.label.length - 1 : d.data.name.length)) : [];
        card.select(".hit-u").attr("d", underlines(d, shown) || null)
            .attr("data-chars", shown.length || null);
    });
    paintPreview();
}

// Whether a match is among the nodes a folded card hides.
function hidesHit(d, hits) {
    let found = false;
    KleinRecording.eachNode(d, (node) => {
        if (node !== d && hits.has(node.data.uid)) found = true;
    });
    return found;
}

// A 2 px accent bar under each run of matched characters (positions in
// the name, ascending, all shown by its label), as one path. The name's
// prefix widths are measured once per card (d._widths).
function underlines(d, pos) {
    if (!pos.length) return "";
    const widths = d._widths || (d._widths = prefixWidths(d.data.name));
    const left = -d.w / 2 + KleinView.CARD.nameX;
    let path = "";
    for (let i = 0; i < pos.length; i++) {
        const start = pos[i];
        while (pos[i + 1] === pos[i] + 1) i++;
        const x = left + widths[start], w = widths[pos[i] + 1] - widths[start];
        path += `M${x.toFixed(1)} 7h${w.toFixed(1)}v2h${(-w).toFixed(1)}Z`;
    }
    return path;
}

// widths[i]: how wide the name's first i characters are on a card.
function prefixWidths(name) {
    const widths = [0];
    for (let i = 1; i <= name.length; i++) widths.push(measureText(name.slice(0, i)));
    return widths;
}

// The search list's previewed match (uid, or null for none): outlined on
// its card, or on the folded card that hides it; with `camera`, that card
// is brought into view if it is off-screen, and nothing unfolds.
function preview(uid, camera = false) {
    previewed = uid;
    paintPreview();
    const node = nodeByUid(uid);
    if (camera && node && hooks.canvasShown()) KleinCamera.bringIntoView(cardBox(shownCard(node)));
}

function paintPreview() {
    const node = nodeByUid(previewed);
    const card = node && shownCard(node);
    gNodes.selectAll("g.node").attr("data-preview", d => (d === card ? "" : null));
}

// The card that stands for a node: its own, or the outermost folded
// ancestor's when a fold hides it.
function shownCard(node) {
    let card = node;
    for (let a = node.parent; a; a = a.parent) if (a._children) card = a;
    return card;
}

// ------------------------------------------------------------------ //
// What the camera is shown (camera.js)
// ------------------------------------------------------------------ //
// A node's place on screen axes (x across, y down, layout units): layout
// coords are (sibling, depth), swapped as nodeTransform() swaps them.
function screenPoint(node) {
    return orientation === "vertical" ? [node.x, node.y] : [node.y, node.x];
}

// The box of a node's card alone (cards are centre-anchored).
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

// R, a new tree and the layout setting: the whole tree, folds and all, fitted
// with its root at the entry point (KleinCamera.fit).
function fitTree() {
    KleinCamera.fit(cardBounds(rootNodeSnapshot.descendants()), orientation);
}

// Open every collapsed ancestor of these nodes, so each one has a card again.
// Says whether anything moved: the caller has to relayout before reading x/y,
// and a node the reader never folded away costs nothing.
function revealAncestors(nodes) {
    let reopened = false;
    for (const node of nodes) {
        for (let ancestor = node.parent; ancestor; ancestor = ancestor.parent) {
            if (!ancestor._children) continue;
            setFolded(ancestor, false);
            reopened = true;
        }
    }
    return reopened;
}

// The tick's leading edge: every RUNNING node with no RUNNING node beneath it.
// A Sequence is RUNNING for as long as the child it is waiting on is, so the
// whole spine from the root down reads RUNNING — the leaves are the only part
// that answers "what is the robot doing?". A Parallel puts several there at once.
//
// Walked over the hierarchy, not the canvas: a collapsed subtree keeps its
// children in _children and has no cards at all, and that is precisely where a
// reader who folded the tree down has lost track of the action.
function runningFrontier(statusMap = lastStatusMap) {
    if (!rootNodeSnapshot) return [];
    const frontier = [];
    (function walk(node) {
        const entry = statusMap[node.data.uid];
        const before = frontier.length;
        for (const child of node.children || node._children || []) walk(child);
        // Nothing below it is running, so this node is where the tick stops.
        if (entry && entry.status === "RUNNING" && frontier.length === before) {
            frontier.push(node);
        }
    })(rootNodeSnapshot);
    return frontier;
}

// Take the camera to whatever the robot is doing right now. A finished tree has
// no frontier, so go to where it last had one; a tree that has never run has
// nothing truer to show than the whole tree. With the Timeline view shown,
// the hidden canvas stays as it is (its folds and camera): only the
// frontier's rows are revealed, in the rows' own folds.
function focusAction() {
    if (!rootNodeSnapshot) return;
    let frontier = runningFrontier();
    if (!frontier.length) frontier = runningFrontier(lastActiveStatusMap);
    if (!hooks.canvasShown()) {
        hooks.revealRows(frontier.map(node => node.data.id));
        return;
    }
    if (!frontier.length) {
        fitTree();
        return;
    }
    if (revealAncestors(frontier)) updateTreeLayout(rootNodeSnapshot);   // sets x/y
    KleinCamera.frame(cardBounds(frontier));
    pulseNodes(frontier);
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

// The canvas's keys' actions, named in keys.js and run by app.js's one key
// listener. Two camera keys, because there are only two questions the
// camera is ever asked: where is the action (F), and where is everything
// (R). And V, which folds the tree down to what ran in the window and
// refits the camera once. Each says whether it acted: with no tree shown
// there is nothing to do.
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

// The layout, "vertical" or "horizontal" (the settings, rail.js): reflow the
// same hierarchy and re-aim the camera; the node/link transitions animate
// the change (updateTreeLayout).
function setOrientation(value) {
    if (value === orientation) return;
    orientation = value;
    if (rootNodeSnapshot) draw();
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export {
    show, draw, hierarchy, paintStatus, paintSelection, paintSearch, preview, reveal, displayed,
    nodeById, nodeByUid, shownCard, toggleFold, unfoldAll, cards, runningFrontier, actions,
    setOrientation, connect,
};

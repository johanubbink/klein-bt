// tree.js — the tree canvas: a card per node of the tree shown (as wide as
// its name: status cap, category glyph, name) and the edges between them,
// lit along the running path; its gestures (docs/ui-rules.md §4: a card's
// click selects, a double-click folds and keeps the selection, a click on
// the background clears it; panning and zooming are camera.js's); a toggle
// on each container's outgoing connector that says +N while folded, whose
// click asks app.js to fold, and a pill for each run of hidden siblings,
// whose click asks app.js to show them (the folds and the hides are
// app.js's shape, focus.js: the canvas draws the shown tree it is given,
// setShown); the displayed state
// and the selection on the cards (paintStatus, paintSelection); and what
// the camera (camera.js) is shown: the whole tree (R), the running
// frontier (F), the selection revealed.
// app.js shows a tree (show, then setShown once the blackboard panel has
// its hierarchy), asks which cards a new tree opens folded (firstFolds),
// paints each render's state and selection, and connects the hooks below
// (KleinTree.connect). The blackboard panel (blackboard.js) paints its key
// outlines onto the cards (cards) and is told when they move or are
// hovered.
// See docs/architecture.md, "Rendering", "Selection" and "The camera".

import * as KleinRecording from "./recording.js";
import * as KleinView from "./view.js";
import * as KleinIcons from "./icons.js";
import * as KleinFormat from "./format.js";
import * as KleinCamera from "./camera.js";
import { restartClass } from "./ui.js";
import { measureText, paintMatches } from "./cardtext.js";

// app.js: whether the canvas is the view shown, bring the Timeline's rows
// for these nodes into view (F), the blackboard panel's marks on the
// cards: put them on whichever cards stand for their nodes after a
// relayout, and a card hovered or left; the uids that ran in the zoomed-in
// strip's window, or null without a recording; fold or unfold a node (its
// layout id), fold the tree down to what ran (V, the uids that ran) and
// show the nodes a pill hides (their layout ids); open a card's menu
// ({uid}) or a pill's ({pill}: its id); and the selection's gestures,
// app.js's one set.
let hooks = { canvasShown: () => true, revealRows() {}, cardsMoved() {}, cardHovered() {},
              ran: () => null, fold() {}, whatRan() {}, showHidden() {}, menu() {}, select() {},
              restoreSelection() {}, clearSelection() {} };

// The tree on the canvas: d3's hierarchy of the shown tree (setShown), folds
// and all (a folded node keeps its children in _children), built afresh on
// every change of what it shows: its nodes, and the caches on them
// (_statusKey, _foldKey), are new each time, so a change repaints every
// card once. Null before the first tree. Its nodes (cards and pills) by
// layout id, its cards by uid, and the pill each hidden node is in, by
// layout id and by uid.
let rootNodeSnapshot = null;
const byId = new Map();
const byUid = new Map();
const pillById = new Map();
const pillByUid = new Map();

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

// "horizontal", the default, grows the tree rightward: root at the left,
// children to its right, siblings top to bottom. "vertical" puts the root at
// the top and its children below. app.js sets it from the settings.
let orientation = "horizontal";

// Each node's card geometry (d.w, d.label, d.truncated: BehaviorTree.CPP
// writes name="Inverter" on an unnamed <Inverter>, so an unnamed node reads
// as its type), measured once per name, or a pill's width, and the number
// of items drawn below it (d.below, what its +N says: the shown tree's,
// focus.js).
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

// The card's class list: its category (the glyph's ink) and whether it opens
// a subtree (the pink ring). "node" stays first so every selectAll("g.node")
// matches. The state is the card's data-status, not a class (paintCards).
function nodeClasses(d) {
    if (d.data.pill) return "node pill";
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
// A fold is app.js's (hooks.fold), which draws it (setShown). A pill's
// click shows the nodes it hides (hooks.showHidden), and selects nothing.
let clickedCard = null;         // the card the last click selected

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
        { depth: d.depth, width: d.w, pill: d._children ? pillWidth(d.below) : 0 })));
    root.each((d) => { d.y = left[d.depth] + d.w / 2; });
}

// Where each card was last laid out, by layout id ({x, y, w}): what the
// next relayout moves cards from. Empty for a new tree.
let placed = new Map();

// The place a card of node d grows out of, or shrinks into, in `places`:
// its nearest ancestor's there (the card it unfolds from, or folds into),
// else the root's place, else the origin.
function anchorIn(places) {
    return (d) => {
        for (let a = d.parent; a; a = a.parent) {
            const place = places.get(a.data.id);
            if (place) return place;
        }
        return places.get(rootNodeSnapshot.data.id) || { x: 0, y: 0, w: rootNodeSnapshot.w };
    };
}

// Lay the tree out again and move everything to its place: the edges, the
// nodes and, for the nodes that just appeared, their cards, out of the card
// above them as it was; the ones that went, into the card above them as it
// is now. Then the displayed state and the blackboard's marks go onto
// whichever cards stand for their nodes now.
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

// The edges (cubic Bézier curves), keyed on stable node id: entering from
// the place their card grows out of, leaving into the one it shrinks into,
// over ms.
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

// The node groups, keyed on stable node id (uid may be null): a card for each
// one entering (appendCards), then all moved to their places over ms.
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

    // Enter sets only what the key alone decides: a card's parts, its name
    // and width (a new tree starts with no cards, show, so an id names one
    // node). Everything drawn from the data that can change for the same
    // key is set here, on the merge, on every relayout: the classes
    // (nothing else puts a class on g.node), the fold toggle (a nested
    // join), its +N and its place, a pill's count and width (a run that
    // grows keeps its key).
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

// The parts of each card entering, in paint order: its tooltip, the rings
// round it, the card itself (a container's fold toggle comes after,
// joinFoldToggles); or a pill's (appendPills).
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

// A pill (docs/ui-rules.md §3, "Hidden pill"): a run of hidden siblings in
// their place among the cards, 22 px high (a row), three dots and the
// count of nodes it hides; the fold toggle's +N pill in look (its
// .fold-pill, .fold-count and .fold-hits, canvas.css), ringed and pulsing
// by the same rule (paintFolds). Its tooltip names what it hides. Behind
// it, a key's writer or reader it hides outlines it (.node-link, as a
// card's; the blackboard panel paints it).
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

// A pill's count, width and parts' places, on every relayout.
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

// The card: its body (outlined in the status colour, canvas.css; the tests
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

// The fold toggle (docs/ui-rules.md §3, "Fold toggle") on every card with
// nodes below it, a nested join: a card that gains or loses its last node
// below gains or loses it. Its +N and its place are set on every relayout
// (placeFoldToggles).
function joinFoldToggles(cards) {
    const toggles = cards.selectAll("g.fold-toggle").data(d => (d.below > 0 ? [d] : []));
    toggles.exit().remove();
    appendFoldToggles(toggles.enter());
    placeFoldToggles(cards.filter(d => d.below > 0));
}

// The toggle's parts: open, a "−" knob shown on hover; folded, a dashed
// stub to a +N pill, ringed in the most urgent status it hides
// (paintFolds). A click on it toggles the fold, and stops there, so it
// never reaches the card.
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

// The toggle's +N and its parts at their places for the orientation, round
// the point TOGGLE_OUT past the card's outgoing edge: on every relayout,
// since the layout setting moves the same cards.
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

// A fold asked for here (a card's double-click, its fold toggle): app.js
// folds or opens the node, and draws the shape (setShown).
function toggleFold(d) {
    if (d && (d.children || d._children)) hooks.fold(d.data.id);
}

// A new tree's first folds (KleinView.defaultFolds), the ids app.js's shape
// gives a tree it meets: none when the whole tree (a layout) fits the
// visible canvas with readable names, else its SubTree cards (in the
// horizontal layout only the innermost ones). Each keeps its own fold, so
// unfolding one shows the ones inside it still folded.
function firstFolds(tree) {
    const root = d3.hierarchy(tree);
    sizeCards(root);
    layOut(root);
    const fit = KleinCamera.fitScale(cardBounds(root.descendants()));
    return KleinView.defaultFolds(tree, fit, orientation);
}

// V, "What ran": app.js folds the tree down to what ran in the zoomed-in
// strip's window (hooks.ran, KleinRecording.ranIn's uids; without a
// recording, what the cards have shown running since the tree was drawn).
function showWhatRan() {
    hooks.whatRan(hooks.ran() ?? shownRun);
}

// The hierarchy node of the node with this uid, folded away or not, or null
// (also before the first tree).
function nodeByUid(uid) {
    return byUid.get(uid) || null;
}

// Cubic Bézier connector drawn card-edge to card-edge: parent bottom-center
// to child top-center when vertical, parent right to child left when
// horizontal. Coords are layout coords (x = sibling axis, y = depth axis).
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

// ------------------------------------------------------------------ //
// A new tree, and what it shows
// ------------------------------------------------------------------ //
// A new tree (a layout): the old one's cards gone, with no state shown on
// it yet. Its hierarchy, every node open, is returned for the blackboard
// panel (KleinBlackboard.show); setShown then puts it on the canvas.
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

// The shown tree (focus.js's shown: `folded` and `below` on every node,
// a pill for each run of hidden siblings) onto the canvas: its hierarchy
// built afresh, a folded node's children in _children, and every card
// moved to its place. The camera: with `fit` it fits the tree once (a new
// tree, V, S, All); with `bring` (layout ids) it brings those cards into
// view, only as far as that takes (a pill's click), when the canvas is
// shown; otherwise it stays.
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

// Lay the whole tree out afresh and fit the camera to it: the layout
// setting.
function draw() {
    updateTreeLayout();
    fitTree();
}

// The hierarchy on the canvas, or null before the first tree.
function hierarchy() {
    return rootNodeSnapshot;
}

// The cards on the canvas and the pills: a d3 selection of g.node, each
// bound to its hierarchy node (shownCard: what stands for a node).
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

// The fold toggles and the pills for a state: +N on the folded cards, the
// "−" knob on the open ones, and each pill. Like the status, a toggle or a
// pill is rewritten only when what it says changed (_foldKey; null on a
// card that (re)appears).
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

// One folded card's toggle, or a pill (KleinView.foldSummary, the one
// summary of what a fold or a pill hides): its ring (data-worst, painted
// by canvas.css), whether it pulses (a Running node inside) and its
// tooltip.
function paintFold(group, d, statusMap) {
    const { worst, running, title } = KleinView.foldSummary(d.data, statusMap);
    const key = worst + "|" + title;
    if (d._foldKey === key) return;
    d._foldKey = key;
    group.attr("data-worst", worst)
        .classed("running", running)
        .select("title").text(title);
}

// A state onto the cards there are, skipping the cards whose status is
// unchanged, and onto the fold toggles and the running path. The status is
// the card's data-status (and data-from, "was X"), which canvas.css paints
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
// the stubs into a +N hiding one, drawn lit (canvas.css .run). Repainted only
// when it changed, or after a relayout redrew the edges (litKey).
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

// ------------------------------------------------------------------ //
// The selection on the cards
// ------------------------------------------------------------------ //
// The selected node's uid (app.js's selection, a node's), or null: its card
// wears the accent ring and shows its fold toggle (data-selected,
// canvas.css), also when a relayout or an unfold brings it back.
let selectedUid = null;

function selectedAttr(d) {
    return d.data.uid != null && d.data.uid === selectedUid ? "" : null;
}

function paintSelection(uid) {
    if (uid === selectedUid) return;
    selectedUid = uid;
    gNodes.selectAll("g.node").attr("data-selected", selectedAttr);
}

// Selecting reveals, once (docs/ui-rules.md §5): app.js has opened the
// folds above the node (focus.js's reveal); the camera moves only if its
// card is not wholly in view (beside the panels, the inspector's inset
// included), and only as far as that takes, at the same zoom.
function reveal(uid) {
    const node = nodeByUid(uid);
    if (node && shownCard(node) === node) KleinCamera.bringIntoView(cardBox(node));
}

// ------------------------------------------------------------------ //
// A search on the cards (find.js)
// ------------------------------------------------------------------ //
// The search's hits (uid -> the matched positions in its name), or null
// without a query, painted on the cards (cardtext.js: dimmed, underlined,
// a fold hiding matches). Typing never unfolds: only committing a match
// reveals it (app.js). Painted again after every relayout, onto the cards
// there are.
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
    paintMatches(gNodes.selectAll("g.node"), gLinks.selectAll("path.link"), rootNodeSnapshot.data, searchHits);
    paintPreview();
}

// The search list's previewed match (uid, or null for none): outlined on
// its card, or on the folded card or the pill that hides it; with
// `camera`, that card is brought into view if it is off-screen, and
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

// The card that stands for a node (a hierarchy node, this one's or an
// earlier one's: the blackboard panel keeps the one show() gave it): its
// own, or the pill it is hidden in, or the outermost folded ancestor's
// when a fold hides that; null for a node not on the canvas.
function shownCard(node) {
    const card = byId.get(node.data.id) || pillById.get(node.data.id);
    return card ? standIn(card) : null;
}

// A card or a pill, or the outermost folded card above it.
function standIn(card) {
    for (let a = card.parent; a; a = a.parent) if (a._children) card = a;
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

// R, a new tree, V and the layout setting: the whole tree, folds and all,
// fitted with its root at the entry point (KleinCamera.fit).
function fitTree() {
    KleinCamera.fit(cardBounds(rootNodeSnapshot.descendants()), orientation);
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
        if (node.data.pill) {               // a pill stands for what runs in it
            if (node.data.uids.some((uid) => statusMap[uid]?.status === "RUNNING")) frontier.push(node);
            return;
        }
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

// Take the camera to whatever the robot is doing right now. No fold opens
// and nothing hidden shows (V does that): a folded card or a pill stands
// for what runs inside it. A finished tree has no frontier, so go to where
// it last had one; a tree that has never run has nothing truer to show
// than the whole tree. With the Timeline view shown, the hidden canvas's
// camera stays as it is: the rows of the same cards and pills (one shown
// tree) are scrolled into view.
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

// The canvas's keys' actions, named in keys.js and run by app.js's one key
// listener. Two camera keys, because there are only two questions the
// camera is ever asked: where is the action (F), and where is everything
// (R). And V, which folds the tree down to what ran in the window (app.js
// refits the camera once). Each says whether it acted: with no tree shown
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
    show, setShown, firstFolds, hierarchy, paintStatus, paintSelection, paintSearch, preview, reveal,
    displayed, nodeByUid, shownCard, cards, runningFrontier, actions, setOrientation, connect,
};

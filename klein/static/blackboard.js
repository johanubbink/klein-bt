// blackboard.js — the Blackboard panel (docs/ui-rules.md §3, "List row"
// and "Panel header"), the sidebar's one panel: under its header a group
// per board, in tree order, each folding, and a 22 px row per key with its
// value and change marks (KleinView.rowMarks). A row's click selects its
// key (app.js's selection; the inspector shows it), and never expands the
// row. The keys are linked to the cards on the canvas: a hovered key row,
// or else the selected key, outlines the cards that write it (solid) and
// read it (dashed), and a hovered card rings its keys' rows. app.js shows
// a new tree's boards (show), the boards at each render (render) and the
// selection (paintSelection), asks what a key links (keyInfo) and
// connects the row's click (connect); the tree's card hover and relayout
// reach here through its hooks (linkCardRows, cardsMoved). The cards are
// tree.js's, handed over by app.js (the cards and shownCard hooks), as is
// frames.js's track.
// See docs/architecture.md, "Rendering" and "Selection".

import * as KleinRenderers from "./renderers.js";
import * as KleinRecording from "./recording.js";
import * as KleinView from "./view.js";
import { catMark, icon } from "./icons.js";
import { restartAttr, syncKeyed, reducedMotion } from "./ui.js";

// app.js: select a key row's key (the selection's gestures, app.js's one
// set); the canvas's cards and pills, a d3 selection (KleinTree.cards),
// and the card that stands for a node, itself, the pill it is hidden in or
// a folded ancestor (KleinTree.shownCard);
// and the blackboard frames' changes, for when there is no recording to
// show (KleinFrames.track): the panel marks changes from it as from a
// segment's track.
let hooks = { select() {}, cards: () => d3.selectAll([]), shownCard: (node) => node,
              frameTrack: null };

// ------------------------------------------------------------------ //
// Boards — one group per subtree, in tree order, values live at 2 Hz
// ------------------------------------------------------------------ //
// The list mirrors the canvas: every subtree that owns a blackboard gets a
// group, nested boards are indented under their parent (14 px a level),
// and each group is bound to the node it belongs to. The root board opens
// on load because it holds the mission's own state; the rest stay closed
// to keep the list scannable.
//
// Open/closed state lives outside the DOM so it survives every update frame.
const bbGroupOpen = {};     // board name -> is its body expanded?
const bbGroupEls = {};      // board name -> { group, header, toggle, body, count, rows, nodes }

let bbLastMode = null;          // the mode the panel was last painted in ("frames": no recording)

// Boards in tree order, from the layout — see collectBoards().
let bbBoardList = [];

const bbGroups = document.getElementById("bb-groups");
const bbCount = document.getElementById("bb-count");
const bbEmpty = document.getElementById("bb-empty");
const sidebar = document.getElementById("sidebar");

// The panel names a board by its last path segment, minus the ::uid suffix
// BehaviorTree.CPP appends to unnamed instances — "MuteRearScannerAndMoveLift",
// not "Pick_SubTree::12/MuteRearScannerAndMoveLift::17". The full path lives
// in the tooltip.
function boardLabel(path) {
    return path.split("/").pop().replace(/::\d+$/, "");
}

// Walk the layout depth-first for every node carrying a board. One pass yields
// tree order, nesting depth, and the node itself — which is what lets a board
// find its card on the canvas. Board names alone could not: an instance
// named in the XML (`park_sequence`) carries no uid in its path.
function collectBoards(root) {
    const boards = [];
    (function walk(node, depth) {
        const board = node.data.board;
        if (board) {
            boards.push({ board, depth, label: boardLabel(board), isRoot: node === root, node });
        }
        // Both branches: a collapsed subtree keeps its children in _children.
        for (const child of node.children || node._children || []) {
            walk(child, board ? depth + 1 : depth);
        }
    })(root, 0);
    return boards;
}

// A board's group: its header, a list row that folds the board (chevron,
// the SubTree glyph, the name, its key count), over its key rows.
function createBBGroup(info) {
    const group = document.createElement("div");
    group.className = "bb-group";
    group.dataset.board = info.board;
    group.style.setProperty("--depth", String(info.depth));

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "bb-group-toggle";
    toggle.title = info.board;      // the full instance path, however long
    toggle.setAttribute("aria-expanded", String(Boolean(bbGroupOpen[info.board])));
    toggle.innerHTML = `<span class="bb-chevron">${icon("chevronRight")}</span>${catMark("SubTree")}`;
    const label = document.createElement("span");
    label.className = "bb-group-name";
    label.textContent = info.label;
    const count = document.createElement("span");
    count.className = "bb-group-count";
    count.dataset.part = "count";
    toggle.append(label, count);
    // Hovering a board's header says which card it belongs to.
    if (info.node) {
        toggle.addEventListener("mouseenter", () => highlightNode(info.node, true));
        toggle.addEventListener("mouseleave", () => highlightNode(info.node, false));
    }

    const body = document.createElement("div");
    body.className = "bb-group-body";
    body.hidden = !bbGroupOpen[info.board];

    const entry = { board: info.board, group, header: toggle, toggle, body, count, rows: {}, nodes: [group] };
    toggle.addEventListener("click", () => setOpen(entry, !bbGroupOpen[info.board]));
    group.append(toggle, body);
    return entry;
}

// Open or close a board's group.
function setOpen(entry, open) {
    bbGroupOpen[entry.board] = open;
    entry.body.hidden = !open;
    // Stop fades on closing, or they replay on opening.
    for (const row of entry.body.querySelectorAll("[data-fresh]")) row.removeAttribute("data-fresh");
    entry.toggle.setAttribute("aria-expanded", String(open));
}

// A key committed from the search (app.js): its board opened if closed,
// and its row scrolled into view only if it is out of view (rules §5.3, a
// list's reveal; nothing on the canvas moves).
function revealKey(board, key) {
    const entry = bbGroupEls[board];
    if (!entry) return;
    if (!bbGroupOpen[board]) setOpen(entry, true);
    entry.rows[key]?.row.scrollIntoView({ block: "nearest" });
}

// A key's row: a list row, not a button (a click selects the key; the
// value's detail is the inspector's). Hovering one outlines the nodes that
// write and read the key on the canvas (linkKey).
function createBBRow(group, key) {
    const row = document.createElement("div");
    row.className = "bb-row";
    row.dataset.key = key;
    markMatch(row, group.board, key);
    if (selectedRef === linkRef(group.board, key)) row.setAttribute("aria-current", "true");

    const keyEl = document.createElement("span");
    keyEl.className = "bb-key";
    keyEl.textContent = key;
    keyEl.title = key;      // long, similar keys truncate alike; hover disambiguates
    const valueEl = document.createElement("span");
    valueEl.className = "bb-value";
    valueEl.dataset.part = "value";
    row.append(keyEl, valueEl);

    // tChange: the change last painted (undefined until the first paint).
    const entry = { row, value: valueEl, text: null, tChange: undefined, nodes: [row] };
    row.addEventListener("click", () => hooks.select({ kind: "key", board: group.board, key }));
    row.addEventListener("mouseenter", () => linkKey(group.board, key, true));
    row.addEventListener("mouseleave", () => linkKey(group.board, key, false));
    // The fade ran out: the change is no longer news.
    row.addEventListener("animationend", (event) => {
        if (event.animationName === "fade-out") row.removeAttribute("data-fresh");
    });
    return entry;
}

// The boards to list, board name -> its info (collectBoards'), in layout
// order first, so the panel reads like the canvas. A board the robot reports
// that the layout never mentioned is still shown, flat at the bottom — cover
// for a robot whose XML omits the instance paths.
function listBoards(boards) {
    const listed = new Map();
    for (const info of bbBoardList) {
        if (info.board in boards && !listed.has(info.board)) listed.set(info.board, info);
    }
    for (const name of Object.keys(boards)) {
        if (listed.has(name)) continue;
        listed.set(name, { board: name, depth: 0, label: name, isRoot: false, node: null });
    }
    return listed;
}

// A subtree whose ports are all remapped to its parent owns nothing. It keeps
// its group so the list still mirrors the tree, but there is nothing to open.
function paintGroupHeader(group, count) {
    const isEmpty = count === 0;
    group.count.textContent = isEmpty ? "—" : String(count);
    group.group.classList.toggle("is-empty", isEmpty);
    group.toggle.disabled = isEmpty;
    group.toggle.title = isEmpty
        ? `${group.board}\nNo values of its own · ports remapped to the parent board`
        : group.board;
}

function paintValue(row, value) {
    const shown = KleinRenderers.renderValue(value);
    if (row.text === shown.summary) return;
    row.value.textContent = shown.summary;
    row.value.title = KleinRenderers.exactText(value);   // exact, on hover
    row.value.classList.toggle("bb-unset", Boolean(shown.missing));
    row.text = shown.summary;
}

// A row's change marks at one `paint` (render): KleinView.rowMarks
// decides, this applies them (data-mark "streaming" or "changed", and the
// data-fresh fade) and notes whether a row keeps a mark.
function markRow(row, ref, shown, paint) {
    const change = KleinRecording.bbChange(paint.track, ref.board, ref.key, paint.rule.t);
    const marks = KleinView.rowMarks({ ...paint.rule, change, shown, seen: row.tChange });
    row.tChange = change.tChange;
    const mark = marks.streaming ? "streaming" : marks.marked ? "changed" : null;
    if (mark) {
        row.row.dataset.mark = mark;
        paint.marked = true;
    } else {
        delete row.row.dataset.mark;
    }
    if (marks.fade === "restart") restartAttr(row.row, "data-fresh");
    else if (marks.fade === "clear") row.row.removeAttribute("data-fresh");
}

// One board's header and rows. A closed board, or the collapsed sidebar,
// shows no row: nothing fades.
function paintGroup(group, entries, paint) {
    // The robot's map order is arbitrary (it walks an unordered_map), so
    // sort to keep rows from reshuffling under the reader between frames.
    const keys = Object.keys(entries).sort();
    paintGroupHeader(group, keys.length);
    const shown = !group.body.hidden && !sidebar.classList.contains("collapsed");
    syncKeyed(group.body, keys, group.rows, (key) => createBBRow(group, key), (row, key) => {
        paintValue(row, entries[key]);
        markRow(row, { board: group.board, key }, shown, paint);
    });
}

// One Tab stop for the list: the first board header that opens (arrows
// belong to the dashboard's keys, docs/ui-rules.md §6, so the list has no
// focus to move within).
function paintTabStop() {
    let stop = true;
    for (const toggle of bbGroups.querySelectorAll(".bb-group-toggle")) {
        toggle.tabIndex = stop && !toggle.disabled ? 0 : -1;
        if (!toggle.disabled) stop = false;
    }
}

// `boards` as of time `t` in the blackboard `track` (a segment's, or by
// default the frames' track, at its newest), shown in `mode`
// ("live", "playing", "paused"); `empty`: what the panel says listing no
// board. Each row's marks are KleinView.rowMarks': a mode or source switch
// only primes the rows. The header counts the keys. Returns whether a row
// kept a mark that time ends (streaming, or the static mark): see
// KleinView.marksAgeOut, and docs/architecture.md, "Rendering".
function render(boards, { track = hooks.frameTrack, t = track.tLast, mode = "live",
                         empty = "No blackboards" } = {}) {
    const painting = track === hooks.frameTrack ? "frames" : mode;
    const rule = { t, mode, primed: painting === bbLastMode, reducedMotion: reducedMotion() };
    bbLastMode = painting;
    // marked: a row has a mark that time ends
    const paint = { track, rule, marked: false };
    const listed = listBoards(boards);
    syncKeyed(bbGroups, [...listed.keys()], bbGroupEls, (name) => createBBGroup(listed.get(name)),
              (group, name) => paintGroup(group, boards[name], paint));
    paintTabStop();

    const keys = Object.values(boards).reduce((n, entries) => n + Object.keys(entries).length, 0);
    bbCount.textContent = listed.size ? String(keys) : "";
    // Per-board dashes cover empty boards; this line is for having none at all.
    bbEmpty.hidden = listed.size > 0;
    bbEmpty.textContent = empty;
    return paint.marked;
}

// A new tree means new boards: drop the old ones rather than leave values that
// will never update again.
function reset() {
    hooks.frameTrack?.clear();
    bbGroups.textContent = "";
    for (const key of Object.keys(bbGroupEls)) delete bbGroupEls[key];
    for (const key of Object.keys(bbGroupOpen)) delete bbGroupOpen[key];
    // The root board carries the mission's own state, so it is the one worth
    // seeing without a click.
    for (const info of bbBoardList) bbGroupOpen[info.board] = info.isRoot;
    bbCount.textContent = "";
    bbEmpty.hidden = false;
    bbEmpty.textContent = "No values";
}

// A new tree, before its cards are drawn (KleinTree.setShown): its boards in
// tree order and the keys its nodes bind, and the panel emptied for them.
function show(root) {
    bbBoardList = collectBoards(root);
    bbLinks = indexBindings(root);
    linkedRef = null;
    selectedRef = null;
    linkedRows = [];
    linkedCard = null;
    reset();
}

// Hovering a board's header says which card it belongs to, without moving
// anything. The canvas builds its hierarchy afresh on every fold, so its
// card is found by the node's id.
function highlightNode(node, on) {
    hooks.cards().filter(d => d.data.id === node.data.id)
        .select(".node-rect").classed("highlight", on);
}

// ------------------------------------------------------------------ //
// Keys and cards, linked on hover and by the selection — from the
// layout's port bindings
// ------------------------------------------------------------------ //
// Each node lists the blackboard entries its ports reach (`bindings`, see
// docs/protocol.md): a hovered key row, or else the selected key, outlines
// its writers (out/inout) solid and its readers dashed; a hovered card
// marks its keys' rows.
function linkRef(board, key) {
    return board + "\u0000" + key;
}
function linkOf(binding) {
    return linkRef(binding.board, binding.key);
}

// linkRef -> {writers, readers}: Sets of hierarchy nodes in tree order. A node
// that both reads and writes an entry is a writer. Built per tree (show).
let bbLinks = new Map();

function indexBindings(root) {
    const links = new Map();
    KleinRecording.eachNode(root, (node) => {
        for (const b of node.data.bindings || []) {
            const ref = linkOf(b);
            if (!links.has(ref)) links.set(ref, { writers: new Set(), readers: new Set() });
            links.get(ref)[b.dir === "in" ? "readers" : "writers"].add(node);
        }
    });
    for (const link of links.values()) for (const node of link.writers) link.readers.delete(node);
    return links;
}

// What the inspector says of a key besides its value: its board as the
// panel names it, and its writers and readers in tree order, each
// {uid, name, category, type}.
function keyInfo(board, key) {
    const link = bbLinks.get(linkRef(board, key));
    const info = bbBoardList.find((b) => b.board === board);
    const nodes = (set) => [...(set || [])].map(({ data }) =>
        ({ uid: data.uid, name: data.name, category: data.category, type: data.type }));
    return { label: info ? info.label : board, writers: nodes(link?.writers),
             readers: nodes(link?.readers) };
}

let linkedRef = null;           // the key row hovered, as a linkRef
let selectedRef = null;         // the key selected, as a linkRef

function linkKey(board, key, on) {
    const ref = linkRef(board, key);
    if (!on && linkedRef !== ref) return;
    linkedRef = on ? ref : null;
    paintKeyLink();
}

// The selection (app.js, on every render): a selected key's row is
// aria-current, and its writers and readers are outlined while no row is
// hovered.
function paintSelection(sel) {
    const ref = sel?.kind === "key" ? linkRef(sel.board, sel.key) : null;
    if (ref === selectedRef) return;
    rowOf(selectedRef)?.removeAttribute("aria-current");
    selectedRef = ref;
    rowOf(ref)?.setAttribute("aria-current", "true");
    paintKeyLink();
}

function rowOf(ref) {
    if (!ref) return null;
    const [board, key] = ref.split("\u0000");
    return bbGroupEls[board]?.rows[key]?.row || null;
}

// The hovered (or else the selected) key's outlines, onto whichever cards
// stand for its nodes now (also after a fold: cardsMoved). Each card keeps
// the role last painted on it (`_linkRole`, on the element: a card that
// (re)appears is a new element, so it is painted afresh).
function paintKeyLink() {
    const ref = linkedRef || selectedRef;
    const link = ref && bbLinks.get(ref);
    const roles = new Map();
    if (link) {
        for (const node of link.readers) roles.set(hooks.shownCard(node), "read");
        for (const node of link.writers) roles.set(hooks.shownCard(node), "write");   // wins
    }
    hooks.cards().each(function(d) {
        const role = roles.get(d) || null;
        if (this._linkRole === role) return;
        this._linkRole = role;
        const outline = this.querySelector(".node-link");
        outline.classList.toggle("write", role === "write");
        outline.classList.toggle("read", role === "read");
    });
}

// The search list's previewed key ({board, key}, or null for none),
// outlined as a hovered row is (find.js, through app.js).
function previewKey(key) {
    linkedRef = key ? linkRef(key.board, key.key) : null;
    paintKeyLink();
}

// The search's keys (linkRefs, or null without a query): a row that
// doesn't match at 35 % (docs/ui-rules.md §3, "List row").
let searchRefs = null;

function paintSearch(refs) {
    if (refs === searchRefs) return;
    searchRefs = refs;
    for (const group of Object.values(bbGroupEls)) {
        for (const [key, entry] of Object.entries(group.rows)) markMatch(entry.row, group.board, key);
    }
}

function markMatch(row, board, key) {
    if (searchRefs) row.dataset.match = searchRefs.has(linkRef(board, key)) ? "yes" : "no";
    else delete row.dataset.match;
}

let linkedRows = [];            // the rows a hovered card marked
let linkedCard = null;          // the card hovered, if any

// A hovered card's keys, marked in the panel (KleinTree's cardHovered). A
// folded card stands for the nodes it hides too, as their outlines go to it;
// clicking it to fold or unfold marks them again (cardsMoved).
function linkCardRows(card, on) {
    for (const row of linkedRows) row.classList.remove("linked");
    linkedRows = [];
    linkedCard = on ? card : null;
    if (!on) return;
    const nodes = [];
    if (card._children) KleinRecording.eachNode(card, (node) => nodes.push(node));
    else nodes.push(card);
    for (const node of nodes) {
        for (const b of node.data.bindings || []) {
            const row = bbGroupEls[b.board]?.rows[b.key]?.row;
            if (row && !row.classList.contains("linked")) {
                row.classList.add("linked");
                linkedRows.push(row);
            }
        }
    }
}

// The cards were laid out again (KleinTree: a new tree, a fold, the layout
// selector): the hovered or selected key's outlines and the hovered card's
// rows go onto whichever cards stand for their nodes now. A fold builds the
// canvas's hierarchy afresh: the hovered card is its node's card now, if
// it still has one.
function cardsMoved() {
    paintKeyLink();
    if (!linkedCard) return;
    const card = hooks.shownCard(linkedCard);
    linkCardRows(card, card?.data.id === linkedCard.data.id);
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { show, render, reset, linkCardRows, cardsMoved, paintSelection, keyInfo, previewKey,
         paintSearch, revealKey, connect,
         bbGroupEls, bbGroupOpen };

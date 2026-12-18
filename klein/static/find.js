// find.js — the search field (docs/ui-rules.md §3 row 6, §6), top right
// in both views, at one place that never moves: a leading search icon, the
// match count inside ("1/5"), ✕ to clear, and a `/` key chip only while it
// is empty and unfocused. One query, shared by the views.
//   Tree view ("Search"): search.js's ranked results, nodes then keys, in a
//     list under the field while it has the focus (rules §3 row 11: the
//     active row selected, with the keyboard's accent inset). ↑ / ↓ move
//     through it and preview the match (outlined, its card brought into
//     view, nothing unfolded: app.js's preview hook); Enter / Shift+Enter
//     commit the next / previous one, as does a row's click (app.js
//     selects it, which reveals a node), and leave the field, so n / N
//     step on at once and every other key is the app's again. The canvas
//     dims what doesn't match and underlines what does (app.js reads
//     hits()).
//   Timeline view ("Filter"): the same query filters the Timeline's rows
//     and the Log's (search.js's nameFilter, read through query()); the
//     count is the nodes it keeps (filtering() says whether it keeps any
//     out). No list.
// Esc closes the list, then clears the query and leaves the field (app.js's
// Esc steps: closeList, clear). app.js's keys reach it through actions,
// and it passes a new query on to the Timeline and the Log (changed).
// See docs/architecture.md, "Search".

import * as KleinSearch from "./search.js";
import * as KleinIcons from "./icons.js";
import * as KleinViews from "./views.js";
import { shownResults, stepShown, listHtml } from "./findlist.js";
import { setText } from "./ui.js";

// app.js: preview a result (or null: none), commit one (select it), the
// query changed (its text: the Log's filter, and a render), and a node
// result's menu ({uid}).
let hooks = { preview() {}, commit() {}, changed() {}, menu() {} };

const field = document.getElementById("find");
const input = document.getElementById("find-input");
const count = document.getElementById("find-count");
const clearButton = document.getElementById("find-clear");
const chip = document.getElementById("find-chip");
const list = document.getElementById("find-list");
document.getElementById("find-icon").innerHTML = KleinIcons.icon("search");
clearButton.innerHTML = KleinIcons.icon("x");

let query = "";
let open = false;                   // the list is shown
let active = 0;                     // the list's active row
let committed = false;              // Enter (or a row's click) chose a match: n / N step on
// What the Tree view searches (update): {nodes, keys, state, stateKey}, and
// its results for the query, as one list of items (nodes, then keys).
let subjects = { nodes: [], keys: [], state: {}, stateKey: null };
let keysSig = null;                 // the boards' keys the key list was built for
let results = KleinSearch.searchAll([], [], "");
let items = [];
let hitMap = null;
let keyRefs = null;
let kept = 0;                       // the nodes the Timeline view's filter keeps
let resultsKey = null;
let listKey = null;

function treeView() {
    return KleinViews.view() === "tree";
}

// ------------------------------------------------------------------ //
// Results
// ------------------------------------------------------------------ //
// The query's results, again only when it, the tree, the keys or (with a
// status prefix, is:) the state changed: an is: query is ranked once per
// moment shown, not on every render.
function refresh() {
    const { status } = KleinSearch.parse(query);
    const { nodes, keys, stateKey } = subjects;
    const last = resultsKey;
    if (last && last.query === query && last.nodes === nodes && last.keys === keys
        && (!status || last.stateKey === stateKey)) return;
    resultsKey = { query, nodes, keys, stateKey };
    results = KleinSearch.searchAll(subjects.nodes, subjects.keys, query, subjects.state);
    items = [...results.nodes.map((r) => ({ kind: "node", ...r })),
             ...results.keys.map((r) => ({ kind: "key", ...r }))];
    const searching = Boolean(query.trim());
    hitMap = searching ? new Map(results.nodes.map((r) => [r.uid, r.pos])) : null;
    keyRefs = searching ? new Set(results.keys.map((r) => `${r.board}\0${r.key}`)) : null;
    const keep = KleinSearch.nameFilter(query);
    kept = keep ? subjects.nodes.filter((n) => keep(n.name, n.subtree)).length : 0;
    active = Math.min(active, Math.max(items.length - 1, 0));
}

// The uid -> matched positions of every node found, for the canvas; null
// without a query. The same Map until the results change.
function hits() {
    return hitMap;
}

// The keys found, as "board\0key", for the Blackboard panel; null without
// a query. The same Set until the results change.
function keyHits() {
    return keyRefs;
}

// The query, for the Timeline's and the Log's filter (search.js's
// nameFilter reads it).
function current() {
    return query;
}

// Whether the query filters the Timeline's and the Log's rows (it has a
// word: a status prefix alone filters nothing there).
function filtering() {
    return KleinSearch.parse(query).terms.length > 0;
}

// ------------------------------------------------------------------ //
// The field and the list
// ------------------------------------------------------------------ //
// What the field shows: the placeholder for the view, the count, ✕ while
// filled, the key chip while empty and unfocused, and the list.
function paint() {
    const focused = document.activeElement === input;
    const tree = treeView();
    input.placeholder = tree ? "Search" : "Filter";
    input.setAttribute("aria-label", input.placeholder);
    setText(count, countText(tree));
    clearButton.hidden = !query;
    chip.hidden = Boolean(query) || focused;
    field.classList.toggle("filled", Boolean(query));
    const shown = open && tree && Boolean(query.trim());
    list.hidden = !shown;
    input.setAttribute("aria-expanded", String(shown));
    if (shown) paintList();
    else listKey = null;
}

// "1/5" (the active match of five) in the Tree view, the nodes kept in
// the Timeline view; "0" for none; nothing without a query.
function countText(tree) {
    if (!query.trim()) return "";
    if (!tree) return String(kept);
    return items.length ? `${active + 1}/${items.length}` : "0";
}

// The list (findlist.js), rebuilt when a row, the active one or a shown
// node's status changed.
function paintList() {
    const shown = shownResults(results);
    const statusOf = (uid) => subjects.state[uid] || { status: "IDLE", from: null };
    const key = [query, active, items.length,
                 shown.nodes.map((r) => `${r.uid}:${statusOf(r.uid).status}:${statusOf(r.uid).from}`),
                 shown.keys.map((r) => `${r.board}\0${r.key}`)].join("|");
    if (key === listKey) return;
    listKey = key;
    list.innerHTML = listHtml(results, subjects, active);
}

// ------------------------------------------------------------------ //
// What a press or a click does
// ------------------------------------------------------------------ //
// The active row moved (↑ / ↓): scrolled into the list's view (only
// then: it costs a layout), and previewed.
function setActive(i) {
    active = (i + items.length) % items.length;
    input.setAttribute("aria-activedescendant", `find-row-${active}`);
    paint();
    list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
    hooks.preview(items[active], { camera: true });
}

// A new query: the first match is the active one, nothing committed; the
// Timeline and the Log list again, and a render dims the canvas.
function changed() {
    committed = false;
    active = 0;
    open = treeView() && document.activeElement === input;
    refresh();
    paint();
    hooks.preview(open ? items[0] || null : null, { camera: false });
    hooks.changed(query);
}

input.addEventListener("input", () => {
    query = input.value;
    changed();
});
input.addEventListener("focus", () => {
    open = treeView();
    paint();
});
input.addEventListener("blur", () => {
    open = false;
    paint();
    hooks.preview(null, { camera: false });
});
clearButton.addEventListener("click", () => clear());
// A row's mousedown keeps the focus in the field until its click commits it.
list.addEventListener("mousedown", (event) => event.preventDefault());
list.addEventListener("click", (event) => {
    const row = event.target.closest(".find-row");
    if (row) commitAt(Number(row.dataset.i));
});
// A node result right-clicked: its node's menu, as its card's.
list.addEventListener("contextmenu", (event) => {
    const row = event.target.closest(".find-row[data-uid]");
    if (row) hooks.menu(event, { uid: Number(row.dataset.uid) });
});

// Commit result i: the list closes and the focus leaves the field.
function commitAt(i) {
    if (!items.length) return false;
    active = (i + items.length) % items.length;
    committed = true;
    open = false;
    input.blur();
    paint();
    hooks.preview(null, { camera: false });
    hooks.commit(items[active]);
    return true;
}

// Enter / Shift+Enter in the field (Tree view): the active match, then the
// next (+1) or previous (-1) once one is committed.
function commitStep(dir) {
    if (!treeView() || !items.length) return false;
    return commitAt(committed || dir < 0 ? active + dir : active);
}

// ↑ / ↓ in the field (Tree view): the list opens, its active row moves
// through the rows it shows (findlist.js's stepShown) and is previewed.
function previewStep(dir) {
    if (!treeView() || !items.length) return false;
    const opening = !open;
    open = true;
    setActive(stepShown(results, active, dir, opening));
    return true;
}

// n / N with the focus elsewhere, while a search is committed.
function matchStep(dir) {
    if (!committed || !query.trim() || !treeView()) return false;
    refresh();
    return commitAt(active + dir);
}

// / and Ctrl/Cmd+F: the focus in the field, its text selected (Enter then
// commits the next match once one is committed).
function focus() {
    input.focus();
    input.select();
    return true;
}

// Esc, first: the list closes. Says whether it did.
function closeList() {
    if (!open || list.hidden) return false;
    open = false;
    paint();
    hooks.preview(null, { camera: false });
    return true;
}

// Esc, next (and ✕): the query cleared and the field left. Says whether
// there was anything to do.
function clear() {
    const focused = document.activeElement === input;
    if (!query && !focused) return false;
    input.blur();
    if (query) setQuery("");
    else paint();
    return true;
}

// Fill the field, as if typed.
function setQuery(text) {
    input.value = query = text;
    changed();
}

// The keys of the boards shown, [{board, key, label}] board by board, each
// board's keys sorted: the same array until the boards' keys or the tree
// change.
function keysOf(boards, boardLabel, nodes) {
    const sig = Object.entries(boards || {}).map(([b, e]) => `${b}\0${Object.keys(e).join("\0")}`).join("\n");
    if (sig === keysSig && nodes === subjects.nodes) return subjects.keys;
    keysSig = sig;
    const keys = [];
    for (const [board, entries] of Object.entries(boards || {})) {
        const label = boardLabel(board);
        for (const key of Object.keys(entries).sort()) keys.push({ board, key, label });
    }
    return keys;
}

// app.js on every render: what the Tree view searches, {nodes: [{uid, name,
// type, category, subtree}] in tree order (KleinRecording.searchNodes),
// boards: the boards shown ({board: {key: value}}, or null), boardLabel:
// board -> its name as the Blackboard panel shows it, state: {uid:
// {status, from}}, stateKey: the state in a word (the same word, the same
// state)}.
function update({ nodes, boards, boardLabel, state, stateKey }) {
    subjects = { nodes, keys: keysOf(boards, boardLabel, nodes), state, stateKey };
    refresh();
    paint();
}

KleinViews.onView(() => {
    open = false;
    refresh();
    paint();
});

const actions = {
    search: focus,
    commitNext: () => commitStep(1), commitPrevious: () => commitStep(-1),
    previewNext: () => previewStep(1), previewPrevious: () => previewStep(-1),
    nextMatch: () => matchStep(1), previousMatch: () => matchStep(-1),
};

// For the tests: the query, the list as shown (each row's uid or board and
// key, the active one), the count, and whether a search is committed.
function debug() {
    const rows = [...list.querySelectorAll(".find-row")].map((r) => (r.dataset.uid
        ? { uid: Number(r.dataset.uid) } : { board: r.dataset.board, key: r.dataset.key }));
    return { query, open: !list.hidden, rows, active: list.hidden ? null : active,
             count: count.textContent, committed, chip: !chip.hidden,
             placeholder: input.placeholder, focused: document.activeElement === input };
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, hits, keyHits, current as query, filtering, closeList, clear, actions, debug, connect };

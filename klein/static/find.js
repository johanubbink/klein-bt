// find.js — the search field (docs/ui-rules.md §3 row 6, §6), top right
// in both views, at one place that never moves. One query, shared by the
// views: in the Tree view a list of search.js's ranked results (nodes, then
// keys) that ↑ / ↓ preview and Enter commits, leaving the field so n / N step
// on; in the Timeline view a filter of the Timeline's and the Log's rows.

import * as KleinSearch from "./search.js";
import * as KleinIcons from "./icons.js";
import * as KleinViews from "./views.js";
import { shownResults, stepShown, listHtml } from "./findlist.js";
import { setText } from "./ui.js";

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
let open = false;
let active = 0;
let committed = false;              // Enter (or a row's click) chose a match: n / N step on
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

// Ranked again only when the query, the tree, the keys or (with an is:
// prefix) the state changed, not on every render.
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

// uid -> matched positions, null without a query; the same Map until the
// results change.
function hits() {
    return hitMap;
}

// "board\0key"s, null without a query; the same Set until the results change.
function keyHits() {
    return keyRefs;
}

function current() {
    return query;
}

// A status prefix alone filters nothing there.
function filtering() {
    return KleinSearch.parse(query).terms.length > 0;
}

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

// "1/5" in the Tree view, the nodes kept in the Timeline view.
function countText(tree) {
    if (!query.trim()) return "";
    if (!tree) return String(kept);
    return items.length ? `${active + 1}/${items.length}` : "0";
}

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

// Scrolled into the list's view only here: it costs a layout.
function setActive(i) {
    active = (i + items.length) % items.length;
    input.setAttribute("aria-activedescendant", `find-row-${active}`);
    paint();
    list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
    hooks.preview(items[active], { camera: true });
}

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
list.addEventListener("contextmenu", (event) => {
    const row = event.target.closest(".find-row[data-uid]");
    if (row) hooks.menu(event, { uid: Number(row.dataset.uid) });
});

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

// The active match, then the next (+1) or previous (-1) once one is committed.
function commitStep(dir) {
    if (!treeView() || !items.length) return false;
    return commitAt(committed || dir < 0 ? active + dir : active);
}

function previewStep(dir) {
    if (!treeView() || !items.length) return false;
    const opening = !open;
    open = true;
    setActive(stepShown(results, active, dir, opening));
    return true;
}

function matchStep(dir) {
    if (!committed || !query.trim() || !treeView()) return false;
    refresh();
    return commitAt(active + dir);
}

function focus() {
    input.focus();
    input.select();
    return true;
}

// Esc, first.
function closeList() {
    if (!open || list.hidden) return false;
    open = false;
    paint();
    hooks.preview(null, { camera: false });
    return true;
}

// Esc, next (and ✕).
function clear() {
    const focused = document.activeElement === input;
    if (!query && !focused) return false;
    input.blur();
    if (query) setQuery("");
    else paint();
    return true;
}

function setQuery(text) {
    input.value = query = text;
    changed();
}

// The same array until the boards' keys or the tree change.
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

// app.js on every render. `stateKey`: the state in a word (same word, same state).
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

function debug() {
    const rows = [...list.querySelectorAll(".find-row")].map((r) => (r.dataset.uid
        ? { uid: Number(r.dataset.uid) } : { board: r.dataset.board, key: r.dataset.key }));
    return { query, open: !list.hidden, rows, active: list.hidden ? null : active,
             count: count.textContent, committed, chip: !chip.hidden,
             placeholder: input.placeholder, focused: document.activeElement === input };
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, hits, keyHits, current as query, filtering, closeList, clear, actions, debug, connect };

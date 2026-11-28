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
// Esc steps: closeList, clear). app.js's keys reach it through actions;
// the Timeline and the Log hear of a new query (onChange).
// See docs/architecture.md, "Search".

import * as KleinSearch from "./search.js";
import * as KleinIcons from "./icons.js";
import * as KleinRail from "./rail.js";
import { setText } from "./ui.js";

// The most rows the list shows per group; the count says how many match.
const LIST_MAX = 50;

// app.js: preview a result (or null: none), commit one (select it), and
// the query changed (a render: the canvas's dimming).
let hooks = { preview() {}, commit() {}, changed() {} };
const listeners = [];               // onChange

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
// What the Tree view searches (update): {nodes, keys, state}, and its
// results for the query, as one list of items (nodes, then keys).
let subjects = { nodes: [], keys: [], state: {} };
let results = KleinSearch.searchAll([], [], "");
let items = [];
let hitMap = null;
let keyRefs = null;
let kept = 0;                       // the nodes the Timeline view's filter keeps
let resultsKey = null;
let listKey = null;

function treeView() {
    return KleinRail.view() === "tree";
}

// ------------------------------------------------------------------ //
// Results
// ------------------------------------------------------------------ //
// The query's results, again only when it, the tree, the keys or (with a
// status prefix) the state changed.
function refresh() {
    const { status } = KleinSearch.parse(query);
    const keys = subjects.keys.map((k) => `${k.board}\0${k.key}`).join("\n");
    const last = resultsKey;
    if (last && last.query === query && last.nodes === subjects.nodes && last.keys === keys
        && (!status || last.state === subjects.state)) return;
    resultsKey = { query, nodes: subjects.nodes, keys, state: subjects.state };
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

// The list: "Nodes", then "Keys", each row a result; "No matches" for none.
// Rebuilt when a row, the active one or a shown node's status changed.
function paintList() {
    const shownNodes = results.nodes.slice(0, LIST_MAX);
    const shownKeys = results.keys.slice(0, LIST_MAX);
    const statusOf = (uid) => subjects.state[uid] || { status: "IDLE", from: null };
    const key = [query, active, items.length,
                 shownNodes.map((r) => `${r.uid}:${statusOf(r.uid).status}:${statusOf(r.uid).from}`),
                 shownKeys.map((r) => `${r.board}\0${r.key}`)].join("|");
    if (key === listKey) return;
    listKey = key;
    const byUid = new Map(subjects.nodes.map((n) => [n.uid, n]));
    let html = items.length ? "" : '<div class="find-empty">No matches</div>';
    if (shownNodes.length) {
        html += '<div class="find-group">Nodes</div>'
            + shownNodes.map((r, i) => nodeRow(r, byUid.get(r.uid), statusOf(r.uid), i)).join("");
    }
    if (shownKeys.length) {
        html += '<div class="find-group">Keys</div>'
            + shownKeys.map((r, i) => keyRow(r, results.nodes.length + i)).join("");
    }
    list.innerHTML = html;
}

function escapeHtml(text) {
    return String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

// A name with its matched characters marked.
function marked(text, pos) {
    const hit = new Set(pos);
    let html = "";
    for (let i = 0; i < text.length; i++) {
        const c = escapeHtml(text[i]);
        html += hit.has(i) ? `<mark>${c}</mark>` : c;
    }
    return html.replace(/<\/mark><mark>/g, "");
}

function rowStart(i, data) {
    return `<div class="find-row" role="option" id="find-row-${i}" data-i="${i}" ${data}`
        + ` aria-selected="${i === active}">`;
}

// A node's row: its status mark, category glyph, name, owning subtree, uid.
function nodeRow(r, node, entry, i) {
    return rowStart(i, `data-uid="${r.uid}"`)
        + KleinIcons.statusMark(entry.status, entry.from)
        + KleinIcons.catMark(node.category, node.type)
        + `<span class="find-name">${marked(node.name, r.pos)}</span>`
        + `<span class="find-owner">${escapeHtml(node.subtree)}</span>`
        + `<span class="find-uid">#${r.uid}</span></div>`;
}

// A key's row: the key, its board as the Blackboard panel names it.
function keyRow(r, i) {
    const label = subjects.keys.find((k) => k.board === r.board && k.key === r.key)?.label || r.board;
    return rowStart(i, `data-board="${escapeHtml(r.board)}" data-key="${escapeHtml(r.key)}"`)
        + '<span class="find-blank"></span>'
        + `<span class="find-name find-key">${marked(r.key, r.pos)}</span>`
        + `<span class="find-owner">${escapeHtml(label)}</span></div>`;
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
    for (const fn of listeners) fn(query);
    hooks.changed();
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

// ↑ / ↓ in the field (Tree view): the list opens, its active row moves and
// is previewed.
function previewStep(dir) {
    if (!treeView() || !items.length) return false;
    const wasOpen = open;
    open = true;
    setActive(wasOpen ? active + dir : active);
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

// Fill the field from elsewhere (the Log's subtree cell), as if typed.
function setQuery(text) {
    input.value = query = text;
    changed();
}

// app.js on every render: what the Tree view searches, {nodes: [{uid, name,
// type, category, subtree}] in tree order, keys: [{board, key, label}],
// state: {uid: {status, from}}}.
function update(next) {
    subjects = next;
    refresh();
    paint();
}

KleinRail.onView(() => {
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

// The Timeline and the Log: fn(query) after every change of the query.
function onChange(fn) {
    listeners.push(fn);
}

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

export { update, hits, keyHits, current as query, filtering, setQuery, closeList, clear, actions, onChange, debug,
         connect };

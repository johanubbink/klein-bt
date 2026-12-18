// rows.js — the Timeline's rows (timeline.js paints their tracks): one per
// node of the drawn tree, in tree order, a section per subtree
// (KleinRecording.timelineSections), and a row per blackboard key under
// the node that opens its board. A node row's label is its chevron,
// category glyph and name, and folded the ringed +N it hides; a pill's
// row (a run of hidden siblings) is its ringed ⋯ N and its nodes' names;
// a key row's is its name and its value at the cursor. They draw the
// shown tree (focus.js: one shape for the canvas, the rows and the tree
// map), counting nothing themselves; a fold or a pill's click asked for
// here goes to timeline.js's hooks. A selection's row (app.js has opened
// the folds above it) scrolls into view, once (reveal). What they show at
// the cursor: the selected row, a selected key's writers and readers
// outlined (a hidden one on its pill's row), a node hovered elsewhere
// outlined, each folded row's and pill's ring in its worst status and its
// tooltip (KleinView.foldSummary).
// See docs/architecture.md, "The Timeline view".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import * as V from "./view.js";
import { same } from "./selection.js";
import { catMark, icon } from "./icons.js";
import { renderValue } from "./renderers.js";
import { formatCount } from "./format.js";

// The panel scrolls the rows under its sticky axis (.tl-head).
const panel = document.getElementById("tl-panel");
const head = panel.querySelector(".tl-head");
const rowsEl = document.getElementById("tl-rows");

// The rows scroll a whole row at a time (timeline.css snaps them) and end on
// a whole row at the panel's bottom, so scrolled to the end no part of one
// shows under the stuck header either.
new ResizeObserver(() => {
    const row = parseFloat(getComputedStyle(panel).getPropertyValue("--row"));
    rowsEl.style.paddingBottom = `${Math.max(0, panel.clientHeight - head.offsetHeight) % row}px`;
}).observe(panel);

let root = null;                    // the shown tree, as refresh() was last given
let byId = new Map();               // its nodes (cards and pills) by id
let built = null;                   // what the rows were built for: {tree, key}
let builds = 0;
let rowsKey = null;
let stateKey = null;
let valuesKey = null;
let rowEls = [];                    // [{el, track, item, header, badge, value}] in tree order

// ------------------------------------------------------------------ //
// Building them
// ------------------------------------------------------------------ //
// The first node of the shown tree that passes `test`, or null.
function nodeWith(test) {
    let found = null;
    if (root) R.eachNode(root, (node) => { if (!found && test(node)) found = node; });
    return found;
}

// The folded nodes' ids: the shown tree's, the one fold set.
function folds() {
    return R.foldedIds(root);
}

// The keys a segment has recorded, by board: {board: [key, …]}.
function keysOf(seg) {
    const out = {};
    if (!seg) return out;
    for (const { board, key } of seg.bb.keys.values()) (out[board] ||= []).push(key);
    for (const keys of Object.values(out)) keys.sort();
    return out;
}

function rowLabel(item) {
    const label = document.createElement("span");
    label.className = "tl-label";
    label.style.paddingLeft = `${8 + item.depth * 14}px`;
    return label;
}

// A container's chevron (the shared fold), or its empty place.
function chevron(item, label) {
    if (!item.expandable) {
        label.appendChild(document.createElement("span")).className = "tl-chevron";
        return;
    }
    const button = label.appendChild(document.createElement("button"));
    button.type = "button";
    button.className = "tl-chevron";
    button.dataset.part = "chevron";
    button.innerHTML = icon(item.folded ? "chevronRight" : "chevronDown");
    button.setAttribute("aria-expanded", String(!item.folded));
    button.setAttribute("aria-label", `${item.folded ? "Unfold" : "Fold"} ${item.name}`);
    button.title = item.folded ? "Unfold" : "Fold";
}

// A pill's row label (docs/ui-rules.md §3, "Hidden pill"): the ringed
// dots and count of the nodes it hides, then their names; its click shows
// them.
function pillLabel(item, row) {
    const label = rowLabel(item);
    label.title = `${item.hidden} hidden: ${item.names.join(", ")}`;
    label.appendChild(document.createElement("span")).className = "tl-chevron";
    row.badge = label.appendChild(document.createElement("span"));
    row.badge.className = "tl-fold tl-pill";
    row.badge.dataset.part = "pill";
    row.badge.innerHTML = `${icon("ellipsis")}<span>${formatCount(item.hidden)}</span>`;
    label.appendChild(document.createElement("span")).className = "tl-pill-names";
    label.lastChild.textContent = item.names.join(", ");
    return label;
}

// A node's row label: chevron, category glyph, name, and folded the ringed
// +N it hides.
function nodeLabel(item, row) {
    if (item.pill) return pillLabel(item, row);
    const label = rowLabel(item);
    label.title = `${item.type} "${item.name}"` + (item.uid !== null ? ` #${item.uid}` : "");
    chevron(item, label);
    label.appendChild(document.createElement("span")).className = "tl-glyph";
    label.lastChild.innerHTML = catMark(item.category, item.type);
    label.appendChild(document.createElement("span")).className = "tl-name";
    label.lastChild.textContent = item.name;
    if (item.folded) {
        row.badge = label.appendChild(document.createElement("span"));
        row.badge.className = "tl-fold";
        row.badge.dataset.part = "fold";
        row.badge.textContent = V.foldCount(item.hidden);
        row.badge.title = `${V.foldCount(item.hidden)} hidden`;
    }
    return label;
}

// A key's row label: its name, and its value at the cursor on the right.
function keyLabel(item, row) {
    const label = rowLabel(item);
    label.title = `${item.key} · ${item.board}`;
    label.appendChild(document.createElement("span")).className = "tl-chevron";
    label.appendChild(document.createElement("span")).className = "tl-key";
    label.lastChild.textContent = item.key;
    row.value = label.appendChild(document.createElement("span"));
    row.value.className = "tl-value";
    return label;
}

function makeRow(item, header) {
    const el = document.createElement("div");
    el.className = "tl-row" + (header ? " tl-header" : "") + (item.context ? " context" : "");
    el.dataset.id = item.id;
    el.dataset.tint = item.tint;
    if (header) el.dataset.header = "";
    const row = { el, item, header };
    if (item.key !== undefined) {
        el.dataset.board = item.board;
        el.dataset.key = item.key;
        el.appendChild(keyLabel(item, row));
    } else {
        if (item.uid !== null) el.dataset.uid = item.uid;
        if (item.folded) el.dataset.folded = "";
        if (item.pill) el.dataset.pill = "";
        if (item.context) el.dataset.context = "";
        el.appendChild(nodeLabel(item, row));
    }
    row.track = el.appendChild(document.createElement("div"));
    row.track.className = "tl-track";
    rowEls.push(row);
    return el;
}

function buildSection(item, parent) {
    const section = parent.appendChild(document.createElement("div"));
    section.className = "tl-section";
    section.appendChild(makeRow(item, true));
    for (const child of item.items) {
        if (child.section) buildSection(child, section);
        else section.appendChild(makeRow(child, false));
    }
}

// The rows for the shown tree (focus.js's; null: none), the segment shown
// (its keys; null: none) and the search field's filter. Cheap to call on
// every paint: they are built again only when the shown tree (a new one
// for every change of the shape), the filter or the keys recorded
// changed. Returns their key, which changes with them.
function refresh(tree, seg, query) {
    root = tree;
    const key = `${query}|${seg ? `${seg.id}:${seg.bb.keys.size}` : ""}`;
    if (built?.tree === tree && built.key === key) return rowsKey;
    built = { tree, key };
    rowsKey = String(++builds);
    stateKey = valuesKey = null;
    rowEls = [];
    rowsEl.textContent = "";
    byId = new Map();
    if (root) R.eachNode(root, (node) => byId.set(node.id, node));
    const sections = root ? R.timelineSections(root, query, keysOf(seg)) : null;
    if (sections) buildSection(sections, rowsEl);
    return rowsKey;
}

// The layout ids of the nodes a pill's row hides: what its click shows.
function membersOf(item) {
    return byId.get(item.id)?.members.map((m) => m.id) || [];
}

// The rows as built: [{el, track, item, header, …}] in tree order.
function list() {
    return rowEls;
}

// The row an element is in, or undefined.
function rowOf(el) {
    const rowEl = el.closest(".tl-row");
    return rowEl ? rowEls.find((r) => r.el === rowEl) : undefined;
}

// What a row selects: its node or its key (null: a node without a uid).
function selectionOf(item) {
    return item.key !== undefined ? { kind: "key", board: item.board, key: item.key }
        : item.uid !== null ? { kind: "node", uid: item.uid } : null;
}

// ------------------------------------------------------------------ //
// What they show at the cursor
// ------------------------------------------------------------------ //
// A selected key's writers (solid) and readers (dashed), outlined; a
// pill's row for the nodes it hides (docs/ui-rules.md §5.3).
function linkOf(item, links) {
    if (!links || item.key !== undefined) return null;
    const uids = item.pill ? item.inner : [item.uid];
    return uids.some((uid) => links.writers.has(uid)) ? "writer"
        : uids.some((uid) => links.readers.has(uid)) ? "reader" : null;
}

// The selected row, the outlined ones and each folded row's and pill's
// ring and tooltip (KleinView.foldSummary, as on the canvas), when the
// selection, the links or the status changed: {selection, links (a
// selected key's {writers, readers} uid sets), status, statusKey}.
function paintState({ selection, links, status, statusKey }) {
    const key = JSON.stringify([selection, links && [...links.writers], links && [...links.readers]])
        + rowsKey + statusKey;
    if (key === stateKey) return;
    stateKey = key;
    for (const { el, item, badge } of rowEls) {
        el.toggleAttribute("data-selected", Boolean(selection) && same(selection, selectionOf(item)));
        const link = linkOf(item, links);
        if (link) el.dataset.link = link;
        else delete el.dataset.link;
        if (!badge) continue;
        const { worst, title } = V.foldSummary(byId.get(item.id), status);
        badge.dataset.worst = worst;
        (item.pill ? badge.parentElement : badge).title = title;
    }
}

// Each key row's value at the moment shown (the cursor at pos in rec).
function paintValues(rec, pos) {
    const keyRows = rowEls.filter((r) => r.value);
    const t = keyRows.length ? C.shownTime(pos, rec) : null;
    const key = `${rowsKey}|${pos.seg}|${t}`;
    if (key === valuesKey) return;
    valuesKey = key;
    const boards = keyRows.length ? R.bbAt(rec.segment(pos.seg), t) : null;
    for (const { value, item } of keyRows) {
        const v = boards?.[item.board]?.[item.key];
        const text = v === undefined ? "–" : renderValue(v).summary;
        if (value.textContent !== text) value.textContent = text;
    }
}

// A node hovered elsewhere (its uid, or null): its row outlined
// (data-hover), as a selected key's writers are; a hidden one's pill row.
function hover(uid) {
    for (const { el, item } of rowEls) {
        const on = uid !== null && (item.pill ? item.inner.includes(uid) : item.uid === uid);
        el.toggleAttribute("data-hover", on);
    }
}

// ------------------------------------------------------------------ //
// Reveal
// ------------------------------------------------------------------ //
// The rows to scroll into view at the next paint: {ids} (F: rows shown
// already) or {sel} (a selection, whose row app.js has unfolded). Applied
// there, once the rows are built for the tree it is in.
let pending = null;

// F (the running frontier's rows shown, tree.js): these nodes' rows
// (layout ids), at the next paint.
function revealIds(ids) {
    pending = { ids };
}

// The selection's row, once (rules §5.2), at the next paint: the render
// the selection asks for, which has drawn its tree.
function reveal(sel) {
    if (sel) pending = { sel };
}

// The pending target in the shown tree `tree`, taken: the ids of the rows
// to scroll to once built (scrollTo), a node's or a key's (under its
// board's node); or null.
function takePending(tree) {
    root = tree;
    const target = pending;
    pending = null;
    if (!target || !root) return null;
    if (target.ids) return target.ids;
    const { sel } = target;
    if (sel.kind === "node") {
        const found = nodeWith((d) => d.uid === sel.uid);
        return found ? [found.id] : null;
    }
    const opener = nodeWith((d) => d.board === sel.board);
    return opener ? [`${opener.id}#${sel.key}`] : null;
}

// Scroll the first row with one of these ids into view, under the sticky
// axis and section header, only if it is out of view (rules §5.3).
function scrollTo(ids) {
    const wanted = new Set(ids);
    const row = rowEls.find((r) => wanted.has(r.item.id));
    if (!row) return;
    const box = panel.getBoundingClientRect();
    const r = row.el.getBoundingClientRect();
    // Under its section's sticky header, unless it is that header.
    const header = row.header ? 0 : row.el.parentElement.firstElementChild.offsetHeight;
    const covered = head.offsetHeight + header;
    if (r.top >= box.top + covered && r.bottom <= box.top + panel.clientHeight) return;
    panel.scrollTop = Math.max(0, r.top - box.top + panel.scrollTop - covered);
}

export {
    refresh, list, rowOf, selectionOf, membersOf, paintState, paintValues, hover, folds, revealIds,
    reveal, takePending, scrollTo,
};

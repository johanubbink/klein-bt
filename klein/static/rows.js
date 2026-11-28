// rows.js — the Timeline's rows (timeline.js paints their tracks): one per
// node of the drawn tree, in tree order, a section per subtree
// (KleinRecording.timelineSections), and a row per blackboard key under
// the node that opens its board. A node row's label is its chevron,
// category glyph and name, and folded the ringed +N it hides; a key row's
// is its name and its value at the cursor. The rows have folds of their
// own, first set from the canvas's first folds for each new tree, and V
// in this view folds them down to what ran. Selecting a node or a key
// whose row a fold hides unfolds its row ancestors (reveal), once, and
// scrolls it into view. What they show at the cursor: the selected row,
// a selected key's writers and readers outlined, a node hovered elsewhere
// outlined, each folded row's ring in its worst status.
// See docs/architecture.md, "The Timeline view".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import * as V from "./view.js";
import { same } from "./selection.js";
import { catMark, icon } from "./icons.js";
import { renderValue } from "./renderers.js";

// The panel scrolls the rows under its sticky axis (.tl-head).
const panel = document.getElementById("tl-panel");
const head = panel.querySelector(".tl-head");
const rowsEl = document.getElementById("tl-rows");

let root = null;                    // the canvas's d3 hierarchy, as refresh() was last given
let rowFolds = new Set();           // the rows' own folds: node ids
let foldsTree = null;               // the tree they belong to (its root's id)
let rowsKey = null;
let stateKey = null;
let valuesKey = null;
let rowEls = [];                    // [{el, track, item, header, badge, value}] in tree order

// ------------------------------------------------------------------ //
// Building them
// ------------------------------------------------------------------ //
// The first hierarchy node whose layout node passes `test`, or null.
function nodeWith(test) {
    let found = null;
    if (root) R.eachNode(root, (node) => { if (!found && test(node.data)) found = node; });
    return found;
}

// A new tree: the rows start from the canvas's folds (its first folds).
function seedFolds() {
    if (!root || root.data.id === foldsTree) return;
    foldsTree = root.data.id;
    rowFolds = new Set();
    R.eachNode(root, (node) => { if (node._children) rowFolds.add(node.data.id); });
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

// A container's chevron (a fold of the rows' own), or its empty place.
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
    button.setAttribute("aria-label", `${item.folded ? "Unfold" : "Fold"} ${item.label}`);
    button.title = item.folded ? "Unfold" : "Fold";
}

// A node's row label: chevron, category glyph, name, and folded the ringed
// +N it hides.
function nodeLabel(item, row) {
    const label = rowLabel(item);
    label.title = `${item.type} "${item.name}"` + (item.uid !== null ? ` #${item.uid}` : "");
    chevron(item, label);
    label.appendChild(document.createElement("span")).className = "tl-glyph";
    label.lastChild.innerHTML = catMark(item.category, item.type);
    label.appendChild(document.createElement("span")).className = "tl-name";
    label.lastChild.textContent = item.label;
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

// The rows for the canvas's hierarchy (null: none), the segment shown
// (its keys; null: none) and the search field's filter. Cheap to call on
// every paint: they are built again only when the tree, a fold, the
// filter or the keys recorded changed. Returns their key, which changes
// with them.
function refresh(hierarchy, seg, query) {
    root = hierarchy;
    seedFolds();
    const key = [root ? root.data.id : "", [...rowFolds].join(","), query,
                 seg ? `${seg.id}:${seg.bb.keys.size}` : ""].join("|");
    if (key === rowsKey) return rowsKey;
    rowsKey = key;
    stateKey = valuesKey = null;
    rowEls = [];
    rowsEl.textContent = "";
    const sections = root ? R.timelineSections(root.data, rowFolds, query, keysOf(seg)) : null;
    if (sections) buildSection(sections, rowsEl);
    return rowsKey;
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
// A selected key's writers (solid) and readers (dashed), outlined.
function linkOf(item, links) {
    if (!links || item.uid === null || item.uid === undefined) return null;
    return links.writers.has(item.uid) ? "writer" : links.readers.has(item.uid) ? "reader" : null;
}

// The selected row, the outlined ones and each folded row's ring, when
// the selection, the links or the status changed: {selection, links (a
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
        if (badge) badge.dataset.worst = V.foldWorst(item.inner, status);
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
// (data-hover), as a selected key's writers are.
function hover(uid) {
    for (const { el, item } of rowEls) el.toggleAttribute("data-hover", uid !== null && item.uid === uid);
}

// ------------------------------------------------------------------ //
// Folds and reveal
// ------------------------------------------------------------------ //
function toggleFold(id) {
    if (rowFolds.has(id)) rowFolds.delete(id);
    else rowFolds.add(id);
}

// V in the Timeline view: the rows folded down to the nodes in `ran` (uids)
// and their ancestors (KleinView.foldsToRan). False without a tree.
function foldToRan(ran) {
    if (!root) return false;
    rowFolds = V.foldsToRan(root.data, ran);
    return true;
}

// The rows' own folds (layout ids), for the tests.
function folds() {
    return [...rowFolds];
}

// Unfold the rows above these hierarchy nodes.
function unfoldAbove(nodes) {
    for (const node of nodes) {
        for (const a of node.ancestors().slice(1)) rowFolds.delete(a.data.id);
    }
}

// The rows to unfold to and scroll into view at the next paint: {ids} (F)
// or {sel} (a selection). Applied there, after a new tree's folds are set.
let pending = null;

// F (the running frontier, tree.js): these nodes' rows (layout ids), at
// the next paint.
function revealIds(ids) {
    pending = { ids };
}

// The selection's row, once (rules §5.2), at the next paint: the render
// the selection asks for, which has drawn its tree.
function reveal(sel) {
    if (sel) pending = { sel };
}

// Unfold the rows above the pending target, in the hierarchy `hierarchy`:
// a node's row ancestors, or for a key its board's node and that node's
// ancestors (a key's row lies under its board's node). Returns the ids of
// the rows to scroll to (scrollTo, once they are built), or null.
function applyPending(hierarchy) {
    root = hierarchy;
    seedFolds();
    const target = pending;
    pending = null;
    if (!target || !root) return null;
    if (target.ids) {
        unfoldAbove(target.ids.map((id) => nodeWith((d) => d.id === id)).filter(Boolean));
        return target.ids;
    }
    const { sel } = target;
    if (sel.kind === "node") {
        const node = nodeWith((d) => d.uid === sel.uid);
        if (node) unfoldAbove([node]);
        return node ? [node.data.id] : null;
    }
    const opener = nodeWith((d) => d.board === sel.board);
    if (!opener) return null;
    rowFolds.delete(opener.data.id);
    unfoldAbove([opener]);
    return [`${opener.data.id}#${sel.key}`];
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
    refresh, list, rowOf, selectionOf, paintState, paintValues, hover, toggleFold, foldToRan, folds,
    revealIds, reveal, applyPending, scrollTo,
};

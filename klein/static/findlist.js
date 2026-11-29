// findlist.js — the search field's list as markup (find.js shows it under
// the field in the Tree view): "Nodes", then "Keys", each row a result
// (docs/ui-rules.md §3 row 11: the active one selected, with the keyboard's
// accent inset), at most LIST_MAX per group; "No matches" for none. A node's
// row is its status mark, category glyph, name with the matched characters
// marked, owning subtree and uid; a key's row is the key and its board as
// the Blackboard panel names it. Each row's data-i is its index among all
// the results (nodes, then keys).
// Pure: no DOM. Checked by gjs vectors (tests/make_vectors.py,
// search_vectors).
// See docs/architecture.md, "Search".

import { catMark, statusMark } from "./icons.js";
import { escapeHtml } from "./format.js";

// The most rows the list shows per group; the count says how many match.
const LIST_MAX = 50;

// The results the list shows, of searchAll's {nodes, keys}.
function shownResults(results) {
    return { nodes: results.nodes.slice(0, LIST_MAX), keys: results.keys.slice(0, LIST_MAX) };
}

// A name with its matched characters (pos) marked.
function marked(text, pos) {
    const hit = new Set(pos);
    let html = "";
    for (let i = 0; i < text.length; i++) {
        const c = escapeHtml(text[i]);
        html += hit.has(i) ? `<mark>${c}</mark>` : c;
    }
    return html.replace(/<\/mark><mark>/g, "");
}

function rowStart(i, active, data) {
    return `<div class="find-row" role="option" id="find-row-${i}" data-i="${i}" ${data}`
        + ` aria-selected="${i === active}">`;
}

// A node's row: its status mark, category glyph, name, owning subtree, uid.
function nodeRow(r, node, entry, i, active) {
    return rowStart(i, active, `data-uid="${r.uid}"`)
        + statusMark(entry.status, entry.from)
        + catMark(node.category, node.type)
        + `<span class="find-name">${marked(node.name, r.pos)}</span>`
        + `<span class="find-owner">${escapeHtml(node.subtree)}</span>`
        + `<span class="find-uid">#${r.uid}</span></div>`;
}

// A key's row: the key, its board's label.
function keyRow(r, label, i, active) {
    return rowStart(i, active, `data-board="${escapeHtml(r.board)}" data-key="${escapeHtml(r.key)}"`)
        + '<span class="find-blank"></span>'
        + `<span class="find-name find-key">${marked(r.key, r.pos)}</span>`
        + `<span class="find-owner">${escapeHtml(label)}</span></div>`;
}

// The list for searchAll's results, what was searched ({nodes, keys,
// state}: find.js's subjects) and the active row's index.
function listHtml(results, { nodes, keys, state }, active) {
    const shown = shownResults(results);
    const byUid = new Map(nodes.map((n) => [n.uid, n]));
    const entry = (uid) => state[uid] || { status: "IDLE", from: null };
    const label = (r) => keys.find((k) => k.board === r.board && k.key === r.key)?.label || r.board;
    let html = results.nodes.length || results.keys.length ? "" : '<div class="find-empty">No matches</div>';
    if (shown.nodes.length) {
        html += '<div class="find-group">Nodes</div>'
            + shown.nodes.map((r, i) => nodeRow(r, byUid.get(r.uid), entry(r.uid), i, active)).join("");
    }
    if (shown.keys.length) {
        html += '<div class="find-group">Keys</div>'
            + shown.keys.map((r, i) => keyRow(r, label(r), results.nodes.length + i, active)).join("");
    }
    return html;
}

export { LIST_MAX, shownResults, marked, listHtml };

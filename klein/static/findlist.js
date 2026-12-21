// findlist.js — the search field's list as markup (find.js shows it under
// the field in the Tree view): "Nodes", then "Keys", at most LIST_MAX rows
// per group. A row's data-i is its index among all the results.
// Pure: no DOM. Checked by gjs vectors (tests/make_vectors/,
// search_vectors).

import { catMark, statusMark } from "./icons.js";
import { escapeHtml } from "./format.js";

// The most rows the list shows per group; the count says how many match.
const LIST_MAX = 50;

function shownResults(results) {
    return { nodes: results.nodes.slice(0, LIST_MAX), keys: results.keys.slice(0, LIST_MAX) };
}

function shownIndexes(results) {
    const n = results.nodes.length;
    const nodes = Math.min(n, LIST_MAX), keys = Math.min(results.keys.length, LIST_MAX);
    return [...Array(nodes).keys(), ...Array.from({ length: keys }, (_, i) => n + i)];
}

// The next row the list shows, round from either end; from a row it doesn't
// show (n / N went there), the next shown one that way. Opening the list
// keeps the active row if shown, else takes the first shown after it.
function stepShown(results, active, dir, opening) {
    const shown = shownIndexes(results);
    if (!shown.length) return active;
    const at = shown.indexOf(active);
    if (at >= 0) return opening ? active : shown[(at + dir + shown.length) % shown.length];
    const after = shown.find((i) => i > active), before = shown.findLast((i) => i < active);
    if (opening || dir > 0) return after ?? shown[0];
    return before ?? shown[shown.length - 1];
}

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

function nodeRow(r, node, entry, i, active) {
    return rowStart(i, active, `data-uid="${r.uid}"`)
        + statusMark(entry.status, entry.from)
        + catMark(node.category, node.type)
        + `<span class="find-name">${marked(node.name, r.pos)}</span>`
        + `<span class="find-owner">${escapeHtml(node.subtree)}</span>`
        + `<span class="find-uid">#${r.uid}</span></div>`;
}

function keyRow(r, label, i, active) {
    return rowStart(i, active, `data-board="${escapeHtml(r.board)}" data-key="${escapeHtml(r.key)}"`)
        + '<span class="find-blank"></span>'
        + `<span class="find-name find-key">${marked(r.key, r.pos)}</span>`
        + `<span class="find-owner">${escapeHtml(label)}</span></div>`;
}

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

export { shownResults, stepShown, marked, listHtml };

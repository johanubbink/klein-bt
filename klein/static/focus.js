// focus.js — what the tree shows: the shape (which nodes are folded, which
// hidden), the saved views, the transitions that change them, and the shown
// tree every view draws from the shape. app.js holds the one state, as it
// holds the one selection, and changes it only through its commit()
// (docs/architecture.md, "What the tree shows"). A shape is {folded, hidden,
// known}, three Sets of layout ids: the folded nodes, the hidden ones, and
// every node the shape names, of any tree it has met (ids are
// generation-prefixed, so two trees never share one). A node it doesn't
// name gets the state a stored shape gives it, else the first folds a new
// tree opens with (meet). A state is {shape, views, active}: the shape, the
// views saved for the drawn tree's main tree (each {name, hidden, folded,
// open}: name paths, namepath.js) and the index of the one chosen, or null.
// Every transition returns a new shape or state, or the same object when
// nothing changes, so that records no undo step; the last action wins.
// Pure: no DOM.
// See docs/architecture.md, "What the tree shows" and "Saved views".

import { foldsToRan } from "./view.js";
import { eachNode } from "./recording.js";
import * as NamePath from "./namepath.js";

// The shape before any tree: it names no node.
function empty() {
    return { folded: new Set(), hidden: new Set(), known: new Set() };
}

const isContainer = (node) => Boolean(node?.children?.length);

// The ids of every node of a layout tree, parents first.
function idsOf(tree) {
    const ids = [];
    eachNode(tree, (node) => ids.push(node.id));
    return ids;
}

// The layout nodes from the root down to the node with id `id`, or null.
function pathTo(node, id) {
    if (node.id === id) return [node];
    for (const child of node.children || []) {
        const path = pathTo(child, id);
        if (path) return [node, ...path];
    }
    return null;
}

// Whether the shape names every node of `tree`.
function knows(shape, tree) {
    const every = (node) => shape.known.has(node.id) && (node.children || []).every(every);
    return every(tree);
}

// The shape meeting `tree`: each node it doesn't name yet is named, hidden
// and folded as the stored shape `stored` ({hidden, folded, open}: name
// paths, or null) says, and a container that names nothing of folded if it
// is in firstFolds (the ids a new tree opens folded,
// KleinView.defaultFolds). The nodes it names keep their state, so a tree
// drawn again (the cursor on an older segment, then back) shows as it was.
function meet(shape, tree, firstFolds, stored = null) {
    if (knows(shape, tree)) return shape;
    const want = targets(stored, tree, firstFolds);
    const known = new Set(shape.known), folded = new Set(shape.folded), hidden = new Set(shape.hidden);
    eachNode(tree, (node) => {
        if (known.has(node.id)) return;
        known.add(node.id);
        if (want.folded.has(node.id)) folded.add(node.id);
        if (want.hidden.has(node.id)) hidden.add(node.id);
    });
    return { folded, hidden, known };
}

// The shape with each [id, on] of `changes` set in its Set `field`
// ("folded" or "hidden"), or the same shape when none changes it.
function withSet(shape, field, changes) {
    let set = null;
    for (const [id, on] of changes) {
        if (shape[field].has(id) === on) continue;
        set ||= new Set(shape[field]);
        if (on) set.add(id);
        else set.delete(id);
    }
    return set ? { ...shape, [field]: set } : shape;
}

// The shape with every node of `tree` set: hidden as isHidden(node) says,
// and each container folded as isFolded(node) says.
function setEvery(shape, tree, isFolded, isHidden) {
    const folded = [], hidden = [];
    eachNode(tree, (node) => {
        if (isContainer(node)) folded.push([node.id, isFolded(node)]);
        hidden.push([node.id, isHidden(node)]);
    });
    return withSet(withSet(shape, "folded", folded), "hidden", hidden);
}

// A fold's click (a card's toggle or double-click, a Timeline row's
// chevron, a tree map's pill): the container `id` of `tree` folded, or
// opened if it was folded. A leaf has nothing to fold.
function fold(shape, tree, id) {
    const node = pathTo(tree, id)?.pop();
    if (!isContainer(node)) return shape;
    return withSet(shape, "folded", [[id, !shape.folded.has(id)]]);
}

// These nodes opened (ids).
function unfold(shape, ids) {
    return withSet(shape, "folded", ids.map((id) => [id, false]));
}

// H: the node `id` of `tree` hidden; it joins its hidden siblings' pill
// (shown). Never the root: there would be nothing left to show.
function hide(shape, tree, id) {
    if ((pathTo(tree, id)?.length ?? 0) < 2) return shape;
    return withSet(shape, "hidden", [[id, true]]);
}

// S, a one-shot: every sibling of the node `id` of `tree` and of each of
// its ancestors hidden, the path itself shown. Nothing inside the node
// changes, folds included, so S again on the same node changes nothing and
// S on a node inside narrows further. Never the root.
function solo(shape, tree, id) {
    const path = pathTo(tree, id) || [];
    const changes = [];
    for (let i = 1; i < path.length; i++) {
        for (const sibling of path[i - 1].children) changes.push([sibling.id, sibling !== path[i]]);
    }
    return withSet(shape, "hidden", changes);
}

// A pill's click: its nodes (ids) shown, as a +N's click opens a fold.
function show(shape, ids) {
    return withSet(shape, "hidden", ids.map((id) => [id, false]));
}

// Selecting the node `id` of `tree` (a card, a search's commit, a failure
// step, a Log row, a Timeline row): whatever hides it or folds it away
// goes, the least that takes: the node and its ancestors shown, the folds
// above it opened. Nothing else changes.
function reveal(shape, tree, id) {
    const path = pathTo(tree, id) || [];
    const shown = show(shape, path.map((node) => node.id));
    return unfold(shown, path.slice(0, -1).map((node) => node.id));
}

// V, "What ran", always wins: the nodes of `tree` that ran (uids) and their
// ancestors open, every other container folded (KleinView.foldsToRan), and
// no node of the tree hidden. It sets every node of the tree, so a second
// V with the same `ran` changes nothing.
function whatRan(shape, tree, ran) {
    const folds = foldsToRan(tree, ran);
    return setEvery(shape, tree, (node) => folds.has(node.id), () => false);
}

// All: every node of `tree` shown and every fold open.
function all(shape, tree) {
    const ids = idsOf(tree);
    return show(unfold(shape, ids), ids);
}

// Whether the shape shows all of `tree` (All, chosen): no node of it
// folded or hidden.
function showsAll(shape, tree) {
    const open = (node) => !shape.folded.has(node.id) && !shape.hidden.has(node.id)
        && (node.children || []).every(open);
    return open(tree);
}

// ------------------------------------------------------------------ //
// Saved views: shapes by name path, per main tree
// ------------------------------------------------------------------ //
const FIELDS = ["hidden", "folded", "open"];

// What the stored shape `view` ({hidden, folded, open}: name paths, or
// null) makes of `tree`: {hidden, folded}, Sets of its ids. A path names
// the node that has it, else the one node with its last name
// (NamePath.match), unless the view names that node by its own path too:
// it says what that node is. A node it names nothing of is shown, and a
// container folded if it is in firstFolds.
function targets(view, tree, firstFolds) {
    const idx = NamePath.index(tree);
    const exact = new Set(FIELDS.flatMap((f) => (view?.[f] || []).map((p) => idx.byPath.get(p))));
    const ids = (field) => new Set((view?.[field] || []).map((path) => NamePath.match(idx, path))
        .filter((id, i) => id !== null && (!exact.has(id) || idx.byPath.get(view[field][i]) === id)));
    const hidden = ids("hidden"), folded = ids("folded"), open = ids("open"), first = new Set(firstFolds);
    const out = { hidden, folded: new Set() };
    eachNode(tree, (node) => {
        if (isContainer(node) && (folded.has(node.id) || (!open.has(node.id) && first.has(node.id)))) {
            out.folded.add(node.id);
        }
    });
    return out;
}

// Whether the shape shows `tree` as `want` (targets) says.
function showsAs(shape, tree, want) {
    const same = (node) => shape.hidden.has(node.id) === want.hidden.has(node.id)
        && (!isContainer(node) || shape.folded.has(node.id) === want.folded.has(node.id))
        && (node.children || []).every(same);
    return same(tree);
}

// The shape's nodes of `tree` as name paths, {hidden, folded, open} (open:
// the containers not folded), each sorted; with `keep` (what was stored
// before), its paths that match nothing in `tree` kept, so storing while
// another tree is drawn never drops a node that tree lacks.
function pathsOf(shape, tree, keep = null) {
    const idx = NamePath.index(tree);
    const out = { hidden: [], folded: [], open: [] };
    eachNode(tree, (node) => {
        const path = idx.pathOf.get(node.id);
        if (shape.hidden.has(node.id)) out.hidden.push(path);
        if (isContainer(node)) out[shape.folded.has(node.id) ? "folded" : "open"].push(path);
    });
    for (const field of FIELDS) {
        out[field].push(...(keep?.[field] || []).filter((path) => NamePath.match(idx, path) === null));
        out[field].sort();
    }
    return out;
}

// The state with `shape` and the view `active` chosen (default: the one
// chosen now), or the same state when neither changes.
function withShape(state, shape, active = state.active) {
    return shape === state.shape && active === state.active ? state : { ...state, shape, active };
}

// Choosing view i: every node of `tree` as it says (targets), one step.
function choose(state, tree, i, firstFolds) {
    const want = targets(state.views[i], tree, firstFolds);
    const shape = setEvery(state.shape, tree, (node) => want.folded.has(node.id), (node) => want.hidden.has(node.id));
    return withShape(state, shape, i);
}

// Save: the shape as a new view, named `View N` (the first N from the
// views' count up that no view has), and chosen.
function save(state, tree) {
    let n = state.views.length + 1;
    while (state.views.some((v) => v.name === `View ${n}`)) n++;
    const views = [...state.views, { name: `View ${n}`, ...pathsOf(state.shape, tree) }];
    return { ...state, views, active: views.length - 1 };
}

// Update: the chosen view takes the shape, keeping its paths that match
// nothing in `tree`.
function update(state, tree) {
    const i = state.active, view = state.views[i];
    if (!view) return state;
    const next = { name: view.name, ...pathsOf(state.shape, tree, view) };
    if (JSON.stringify(next) === JSON.stringify(view)) return state;
    return { ...state, views: state.views.map((v, k) => (k === i ? next : v)) };
}

// View i named `name` (trimmed); an empty name, or its own, changes nothing.
function rename(state, i, name) {
    const named = (name || "").trim();
    if (!state.views[i] || !named || named === state.views[i].name) return state;
    return { ...state, views: state.views.map((v, k) => (k === i ? { ...v, name: named } : v)) };
}

// Delete view i. Deleting the chosen one shows every node of `tree`, the
// folds kept, and none is chosen.
function remove(state, i, tree) {
    if (!state.views[i]) return state;
    const views = state.views.filter((_, k) => k !== i);
    if (state.active !== i) {
        return { ...state, views, active: state.active !== null && state.active > i ? state.active - 1 : state.active };
    }
    return { shape: show(state.shape, idsOf(tree)), views, active: null };
}

// Whether the chosen view shows `tree` otherwise than the shape does.
function edited(state, tree, firstFolds) {
    const view = state.views[state.active];
    return Boolean(view) && !showsAs(state.shape, tree, targets(view, tree, firstFolds));
}

// The name of the first view that shows `tree` as the shape does, else
// "All" if the shape shows all of it, else null: Save is greyed, "Same as
// X".
function sameAs(state, tree, firstFolds) {
    const view = state.views.find((v) => showsAs(state.shape, tree, targets(v, tree, firstFolds)));
    return view ? view.name : showsAll(state.shape, tree) ? "All" : null;
}

// What is stored for a main tree (localStorage, app.js), as JSON: the
// views, the one chosen and the shape, by name path (pathsOf), the paths
// `before` (fromStorage's) held that match nothing in `tree` kept; without
// a tree, the shape stored before.
function toStorage(state, tree, before) {
    const shape = tree ? pathsOf(state.shape, tree, before?.shape) : before?.shape || null;
    return JSON.stringify({ views: state.views, active: state.active, shape });
}

// What toStorage stored, {views, active, shape}, anything malformed left
// out; null for nothing stored.
function fromStorage(text) {
    let data = null;
    try {
        data = JSON.parse(text);
    } catch (e) { /* nothing usable */ }
    if (!data || typeof data !== "object") return null;
    const paths = (o) => Object.fromEntries(FIELDS.map((f) => [f, Array.isArray(o?.[f]) ? o[f].map(String) : []]));
    const views = (Array.isArray(data.views) ? data.views : [])
        .filter((v) => v && typeof v.name === "string" && v.name)
        .map((v) => ({ name: v.name, ...paths(v) }));
    const active = Number.isInteger(data.active) && data.active >= 0 && data.active < views.length ? data.active : null;
    return { views, active, shape: data.shape ? paths(data.shape) : null };
}

// How many nodes a layout subtree holds, itself included.
function size(node) {
    return (node.children || []).reduce((n, child) => n + size(child), 1);
}

// The uids of a layout subtree, in tree order.
function uidsOf(node, out = []) {
    eachNode(node, (n) => { if (n.uid != null) out.push(n.uid); });
    return out;
}

// A run of hidden siblings, under the node with id `parentId`, after the
// shown sibling `before` (an id, or "first"), as the shown tree's one pill
// for it: keyed by its place, so a run that grows up or down stays the
// same pill, and two runs under one parent never share a key.
function pill(parentId, before, members) {
    return {
        id: `pill:${parentId}:${before}`, pill: true, members,
        uids: members.flatMap((m) => uidsOf(m)), names: members.map((m) => m.name),
        count: members.reduce((n, m) => n + size(m), 0), children: [], below: 0, folded: false,
    };
}

// The shown tree: what the canvas draws, a fresh copy of the layout `tree`
// in which every node carries what it displays besides its own fields:
// `folded` (a container the shape folds) and `below` (how many items are
// drawn under it, cards and pills one each, folded or not: what a fold's
// +N says). Each run of hidden siblings is one pill (pill): {id, pill,
// members (the layout nodes), uids, names, count (the nodes it hides)}.
// The views read it and count nothing.
function shown(tree, shape) {
    const copy = (node) => {
        const children = [];
        let run = [], before = "first";
        const flush = () => {
            if (run.length) children.push(pill(node.id, before, run));
            run = [];
        };
        for (const child of node.children || []) {
            if (shape.hidden.has(child.id)) {
                run.push(child);
                continue;
            }
            flush();
            children.push(copy(child));
            before = child.id;
        }
        flush();
        const below = children.reduce((n, child) => n + 1 + child.below, 0);
        return { ...node, children, below, folded: children.length > 0 && shape.folded.has(node.id) };
    };
    return copy(tree);
}

// Whether the node `uid` has a card in a shown tree: it is in the tree, not
// in a pill, and no fold above it hides it.
function isShown(node, uid) {
    if (node.uid === uid) return true;
    return !node.folded && node.children.some((child) => isShown(child, uid));
}

// The uids of every node a shown tree's pills hide, in tree order: the
// Log leaves their rows out.
function hiddenUids(node, out = []) {
    if (node.pill) out.push(...node.uids);
    for (const child of node.children) hiddenUids(child, out);
    return out;
}

export {
    empty, knows, meet, fold, unfold, hide, solo, show, reveal, whatRan, all, showsAll, shown, isShown,
    hiddenUids, withShape, choose, save, update, rename, remove, edited, sameAs, toStorage, fromStorage,
};

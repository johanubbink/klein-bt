// focus.js — what the tree shows: the shape (which nodes are folded, which
// hidden), the transitions that change it, and the shown tree every view
// draws from it. app.js holds the one shape, as it holds the one
// selection, and changes it only through its commit() (docs/architecture.md,
// "What the tree shows"). A shape is {folded, hidden, known}, three Sets of
// layout ids: the folded nodes, the hidden ones, and every node the shape
// names, of any tree it has met (ids are generation-prefixed, so two trees
// never share one). A node it doesn't name gets the first folds a new tree
// opens with (meet). Every transition returns a new shape, or the same
// object when nothing changes, so that records no undo step; the last
// action wins.
// Pure: no DOM.
// See docs/architecture.md, "What the tree shows".

import { foldsToRan } from "./view.js";

// The shape before any tree: it names no node.
function empty() {
    return { folded: new Set(), hidden: new Set(), known: new Set() };
}

// fn(node) for every node of a layout tree, parents first.
function eachNode(node, fn) {
    fn(node);
    for (const child of node.children || []) eachNode(child, fn);
}

const isContainer = (node) => Boolean(node?.children?.length);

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

// The shape meeting `tree`: each node it doesn't name yet is named, folded
// if it is in firstFolds (the ids a new tree opens folded,
// KleinView.defaultFolds). The nodes it names keep their state, so a tree
// drawn again (the cursor on an older segment, then back) shows as it was.
function meet(shape, tree, firstFolds) {
    if (knows(shape, tree)) return shape;
    const first = new Set(firstFolds);
    const known = new Set(shape.known), folded = new Set(shape.folded);
    eachNode(tree, (node) => {
        if (known.has(node.id)) return;
        known.add(node.id);
        if (first.has(node.id)) folded.add(node.id);
    });
    return { ...shape, folded, known };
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
    const folded = [], hidden = [];
    eachNode(tree, (node) => {
        if (isContainer(node)) folded.push([node.id, folds.has(node.id)]);
        hidden.push([node.id, false]);
    });
    return withSet(withSet(shape, "folded", folded), "hidden", hidden);
}

// All: every node of `tree` shown and every fold open.
function all(shape, tree) {
    const ids = [];
    eachNode(tree, (node) => ids.push(node.id));
    return show(unfold(shape, ids), ids);
}

// Whether the shape shows all of `tree` (All, chosen): no node of it
// folded or hidden.
function showsAll(shape, tree) {
    const open = (node) => !shape.folded.has(node.id) && !shape.hidden.has(node.id)
        && (node.children || []).every(open);
    return open(tree);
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
    hiddenUids,
};

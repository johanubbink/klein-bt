// focus.js — what the tree shows: the shape (which nodes are folded), the
// transitions that change it, and the shown tree every view draws from it.
// app.js holds the one shape, as it holds the one selection, and changes it
// only through its commit() (docs/architecture.md, "Folds"). A shape is
// {folded, known}, two Sets of layout ids: the folded nodes, and every node
// the shape names, of any tree it has met (ids are generation-prefixed, so
// two trees never share one). A node it doesn't name gets the first folds
// a new tree opens with (meet). Every transition returns a new shape, or
// the same object when nothing changes, so that records no undo step.
// Pure: no DOM.
// See docs/architecture.md, "Folds".

import { foldsToRan } from "./view.js";

// The shape before any tree: it names no node.
function empty() {
    return { folded: new Set(), known: new Set() };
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

// The shape with each [id, folded] of `changes` set, or the same shape when
// none changes it.
function withFolds(shape, changes) {
    let folded = null;
    for (const [id, on] of changes) {
        if (shape.folded.has(id) === on) continue;
        folded ||= new Set(shape.folded);
        if (on) folded.add(id);
        else folded.delete(id);
    }
    return folded ? { ...shape, folded } : shape;
}

// A fold's click (a card's toggle or double-click, a Timeline row's
// chevron, a tree map's pill): the container `id` of `tree` folded, or
// opened if it was folded. A leaf has nothing to fold.
function fold(shape, tree, id) {
    const node = pathTo(tree, id)?.pop();
    if (!isContainer(node)) return shape;
    return withFolds(shape, [[id, !shape.folded.has(id)]]);
}

// These nodes opened (ids).
function unfold(shape, ids) {
    return withFolds(shape, ids.map((id) => [id, false]));
}

// Selecting the node `id` of `tree` (a card, a search's commit, a failure
// step, a Log row): the folds above it open, and nothing else changes.
function reveal(shape, tree, id) {
    const path = pathTo(tree, id) || [];
    return unfold(shape, path.slice(0, -1).map((node) => node.id));
}

// V, "What ran": the nodes of `tree` that ran (uids) and their ancestors
// open, every other container folded (KleinView.foldsToRan). It sets every
// fold of the tree, so a second V with the same `ran` changes nothing.
function whatRan(shape, tree, ran) {
    const folds = foldsToRan(tree, ran);
    const changes = [];
    eachNode(tree, (node) => { if (isContainer(node)) changes.push([node.id, folds.has(node.id)]); });
    return withFolds(shape, changes);
}

// The shown tree: what every view draws (the canvas, the Timeline's rows,
// the tree map), a fresh copy of the layout `tree` in which every node
// carries what it displays besides its own fields: `folded` (a container
// the shape folds) and `below` (how many nodes are drawn under it, folded
// or not: what a fold's +N says). The views read it and count nothing.
function shown(tree, shape) {
    const copy = (node) => {
        const children = (node.children || []).map(copy);
        const below = children.reduce((n, child) => n + 1 + child.below, 0);
        return { ...node, children, below, folded: children.length > 0 && shape.folded.has(node.id) };
    };
    return copy(tree);
}

// Whether the node `uid` has a card in a shown tree: it is in the tree and
// no fold above it hides it.
function isShown(node, uid) {
    if (node.uid === uid) return true;
    return !node.folded && node.children.some((child) => isShown(child, uid));
}

export { empty, knows, meet, fold, unfold, reveal, whatRan, shown, isShown };

// namepath.js — a node's name across trees: its name path, the names from
// the root down joined by "/" (`barista/Brew/brew/Rinse`), a repeated
// sibling name numbered `~2`, `~3`. Ids change with every tree a robot loads;
// a name path is how a saved view names a node in the next one. A path that
// doesn't match falls back to a unique last name, never a guess.
// Pure: no DOM.

const SEP = "/";

function index(tree) {
    const pathOf = new Map(), byPath = new Map(), byName = new Map();
    const walk = (node, path) => {
        pathOf.set(node.id, path);
        byPath.set(path, node.id);
        if (!byName.has(node.name)) byName.set(node.name, []);
        byName.get(node.name).push(node.id);
        const seen = new Map();
        for (const child of node.children || []) {
            const n = (seen.get(child.name) || 0) + 1;
            seen.set(child.name, n);
            walk(child, path + SEP + child.name + (n > 1 ? `~${n}` : ""));
        }
    };
    walk(tree, tree.name);
    return { pathOf, byPath, byName };
}

function match(idx, path) {
    const id = idx.byPath.get(path);
    if (id !== undefined) return id;
    const named = idx.byName.get(path.slice(path.lastIndexOf(SEP) + 1)) || [];
    return named.length === 1 ? named[0] : null;
}

export { index, match };

// selection.js — the one selection the dashboard shares (docs/ui-rules.md
// §5): nothing, a node or a key. A click remembers what it replaced, so the
// double-click it starts can put that back (§4); any other selecting forgets
// it. defer holds a selection for the next tree drawn: a failure's node in
// another tree run than the one shown.
// Pure: no DOM.
// See docs/architecture.md, "Selection".

function same(a, b) {
    if (!a || !b) return !a && !b;
    if (a.kind !== b.kind) return false;
    return a.kind === "node" ? a.uid === b.uid : a.board === b.board && a.key === b.key;
}

// Each change returns whether the selection changed.
function create() {
    let current = null;
    let replaced;               // undefined: no click to undo
    let deferred = null;
    const set = (sel) => {
        const changed = !same(current, sel);
        current = sel || null;
        return changed;
    };
    return {
        get: () => current,
        select(sel) {
            replaced = undefined;
            return set(sel);
        },
        click(sel) {
            replaced = current;
            return set(sel);
        },
        restore() {
            if (replaced === undefined) return false;
            const back = replaced;
            replaced = undefined;
            return set(back);
        },
        clear() {
            return this.select(null);
        },
        defer(sel) {
            deferred = sel;
        },
        takeDeferred() {
            const sel = deferred;
            deferred = null;
            return sel;
        },
    };
}

export { create, same };

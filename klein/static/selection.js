// selection.js — the one selection the dashboard shares (docs/ui-rules.md
// §5): nothing, a node ({kind: "node", uid}) or a key ({kind: "key", board,
// key}). app.js holds one (create) and hands what it holds to the painters,
// as it does the clock. A click selects and remembers what it replaced, so
// the double-click that click starts can put that back (§4: a double-click
// folds and keeps the previous selection); any other selecting forgets it.
// A selection can also wait for the next tree drawn (defer): a failure's
// node in another tree run than the one shown.
// Pure: no DOM.
// See docs/architecture.md, "Selection".

// Whether two selections are the same thing (null for nothing).
function same(a, b) {
    if (!a || !b) return !a && !b;
    if (a.kind !== b.kind) return false;
    return a.kind === "node" ? a.uid === b.uid : a.board === b.board && a.key === b.key;
}

// A selection store. Each change says whether the selection changed.
//   get()      the selection, or null
//   select(s)  select s (null clears)
//   click(s)   a click selected s: as select, remembering what it replaced
//   restore()  that click's double-click: what it replaced comes back
//   clear()    select nothing
//   defer(s)   select s once the next tree is drawn (which drops the
//              selection): app.js takes it on its next render
//   takeDeferred()  what defer() asked for, or null; forgotten either way
function create() {
    let current = null;
    let replaced;               // what the last click replaced; undefined: no click to undo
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

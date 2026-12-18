// history.js — undo and redo: two stacks of the states before and after
// each change, at most `limit` changes back. record(state) before a change,
// which drops what could be redone; undo(current) and redo(current) trade
// the current state for the one before or after it, or answer null when
// there is none; clear() forgets them all. app.js keeps one, of what the
// tree shows (focus.js).
// Pure: no DOM.
// See docs/architecture.md, "What the tree shows".

const LIMIT = 50;

function create(limit = LIMIT) {
    const past = [], future = [];
    return {
        record(before) {
            past.push(before);
            if (past.length > limit) past.shift();
            future.length = 0;
        },
        undo(current) {
            if (!past.length) return null;
            future.push(current);
            return past.pop();
        },
        redo(current) {
            if (!future.length) return null;
            past.push(current);
            return future.pop();
        },
        clear() {
            past.length = 0;
            future.length = 0;
        },
    };
}

export { create };

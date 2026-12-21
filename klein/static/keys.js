// keys.js — the dashboard's keys: one table of what each key does (KEYS),
// what a press means (resolve), and the ? sheet the table makes. app.js's one
// keydown listener preventDefaults only a press whose handler acted, so a key
// with nothing to do is left to the browser. The sheet is built from the
// table so it cannot drift from it.
// Pure: no DOM.
// See docs/ui-rules.md §6.

// The presses of one action share a label: one sheet row, a chip per press.
const KEYS = [
    { press: "ArrowLeft", action: "stepBack", group: "Time", label: "Transition" },
    { press: "ArrowRight", action: "stepForward", group: "Time", label: "Transition" },
    { press: "ArrowUp", action: "stepBack", group: "Time", label: "Transition" },
    { press: "ArrowDown", action: "stepForward", group: "Time", label: "Transition" },
    { press: "Shift+ArrowLeft", action: "previousFailure", group: "Time", label: "Failure" },
    { press: "Shift+ArrowRight", action: "nextFailure", group: "Time", label: "Failure" },
    { press: "[", action: "previousChange", group: "Time", label: "Change" },
    { press: "]", action: "nextChange", group: "Time", label: "Change" },
    { press: " ", action: "playPause", group: "Time", label: "Play, pause" },
    { press: "Home", action: "oldest", group: "Time", label: "Oldest" },
    { press: "End", action: "live", group: "Time", label: "Live" },
    { press: "Escape", action: "back", group: "Time", label: "Close, clear, live" },
    { press: "f", action: "followAction", group: "Tree", label: "Follow" },
    { press: "r", action: "fit", group: "Tree", label: "Show all" },
    { press: "v", action: "whatRan", group: "Tree", label: "What ran" },
    { press: "s", action: "solo", group: "Tree", label: "Solo" },
    { press: "h", action: "hide", group: "Tree", label: "Hide" },
    { press: "Ctrl+z", action: "undo", group: "Tree", label: "Undo" },
    { press: "Shift+Ctrl+z", action: "redo", group: "Tree", label: "Redo" },
    { press: "Ctrl+y", action: "redo", group: "Tree", label: "Redo" },
    { press: "1", action: "treeView", group: "Tree", label: "Tree" },
    { press: "2", action: "timelineView", group: "Tree", label: "Timeline" },
    { press: "b", action: "blackboard", group: "Tree", label: "Blackboard" },
    { press: "?", action: "keySheet", group: "Tree", label: "Keys" },
    { press: "/", action: "search", group: "Search", label: "Search" },
    { press: "Ctrl+f", action: "search", group: "Search", label: "Search" },
    { press: "Enter", action: "commitNext", group: "Search", label: "Next match", field: true },
    { press: "Shift+Enter", action: "commitPrevious", group: "Search", label: "Previous match",
      field: true },
    { press: "ArrowUp", action: "previewPrevious", group: "Search", label: "Preview", field: true },
    { press: "ArrowDown", action: "previewNext", group: "Search", label: "Preview", field: true },
    { press: "n", action: "nextMatch", group: "Search", label: "Next, previous" },
    { press: "Shift+n", action: "previousMatch", group: "Search", label: "Next, previous" },
];
const IN_FIELD = new Map(KEYS.filter((row) => row.field).map((row) => [row.press, row]));
const BY_PRESS = new Map(KEYS.filter((row) => !row.field).map((row) => [row.press, row]));

// What the focus keeps for itself; in the search field a second Ctrl+F is
// the browser's.
const KEPT = {
    text: () => true,
    search: (press) => !IN_FIELD.has(press) && press !== "Escape",
    choice: (press) => press === " " || press.startsWith("Arrow"),
    button: (press) => press === " ",
};

// A press as the table names it, or null when the browser keeps it. A symbol
// (\ / ? [ ]) counts as typed whatever Shift or AltGr the layout needs;
// Windows reports AltGr as Ctrl+Alt. Otherwise Ctrl/Cmd and Alt leave the
// press to the browser (Ctrl+R reloads, Alt+← goes Back) but for ctrlChord's;
// a letter is lowercased (caps lock) and Shift makes a press of its own.
function chord(event) {
    const { key, shift, ctrl, meta, alt } = event;
    if (!key) return null;
    if (isSymbol(key)) return symbolTyped(event) ? key : null;
    if (ctrl || meta || alt) return ctrlChord(event);
    const name = key.length === 1 ? key.toLowerCase() : key;
    return shift ? `Shift+${name}` : name;
}

// Not Cmd+Y: that is a Mac browser's History.
function ctrlChord({ key, shift, ctrl, meta, alt }) {
    if (alt || !(ctrl || meta)) return null;
    const letter = key.toLowerCase();
    if (letter === "z") return shift ? "Shift+Ctrl+z" : "Ctrl+z";
    if (shift) return null;
    if (letter === "f") return "Ctrl+f";
    return letter === "y" && ctrl && !meta ? "Ctrl+y" : null;
}

function isSymbol(key) {
    return key.length === 1 && key !== " " && key.toLowerCase() === key.toUpperCase();
}

function symbolTyped({ ctrl, meta, alt, altGraph }) {
    const altGr = altGraph || (ctrl && alt);
    return !meta && (altGr || !(ctrl || alt));
}

// ctx.focus: "text", "search", "choice", "button" or null (see KEPT).
function resolve(event, ctx = {}) {
    const press = chord(event);
    if (!press || KEPT[ctx.focus]?.(press)) return null;
    const row = (ctx.focus === "search" && IN_FIELD.get(press)) || BY_PRESS.get(press);
    return row ? row.action : null;
}

const NAMES = { ArrowLeft: "←", ArrowRight: "→", ArrowUp: "↑", ArrowDown: "↓", " ": "Space",
                Escape: "Esc" };
function keyName(press) {
    for (const mod of ["Shift+", "Ctrl+"]) {
        if (press.startsWith(mod)) return mod + keyName(press.slice(mod.length));
    }
    return NAMES[press] || (press.length === 1 ? press.toUpperCase() : press);
}

function sheet() {
    const groups = [];
    for (const { press, group, label } of KEYS) {
        let g = groups.find((x) => x.group === group);
        if (!g) groups.push(g = { group, rows: [] });
        let row = g.rows.find((r) => r.label === label);
        if (!row) g.rows.push(row = { keys: [], label });
        row.keys.push(keyName(press));
    }
    return groups;
}

export { chord, resolve, keyName, sheet };

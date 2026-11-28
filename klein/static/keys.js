// keys.js — the dashboard's keys: one table of what each key does (KEYS),
// what a press means (resolve), from event.key, its modifiers and where the
// focus is, and the ? sheet the table makes (sheet, keyName). app.js has
// the one keydown listener: it asks resolve for the action and runs that
// action's handler, which says whether it acted; only a press that acted is
// preventDefaulted, so a key with nothing to do is left to the browser. The
// sheet (rail.js) is the one place that lists the keys (docs/ui-rules.md
// §6), so it is built from this table and cannot drift from it.
// Pure: no DOM.
// See docs/ui-rules.md, "Keyboard", and docs/architecture.md, "Keys".

// Each row: the press (chord's name for it), the action app.js runs, and
// where the ? sheet lists it: its group and its words, which the presses
// of one action share (one sheet row, a chip per press).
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
    { press: "1", action: "treeView", group: "Tree", label: "Tree" },
    { press: "2", action: "timelineView", group: "Tree", label: "Timeline" },
    { press: "?", action: "keySheet", group: "Tree", label: "Keys" },
];
const BY_PRESS = new Map(KEYS.map((row) => [row.press, row]));

// What the focus keeps for itself: a text field every key, a choice (a
// radio or checkbox) its arrows and Space, a button (or a disclosure) Space.
const KEPT = {
    text: () => true,
    choice: (press) => press === " " || press.startsWith("Arrow"),
    button: (press) => press === " ",
};

// A press as the table names it, or null when the browser keeps it. A
// symbol (a printed character that is not a letter: \ / ? [ ]) counts as
// typed, whatever Shift or AltGr the layout types it with; Windows reports
// AltGr as Ctrl+Alt. Otherwise Ctrl/Cmd and Alt leave the press to the
// browser (Ctrl+R reloads, Alt+← goes Back), and on a letter (either case:
// caps lock) or a named key Shift makes a press of its own ("Shift+r").
function chord(event) {
    const { key, shift, ctrl, meta, alt } = event;
    if (!key) return null;
    if (isSymbol(key)) return symbolTyped(event) ? key : null;
    if (ctrl || meta || alt) return null;
    const name = key.length === 1 ? key.toLowerCase() : key;
    return shift ? `Shift+${name}` : name;
}

// A printed character with no case (not a letter), Space aside.
function isSymbol(key) {
    return key.length === 1 && key !== " " && key.toLowerCase() === key.toUpperCase();
}

// Whether a symbol was typed rather than a browser shortcut: no Cmd, and
// Ctrl or Alt only as AltGr.
function symbolTyped({ ctrl, meta, alt, altGraph }) {
    const altGr = altGraph || (ctrl && alt);
    return !meta && (altGr || !(ctrl || alt));
}

// The action a press names, or null: none bound, the browser's, or the
// focus keeps it. ctx.focus is where the focus is: "text", "choice",
// "button" or null (see KEPT).
function resolve(event, ctx = {}) {
    const press = chord(event);
    const row = press && BY_PRESS.get(press);
    if (!row || KEPT[ctx.focus]?.(press)) return null;
    return row.action;
}

// A press as its key chip shows it: an arrow, "Space", "Esc", a letter in
// capitals, anything else as typed; "Shift+" before it.
const NAMES = { ArrowLeft: "←", ArrowRight: "→", ArrowUp: "↑", ArrowDown: "↓", " ": "Space",
                Escape: "Esc" };
function keyName(press) {
    if (press.startsWith("Shift+")) return `Shift+${keyName(press.slice(6))}`;
    return NAMES[press] || (press.length === 1 ? press.toUpperCase() : press);
}

// The ? sheet: per group, in the table's order, a row per label with the
// chips of every press that shares it. [{group, rows: [{keys, label}]}]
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

export { KEYS, chord, resolve, keyName, sheet };

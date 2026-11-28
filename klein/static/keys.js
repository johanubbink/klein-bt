// keys.js — the dashboard's keys: one table of what each key does (KEYS),
// and what a press means (resolve), from event.key, its modifiers and where
// the focus is. app.js has the one keydown listener: it asks resolve for the
// action and runs that action's handler, which says whether it acted; only
// a press that acted is preventDefaulted, so a key with nothing to do is
// left to the browser. The table will also feed the key sheet and tooltips.
// Pure: no DOM.
// See docs/ui-rules.md, "Keyboard", and docs/architecture.md, "Keys".

// Each row: the press (chord's name for it), the action app.js runs, and
// what it does in words.
const KEYS = [
    { press: "ArrowLeft", action: "stepBack", does: "Previous transition" },
    { press: "ArrowRight", action: "stepForward", does: "Next transition" },
    { press: "ArrowUp", action: "stepBack", does: "Previous transition" },
    { press: "ArrowDown", action: "stepForward", does: "Next transition" },
    { press: " ", action: "playPause", does: "Play / pause" },
    { press: "Home", action: "oldest", does: "Oldest moment kept" },
    { press: "End", action: "live", does: "Live" },
    { press: "Escape", action: "back", does: "Step back: close, clear, then live" },
    { press: "f", action: "followAction", does: "Follow the action" },
    { press: "r", action: "fit", does: "Show everything" },
    { press: "v", action: "whatRan", does: "What ran" },
    { press: "[", action: "previousChange", does: "Previous change of the selection" },
    { press: "]", action: "nextChange", does: "Next change of the selection" },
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

export { KEYS, chord, resolve };

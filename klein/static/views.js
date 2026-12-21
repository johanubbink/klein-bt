// views.js — which of the two views is shown, "tree" or "timeline"
// (docs/ui-rules.md §6), kept across visits (localStorage "klein.view"),
// and who hears of a change: modules that paint in one view read it and
// hear of a change here, so none of them needs the rail.

import { stored, store } from "./ui.js";

const VIEWS = ["tree", "timeline"];
const listeners = [];
const storedView = stored("klein.view");
let shown = VIEWS.includes(storedView) ? storedView : "tree";

function view() {
    return shown;
}

function setView(v) {
    if (v === shown || !VIEWS.includes(v)) return false;
    shown = v;
    store("klein.view", v);
    for (const fn of listeners) fn(v);
    return true;
}

// Listeners run in the order registered: the modules' own as they load,
// then app.js's, which paints.
function onView(fn) {
    listeners.push(fn);
}

export { view, setView, onView };

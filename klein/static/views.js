// views.js — which of the two views is shown, "tree" or "timeline"
// (docs/ui-rules.md §6), kept across visits (localStorage "klein.view"),
// and who hears of a change. The rail (rail.js) shows the view and
// switches it; the modules that paint in one view only read it (view) and
// hear of a change (onView), so none of them needs the rail.
// See docs/architecture.md, "Views".

import { stored, store } from "./ui.js";

const VIEWS = ["tree", "timeline"];
const listeners = [];               // onView
const storedView = stored("klein.view");
let shown = VIEWS.includes(storedView) ? storedView : "tree";

// The view shown, "tree" or "timeline".
function view() {
    return shown;
}

// Show view v (a rail icon, the inspector's other-view button, 1 and 2);
// the listeners (onView) hear of a change at once. Says whether it changed.
function setView(v) {
    if (v === shown || !VIEWS.includes(v)) return false;
    shown = v;
    store("klein.view", v);
    for (const fn of listeners) fn(v);
    return true;
}

// Call fn(view) on every change of view, in the order asked: the modules'
// own (the Log's, the rail's, the search field's) as they load, then
// app.js's, which paints it.
function onView(fn) {
    listeners.push(fn);
}

export { view, setView, onView };

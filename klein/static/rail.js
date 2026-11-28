// rail.js — the rail down the window's left edge (docs/ui-rules.md §3, §6):
// the two views, Tree and Timeline, at the top, and the key sheet (?,
// keysheet.js) and the settings (settings.js) at the bottom, each a click
// popover; the recorder above them is recorder.js's. It keeps which view
// is shown (view, setView; body[data-view], localStorage "klein.view") and
// tells the listeners of a change (onView: app.js renders and keeps the
// selection in view), and the open popover (togglePopover, closePopover).
// app.js connects its hook (connect): fold the side panel (the active Tree
// icon).
// See docs/architecture.md, "The rail".

import * as KleinIcons from "./icons.js";
import * as KleinKeySheet from "./keysheet.js";
import * as KleinSettings from "./settings.js";
import { blurOnClick, stored, store } from "./ui.js";

// app.js: fold the Tree view's side panel.
let hooks = { togglePanel() {} };
const viewListeners = [];               // onView

const rail = document.getElementById("rail");
const viewButtons = [...rail.querySelectorAll("[data-view]")];
const popoverButtons = [...rail.querySelectorAll("[data-popover]")];

const VIEWS = ["tree", "timeline"];
const storedView = stored("klein.view");
let shownView = VIEWS.includes(storedView) ? storedView : "tree";

// ------------------------------------------------------------------ //
// Views
// ------------------------------------------------------------------ //
// The view shown, "tree" or "timeline".
function view() {
    return shownView;
}

// Each icon's state: pressed while its view is shown. The shown Tree's icon
// folds the Blackboard panel, and says so (rules §6.5), its name too.
const VIEW_NAMES = { tree: ["Tree", "1"], timeline: ["Timeline", "2"] };
function paintViews() {
    document.body.dataset.view = shownView;
    for (const button of viewButtons) {
        const active = button.dataset.view === shownView;
        const [name, key] = active && button.dataset.view === "tree" ? ["Blackboard", ""]
            : VIEW_NAMES[button.dataset.view];
        button.setAttribute("aria-pressed", String(active));
        button.setAttribute("aria-label", name);
        button.title = key ? `${name} ${key}` : name;
    }
}

// Show view v (a rail icon, the inspector's other-view button, 1 and 2);
// the listeners (onView) hear of a change at once. Says whether it changed.
function setView(v) {
    if (v === shownView || !VIEWS.includes(v)) return false;
    shownView = v;
    store("klein.view", v);
    paintViews();
    for (const listener of viewListeners) listener(v);
    return true;
}

// Call fn(view) on every change of view, in the order asked: the Log's
// first (it repaints once shown again), then app.js's, which paints it.
function onView(fn) {
    viewListeners.push(fn);
}

for (const button of viewButtons) {
    button.innerHTML = KleinIcons.icon(button.dataset.view);
    button.addEventListener("click", () => {
        if (button.dataset.view !== shownView) setView(button.dataset.view);
        else if (shownView === "tree") hooks.togglePanel();
    });
}

// ------------------------------------------------------------------ //
// Popovers
// ------------------------------------------------------------------ //
// One at a time, beside its rail button, its bottom level with the button's
// (rules §3, "Popover"): it stays until Esc, a press outside it, or its
// button again.
const popover = document.body.appendChild(document.createElement("div"));
popover.id = "popover";
popover.setAttribute("role", "dialog");
popover.hidden = true;
blurOnClick(popover);
let openName = null;
const BUILD = { keys: KleinKeySheet.build, settings: KleinSettings.build };
const GAP = 8;                          // px between the rail and the popover

function trigger(name) {
    return popoverButtons.find((b) => b.dataset.popover === name);
}

function open(name) {
    close();
    openName = name;
    const button = trigger(name);
    popover.dataset.popover = name;
    popover.setAttribute("aria-label", button.getAttribute("aria-label"));
    popover.replaceChildren(BUILD[name]());
    popover.hidden = false;
    button.setAttribute("aria-expanded", "true");
    place();
}

// Beside the open popover's button, its bottom level with the button's (or
// GAP below the window's top): on opening and whenever the window resizes.
function place() {
    if (!openName) return;
    const b = trigger(openName).getBoundingClientRect();
    popover.style.left = `${b.right + GAP}px`;
    popover.style.top = `${Math.max(GAP, b.bottom - popover.offsetHeight)}px`;
}
window.addEventListener("resize", place);

// Close the open popover; says whether one was open (Esc's first step).
// The focus inside it goes back to its button.
function close() {
    if (!openName) return false;
    const button = trigger(openName);
    const focused = popover.contains(document.activeElement);
    button.setAttribute("aria-expanded", "false");
    popover.hidden = true;
    popover.replaceChildren();
    delete popover.dataset.popover;
    openName = null;
    if (focused) button.focus();
    return true;
}

// Open popover `name`, or close it when it is the one open (its button,
// and ? for the key sheet).
function togglePopover(name) {
    if (openName === name) close();
    else open(name);
    return true;
}

for (const button of popoverButtons) {
    button.innerHTML = KleinIcons.icon(button.dataset.popover === "keys" ? "help" : "settings");
    button.addEventListener("click", () => togglePopover(button.dataset.popover));
}

// A press anywhere but in the popover or on its button closes it.
document.addEventListener("pointerdown", (event) => {
    if (openName && !popover.contains(event.target)
        && !trigger(openName).contains(event.target)) close();
}, true);

blurOnClick(rail);

paintViews();

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { view, setView, onView, togglePopover, close as closePopover, connect };

// rail.js — the rail down the window's left edge (docs/ui-rules.md §3, §6):
// the two views, Tree and Timeline, at the top, the Blackboard panel's
// toggle under them, and the key sheet (?, keysheet.js) and the settings
// (settings.js) at the bottom, each a click popover; the recorder above
// them is recorder.js's. It shows which view
// is shown (views.js's view, setView and onView, passed on here; body
// [data-view]) and switches it, and keeps the open popover (togglePopover,
// closePopover).
// app.js connects its hooks (connect): fold the side panel (togglePanel:
// the Blackboard icon and B), and whether it is open (the icon pressed;
// paintPanel repaints it). The view icons only switch views.
// See docs/architecture.md, "The rail".

import * as KleinIcons from "./icons.js";
import * as KleinKeySheet from "./keysheet.js";
import * as KleinSettings from "./settings.js";
import { view, setView, onView } from "./views.js";
import { blurOnClick } from "./ui.js";

// app.js: fold the Tree view's side panel; whether it is open.
let hooks = { togglePanel() {}, panelOpen: () => true };

const rail = document.getElementById("rail");
const viewButtons = [...rail.querySelectorAll("[data-view]")];
const panelButton = document.getElementById("rail-bb");
const popoverButtons = [...rail.querySelectorAll("[data-popover]")];

// ------------------------------------------------------------------ //
// Views
// ------------------------------------------------------------------ //
// Each icon's state: pressed while its view is shown (rules §6.5).
function paintViews() {
    const shownView = view();
    document.body.dataset.view = shownView;
    for (const button of viewButtons) {
        button.setAttribute("aria-pressed", String(button.dataset.view === shownView));
    }
    paintPanel();
}

// The Blackboard icon: pressed while the panel is open, disabled in the
// Timeline view (the panel is the Tree view's).
function paintPanel() {
    const timeline = view() === "timeline";
    panelButton.disabled = timeline;
    panelButton.setAttribute("aria-pressed", String(!timeline && hooks.panelOpen()));
}

// Fold or open the Blackboard panel (its icon, B); says whether it did:
// not in the Timeline view.
function togglePanel() {
    if (view() !== "tree") return false;
    hooks.togglePanel();
    return true;
}

onView(paintViews);

for (const button of viewButtons) {
    button.innerHTML = KleinIcons.icon(button.dataset.view);
    button.addEventListener("click", () => setView(button.dataset.view));
}
panelButton.innerHTML = KleinIcons.icon("braces");
panelButton.addEventListener("click", togglePanel);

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
    paintPanel();
}

export { view, setView, onView, togglePanel, paintPanel, togglePopover, close as closePopover, connect };

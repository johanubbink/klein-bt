// rail.js — the rail down the window's left edge (docs/ui-rules.md §3, §6):
// the two views, Tree and Timeline, at the top, and the key sheet (?) and
// the settings at the bottom, each a click popover. It keeps which view is
// shown (view, setView; body[data-view], localStorage "klein.view"), the
// open popover (popover, togglePopover, closePopover) and the two settings:
// the theme (Auto, Light, Dark: <html data-theme>, "klein.theme", which
// index.html's head script applies before the first paint) and the tree's
// layout (Vertical, Horizontal: "klein.layout"). The key sheet is built from
// keys.js's table, the one list of the keys. app.js connects its hooks
// (connect): open a view (a rail icon, keeping the selection in view),
// fold the side panel (the active Tree icon) and lay the tree out.
// See docs/architecture.md, "The rail".

import * as KleinIcons from "./icons.js";
import * as KleinKeys from "./keys.js";
import { blurOnClick } from "./ui.js";

// app.js: open a view, fold the Tree view's side panel, lay the tree out.
let hooks = { openView() {}, togglePanel() {}, layout() {} };
const viewListeners = [];               // onView

const rail = document.getElementById("rail");
const viewButtons = [...rail.querySelectorAll("[data-view]")];
const popoverButtons = [...rail.querySelectorAll("[data-popover]")];

// ------------------------------------------------------------------ //
// Stored choices
// ------------------------------------------------------------------ //
// Storage can be missing or throw (a private window, blocked site data):
// every choice then starts at its default, and still works unsaved.
function stored(key, values, fallback) {
    try {
        const value = localStorage.getItem(key);
        return values.includes(value) ? value : fallback;
    } catch (e) {
        return fallback;
    }
}

function store(key, value) {
    try {
        localStorage.setItem(key, value);
    } catch (e) { /* not remembered, still works */ }
}

const VIEWS = ["tree", "timeline"];
const THEMES = ["auto", "light", "dark"];
const LAYOUTS = ["vertical", "horizontal"];

let shownView = stored("klein.view", VIEWS, "tree");
let theme = stored("klein.theme", THEMES, "auto");
let layout = stored("klein.layout", LAYOUTS, "vertical");

// ------------------------------------------------------------------ //
// Views
// ------------------------------------------------------------------ //
// The view shown, "tree" or "timeline".
function view() {
    return shownView;
}

// Each icon's state: pressed while its view is shown. The shown Tree's icon
// folds the Blackboard panel, and says so (rules §6.5).
function paintViews() {
    document.body.dataset.view = shownView;
    for (const button of viewButtons) {
        const active = button.dataset.view === shownView;
        button.setAttribute("aria-pressed", String(active));
        button.title = button.dataset.view === "tree" ? (active ? "Blackboard" : "Tree 1")
                                                      : "Timeline 2";
    }
}

// Show view v; the listeners (onView) hear of a change before anything
// paints it. Says whether it changed.
function setView(v) {
    if (v === shownView || !VIEWS.includes(v)) return false;
    shownView = v;
    store("klein.view", v);
    paintViews();
    for (const listener of viewListeners) listener(v);
    return true;
}

// Call fn(view) on every change of view, before the render that paints it.
function onView(fn) {
    viewListeners.push(fn);
}

for (const button of viewButtons) {
    button.innerHTML = KleinIcons.icon(button.dataset.view);
    button.addEventListener("click", () => {
        if (button.dataset.view !== shownView) hooks.openView(button.dataset.view);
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
const BUILD = { keys: keySheet, settings };
const GAP = 8;                          // px between the rail and the popover

// The popover open, "keys" or "settings", or null.
function openPopover() {
    return openName;
}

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
    const b = button.getBoundingClientRect();
    popover.style.left = `${b.right + GAP}px`;
    popover.style.top = `${Math.max(GAP, b.bottom - popover.offsetHeight)}px`;
}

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

// ------------------------------------------------------------------ //
// The key sheet
// ------------------------------------------------------------------ //
// keys.js's table by group (KleinKeys.sheet), each row its key chips and
// words; then the status marks and the category marks, named. No sentences.
function keySheet() {
    const sheet = el("div", "key-sheet");
    for (const { group, rows } of KleinKeys.sheet()) {
        const column = sheet.appendChild(el("div", "key-group"));
        column.appendChild(el("h3", "", group));
        const list = column.appendChild(el("div", "key-rows"));
        for (const { keys, label } of rows) {
            const chips = list.appendChild(el("span", "key-chips"));
            for (const key of keys) chips.appendChild(el("kbd", "", key));
            list.appendChild(el("span", "key-label", label));
        }
    }
    const statuses = ["RUNNING", "SUCCESS", "FAILURE", "SKIPPED", "IDLE"]
        .map((s) => [KleinIcons.statusMark(s), KleinIcons.statusWord(s)]);
    statuses.push([KleinIcons.statusMark("IDLE", "SUCCESS"), "Was success"]);
    const categories = [["Control", "Sequence"], ["Control", "Fallback"], ["Control", "Parallel"],
                        ["Decorator"], ["Condition"], ["Action"], ["SubTree"]]
        .map(([cat, type]) => [KleinIcons.catMark(cat, type), type || cat]);
    for (const marks of [statuses, categories]) {
        const row = sheet.appendChild(el("div", "key-marks"));
        for (const [mark, word] of marks) {
            const item = row.appendChild(el("span", "", word));
            item.insertAdjacentHTML("afterbegin", mark);
        }
    }
    return sheet;
}

function el(tag, className, text) {
    const e = document.createElement(tag);
    if (className) e.className = className;
    if (text !== undefined) e.textContent = text;
    return e;
}

// ------------------------------------------------------------------ //
// Settings
// ------------------------------------------------------------------ //
// Theme and Layout, each a segmented control (rules §3, row 5: only here):
// an ARIA radio group whose arrows move the choice, and whose buttons keep
// the arrows and Space (app.js focusKind), so no key is trapped elsewhere.
function settings() {
    const box = el("div", "settings");
    box.append(el("span", "settings-label", "Theme"),
               segmented("theme", [["auto", "Auto"], ["light", "Light"], ["dark", "Dark"]], theme,
                         setTheme),
               el("span", "settings-label", "Layout"),
               segmented("layout", [["vertical", "Vertical"], ["horizontal", "Horizontal"]], layout,
                         setLayout));
    return box;
}

function segmented(name, options, value, pick) {
    const group = el("div", "segmented");
    group.setAttribute("role", "radiogroup");
    group.setAttribute("aria-label", name[0].toUpperCase() + name.slice(1));
    group.dataset.setting = name;
    const buttons = options.map(([v, label]) => {
        const b = group.appendChild(el("button", "", label));
        b.type = "button";
        b.setAttribute("role", "radio");
        b.dataset.value = v;
        return b;
    });
    const choose = (i, focus) => {
        buttons.forEach((b, j) => {
            b.setAttribute("aria-checked", String(i === j));
            b.tabIndex = i === j ? 0 : -1;
        });
        if (focus) buttons[i].focus();
        pick(buttons[i].dataset.value);
    };
    buttons.forEach((b, i) => {
        b.setAttribute("aria-checked", String(b.dataset.value === value));
        b.tabIndex = b.dataset.value === value ? 0 : -1;
        b.addEventListener("click", () => choose(i, false));
        b.addEventListener("keydown", (event) => {
            const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
            if (!step) return;
            event.preventDefault();
            choose((i + step + buttons.length) % buttons.length, true);
        });
    });
    return group;
}

// The theme on <html> (index.html's head script does the same before the
// first paint): data-theme "light" or "dark", none for Auto.
function applyTheme() {
    if (theme === "auto") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
}

function setTheme(v) {
    theme = v;
    store("klein.theme", v);
    applyTheme();
}

// The tree's layout, "vertical" or "horizontal".
function treeLayout() {
    return layout;
}

function setLayout(v) {
    if (v === layout) return;
    layout = v;
    store("klein.layout", v);
    hooks.layout(v);
}

paintViews();

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { view, setView, onView, openPopover, togglePopover, close as closePopover, treeLayout,
         connect };

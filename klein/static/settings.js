// settings.js — the settings, the rail's popover with the reader's two
// choices (docs/ui-rules.md §3, row 5): the theme (Auto, Light, Dark:
// <html data-theme>, "klein.theme", which index.html's head script applies
// before the first paint) and the tree's layout (Vertical, Horizontal:
// "klein.layout", Horizontal unless one is stored). rail.js opens it
// (build); app.js reads the layout (treeLayout) and connects a hook that
// lays the tree out (connect).
// See docs/architecture.md, "The key sheet and the settings".

import { el, stored, store } from "./ui.js";

// app.js: lay the tree out.
let hooks = { layout() {} };

const THEMES = [["auto", "Auto"], ["light", "Light"], ["dark", "Dark"]];
const LAYOUTS = [["vertical", "Vertical"], ["horizontal", "Horizontal"]];

// A stored choice among `options`, else `fallback`.
function choice(key, options, fallback) {
    const value = stored(key);
    return options.some(([v]) => v === value) ? value : fallback;
}

let theme = choice("klein.theme", THEMES, "auto");
let layout = choice("klein.layout", LAYOUTS, "horizontal");

// Theme and Layout, each a segmented control (rules §3, row 5: only here):
// an ARIA radio group whose arrows move the choice, and whose buttons keep
// the arrows and Space (ui.js focusKind), so no key is trapped elsewhere.
function build() {
    const box = el("div", "settings");
    box.append(el("span", "settings-label", "Theme"), segmented("theme", THEMES, theme, setTheme),
               el("span", "settings-label", "Layout"), segmented("layout", LAYOUTS, layout, setLayout));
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
function setTheme(v) {
    theme = v;
    store("klein.theme", v);
    if (theme === "auto") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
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

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { build, treeLayout, connect };

// menu.js — a menu at the pointer, a component like ui.js's helpers:
// open(at, items) shows one row per item, its key right-aligned
// (docs/ui-rules.md §3, "Menu"), and only one is open at a time. It closes
// on a row's click, a press outside it, a wheel, and any key but its own
// (key): ↑ / ↓ move between the rows, Enter acts on the one reached, a
// row's key acts on its row; Esc is the Esc chain's first step (app.js's,
// close). app.js's node menu uses it, and focusbar.js's view menu and +N
// list.

import { el } from "./ui.js";

const GAP = 8;                      // px kept from the window's edges
const MODIFIERS = new Set(["Shift", "Control", "Alt", "Meta", "AltGraph"]);

const menu = document.body.appendChild(el("div"));
menu.id = "menu";
menu.setAttribute("role", "menu");
menu.hidden = true;
// A press inside keeps the focus where it was, so the keys go on working.
menu.addEventListener("mousedown", (event) => event.preventDefault());

let items = [];                     // the open menu's items, and their rows
let rows = [];
let active = -1;                    // the row ↑ / ↓ reached (or the pointer), -1 none

// Open the menu at the point `at` ({clientX, clientY}: a mouse event), kept
// inside the window. `items`: [{label, key, enabled, title, rule, checked,
// action, menu}], in order: `key` the key shown right-aligned (and pressed,
// its row's), `enabled` false greys it (default true), `title` its
// tooltip, `rule` a rule above it, `checked` marks the one chosen;
// `action()` runs once the menu is closed, and `menu(event)`, if given, on
// the row's right-click, in its place (the row's own menu).
function open(at, list) {
    items = list;
    active = -1;
    rows = list.map((item, i) => {
        const row = el("button", "menu-row");
        row.type = "button";
        row.setAttribute("role", "menuitem");
        row.disabled = item.enabled === false;
        if (item.title) row.title = item.title;
        if (item.checked) row.setAttribute("aria-checked", "true");
        row.append(el("span", "", item.label));
        if (item.key) row.append(el("kbd", "", item.key));
        row.addEventListener("click", () => act(i));
        row.addEventListener("pointermove", () => reach(i));
        row.addEventListener("contextmenu", (event) => {
            event.preventDefault();
            if (!item.menu) return;
            close();
            item.menu(event);
        });
        return row;
    });
    menu.replaceChildren(...list.flatMap((item, i) => (item.rule ? [el("div", "menu-sep"), rows[i]] : [rows[i]])));
    menu.hidden = false;
    menu.style.left = `${Math.max(GAP, Math.min(at.clientX, innerWidth - menu.offsetWidth - GAP))}px`;
    menu.style.top = `${Math.max(GAP, Math.min(at.clientY, innerHeight - menu.offsetHeight - GAP))}px`;
}

// Close the menu; says whether it was open (the Esc chain's first step).
function close() {
    if (menu.hidden) return false;
    menu.hidden = true;
    menu.replaceChildren();
    items = rows = [];
    return true;
}

// Item i's action, the menu closed first; a greyed one only closes it.
function act(i) {
    const item = items[i];
    close();
    if (item && item.enabled !== false) item.action();
}

// Row i the one reached (-1: none), marked as the pointer marks it.
function reach(i) {
    if (i >= 0 && rows[i].disabled) return;
    active = i;
    rows.forEach((row, j) => row.classList.toggle("active", j === i));
}

// ↑ (-1) / ↓ (+1): the next row that is not greyed, round the ends.
function move(dir) {
    for (let step = 1; step <= rows.length; step++) {
        const i = (((active < 0 && dir < 0 ? 0 : active) + dir * step) % rows.length + rows.length) % rows.length;
        if (!rows[i].disabled) return reach(i);
    }
}

// A key press (app.js's one listener asks first): whether it was the
// menu's own, done. Any other key but Esc (the Esc chain's) and a lone
// modifier closes the menu and is left to act as usual.
function key(event) {
    if (menu.hidden || event.key === "Escape" || MODIFIERS.has(event.key)) return false;
    const plain = !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey;
    const own = plain ? items.findIndex((item) => item.key?.toLowerCase() === event.key.toLowerCase()) : -1;
    if (plain && (event.key === "ArrowDown" || event.key === "ArrowUp")) move(event.key === "ArrowDown" ? 1 : -1);
    else if (plain && event.key === "Enter") act(active);
    else if (own >= 0) act(own);
    else {
        close();
        return false;
    }
    return true;
}

// A press anywhere outside it, or a wheel, closes it.
document.addEventListener("pointerdown", (event) => { if (!menu.contains(event.target)) close(); }, true);
window.addEventListener("wheel", () => close(), { capture: true, passive: true });

export { open, close, key };

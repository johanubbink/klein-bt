// focusbar.js — the views strip, top left in both views, in the search
// field's band (docs/ui-rules.md §3, "Views strip"): All, a tag per saved
// view, a rule, Save. A painter: app.js paints it from the state (paint)
// and is told what the reader asks for (connect); its own state is only the
// name field open (rename) and what fits, measured once a paint and decided
// by KleinView.stripFit. A tag's right-click, or a row's of the +N list,
// opens the view's menu (menu.js). Its parts carry `data-part` (all, view,
// delete, more, save, field) and a tag `data-view`, its name: the tests'
// hooks.
// See docs/architecture.md, "Saved views".

import { blurOnClick, el } from "./ui.js";
import { icon } from "./icons.js";
import { stripFit } from "./view.js";
import * as KleinMenu from "./menu.js";

// app.js: All chosen; view i chosen, renamed, updated or deleted; Save.
let hooks = { all() {}, choose() {}, save() {}, rename() {}, update() {}, remove() {} };

const GAP = 2;              // px between the strip's parts (#focusbar's gap)
const CUT = 64;             // px a chosen name is cut to when the strip is narrow

const strip = document.getElementById("focusbar");
blurOnClick(strip);

// What app.js painted: {key, views: [name], active, edited, sameAs, all}
// (key: the main tree the views are of), or null before a tree.
let model = null;
let naming = null;          // the view whose name field is open, or null
let field = null;           // that field, kept across paints
let pressing = false;       // a press on the strip, until it is let go
strip.addEventListener("pointerdown", () => { pressing = true; }, true);
addEventListener("pointerup", () => { pressing = false; }, true);

function textButton(label, part, onClick) {
    const button = el("button", "text-button", label);
    button.type = "button";
    button.dataset.part = part;
    button.addEventListener("click", onClick);
    return button;
}

// View i's tag: its name (and `edited`, chosen and changed since); the
// chosen one pressed, with its ✕ (Delete). Its right-click: its menu.
function tag(name, i) {
    const button = textButton("", "view", () => hooks.choose(i));
    button.title = name;
    button.append(el("span", "view-name-text", name));
    const chosen = i === model.active;
    button.setAttribute("aria-pressed", String(chosen));
    if (chosen && model.edited) button.append(el("span", "view-edited", "edited"));
    const out = chosen ? el("span", "view-tag active") : el("span", "view-tag");
    out.dataset.view = name;
    out.dataset.edited = String(chosen && model.edited);
    out.append(button);
    if (chosen) {
        const x = el("button", "icon-button view-x");
        x.type = "button";
        x.dataset.part = "delete";
        x.innerHTML = icon("x");
        x.title = "Delete view";
        x.setAttribute("aria-label", `Delete ${name}`);
        x.addEventListener("click", () => hooks.remove(i));
        out.append(x);
    }
    out.addEventListener("contextmenu", (event) => viewMenu(event, i));
    return out;
}

// View i's menu at the pointer: Rename, Update (while it is chosen and
// edited), Delete.
function viewMenu(event, i) {
    event.preventDefault();
    KleinMenu.open(event, [
        { label: "Rename", action: () => rename(i) },
        { label: "Update", enabled: i === model.active && model.edited, action: () => hooks.update(i) },
        { label: "Delete", action: () => hooks.remove(i) },
    ]);
}

// The name field in view i's place, open (after Save, or Rename): Enter or
// leaving it keeps the name typed, Esc the name it had.
function rename(i) {
    naming = i;
    field = null;
    paint();
    field?.focus();
    field?.select();
}

function nameField(name, i) {
    if (field) return field;
    field = el("input", "view-name-field");
    field.dataset.part = "field";
    field.value = name;
    field.setAttribute("aria-label", "View name");
    const input = field;
    const fit = () => { input.size = Math.max(4, input.value.length); };
    fit();
    const done = (keep) => {
        if (naming !== i) return;
        naming = field = null;
        hooks.rename(i, keep ? input.value : null);
        paint();
    };
    input.addEventListener("input", fit);
    input.addEventListener("keydown", (event) => {
        if (event.key !== "Enter" && event.key !== "Escape") return;
        event.stopPropagation();        // the field's own, not the Esc chain
        done(event.key === "Enter");
    });
    // Left by a press on the strip: kept once its click is over, so the
    // repaint doesn't take the button away under it and lose the click.
    input.addEventListener("blur", () => {
        if (!pressing) return done(true);
        addEventListener("pointerup", () => setTimeout(() => done(true)), { once: true, capture: true });
    });
    return input;
}

// +N: the parts that don't fit (`over`: "all" or a view's index), a list
// of them; pressed while it holds the one chosen.
function moreButton(over) {
    const button = textButton(`+${over.length}`, "more", () => {
        const r = button.getBoundingClientRect();
        KleinMenu.open({ clientX: r.left, clientY: r.bottom + GAP }, over.map((item) => (item === "all"
            ? { label: "All", checked: model.all, action: () => hooks.all() }
            : { label: model.views[item], checked: item === model.active, action: () => hooks.choose(item),
                menu: (e) => viewMenu(e, item) })));
    });
    button.classList.add("focus-more");
    button.title = "More views";
    const holds = over.some((item) => (item === "all" ? model.all : item === model.active));
    button.setAttribute("aria-pressed", String(holds));
    return button;
}

// Paint `next` (default: what was painted last): every part laid out
// once and measured, then what doesn't fit given way (stripFit).
function paint(next = model) {
    if (next?.key !== model?.key) naming = field = null;     // another tree's views: its name field goes
    model = next;
    strip.hidden = !model;
    if (!model) return;
    const all = textButton("All", "all", () => hooks.all());
    all.id = "focus-all";
    all.title = "Every node shown, every fold open";
    all.setAttribute("aria-pressed", String(model.all));
    const tags = model.views.map((name, i) => (i === naming ? nameField(name, i) : tag(name, i)));
    const save = textButton("Save", "save", () => hooks.save());
    save.id = "focus-save";
    save.disabled = Boolean(model.sameAs) || naming !== null;
    save.title = model.sameAs ? `Same as ${model.sameAs}` : "Save view";
    const tail = el("span", "focus-tail");
    tail.append(el("span", "focus-rule"), save);
    const probe = moreButton(model.views.map((_, i) => i).concat("all"));
    strip.replaceChildren(all, ...tags, probe, tail);
    const width = (e) => e.getBoundingClientRect().width;
    const name = tags[model.active]?.querySelector(".view-name-text");
    const fit = stripFit({ room: strip.clientWidth, gap: GAP, all: width(all), views: tags.map(width),
                           cut: name ? Math.max(0, width(name) - CUT) : 0, more: width(probe), tail: width(tail) },
                         model.active, naming);
    probe.remove();
    if (!fit.all) all.remove();
    tags.forEach((t, i) => {
        if (!fit.views.includes(i)) return t.remove();
        t.dataset.cut = String(fit.cut && i === model.active);
    });
    if (fit.over.length) strip.insertBefore(moreButton(fit.over), tail);
}

new ResizeObserver(() => paint()).observe(strip);

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { paint, rename, connect };

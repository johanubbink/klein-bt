// ui.js — the dashboard's toolkit: the DOM helpers every view uses.
// Generic: it knows no view, keeps no state of its own and imports nothing.

// Pointer capture keeps the drag going when the pointer leaves el.
function drag(el, event, move, end) {
    el.setPointerCapture(event.pointerId);
    const done = (e) => {
        el.removeEventListener("pointermove", move);
        el.removeEventListener("pointerup", done);
        el.removeEventListener("pointercancel", done);
        end(e);
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", done);
    el.addEventListener("pointercancel", done);
}

// onMove(from, delta): the size at the press and the pointer's offset
// since. An unmoved press (half of a double-click) changes nothing, so it
// can't expand a collapsed panel to its minimum.
function dragEdge(edge, axis, size, onMove, onEnd) {
    const coord = axis === "x" ? "clientX" : "clientY";
    edge.addEventListener("pointerdown", (event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        const start = event[coord];
        const from = size();
        drag(edge, event, (e) => { if (e[coord] !== start) onMove(from, e[coord] - start); }, () => onEnd());
    });
}

// A mouse click inside el lets go of the focus, so the keys (Space and the
// arrows above all) work right away; a key press keeps it there.
function blurOnClick(el) {
    el.addEventListener("click", (event) => {
        const control = event.target.closest("button, summary, input[type=radio], input[type=checkbox]");
        if (control && event.detail) control.blur();
    });
}

// A panel dragged to size on one edge and folded by its button, a
// double-click on that edge or toggle(). Its shown size goes in `cssVar` on
// <html>, so whatever sits beside it follows in CSS alone. `grow` ±1: the
// way it grows; clamp(px) limits the expanded size, strip() is the collapsed
// one; `double` replaces folding on a double-click. fit() lays it out again
// when its limits change other than with the window. `bodyClass` marks it
// folded on <body> too, for rules elsewhere on the page: a body:has() would
// make Chrome recheck the whole page on every DOM change.
function pane({ el, handle, button = null, key, sizeName, cssVar, axis, grow, initial, clamp,
                strip, labels = ["", ""], ariaLabel = false, onResize = () => {},
                onFold = () => {}, double = null, bodyClass = null }) {
    let size = initial;
    let collapsed = false;
    let saved = null;
    try {
        saved = JSON.parse(stored(key));
    } catch (e) { /* a stray value: the defaults */ }
    if (saved && Number.isFinite(saved[sizeName])) size = saved[sizeName];
    if (saved) collapsed = Boolean(saved.collapsed);

    function save() {
        store(key, JSON.stringify({ [sizeName]: size, collapsed }));
    }

    const shown = () => (collapsed ? strip() : clamp(size));

    function apply() {
        document.documentElement.style.setProperty(cssVar, `${shown()}px`);
        el.classList.toggle("collapsed", collapsed);
        if (bodyClass) document.body.classList.toggle(bodyClass, collapsed);
        if (!button) return;
        const label = labels[collapsed ? 1 : 0];
        button.setAttribute("aria-expanded", String(!collapsed));
        if (ariaLabel) button.setAttribute("aria-label", label);
        button.title = label;
    }

    function toggle() {
        const before = shown();
        collapsed = !collapsed;
        apply();
        onResize();
        save();
        onFold(before);
    }

    function resize(px) {
        collapsed = false;
        size = clamp(px);
        apply();
        onResize();
    }

    dragEdge(handle, axis, () => (axis === "x" ? el.offsetWidth : el.offsetHeight),
             (from, d) => resize(from + grow * d), save);
    handle.addEventListener("dblclick", () => (double ? double() : toggle()));
    if (button) {
        button.addEventListener("click", toggle);
        blurOnClick(button);
    }
    window.addEventListener("resize", apply);   // the limits follow the window
    apply();
    return {
        shown, collapsed: () => collapsed, toggle, fit: apply,
        resize: (px) => {
            resize(px);
            save();
        },
    };
}

// As keys.js reads it: a text field keeps every key (the search field all
// but its own and Esc), a choice its arrows and Space, a button its Space.
function focusKind(target) {
    if (!target.closest) return null;           // the window, for a dispatched event
    if (target.id === "find-input") return "search";
    if (target.closest("textarea, select, [contenteditable]")) return "text";
    if (target.closest('[role="radio"]')) return "choice";
    const input = target.closest("input");
    if (input) return input.type === "radio" || input.type === "checkbox" ? "choice" : "text";
    return target.closest("button, summary") ? "button" : null;
}

// localStorage can be missing or throw (a private window, blocked site
// data): every choice then starts at its default and still works, unsaved.
function stored(key) {
    try {
        return localStorage.getItem(key);
    } catch (e) {
        return null;
    }
}

function store(key, value) {
    try {
        localStorage.setItem(key, value);
    } catch (e) { /* not remembered, still works */ }
}

// The views paint on every render, so these write only what changed: a new
// text node or attribute on every frame would have the browser lay the page
// out again each time.
function setText(el, text) {
    if (el.textContent !== text) el.textContent = text;
}

function setAttr(el, name, value) {
    if (el.getAttribute(name) !== value) el.setAttribute(name, value);
}

function setStyle(el, name, value) {
    if (el.style[name] !== value) el.style[name] = value;
}

function el(tag, className, text) {
    const e = document.createElement(tag);
    if (className) e.className = className;
    if (text !== undefined) e.textContent = text;
    return e;
}

// Add cls to el, restarting its animation if one is in flight.
function restartClass(el, cls) {
    el.classList.remove(cls);
    void el.getBoundingClientRect();
    el.classList.add(cls);
}

// The same for an attribute (a blackboard row's data-fresh fade).
function restartAttr(el, name) {
    el.removeAttribute(name);
    void el.getBoundingClientRect();
    el.setAttribute(name, "");
}

// `cache`: key -> its entry, whose `nodes` are its elements. Children are
// reordered only when the order is actually wrong: re-appending a node
// restarts its animation (a row's fade).
function syncKeyed(container, keys, cache, create, update) {
    const wanted = new Set(keys);
    for (const key of keys) {
        let entry = cache[key];
        if (!Object.hasOwn(cache, key)) {
            entry = cache[key] = create(key);
            container.append(...entry.nodes);
        }
        update(entry, key);
    }
    for (const key of Object.keys(cache)) {
        if (wanted.has(key)) continue;
        for (const node of cache[key].nodes) node.remove();
        delete cache[key];
    }
    const ordered = keys.flatMap(key => cache[key].nodes);
    const correct = ordered.length === container.children.length
        && ordered.every((el, i) => container.children[i] === el);
    if (!correct) container.append(...ordered);
}

const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
function reducedMotion() {
    return motion.matches;
}
function onReducedMotion(changed) {
    motion.addEventListener("change", changed);
}

export {
    drag, blurOnClick, focusKind, pane, stored, store, setText, setAttr, setStyle, el, restartClass, restartAttr,
    syncKeyed, reducedMotion, onReducedMotion,
};

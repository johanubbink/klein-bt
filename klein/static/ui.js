// ui.js — the dashboard's toolkit: the DOM helpers every view uses (a
// pointer drag, a panel dragged to size and folded to a strip, a stored
// choice that survives blocked storage, writes that skip what is
// unchanged (markup too), a new element, keyed reconciliation of a list, a
// restarted animation, the reader's reduced-motion preference, where the
// focus is for the keys). The words times,
// counts and sizes are written in are format.js's. Generic: it knows no view
// and keeps no state of its own. The bar, the recorder, the Log, the
// Timeline, its splitters, the overview, the tree, the blackboard panel,
// the rail, its popovers, the inspector, the cursor flag and app.js import
// it; it imports nothing.
// See docs/architecture.md, "The sidebar", "Views" and "The bar and strips".

// ------------------------------------------------------------------ //
// Pointer drags and panels
// ------------------------------------------------------------------ //
// Follow a press on el (its pointerdown event) to its release: move(e) on
// each pointermove, then end(e) on pointerup or pointercancel. Pointer
// capture keeps the drag going when the pointer leaves el. The panels'
// edges, the Timeline's ruler and lanes, and the overview drag with it.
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

// Drag a panel's edge along one axis ("x" or "y"): onMove(from, delta) with
// the panel's size() at the press and the pointer's offset since, then
// onEnd() on release. An unmoved press (half of a double-click) changes
// nothing, so it can't expand a collapsed panel to its minimum.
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

// A mouse click on a button, disclosure or choice inside el lets go of the
// focus, so the keys (Space and the arrows above all) work right away; a key
// press keeps it there.
function blurOnClick(el) {
    el.addEventListener("click", (event) => {
        const control = event.target.closest("button, summary, input[type=radio], input[type=checkbox]");
        if (control && event.detail) control.blur();
    });
}

// A panel dragged to size on one edge and folded by its button, a
// double-click on that edge or toggle(), remembered in localStorage: the
// sidebar, the inspector and the Timeline view's two splitters
// (splits.js). Its shown size goes in a custom property on <html>, so
// whatever sits beside it follows in CSS alone.
//   el, handle, button  the panel, its edge, its fold button (or none)
//   key, sizeName       the storage key, holding {[sizeName]: px, collapsed}
//   cssVar              the custom property
//   axis, grow          the drag axis ("x" or "y"), +1 or -1: the way it grows
//   initial             the size until the reader picks one
//   clamp(px), strip()  the expanded size's limits, and the collapsed size
//   labels              the button's title, [expanded, collapsed]; also its
//                       aria-label with ariaLabel
//   onResize()          after every change of the shown size
//   onFold(before)      after a fold or an unfold, with the size shown before
//   double()            what a double-click on the edge does instead of
//                       folding (the Log | map splitter halves, the
//                       inspector resets)
// Returns {shown(), collapsed(), toggle(), resize(px), fit()}: resize opens
// it at px, clamped, and remembers that; fit lays it out again when its
// limits change other than with the window (the Log's, with the inspector).
function pane({ el, handle, button = null, key, sizeName, cssVar, axis, grow, initial, clamp,
                strip, labels = ["", ""], ariaLabel = false, onResize = () => {},
                onFold = () => {}, double = null }) {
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

// Where the focus is, as keys.js reads it (KleinKeys.resolve's focus): a
// text field keeps every key (the search field all but its own and Esc), a
// choice (a radio, a settings segment, a checkbox) its arrows and Space, a
// button or disclosure its Space.
function focusKind(target) {
    if (!target.closest) return null;           // the window, for a dispatched event
    if (target.id === "find-input") return "search";
    if (target.closest("textarea, select, [contenteditable]")) return "text";
    if (target.closest('[role="radio"]')) return "choice";
    const input = target.closest("input");
    if (input) return input.type === "radio" || input.type === "checkbox" ? "choice" : "text";
    return target.closest("button, summary") ? "button" : null;
}

// ------------------------------------------------------------------ //
// Stored choices
// ------------------------------------------------------------------ //
// localStorage can be missing or throw (a private window, blocked site
// data): a read then finds nothing and a write is dropped, so every choice
// starts at its default and still works, unsaved. The panels' sizes, the
// view and the settings are kept this way.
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

// ------------------------------------------------------------------ //
// Writes
// ------------------------------------------------------------------ //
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

// Make el's content the markup `html`, writing only what differs: an
// element that keeps its place and tag stays (its attributes and content
// brought up to date), so a button under the pointer or with the focus
// survives a repaint and a press on it still clicks.
function setHTML(el, html) {
    const next = document.createElement("template");
    next.innerHTML = html;
    patchChildren(el, next.content);
}

function patchChildren(el, next) {
    const was = [...el.childNodes], now = [...next.childNodes];
    now.forEach((node, i) => {
        const old = was[i];
        if (!old) el.append(node);
        else if (old.nodeName !== node.nodeName) old.replaceWith(node);
        else if (node.nodeType !== Node.ELEMENT_NODE) setNodeValue(old, node.nodeValue);
        else {
            patchAttributes(old, node);
            patchChildren(old, node);
        }
    });
    for (const old of was.slice(now.length)) old.remove();
}

function setNodeValue(node, value) {
    if (node.nodeValue !== value) node.nodeValue = value;
}

function patchAttributes(el, next) {
    for (const { name } of [...el.attributes]) if (!next.hasAttribute(name)) el.removeAttribute(name);
    for (const { name, value } of next.attributes) setAttr(el, name, value);
}

// A new element: tag, its class (or ""), its text (or none).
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

// Reconcile `container`'s children with `keys`, in that order, through
// `cache`: key -> its entry, whose `nodes` are its elements. A new key's
// entry is create(key), its nodes appended; every key's entry is then
// update(entry, key); a key gone has its nodes removed. Children are
// reordered only when the order is actually wrong: re-appending a node
// restarts its animation (a row's fade). The blackboard panel's boards and
// their rows use it.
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

// Whether the reader asked the system for reduced motion: the camera then
// moves at once, and nothing on the blackboard fades.
const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
function reducedMotion() {
    return motion.matches;
}

export {
    drag, blurOnClick, focusKind, pane, stored, store, setText, setAttr, setStyle, setHTML, el, restartClass, restartAttr,
    syncKeyed, reducedMotion,
};

// banners.js — one stack of banners along the top of the canvas
// (docs/ui-rules.md §8.3): only for a one-off event that needs a reaction;
// a persistent state, such as a link down, is the bar's mode. One line
// each, with a dismiss ✕. A banner is addressed by a stable `key`, so
// repeated news about the same thing replaces it instead of piling up, and
// any caller can take its own message down without knowing what else is on
// screen. `kind` picks the dot colour and the sort order (see .banner.* in
// styles.css); `timeout` makes a purely informational one clear itself
// (§8.3: a tree loaded, older history dropped, a file saved), while one
// that needs a reaction (Save failed) stays until dismissed or replaced. A
// new kind of message costs one show() call.
// See docs/architecture.md, "Banners".

import * as KleinIcons from "./icons.js";

const stack = document.getElementById("banner-stack");
const FADE_MS = 450;            // must match the .banner.leaving transition
const banners = new Map();      // key -> { el, text, timers }

function show(key, text, { kind = "info", timeout = 0 } = {}) {
    let entry = banners.get(key);
    if (!entry) {
        const el = stack.appendChild(document.createElement("div"));
        el.dataset.key = key;
        const textEl = el.appendChild(document.createElement("span"));
        textEl.className = "banner-text";
        const dismiss = el.appendChild(document.createElement("button"));
        dismiss.type = "button";
        dismiss.className = "icon-button banner-dismiss";
        dismiss.setAttribute("aria-label", "Dismiss");
        dismiss.title = "Dismiss";
        dismiss.innerHTML = KleinIcons.icon("x");
        dismiss.addEventListener("click", () => hide(key));
        entry = { el, text: textEl, timers: [] };
        banners.set(key, entry);
    }
    entry.timers.forEach(clearTimeout);     // a repeat restarts the clock
    entry.timers = [];
    // Assigning the same className is a no-op, so a banner that is merely
    // re-asserted does not replay its entry animation.
    const className = `banner ${kind}`;
    if (entry.el.className !== className) entry.el.className = className;
    if (entry.text.textContent !== text) entry.text.textContent = text;
    entry.text.title = text;                // the whole of a line cut short
    if (timeout > 0) {
        // Removed in two steps: the element has to leave the flex stack to
        // avoid holding a gap open, and that cannot be transitioned — so it
        // fades under .leaving first, then goes.
        entry.timers.push(setTimeout(() => {
            entry.el.classList.add("leaving");
            entry.timers.push(setTimeout(() => hide(key), FADE_MS));
        }, timeout));
    }
}

function hide(key) {
    const entry = banners.get(key);
    if (!entry) return;
    entry.timers.forEach(clearTimeout);
    entry.el.remove();
    banners.delete(key);
}

export { show, hide, banners };

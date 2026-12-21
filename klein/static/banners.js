// banners.js — one stack of banners along the top of the canvas
// (docs/ui-rules.md §8.3). A banner is addressed by a stable `key`, so news
// about the same thing replaces it instead of piling up; `timeout` makes an
// informational one clear itself.

import * as KleinIcons from "./icons.js";

const stack = document.getElementById("banner-stack");
const FADE_MS = 450;            // must match the .banner.leaving transition
const banners = new Map();

function show(key, text, { kind = "info", timeout = 0, action = null } = {}) {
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
        entry = { el, text: textEl, dismiss, button: null, timers: [] };
        banners.set(key, entry);
    }
    entry.button?.remove();
    entry.button = action && entry.el.insertBefore(actionButton(key, action), entry.dismiss);
    entry.timers.forEach(clearTimeout);     // a repeat restarts the clock
    entry.timers = [];
    // Assigning the same className is a no-op, so a banner that is merely
    // re-asserted does not replay its entry animation.
    const className = `banner ${kind}`;
    if (entry.el.className !== className) entry.el.className = className;
    if (entry.text.textContent !== text) entry.text.textContent = text;
    entry.text.title = text;                // the whole of a line cut short
    if (timeout > 0) {
        // Two steps: leaving the flex stack can't be transitioned, so it
        // fades under .leaving first, then goes.
        entry.timers.push(setTimeout(() => {
            entry.el.classList.add("leaving");
            entry.timers.push(setTimeout(() => hide(key), FADE_MS));
        }, timeout));
    }
}

function actionButton(key, { label, run }) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "text-button banner-action";
    button.dataset.action = label;
    button.textContent = label;
    button.addEventListener("click", () => {
        hide(key);
        run();
    });
    return button;
}

function hide(key) {
    const entry = banners.get(key);
    if (!entry) return;
    entry.timers.forEach(clearTimeout);
    entry.el.remove();
    banners.delete(key);
}

export { show, hide, banners };

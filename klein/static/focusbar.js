// focusbar.js — the strip at the top of the canvas, in the search field's
// band, the Tree view's only (docs/ui-rules.md §3, "Views strip"): All, a
// text button that shows every node and opens every fold, pressed while
// that is what the tree shows. It holds no state: app.js paints it from
// the shape (paint) and is told of a click (connect).
// See docs/architecture.md, "What the tree shows".

import { blurOnClick } from "./ui.js";

// app.js: All chosen.
let hooks = { all() {} };

const strip = document.getElementById("focusbar");
const allButton = document.getElementById("focus-all");
allButton.addEventListener("click", () => hooks.all());
blurOnClick(strip);

// {all}: whether the tree shows all of itself (Focus.showsAll). Shown
// once there is a tree.
function paint({ all }) {
    strip.hidden = false;
    allButton.setAttribute("aria-pressed", String(all));
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { paint, connect };

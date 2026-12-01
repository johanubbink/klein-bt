// flag.js — the cursor flag (docs/ui-rules.md §7.3) in a row of tick
// labels: the zoomed-in strip's (overview.js) and the Timeline's ruler
// (timeline.js). Where it goes is KleinView.flagPlace's; this only paints.
// See docs/architecture.md, "The bar and strips".

import { setText, setAttr, setStyle } from "./ui.js";

// The flag shows text, with title its tooltip, where place(w) puts a flag
// w px wide ({left, side}: KleinView.flagPlace), and the tick labels in
// ticks under it, 4 px either side, are covered (data-covered). A null
// text hides it and uncovers them all.
function paintFlag(flag, ticks, text, title, place) {
    const labels = ticks.querySelectorAll('[data-part="tick"]');
    flag.hidden = text === null;
    if (text === null) {
        for (const label of labels) label.removeAttribute("data-covered");
        return;
    }
    setText(flag, text);
    setAttr(flag, "title", title);
    const { left, side } = place(flag.offsetWidth);
    setStyle(flag, "left", `${left.toFixed(2)}px`);
    if (flag.dataset.side !== side) flag.dataset.side = side;
    const r = flag.getBoundingClientRect();
    for (const label of labels) {
        const b = label.getBoundingClientRect();
        label.toggleAttribute("data-covered", b.left < r.right + 4 && b.right > r.left - 4);
    }
}

export { paintFlag };

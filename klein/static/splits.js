// splits.js — the Timeline view's two splitters (docs/ui-rules.md §3,
// "Splitter"): the Log | map edge (drag; a double-click splits the top in
// half) and the top | Timeline edge (drag; a double-click folds the top to
// its 32 px strip, the Log's header, which hides the map and the docked
// inspector and keeps the selection; again, or a drag, opens it). Each is a
// pane (ui.js): its size in a custom property on <html> (--split-side,
// --split-top) that styles.css lays the view out by, clamped by
// KleinView.splitSize (pure) and remembered per browser ("klein.split.side",
// "klein.split.top" with the folded state). What sits in the panes follows
// by itself: the Log and the tree map repaint when their boxes resize.
// See docs/architecture.md, "The Timeline view".

import { pane } from "./ui.js";
import { splitSize, SPLITS } from "./view.js";

const FOLDED = 33;                  // px: the folded top, its 32 px strip and its border

const view = document.getElementById("timeline-view");
const RAIL = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--rail"));

// The view's width and height, laid out in either view (hidden, not gone).
function width() {
    return view.clientWidth || window.innerWidth - RAIL;
}

function height() {
    return view.clientHeight || window.innerHeight;
}

const side = pane({
    el: document.getElementById("log-panel"), handle: document.getElementById("split-side"),
    key: "klein.split.side", sizeName: "width", cssVar: "--split-side", axis: "x", grow: 1,
    initial: Math.round(SPLITS.side.initial * width()), strip: () => 0,
    clamp: (w) => splitSize("side", w, width()),
    double: () => side.resize(width() / 2),
});

const top = pane({
    el: document.getElementById("tl-top"), handle: document.getElementById("split-top"),
    key: "klein.split.top", sizeName: "height", cssVar: "--split-top", axis: "y", grow: 1,
    initial: Math.round(SPLITS.top.initial * height()), strip: () => FOLDED,
    clamp: (h) => splitSize("top", h, height()),
});

// For the tests: the Log's width, the top's height and whether it is folded.
function debug() {
    return { side: side.shown(), top: top.shown(), folded: top.collapsed() };
}

export { debug };

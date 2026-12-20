// splits.js — the dashboard's splitters, each a pane (ui.js): its size in a
// custom property on <html> that the stylesheets lay the page out by, and
// remembered per browser.
//
// The sidebar, the Tree view's side panel right of the rail and above the
// bar (--sidebar-width, "klein.sidebar"): dragged to size on its right
// edge, folded to nothing and back by the rail's Blackboard icon and B
// (rules §6.5), the Blackboard panel's header button and a double-click on
// its edge (sidebarOpen says which way). The banner stack's centre and the
// past's edge follow it in CSS alone (--side); the camera reads
// sidebarWidth().
//
// The inspector, on the right in both views, one width for both
// (--inspector-width, "klein.inspector"): dragged to size on its left
// edge, a double-click on it sets it back to its default. The zoom buttons
// and the tree map follow it in CSS alone; the camera reads the token
// (inspector.js width()), the strip repaints when its box resizes.
//
// The Timeline view's two (docs/ui-rules.md §3, "Splitter"): the Log | map
// edge (drag; a double-click splits the top in half) and the top | Timeline
// edge (drag; a double-click folds the top to its 32 px strip, the Log's
// header, which hides the map and the docked inspector and keeps the
// selection; again, or a drag, opens it), in --split-side and --split-top,
// clamped by KleinView.splitSize (pure) ("klein.split.side",
// "klein.split.top"). What sits in them follows by itself: the Log and the
// tree map repaint when their boxes resize.
// See docs/architecture.md, "The sidebar" and "The Timeline view".

import { blurOnClick, pane } from "./ui.js";
import { icon } from "./icons.js";
import { splitSize, SPLITS } from "./view.js";

// app.js: the sidebar or the inspector resized (the canvas changed width
// with it, so a render follows), and folded or unfolded by `delta` px.
let hooks = { resized() {}, folded() {} };

// The rail's width (--rail), left of everything.
const RAIL = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--rail"));

// ------------------------------------------------------------------ //
// The sidebar
// ------------------------------------------------------------------ //
const SIDEBAR_DEFAULT = 320;                // px
const SIDEBAR_MIN = 200;                    // px; at most half the window

// The Blackboard panel's header button folds it too (folded, the button
// is gone with the panel, so only its "Collapse" label is ever seen).
const sidebarEl = document.getElementById("sidebar");
const collapseButton = document.getElementById("bb-collapse");
collapseButton.innerHTML = icon("panelLeft");

// Right is wider.
const sidebar = pane({
    el: sidebarEl, handle: document.getElementById("sidebar-handle"), button: collapseButton,
    labels: ["Collapse Blackboard", "Expand Blackboard"], ariaLabel: true,
    key: "klein.sidebar", sizeName: "width", cssVar: "--sidebar-width", axis: "x", grow: 1,
    initial: SIDEBAR_DEFAULT, strip: () => 0,
    clamp: (w) => Math.round(Math.max(SIDEBAR_MIN, Math.min(w, window.innerWidth / 2))),
    onResize: () => hooks.resized(),
    onFold: (before) => hooks.folded(sidebar.shown() - before),
});
// A mouse click on any of its buttons, disclosures or choices lets go of
// the focus, so the keys work at once.
blurOnClick(sidebarEl);

// How much of the viewport's left edge the rail and the sidebar cover. The
// canvas spans the whole window, so this is what keeps the tree out from
// under them.
function sidebarWidth() {
    return RAIL + sidebar.shown();
}

// ------------------------------------------------------------------ //
// The inspector
// ------------------------------------------------------------------ //
const INSPECTOR_DEFAULT = 300;              // px
const INSPECTOR_MIN = 260;                  // px; at most 560 px and 40 % of the window
const INSPECTOR_MAX = 560;

// Left is wider. The Log | map splitter's limit depends on it (below).
const inspector = pane({
    el: document.getElementById("inspector"), handle: document.getElementById("insp-handle"),
    key: "klein.inspector", sizeName: "width", cssVar: "--inspector-width", axis: "x", grow: -1,
    initial: INSPECTOR_DEFAULT, strip: () => 0,
    clamp: (w) => Math.round(Math.max(INSPECTOR_MIN, Math.min(w, INSPECTOR_MAX, 0.4 * window.innerWidth))),
    onResize: () => {
        side.fit();
        hooks.resized();
    },
    double: () => inspector.resize(INSPECTOR_DEFAULT),
});

// ------------------------------------------------------------------ //
// The Timeline view's splitters
// ------------------------------------------------------------------ //
const FOLDED = 33;                  // px: the folded top, its 32 px strip and its border

const view = document.getElementById("timeline-view");

// The view's width and height, laid out in either view (hidden, not gone).
function width() {
    return view.clientWidth || window.innerWidth - RAIL;
}

function height() {
    return view.clientHeight || window.innerHeight;
}

// SPLITS.side.rest keeps the map pane room for 160 px of map beside the
// docked inspector at its default width; a wider inspector takes the rest
// of its width from the Log's limit.
const side = pane({
    el: document.getElementById("log-panel"), handle: document.getElementById("split-side"),
    key: "klein.split.side", sizeName: "width", cssVar: "--split-side", axis: "x", grow: 1,
    initial: Math.round(SPLITS.side.initial * width()), strip: () => 0,
    clamp: (w) => splitSize("side", w, width() - (inspector.shown() - INSPECTOR_DEFAULT)),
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

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

const toggleSidebar = () => sidebar.toggle();
const sidebarOpen = () => !sidebar.collapsed();

export { sidebarWidth, toggleSidebar, sidebarOpen, debug, connect };

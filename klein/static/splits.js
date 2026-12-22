// splits.js — the dashboard's splitters, each a pane (ui.js): its size in a
// custom property on <html> that the stylesheets lay the page out by, and
// remembered per browser: the sidebar, the inspector, and the Timeline
// view's two (docs/ui-rules.md §3, "Splitter").

import { blurOnClick, pane } from "./ui.js";
import { icon } from "./icons.js";
import { splitSize, SPLITS } from "./view.js";

let hooks = { resized() {}, folded() {} };

const RAIL = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--rail"));

const SIDEBAR_DEFAULT = 320;                // px
const SIDEBAR_MIN = 200;                    // px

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
// A click lets go of the focus, so the keys work at once.
blurOnClick(sidebarEl);

// The canvas spans the whole window, so this keeps the tree out from under
// the rail and the sidebar.
function sidebarWidth() {
    return RAIL + sidebar.shown();
}

const INSPECTOR_DEFAULT = 300;              // px
const INSPECTOR_MIN = 260;                  // px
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
    initial: Math.round(SPLITS.top.initial * height()), strip: () => FOLDED, bodyClass: "tl-folded",
    clamp: (h) => splitSize("top", h, height()),
});

// For the tests: the Log's width, the top's height and whether it is folded.
function debug() {
    return { side: side.shown(), top: top.shown(), folded: top.collapsed() };
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

const toggleSidebar = () => sidebar.toggle();
const sidebarOpen = () => !sidebar.collapsed();

export { sidebarWidth, toggleSidebar, sidebarOpen, debug, connect };

// camera.js — the tree canvas's camera: pan and zoom by hand
// (docs/ui-rules.md §4), and every move the dashboard makes. Each aims at
// the part of the window the canvas can be seen in (viewport). It knows
// boxes, not cards: {minX, maxX, minY, maxY} in layout units (x across, y down).

import * as KleinView from "./view.js";
import { icon } from "./icons.js";
import { blurOnClick } from "./ui.js";

let hooks = { sidebarWidth: () => 0, rightInset: () => 0, fit: () => {} };

const svg = d3.select("#canvas");
const stage = svg.append("g").attr("class", "draw-group");

// A drag past 3 px pans (shorter is a click); a double-click folds
// (tree.js), never zooms. MIN_ZOOM gives way to a tree that only fits
// further out (fit).
const MIN_ZOOM = 0.1;

// A pinch arrives as a Ctrl+wheel; a Ctrl+press is a Mac's right-click.
function zoomFilter(event) {
    if (event.type === "wheel") return event.ctrlKey || event.metaKey;
    return !event.button && !event.ctrlKey && event.type !== "dblclick";
}

// In proportion to the delta, one rate for every device, so a touchpad's or
// a pinch's small steps zoom smoothly; capped, so a mouse notch or a fast
// flick is one even step, never a jump. d3 zooms by 2 to its power.
const MAX_WHEEL_STEP = 0.3;         // ×1.23 per step
function wheelDelta(event) {
    const unit = event.deltaMode === 1 ? 0.1 : event.deltaMode ? 2 : 0.005;
    const step = -event.deltaY * unit;
    return Math.min(Math.max(step, -MAX_WHEEL_STEP), MAX_WHEEL_STEP);
}

const zoomBehavior = d3.zoom()
    .scaleExtent([MIN_ZOOM, 3])
    .clickDistance(3)
    .filter(zoomFilter)
    .wheelDelta(wheelDelta)
    // The window, which the svg spans: d3 would measure the svg, 0 × 0 while
    // the Timeline view hides it, and fly the camera through NaN.
    .extent(() => [[0, 0], [window.innerWidth, window.innerHeight]])
    .on("zoom", (event) => {
        stage.attr("transform", event.transform);
        paintButtons(event.transform.k);
    });
svg.call(zoomBehavior).on("dblclick.zoom", null);

// deltaMode 1 counts lines, 16 px each.
svg.on("wheel.pan", (event) => {
    if (event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    const unit = event.deltaMode === 1 ? 16 : 1;
    const sideways = event.shiftKey && !event.deltaX;
    const dx = (sideways ? event.deltaY : event.deltaX) * unit;
    const dy = (sideways ? 0 : event.deltaY) * unit;
    const k = d3.zoomTransform(svg.node()).k;
    zoomBehavior.translateBy(svg, -dx / k, -dy / k);
}, { passive: false });

// The svg spans the whole window under the rail, the panels, the banners
// and the bar's strip, so every camera move aims at this part of it instead.
const bottom = document.getElementById("zoomed");

// Kept clear for one banner pill (below the views strip's 32px band and
// 4px, a 34px pill, a margin), so a pill coming or going doesn't move the tree.
const BANNER_INSET = 32 + 4 + 34 + 10;

function viewport() {
    const left = hooks.sidebarWidth();
    return { left, top: BANNER_INSET, width: window.innerWidth - left - hooks.rightInset(),
             height: bottom.getBoundingClientRect().top - BANNER_INSET };
}

// In layout units.
const FRAME_PAD = 24;

// Room kept round a box brought into view, in screen px.
const REVEAL_PAD = 12;

function fitScale(box) {
    const view = viewport();
    return Math.min(view.width / (box.maxX - box.minX + FRAME_PAD * 2),
                    view.height / (box.maxY - box.minY + FRAME_PAD * 2));
}

// How long the camera flies: --t-camera, which reduced motion zeroes.
function cameraMs() {
    return parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--t-camera")) || 0;
}

// Where the camera is flying to, while it flies (null at rest, or once a
// gesture or another move interrupts it): zoomStep steps from there.
let flying = null;

function fly(transform) {
    flying = transform;
    svg.transition().duration(cameraMs()).ease(d3.easeCubicOut)
        .call(zoomBehavior.transform, transform)
        .on("end.camera interrupt.camera", () => { if (flying === transform) flying = null; });
}

// The root at the conventional entry point: top centre for a vertical tree,
// left middle for a horizontal one. Never zooms in past 1:1. A tree too big
// to fit at MIN_ZOOM lowers the zoom floor to its fit; the floor moves only
// here (R, a new tree, the layout setting), so after unfolding more the
// wheel stops at the old floor until R.
function fit(box, orientation) {
    const view = viewport();
    const fitted = fitScale(box);
    // The floor set before the scale, which it then never clamps: d3 silently
    // clamps the transform it stores, which would leave the translate below
    // computed for another scale.
    zoomBehavior.scaleExtent([Math.min(MIN_ZOOM, fitted), 3]);
    const scale = Math.min(1, fitted);
    const target = orientation === "vertical"
        ? d3.zoomIdentity.translate(view.left + view.width / 2 - (box.minX + box.maxX) / 2 * scale,
                                    view.top + (FRAME_PAD - box.minY) * scale)
        : d3.zoomIdentity.translate(view.left + (FRAME_PAD - box.minX) * scale,
                                    view.top + view.height / 2 - (box.minY + box.maxY) / 2 * scale);
    fly(target.scale(scale));
}

// [x, y] in layout units, screen-oriented.
function centre([x, y], scale) {
    const view = viewport();
    fly(d3.zoomIdentity.translate(view.left + view.width / 2 - x * scale,
                                  view.top + view.height / 2 - y * scale).scale(scale));
}

// Keeps the reader's zoom whenever the box fits and only ever zooms out: a
// single running leaf should not throw the reader to 3x, and a second press
// is a no-op rather than a lurch.
function frame(box) {
    const [minScale] = zoomBehavior.scaleExtent();
    const scale = Math.max(minScale, Math.min(d3.zoomTransform(svg.node()).k, fitScale(box)));
    centre([(box.minX + box.maxX) / 2, (box.minY + box.maxY) / 2], scale);
}

// The least pan that puts the box in view; one too big for it is centred on
// that axis (KleinView.shortfall).
function bringIntoView(box) {
    const view = viewport();
    const t = d3.zoomTransform(svg.node());
    const [x0, y0] = t.apply([box.minX, box.minY]);
    const [x1, y1] = t.apply([box.maxX, box.maxY]);
    const dx = KleinView.shortfall(x0 - REVEAL_PAD, x1 + REVEAL_PAD, view.left, view.left + view.width);
    const dy = KleinView.shortfall(y0 - REVEAL_PAD, y1 + REVEAL_PAD, view.top, view.top + view.height);
    if (!dx && !dy) return;
    fly(d3.zoomIdentity.translate(t.x + dx, t.y + dy).scale(t.k));
}

// The sidebar folded or unfolded: half the change keeps the tree centred in
// the space that is actually visible.
function nudge(dx) {
    const current = d3.zoomTransform(svg.node());
    fly(d3.zoomIdentity.translate(current.x + dx, current.y).scale(current.k));
}

// One capped Ctrl+wheel notch round the viewport's centre, from where a move
// in flight is going, so quick clicks add up.
function zoomStep(sign) {
    const [lo, hi] = zoomBehavior.scaleExtent();
    const t = flying || d3.zoomTransform(svg.node());
    const k = Math.min(Math.max(t.k * 2 ** (sign * MAX_WHEEL_STEP), lo), hi);
    const view = viewport();
    const p = [view.left + view.width / 2, view.top + view.height / 2];
    const [x, y] = t.invert(p);
    fly(d3.zoomIdentity.translate(p[0] - x * k, p[1] - y * k).scale(k));
}

const zoomGroup = document.getElementById("zoom-buttons");
const buttons = Object.fromEntries(["out", "fit", "in"].map(
    (name) => [name, zoomGroup.querySelector(`[data-part="zoom-${name}"]`)]));
buttons.out.innerHTML = icon("minus");
buttons.fit.innerHTML = icon("fit");
buttons.in.innerHTML = icon("plus");
buttons.out.addEventListener("click", () => zoomStep(-1));
buttons.in.addEventListener("click", () => zoomStep(1));
buttons.fit.addEventListener("click", () => hooks.fit());
blurOnClick(zoomGroup);

// The zoom `k` against the limits (a hair inside them counts as there).
function paintButtons(k) {
    const [lo, hi] = zoomBehavior.scaleExtent();
    buttons.out.disabled = k <= lo * (1 + 1e-9);
    buttons.in.disabled = k >= hi * (1 - 1e-9);
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { svg, stage, zoomBehavior, viewport, fitScale, fit, frame, bringIntoView, nudge, connect };

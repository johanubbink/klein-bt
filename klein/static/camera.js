// camera.js — the tree canvas's camera: pan and zoom by hand
// (docs/ui-rules.md §4: a drag or the wheel pans, Ctrl/Cmd+wheel or a pinch
// zooms round the pointer, a double-click doesn't zoom), and every move the
// dashboard makes (fit, frame, centre, bring into view, nudge), each aimed
// at the part of the window the canvas can be seen in (viewport) and flown
// over --t-camera, and the canvas's − ⤢ + buttons (zoomStep, R's fit). It knows boxes, not cards: tree.js hands it the
// screen-oriented box of the cards to show, {minX, maxX, minY, maxY} in
// layout units (x across, y down), and draws into `stage`, the group the
// camera moves. app.js connects the panels' edges (connect).
// See docs/architecture.md, "The camera".

import * as KleinView from "./view.js";
import { icon } from "./icons.js";
import { blurOnClick } from "./ui.js";

// app.js: the rail's and sidebar's width and the inspector's (the
// viewport's left and right edges), and R's fit (the ⤢ button).
let hooks = { sidebarWidth: () => 0, rightInset: () => 0, fit: () => {} };

// The canvas, and the group in it that the camera moves.
const svg = d3.select("#canvas");
const stage = svg.append("g").attr("class", "draw-group");

// ------------------------------------------------------------------ //
// By hand
// ------------------------------------------------------------------ //
// A drag past 3 px pans (shorter is a click), the wheel pans (Shift:
// sideways), Ctrl/Cmd+wheel and a trackpad's pinch zoom round the pointer,
// and a double-click is no zoom: it folds (tree.js). The zoom stops at
// MIN_ZOOM, or further out on a tree that only fits there (fit).
const MIN_ZOOM = 0.1;

// The events d3's zoom takes: the wheel only with Ctrl/Cmd (a pinch arrives
// as a Ctrl+wheel), a press of the main button without Ctrl (a Mac's
// right-click), never a double-click.
function zoomFilter(event) {
    if (event.type === "wheel") return event.ctrlKey || event.metaKey;
    return !event.button && !event.ctrlKey && event.type !== "dblclick";
}

// How far a zooming wheel step scales (d3 zooms by 2 to its power): in
// proportion to the delta, one rate for every device, so a touchpad's or a
// pinch's small steps zoom smoothly; one step at most MAX_WHEEL_STEP, so a
// mouse notch or a fast flick is one even step, never a jump.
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
    .on("zoom", (event) => {
        stage.attr("transform", event.transform);
        paintButtons(event.transform.k);
    });
svg.call(zoomBehavior).on("dblclick.zoom", null);

// The wheel without Ctrl/Cmd pans by its deltas (lines count 16 px); with
// Shift, a mouse's vertical wheel pans sideways.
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

// ------------------------------------------------------------------ //
// Where it aims
// ------------------------------------------------------------------ //
// The part of the window the canvas can actually be seen in: right of the
// rail and the sidebar, left of the inspector while it is open, below the
// banner strip and above the zoomed-in strip over the bar. The svg spans
// the whole window under them, so every camera move aims at this instead.
const bottom = document.getElementById("zoomed");

// The top strip is always kept clear for one banner pill (#banner-stack:
// below the views strip's 32px band and 4px, a 34px pill, plus a margin),
// so the camera never puts
// the tree under a pill (a notice, a saved file) and a pill
// coming or going doesn't move it. A second pill at once may overlap the
// tree's top for a moment.
const BANNER_INSET = 32 + 4 + 34 + 10;

function viewport() {
    const left = hooks.sidebarWidth();
    return { left, top: BANNER_INSET, width: window.innerWidth - left - hooks.rightInset(),
             height: bottom.getBoundingClientRect().top - BANNER_INSET };
}

// Breathing room around a framed box, in layout units, so the framed cards
// never sit against the window edge.
const FRAME_PAD = 24;

// Room kept round a box brought into view, in screen px.
const REVEAL_PAD = 12;

// The scale at which a box (plus FRAME_PAD all round) just fits the viewport.
function fitScale(box) {
    const view = viewport();
    return Math.min(view.width / (box.maxX - box.minX + FRAME_PAD * 2),
                    view.height / (box.maxY - box.minY + FRAME_PAD * 2));
}

// ------------------------------------------------------------------ //
// The moves
// ------------------------------------------------------------------ //
// How long the camera flies: --t-camera, which reduced motion zeroes.
function cameraMs() {
    return parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--t-camera")) || 0;
}

// Where the camera is flying to, while it flies (null at rest, or once a
// gesture or another move interrupts it): zoomStep steps from there.
let flying = null;

// Every camera move: to `transform` over --t-camera (docs/ui-rules.md §8,
// 300 ms; 0 with reduced motion), easing out.
function fly(transform) {
    flying = transform;
    svg.transition().duration(cameraMs()).ease(d3.easeCubicOut)
        .call(zoomBehavior.transform, transform)
        .on("end.camera interrupt.camera", () => { if (flying === transform) flying = null; });
}

// Fit the whole tree's box into the viewport, with the root at the
// conventional entry point: the box's top edge at the top, centred across,
// for a vertical tree; its left edge at the left, centred down, for a
// horizontal one. Never zooms in past 1:1, so a small tree isn't blown up.
// A tree too big to fit at MIN_ZOOM lowers the zoom floor to its fit, so the
// whole tree always fits; the floor moves only here (R, a new tree, the layout
// setting), so after unfolding more the wheel stops at the old floor until R.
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

// The point [x, y] (layout units, screen-oriented) to the viewport's centre,
// at `scale`.
function centre([x, y], scale) {
    const view = viewport();
    fly(d3.zoomIdentity.translate(view.left + view.width / 2 - x * scale,
                                  view.top + view.height / 2 - y * scale).scale(scale));
}

// Centre a box in the viewport, keeping the reader's zoom whenever it
// already fits and only ever zooming *out*, never past the floor fit set: a
// single running leaf should not throw the reader to 3x, and holding the
// scale makes a second press a no-op rather than a lurch.
function frame(box) {
    const [minScale] = zoomBehavior.scaleExtent();
    const scale = Math.max(minScale, Math.min(d3.zoomTransform(svg.node()).k, fitScale(box)));
    centre([(box.minX + box.maxX) / 2, (box.minY + box.maxY) / 2], scale);
}

// Pan the least that puts a box (plus REVEAL_PAD) in the viewport, at the
// same zoom; a box too big for it is centred on that axis
// (KleinView.shortfall). No move when it is in view already.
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

// Move the view dx px across without throwing away the reader's zoom/pan:
// the sidebar was folded or unfolded, and half the change keeps the tree
// centred in the space that is actually visible.
function nudge(dx) {
    const current = d3.zoomTransform(svg.node());
    fly(d3.zoomIdentity.translate(current.x + dx, current.y).scale(current.k));
}

// One even step in (sign 1) or out (-1), as a capped Ctrl+wheel notch
// (MAX_WHEEL_STEP), round the viewport's centre, held to the zoom's limits.
// It steps from where a move in flight is going, so quick clicks add up.
function zoomStep(sign) {
    const [lo, hi] = zoomBehavior.scaleExtent();
    const t = flying || d3.zoomTransform(svg.node());
    const k = Math.min(Math.max(t.k * 2 ** (sign * MAX_WHEEL_STEP), lo), hi);
    const view = viewport();
    const p = [view.left + view.width / 2, view.top + view.height / 2];
    const [x, y] = t.invert(p);
    fly(d3.zoomIdentity.translate(p[0] - x * k, p[1] - y * k).scale(k));
}

// ------------------------------------------------------------------ //
// The buttons: − ⤢ + in the canvas's corner
// ------------------------------------------------------------------ //
// − and + step (zoomStep), each disabled at its limit; ⤢ fits as R does.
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

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { svg, stage, zoomBehavior, viewport, fitScale, fit, frame, bringIntoView, nudge, connect };

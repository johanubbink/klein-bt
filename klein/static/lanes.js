// lanes.js — the Timeline's lanes as markup (timeline.js puts it into each
// row's track): a node's soft bars capped in their outcome, its single
// marks, a folded row's or a pill's changes below it and a section
// header's or a pill's failures inside it (nodeShapes, nodeTrack); a
// blackboard key's value as a step line with a dot per change (keyTrack).
// And the inspector's 24 px strips
// over the same window (inspector.js): a node's row with a pin at each
// failure (nodeStrip); a key's value as a step sparkline, labelled
// segments or change ticks (keyStrip). Each shape carries data-shape
// ("bar", "cap", "mark", "kid", "fail", "pin"; "area", "spark", "seg",
// "label", "tick") and, coloured by a status, data-status, for the tests.
// Pure: no DOM. Checked by gjs vectors (tests/unit/test_timeline_model.py,
// lane_shape_vectors).
// See docs/architecture.md, "The Timeline view".

import * as R from "./recording.js";
import * as V from "./view.js";
import * as KleinFacts from "./facts.js";
import { renderValue } from "./renderers.js";
import { escapeHtml } from "./format.js";

const MARK = 3;                     // px: an outcome cap or a single mark
const ROW = 22;                     // px, as .tl-row
const STRIP = 24;                   // px, as #insp-strip
const CHAR = 6.6;                   // px: a character of a lane's mono label, about

// Shapes for a row's track as HTML, each drawn once per pixel.
function shapes() {
    const drawn = new Set();
    const out = [];
    const put = (cls, data, left, width = null) => {
        const key = `${cls}|${Math.round(left)}|${Math.round(width ?? 0)}`;
        if (drawn.has(key)) return;
        drawn.add(key);
        out.push(`<i class="${cls}" ${data} style="left:${left.toFixed(2)}px`
                 + (width === null ? "" : `;width:${width.toFixed(2)}px`) + '"></i>');
    };
    return { put, html: () => out.join("") };
}

// The class and data hooks of a shape coloured by status s.
function coloured(shape, s) {
    return [`tl-${shape} s-${s}`, `data-shape="${shape}" data-status="${s}"`];
}

// What a node row's track shows, from the window's marks per uid
// (KleinView.timelineWindow's per): {own: its own timelineMarks or null,
// kids: each change below a folded row or in a pill's, fails: each failure
// inside a section's header (`header`) or a pill's row}, times in µs.
function nodeShapes(item, header, per) {
    const own = item.uid !== null && per.get(item.uid) || null;
    const below = (field) => item.inner.flatMap((uid) => per.get(uid)?.[field] || []);
    return { own, kids: item.folded || item.pill ? below("changes") : [],
             fails: header || item.pill ? below("failures") : [] };
}

// A node row's track as HTML, `shown` from nodeShapes, the window starting
// at t0 and k px per µs: its bars, soft in the colour of the outcome that
// ended them (an open one Running's) with that outcome's cap, its single
// marks, then the marks below it.
function nodeTrack({ own, kids, fails }, t0, k) {
    const { put, html } = shapes();
    const x = (t) => (t - t0) * k;
    for (const bar of own?.bars || []) {
        const x0 = x(bar.t0), x1 = x(bar.t1);
        put(...coloured("bar", bar.end ?? 1), x0, Math.max(2, x1 - x0));
        if (bar.end) put(...coloured("cap", bar.end), Math.max(x0, x1 - MARK));
    }
    for (const mark of own?.marks || []) put(...coloured("mark", mark.status), x(mark.t) - MARK / 2);
    for (const t of kids) put("tl-sub kid", 'data-shape="kid"', x(t) - 1);
    for (const t of fails) put("tl-sub s-3", 'data-shape="fail" data-status="3"', x(t) - 1);
    return html();
}

// A change's dot on a key's lane (hollow where the key was unset), and on
// a flat line its value beside it where there is room before the next.
function keyDot(p, x0, y, x1, levels) {
    const unset = p.value === null ? " unset" : "";
    let out = `<circle class="tl-dot${unset}" cx="${x0.toFixed(1)}" cy="${y}" r="2.5"/>`;
    const text = p.value === null ? "" : renderValue(p.value).summary.slice(0, 16);
    if (!levels && text && x1 - x0 > 12 + 6.6 * text.length) {
        out += `<text class="tl-vtext" x="${(x0 + 5).toFixed(1)}" y="8">${escapeHtml(text)}</text>`;
    }
    return out;
}

// One key's lane as SVG, from a segment's BlackboardTrack over the window
// (t0, t1] drawn `width` px wide, up to headT (the time shown at the head):
// its value as a step line (numbers at their level, anything else flat),
// unset left blank, a dot at each change (unless there are more than one
// per 4 px).
function keyTrack(track, board, key, t0, t1, width, headT) {
    const lane = R.keyLane(track, board, key, t0, t1);
    const points = [{ t: lane.from, value: lane.start }, ...lane.changes];
    const levels = V.keyLevels(points.map((p) => p.value));
    const y = (i) => (levels ? 16 - levels[i] * 10 : 11);
    const k = width / (t1 - t0);
    const x = (t) => (t - t0) * k;
    const end = Math.min(t1, headT);
    const dotted = lane.changes.length <= width / 4;
    const path = [], dots = [];
    points.forEach((p, i) => {
        const x0 = Math.max(0, x(p.t)), x1 = Math.max(x0, x(i + 1 < points.length ? points[i + 1].t : end));
        if (p.value !== null) path.push(`M${x0.toFixed(1)} ${y(i)}H${x1.toFixed(1)}`);
        if (p.value !== null && i > 0 && points[i - 1].value !== null) {
            path.push(`M${x0.toFixed(1)} ${y(i - 1)}V${y(i)}`);
        }
        if (i > 0 && dotted) dots.push(keyDot(p, x0, y(i), x1, levels));
    });
    return `<svg class="tl-steps" width="${width}" height="${ROW}"><path class="tl-step" `
        + `d="${path.join("")}"/>${dots.join("")}</svg>`;
}

// The inspector's strip for a node as HTML, from its timelineMarks over
// the window starting at t0, k px per µs: its Timeline row's shapes
// (nodeTrack), then a red pin at each failure, as the bar's strips draw
// them, the one at t (the cursor's) current.
function nodeStrip(marks, t0, k, t) {
    const { put, html } = shapes();
    for (const f of marks?.failures || []) {
        const current = f === t;
        put(`ov-pin${current ? " current" : ""}`, `data-shape="pin"${current ? " data-current" : ""}`,
            (f - t0) * k);
    }
    return nodeTrack({ own: marks, kids: [], fails: [] }, t0, k) + html();
}

// The inspector's strip for a key, from its keyLane over the window (t0,
// t1] drawn `width` px wide, up to `end` (the time shown at the head), the
// cursor at t: {kind, html}, kind KleinFacts.keyKind's. A number: a step
// sparkline over a soft area (unset left blank). An enum or a string: a
// segment per value, one of four neutral shades per value in the order
// they first appear, labelled where the label fits; the cursor's
// emphasised. Anything else: a base line and a tick per change, the last
// one at or before t emphasised.
function keyStrip(lane, t0, t1, width, end, t) {
    const points = [{ t: lane.from, value: lane.start }, ...lane.changes];
    const kind = KleinFacts.keyKind(points.map((p) => p.value));
    const k = width / (t1 - t0);
    const x = (time) => Math.max(0, (time - t0) * k);
    let at = -1;
    points.forEach((p, i) => { if (p.t <= t) at = i; });
    const spans = points.map((p, i) => ({ ...p, i, on: i === at, x0: x(p.t),
                                          x1: x(i + 1 < points.length ? points[i + 1].t : end) }));
    const draw = kind === "number" ? sparkline : kind === "enum" ? segments : ticks;
    return { kind, html: `<svg class="ln-strip" width="${width}" height="${STRIP}">`
                         + `${draw(spans, x(end))}</svg>` };
}

// A number's spans as a step line over its area, from 20 px (the least) up
// to 4 px (the most).
function sparkline(spans) {
    const levels = V.keyLevels(spans.map((p) => p.value));
    const y = (i) => (20 - levels[i] * 16).toFixed(1);
    const line = [], area = [];
    for (const p of spans) {
        if (p.value === null || p.x1 < p.x0) continue;
        const [a, b] = [p.x0.toFixed(1), p.x1.toFixed(1)];
        if (p.i > 0 && spans[p.i - 1].value !== null) line.push(`M${a} ${y(p.i - 1)}V${y(p.i)}`);
        line.push(`M${a} ${y(p.i)}H${b}`);
        area.push(`M${a} ${STRIP}V${y(p.i)}H${b}V${STRIP}Z`);
    }
    return `<path class="ln-area" data-shape="area" d="${area.join("")}"/>`
        + `<path class="ln-spark" data-shape="spark" d="${line.join("")}"/>`;
}

// An enum's or a string's spans as shaded segments, labelled where the
// label fits.
function segments(spans) {
    const order = [];
    const out = [];
    for (const p of spans) {
        if (p.value === null || p.x1 <= p.x0) continue;
        const label = renderValue(p.value).summary;
        if (!order.includes(label)) order.push(label);
        const on = p.on ? " on" : "", w = p.x1 - p.x0;
        out.push(`<rect class="ln-seg v${order.indexOf(label) % 4}${on}" data-shape="seg" `
                 + `data-value="${escapeHtml(label)}" x="${(p.x0 + 0.5).toFixed(1)}" y="6" `
                 + `width="${Math.max(1, w - 1).toFixed(1)}" height="12" rx="2"/>`);
        if (w > 8 + CHAR * label.length) {
            out.push(`<text class="ln-seg-t${on}" data-shape="label" x="${(p.x0 + 4).toFixed(1)}" `
                     + `y="16">${escapeHtml(label)}</text>`);
        }
    }
    return out.join("");
}

// Any other value's changes as ticks on a base line to the head.
function ticks(spans, xEnd) {
    const out = [`<line class="ln-base" x1="0" x2="${xEnd.toFixed(1)}" y1="12" y2="12"/>`];
    for (const p of spans.slice(1)) {
        out.push(`<line class="ln-tick${p.on ? " on" : ""}" data-shape="tick" x1="${p.x0.toFixed(1)}" `
                 + `x2="${p.x0.toFixed(1)}" y1="6" y2="18"/>`);
    }
    return out.join("");
}

export { nodeShapes, nodeTrack, keyTrack, nodeStrip, keyStrip };

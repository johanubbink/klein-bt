// lanes.js — the Timeline's lanes as markup (timeline.js puts it into each
// row's track), the inspector's 24 px strips over the same window, and the
// overview strip's activity curve. Each shape carries data-shape and,
// coloured by a status, data-status, for the tests.
// Pure: no DOM. Checked by gjs vectors (tests/unit/test_timeline_model.py,
// lane_shape_vectors).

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

function coloured(shape, s) {
    return [`tl-${shape} s-${s}`, `data-shape="${shape}" data-status="${s}"`];
}

// {own, kids: changes below a folded row or in a pill, fails: failures
// inside a section header or a pill's row}, times in µs.
function nodeShapes(item, header, per) {
    const own = item.uid !== null && per.get(item.uid) || null;
    const below = (field) => item.inner.flatMap((uid) => per.get(uid)?.[field] || []);
    return { own, kids: item.folded || item.pill ? below("changes") : [],
             fails: header || item.pill ? below("failures") : [] };
}

// Bars soft in the colour of the outcome that ended them (an open one
// Running's), with that outcome's cap; k px per µs.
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

// Hollow where the key was unset; on a flat line, the value beside it where
// there is room before the next.
function keyDot(p, x0, y, x1, levels) {
    const unset = p.value === null ? " unset" : "";
    let out = `<circle class="tl-dot${unset}" cx="${x0.toFixed(1)}" cy="${y}" r="2.5"/>`;
    const text = p.value === null ? "" : renderValue(p.value).summary.slice(0, 16);
    if (!levels && text && x1 - x0 > 12 + 6.6 * text.length) {
        out += `<text class="tl-vtext" x="${(x0 + 5).toFixed(1)}" y="8">${escapeHtml(text)}</text>`;
    }
    return out;
}

// Numbers step at their level, anything else flat; unset left blank; no
// dots past one per 4 px.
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

// Then a red pin at each failure, as the bar's strips draw them.
function nodeStrip(marks, t0, k, t) {
    const { put, html } = shapes();
    for (const f of marks?.failures || []) {
        const current = f === t;
        put(`ov-pin${current ? " current" : ""}`, `data-shape="pin"${current ? " data-current" : ""}`,
            (f - t0) * k);
    }
    return nodeTrack({ own: marks, kids: [], fails: [] }, t0, k) + html();
}

// A number: a step sparkline. An enum or a string: a segment per value, in
// one of four neutral shades by first appearance. Anything else: a tick per
// change. The cursor's (at or before t) emphasised.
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

// y from 20 px (the least) up to 4 px (the most).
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

function ticks(spans, xEnd) {
    const out = [`<line class="ln-base" x1="0" x2="${xEnd.toFixed(1)}" y1="12" y2="12"/>`];
    for (const p of spans.slice(1)) {
        out.push(`<line class="ln-tick${p.on ? " on" : ""}" data-shape="tick" x1="${p.x0.toFixed(1)}" `
                 + `x2="${p.x0.toFixed(1)}" y1="6" y2="18"/>`);
    }
    return out.join("");
}

// A B-spline through points (3 or more), as d3.line().curve(d3.curveBasis)
// writes it, to the 1/1000 px.
function basisLine(points) {
    const r = (v) => Math.round(v * 1000) / 1000;
    const [[x0, y0], [x1, y1]] = points;
    let path = `M${r(x0)},${r(y0)}L${r((5 * x0 + x1) / 6)},${r((5 * y0 + y1) / 6)}`;
    for (let i = 2; i <= points.length; i++) {
        const [a, b, c] = [points[i - 2], points[i - 1], points[Math.min(i, points.length - 1)]];
        path += `C${r((2 * a[0] + b[0]) / 3)},${r((2 * a[1] + b[1]) / 3)},`
            + `${r((a[0] + 2 * b[0]) / 3)},${r((a[1] + 2 * b[1]) / 3)},`
            + `${r((a[0] + 4 * b[0] + c[0]) / 6)},${r((a[1] + 4 * b[1] + c[1]) / 6)}`;
    }
    const [xn, yn] = points[points.length - 1];
    return `${path}L${r(xn)},${r(yn)}`;
}

// The overview strip's activity curve: the area between basisLine(points)
// and y = base, as d3.area().y0(base).curve(d3.curveBasis) writes it.
function basisArea(points, base) {
    const floor = points.map(([x]) => [x, base]).reverse();
    return `${basisLine(points)}L${basisLine(floor).slice(1)}Z`;
}

export { nodeShapes, nodeTrack, keyTrack, nodeStrip, keyStrip, basisArea };

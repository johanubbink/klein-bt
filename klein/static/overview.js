// overview.js — the overview strips (docs/ui-rules.md §7.8): create(el,
// {zoomed}) makes one in el. The bar's, the long strip, shows the whole
// recording or a minimap's sweep of it (KleinWindow.longStrip), its box the
// Timeline's window; the zoomed-in one, above the bar in the Tree view,
// shows that window itself. Red failure pins are their only colour (rules §2).

import * as R from "./recording.js";
import * as C from "./cursor.js";
import * as W from "./window.js";
import * as F from "./format.js";
import * as KleinWords from "./words.js";
import * as V from "./view.js";
import * as KleinViews from "./views.js";
import * as KleinScrollbar from "./scrollbar.js";
import { drag, setStyle } from "./ui.js";
import { paintFlag } from "./flag.js";

const COLUMN = 8;                   // px: a density column, about
const PIN_REACH = 4;                // px: a press this close to a pin (or a tab) is on it
const SLOP = 3;                     // px: a press that moves less is a click
const TIP_DELAY = 500;              // ms before the tooltip shows (rules §3, row 14)
const TICK_GAP = 120;               // px: the least room between two ticks
const STEPS = [1, 2, 5];            // µs × 10^n: column widths and tick steps

function clamp(v, lo, hi) {
    return Math.min(Math.max(v, lo), hi);
}

function px(v) {
    return `${v.toFixed(2)}px`;
}

// The least of 1, 2, 5 × 10^n µs that is at least `us`.
function niceStep(us) {
    for (let p = 1; ; p *= 10) {
        const step = STEPS.map((m) => m * p).find((s) => s >= us);
        if (step) return step;
    }
}

function create(el, { zoomed = false } = {}) {
    el.classList.add("ov", zoomed ? "ov-zoomed" : "ov-bar");
    // The data-part and data-mark hooks are for the tests (tests/harness/probes/).
    el.innerHTML = '<div class="ov-strip" data-part="strip"><svg class="ov-density" aria-hidden="true">'
        + '<path class="ov-area"></path></svg><div class="ov-marks"></div>'
        + (zoomed ? "" : '<div class="ov-box" data-part="box" hidden></div>')
        + '<div class="ov-cursor" data-part="cursor" hidden></div></div>'
        + (zoomed ? '<div class="ov-ticks"><div class="ov-tick-labels"></div>'
                    + '<span class="flag" data-part="flag" data-time hidden></span></div>' : "")
        + '<div class="ov-tip" data-part="tip" hidden></div>';
    const strip = el.querySelector(".ov-strip");
    const area = el.querySelector(".ov-area");
    const marks = el.querySelector(".ov-marks");
    const box = el.querySelector(".ov-box");
    const line = el.querySelector(".ov-cursor");
    const ticks = el.querySelector(".ov-tick-labels");
    const flag = el.querySelector(".flag");
    const tip = el.querySelector(".ov-tip");
    const scrollbar = zoomed ? null : KleinScrollbar.create(el, tip);

    let rec = null;
    let pos = null;
    let ctx = { mode: "offline", offline: 0, fails: [], at: -1 };
    let hooks = { seek() {}, failure() {} };
    let shown = null;               // the layout as last painted
    let held = null;                // a scrub on the long strip: the strip it started on
    const painted = new Map();      // each part: the key it was last drawn for
    // The strip's size, kept current by an observer rather than read (a
    // layout) on every render.
    let width = Math.max(1, strip.clientWidth);
    let height = strip.clientHeight;
    new ResizeObserver(() => {
        width = Math.max(1, strip.clientWidth);
        height = strip.clientHeight;
        paint();
    }).observe(strip);

    function changed(part, key) {
        key = key.join(" ");
        if (painted.get(part) === key) return false;
        painted.set(part, key);
        return true;
    }

    // KleinWindow's window, shifted on to now offline (by ctx.offline).
    function range() {
        const win = rec && W.get();
        return win ? [win.t0 + ctx.offline, win.t1 + ctx.offline] : null;
    }

    // Where this strip lies, or null: the window, the strip's range [r0, r1]
    // at k px per µs, the recording's ends (tMin, head), now (end, offline
    // past the head), the cursor's time (at) and the scrollbar's scale (bar).
    function layout() {
        const win = range();
        if (!win) return null;
        const head = C.headTime(rec), end = head + ctx.offline;
        const strip = zoomed ? { r0: win[0], r1: win[1], fits: true }
            : W.longStrip({ tMin: rec.tMin, end, t0: win[0], span: win[1] - win[0],
                            file: rec.source === "file", held });
        return { win, ...strip, k: width / Math.max(1, strip.r1 - strip.r0), tMin: rec.tMin, head, end,
                 at: C.shownTime(pos, rec), bar: { a: rec.tMin, kb: width / Math.max(1, end - rec.tMin) } };
    }

    // Columns lie on a grid of whole µs, so a column keeps its count as the
    // strip scrolls. Heights are log-scaled: the zoomed-in strip's against the
    // busiest column of everything kept, so they hold still as it scrolls.
    function paintDensity(s) {
        const a = Math.max(s.r0, s.tMin), b = Math.min(s.r1, s.head);
        const d = niceStep(COLUMN / s.k);
        const last = rec.segments[rec.segments.length - 1];
        if (!changed("density", [s.r0, s.k, a, b, height, rec.segments.length, last.headSeq, rec.tMin])) {
            return;
        }
        if (b <= a) {
            area.setAttribute("d", "");
            return;
        }
        const c0 = Math.floor(a / d), n = Math.max(1, Math.ceil(b / d) - c0);
        const counts = R.countIn(rec, Array.from({ length: n + 1 }, (_, i) => (c0 + i) * d));
        const scale = Math.log1p(zoomed ? R.busiestColumn(rec, d) : Math.max(1, ...counts));
        const base = height - 0.5, top = 4;
        const x = (t) => clamp((t - s.r0) * s.k, 0, width);
        const y = (count) => base - Math.min(1, Math.log1p(count) / scale) * (base - top);
        const points = counts.map((count, i) => [x((c0 + i + 0.5) * d), y(count)]);
        points.unshift([x(a), base]);
        points.push([x(b), base]);
        area.setAttribute("d", d3.area().x((p) => p[0]).y0(base).y1((p) => p[1])
            .curve(d3.curveBasis)(points));
    }

    function paintMarks(s) {
        const runs = R.treeRuns(rec);
        if (!changed("marks", [s.r0, s.r1, width, rec.gaps.length, s.end, s.tMin, runs.map((r) => r[0]).join(","),
                               ctx.fails.length, ctx.fails[0]?.seq, ctx.at])) return;
        const x = (t) => (t - s.r0) * s.k;
        const out = [];
        if (x(s.tMin) >= 1 && x(s.tMin) <= width) {
            out.push(`<i class="ov-start" data-mark="start" style="left:${px(x(s.tMin))}"></i>`);
        }
        const gap = (from, to, mark) => {
            const left = Math.max(0, x(from)), right = Math.min(width, x(to));
            if (right > left) {
                out.push(`<i class="ov-gap${mark === "offline" ? " ov-offline" : ""}" data-mark="${mark}"`
                         + ` style="left:${px(left)};width:${px(right - left)}"></i>`);
            }
        };
        for (const g of R.gapsIn(rec, s.r0, s.r1)) gap(g.tFrom, g.tTo, "gap");
        if (s.end > s.head) gap(s.head, s.end, "offline");
        runs.forEach((run, i) => {
            const t = rec.segment(run[0]).tBegin;
            if (i > 0 && t >= s.r0 && t <= s.r1) {
                out.push(`<i class="ov-run" data-mark="run" data-run="${i + 1}" style="left:${px(x(t))}">`
                         + `<b>${i + 1}</b></i>`);
            }
        });
        // A pin per pixel at most (a tree failing every tick fails thousands
        // of times), the current one always.
        const taken = new Set();
        ctx.fails.forEach((f, i) => {
            const at = Math.round(x(f.t)), current = i === ctx.at;
            if (f.t < s.r0 || f.t > s.r1 || (taken.has(at) && !current)) return;
            taken.add(at);
            out.push(`<i class="ov-pin${current ? " current" : ""}" data-mark="pin"${current ? " data-current" : ""}`
                     + ` style="left:${px(x(f.t))}"></i>`);
        });
        marks.innerHTML = out.join("");
    }

    function paintTicks(s) {
        const step = niceStep(TICK_GAP / s.k);
        const base = rec.tOrigin;
        if (!changed("ticks", [s.r0, s.r1, width, step, base])) return;
        const out = [];
        const first = base + Math.ceil((Math.max(s.r0, base) - base) / step) * step;
        for (let t = first; t <= s.r1; t += step) {
            const x = (t - s.r0) * s.k;
            const label = F.elapsedTick(t - base, step);
            const edge = x < 20 ? " start" : x > width - 20 ? " end" : "";
            out.push(`<span class="ov-tick${edge}" data-part="tick" style="left:${px(x)}">${label}</span>`);
        }
        ticks.innerHTML = out.join("");
    }

    function paintCursorFlag(s) {
        const X = (s.at - s.r0) * s.k;
        const on = (ctx.mode === "past" || ctx.mode === "file") && X >= 0 && X <= width;
        paintFlag(flag, ticks, on ? F.elapsed(s.at - rec.tOrigin) : null, on ? F.abs(s.at) : "",
                  (w) => V.flagPlace(X, w, width));
    }

    function boxPlace(s) {
        const l = clamp((s.win[0] - s.r0) * s.k, 0, width), r = clamp((s.win[1] - s.r0) * s.k, 0, width);
        return { x: l, w: Math.max(2, r - l) };
    }

    function clear() {
        if (box) box.hidden = true;
        scrollbar?.hide();
        if (flag) paintFlag(flag, ticks, null, "", null);
        line.hidden = tip.hidden = true;
        if (painted.size) {
            area.setAttribute("d", "");
            marks.textContent = "";
            if (ticks) ticks.textContent = "";
            painted.clear();
        }
    }

    function paint() {
        if (zoomed && KleinViews.view() !== "tree") return;
        const s = shown = layout();
        el.toggleAttribute("data-empty", !s);
        if (!s) {
            clear();
            return;
        }
        const x = (t) => (t - s.r0) * s.k;
        paintDensity(s);
        paintMarks(s);
        if (ticks) {
            paintTicks(s);
            paintCursorFlag(s);
        }
        if (box) {
            const b = boxPlace(s);
            box.hidden = false;
            setStyle(box, "left", px(b.x));
            setStyle(box, "width", px(b.w));
            scrollbar.paint(s, width);
        }
        line.hidden = x(s.at) < -1 || x(s.at) > width + 1;
        setStyle(line, "left", px(clamp(x(s.at), 0, width)));
    }

    // From app.js's render(), after KleinWindow.sync. `context`: {mode,
    // offline (µs since the robot was last seen), fails, at (-1 for none)}.
    function update(recording, position, context) {
        rec = recording || null;
        pos = rec ? position : null;
        ctx = { ...ctx, ...context };
        paint();
    }

    let tipTimer = null;
    let tipReady = false;               // the delay has passed while over the strip

    function showTip(event) {
        const s = shown;
        const r = strip.getBoundingClientRect();
        if (!s || !tipReady || event.clientY > r.bottom + 1 || event.clientY < r.top - 1) {
            tip.hidden = true;
            return;
        }
        const words = KleinWords.stripTip(rec, s, s.r0 + (event.clientX - r.left) / s.k, {
            fails: ctx.fails, stretch: (s.r1 - s.r0) / (zoomed ? 25 : 50), reach: PIN_REACH / s.k,
        });
        tip.textContent = zoomed ? words : `${words} · ${F.elapsed(s.head - rec.tOrigin)} recorded`;
        tip.hidden = false;
        const half = tip.offsetWidth / 2, left = el.getBoundingClientRect().left;
        tip.style.left = px(r.left - left + clamp(event.clientX - r.left, half, width - half));
    }

    function hover(event) {
        if (el.classList.contains("dragging")) return;
        if (!tipReady && tipTimer === null) {
            tipTimer = setTimeout(() => {
                tipReady = true;
                showTip(event);
            }, TIP_DELAY);
        }
        showTip(event);
    }

    function leave() {
        clearTimeout(tipTimer);
        tipTimer = null;
        tipReady = false;
        tip.hidden = true;
    }

    // `x`: px from the strip's left.
    function pinAt(s, x) {
        let best = null, dist = PIN_REACH + 1;
        for (const f of ctx.fails) {
            const d = Math.abs((f.t - s.r0) * s.k - x);
            if (d < dist) [best, dist] = [f, d];
        }
        return best;
    }

    function seekTime(t) {
        hooks.seek(C.pauseAt(rec, t));
    }

    function click(s, x) {
        const pin = pinAt(s, x);
        if (pin) hooks.failure(pin);
        else seekTime(s.r0 + x / s.k);
    }

    // At the strip's scale while it fits, else at the minimap's.
    function panBox(s, event) {
        let panned = false;
        const x0 = event.clientX, t1 = W.get().t1, span = s.win[1] - s.win[0];
        const perPx = s.fits ? 1 / s.k : (s.end - s.tMin - span) / Math.max(1, width - span * s.k);
        return {
            move: (e) => {
                if (!panned && Math.abs(e.clientX - x0) < SLOP) return;
                panned = true;
                W.set(t1 + (e.clientX - x0) * perPx);
            },
            end: (e, at) => { if (!panned && e.type === "pointerup") click(s, at); },
            panning: true,
        };
    }

    // The window and the long strip hold still until the release; a press
    // on a pin waits, and released there goes to the failure.
    function scrub(s, event, x) {
        const pin = pinAt(s, x);
        let moved = false;
        W.hold(true);
        if (!zoomed) held = { r0: s.r0, r1: s.r1, fits: s.fits };
        if (!pin) seekTime(s.r0 + x / s.k);
        return {
            move: (e, at) => {
                if (!moved && Math.abs(e.clientX - event.clientX) < SLOP) return;
                moved = true;
                const now = layout() || s;      // live, the strip runs on meanwhile
                seekTime(now.r0 + at / now.k);
            },
            end: () => {
                W.hold(false);
                held = null;
                if (pin && !moved) hooks.failure(pin);
                else if (!zoomed) W.reveal();       // repaints (onMove)
            },
            panning: false,
        };
    }

    el.addEventListener("pointerdown", (event) => {
        if (event.button !== 0) return;
        event.preventDefault();             // no focus from the mouse: R and F keep working
        const s = layout();
        if (!s) return;
        leave();
        const left = strip.getBoundingClientRect().left;
        const at = (e) => clamp(e.clientX - left, 0, width);
        const gesture = scrollbar?.contains(event.target) ? scrollbar.press(s, event, at(event), ctx.offline)
            : box && event.target.closest(".ov-box") ? panBox(s, event) : scrub(s, event, at(event));
        if (!gesture) return;
        el.classList.add("dragging");
        el.classList.toggle("panning", gesture.panning);
        drag(el, event, (e) => gesture.move(e, at(e)), (e) => {
            gesture.end(e, at(event));
            el.classList.remove("dragging", "panning");
        });
    });
    el.addEventListener("pointermove", hover);
    el.addEventListener("pointerleave", leave);

    el.addEventListener("wheel", (event) => {
        const s = layout();
        if (!s) return;
        event.preventDefault();
        if (event.ctrlKey || event.metaKey) {
            const t = s.r0 + (event.clientX - strip.getBoundingClientRect().left) / s.k;
            W.zoomBy(event.deltaY, t - (s.end - s.head));
        } else {
            const d = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
            W.set(W.get().t1 + d * (s.win[1] - s.win[0]) / width);
        }
    }, { passive: false });

    W.onMove(paint);

    function debug() {
        const s = shown;
        if (!s) return null;
        return {
            left: strip.getBoundingClientRect().left, width, t0: s.r0, t1: s.r1, tMin: s.tMin,
            tMax: s.head, end: s.end, win: s.win, at: ctx.at, fits: s.fits,
            box: box && boxPlace(s),
            sb: scrollbar && scrollbar.debug(s),
        };
    }

    function connect(h) {
        hooks = { ...hooks, ...h };
    }

    return { update, debug, range, connect };
}

export { create };

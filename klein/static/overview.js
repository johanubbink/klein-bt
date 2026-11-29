// overview.js — the overview strips (docs/ui-rules.md §7.8): create(el,
// {zoomed}) makes one in el. The bar's, the long strip, shows the whole
// recording while it is at most 8 windows long (always an opened file's),
// else 8 windows of it that the box sweeps as a minimap's does
// (KleinWindow.longStrip); its box is the Timeline's window (in the
// Timeline view, the brush), and under it, on hover, a thin scrollbar for
// the whole recording: its thumb the strip's stretch (drag it to pan,
// press beside it to jump), its tick the cursor. The zoomed-in one, across
// the Tree view above the bar, shows that window itself, with elapsed-time
// ticks under it and, in the past and a file, the cursor flag among them
// (the cursor's time; KleinView.flagPlace). Both draw the same things (rules
// §2: red pins are their only colour): the transitions' density as a grey
// line over a quiet fill, red failure pins (KleinRecording.failures; the
// one the cursor is on emphasised), a neutral numbered tab where each tree
// run after the first starts, hatched gaps (offline, the time since last
// seen too: both strips then run on to now, the window shifted with them),
// the dashed start mark where the recording starts (when that is inside),
// and the cursor in the accent. A press puts the cursor there and a drag
// scrubs, the strips held still; a press on a pin selects its failing node
// and goes there; on the bar's box a drag pans the window; the wheel pans
// the window and Ctrl+wheel zooms it. The hover tooltip states the stretch
// under the pointer: its time, transitions and failures; the long strip's
// adds the recording's length. The window is KleinWindow's
// (window.js). See docs/architecture.md, "The bar and strips".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import * as W from "./window.js";
import * as F from "./format.js";
import * as KleinWords from "./words.js";
import * as V from "./view.js";
import * as KleinViews from "./views.js";
import { drag, setStyle, paintFlag } from "./ui.js";

const COLUMN = 8;                   // px: a density column, about
const PIN_REACH = 4;                // px: a press this close to a pin (or a tab) is on it
const SLOP = 3;                     // px: a press that moves less is a click
const TIP_DELAY = 500;              // ms before the tooltip shows (rules §3, row 14)
const TICK_GAP = 120;               // px: the least room between two ticks
const THUMB = 18;                   // px: the scrollbar's thumb is drawn at least this wide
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
    // The data-part and data-mark hooks are for the tests (probes.py).
    el.innerHTML = '<div class="ov-strip" data-part="strip"><svg class="ov-density" aria-hidden="true">'
        + '<path class="ov-area"></path></svg><div class="ov-marks"></div>'
        + (zoomed ? "" : '<div class="ov-box" data-part="box" hidden></div>')
        + '<div class="ov-cursor" data-part="cursor" hidden></div></div>'
        + (zoomed ? '<div class="ov-ticks"><div class="ov-tick-labels"></div>'
                    + '<span class="flag" data-part="flag" data-time hidden></span></div>'
                  : '<div class="ov-sb" data-part="scrollbar"><div class="ov-track"></div>'
                    + '<div class="ov-thumb" data-part="thumb" hidden></div>'
                    + '<div class="ov-sb-tick" data-part="sb-tick"></div></div>')
        + '<div class="ov-tip" data-part="tip" hidden></div>';
    const strip = el.querySelector(".ov-strip");
    const area = el.querySelector(".ov-area");
    const marks = el.querySelector(".ov-marks");
    const box = el.querySelector(".ov-box");
    const line = el.querySelector(".ov-cursor");
    const ticks = el.querySelector(".ov-tick-labels");
    const flag = el.querySelector(".flag");
    const thumb = el.querySelector(".ov-thumb");
    const sbTick = el.querySelector(".ov-sb-tick");
    const tip = el.querySelector(".ov-tip");

    let rec = null;                 // what update() was last given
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

    // False when part was last drawn for this key (nothing to redraw).
    function changed(part, key) {
        key = key.join(" ");
        if (painted.get(part) === key) return false;
        painted.set(part, key);
        return true;
    }

    // The window as the strips show it: KleinWindow's, shifted on to now
    // offline (by ctx.offline). [t0, t1], or null without a recording.
    function range() {
        const win = rec && W.get();
        return win ? [win.t0 + ctx.offline, win.t1 + ctx.offline] : null;
    }

    // Where this strip lies, or null with nothing to show: the window (the
    // zoomed-in strip's whole range, the bar's box), and the strip's range
    // [r0, r1] at k px per µs (the bar's: KleinWindow.longStrip, fits while
    // it shows the whole recording); the recording's ends (tMin, head) and
    // now (end: the head, or offline past it), the cursor's time (at) and,
    // the bar's, its scrollbar: the whole recording from a at kb px per µs.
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

    // The density: kept transitions per column over [a, b] (the kept part
    // of the strip), as an area with its line. The columns lie on a grid of
    // whole µs, a nice width about COLUMN px wide, so a column keeps its
    // count as the strip scrolls. Heights are log-scaled: the zoomed-in
    // strip against the busiest column of everything kept
    // (KleinRecording.busiestColumn), so they hold still as it scrolls; the
    // bar's, which shows it all, against its own busiest.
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

    // The marks over [r0, r1]: gaps (and offline, the time since last seen),
    // the tree-run tabs and the failure pins; redrawn only when one of them,
    // the scale or the failure the cursor is on changes.
    function paintMarks(s) {
        const runs = R.treeRuns(rec);
        if (!changed("marks", [s.r0, s.r1, width, rec.gaps.length, s.end, s.tMin, runs.map((r) => r[0]).join(","),
                               ctx.fails.length, ctx.fails[0]?.seq, ctx.at])) return;
        const x = (t) => (t - s.r0) * s.k;
        const out = [];
        // Where the recording starts, inside the strip: a dashed mark.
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

    // The zoomed-in strip's ticks: elapsed from the session's start (none
    // before it), a nice step at least TICK_GAP px apart.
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

    // The cursor flag among the ticks, in the past and a file, while the
    // cursor is on the strip: its time from the session's start, the wall
    // clock its tooltip (rules §7.3).
    function paintCursorFlag(s) {
        const X = (s.at - s.r0) * s.k;
        const on = (ctx.mode === "past" || ctx.mode === "file") && X >= 0 && X <= width;
        paintFlag(flag, ticks, on ? F.elapsed(s.at - rec.tOrigin) : null, on ? F.abs(s.at) : "",
                  (w) => V.flagPlace(X, w, width));
    }

    // The scrollbar under the long strip: the whole recording, the strip's
    // stretch its thumb (none while the strip shows it all), the cursor
    // its tick.
    function paintScrollbar(s) {
        const { a, kb } = s.bar;
        thumb.hidden = s.fits;
        if (!s.fits) {
            const l = (s.r0 - a) * kb, r = (s.r1 - a) * kb, w = Math.max(THUMB, r - l);
            setStyle(thumb, "left", px(clamp((l + r - w) / 2, 0, width - w)));
            setStyle(thumb, "width", px(w));
        }
        setStyle(sbTick, "left", px(clamp((s.at - a) * kb - 1, 0, width - 2)));
    }

    // The bar's box: the window, cut to the strip (a window longer than
    // the recording covers all of it).
    function boxPlace(s) {
        const l = clamp((s.win[0] - s.r0) * s.k, 0, width), r = clamp((s.win[1] - s.r0) * s.k, 0, width);
        return { x: l, w: Math.max(2, r - l) };
    }

    function clear() {
        if (box) box.hidden = true;
        if (thumb) thumb.hidden = true;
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
        if (zoomed && KleinViews.view() !== "tree") return;     // shown in the Tree view only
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
            paintScrollbar(s);
        }
        line.hidden = x(s.at) < -1 || x(s.at) > width + 1;
        setStyle(line, "left", px(clamp(x(s.at), 0, width)));
    }

    // What the dashboard shows, from app.js's render(), after
    // KleinWindow.sync: the recording (null without one), the cursor's
    // position and {mode, offline, fails, at}: the bar's mode
    // (KleinView.frame's), offline the time since the robot
    // was last seen (µs; else 0), the failures (KleinRecording.failures) and
    // the index of the one the cursor is on (KleinView.failureAt, -1 for
    // none).
    function update(recording, position, context) {
        rec = recording || null;
        pos = rec ? position : null;
        ctx = { ...ctx, ...context };
        paint();
    }

    // ---------------------------------------------------------------- //
    // The tooltip
    // ---------------------------------------------------------------- //
    let tipTimer = null;
    let tipReady = false;               // the delay has passed while over the strip

    function showTip(event) {
        const s = shown;
        const r = strip.getBoundingClientRect();
        if (!s || !tipReady || event.clientY > r.bottom + 1 || event.clientY < r.top - 1) {
            tip.hidden = true;
            return;
        }
        // The stretch stated: a 50th of the bar's strip, a 25th of the
        // zoomed-in one.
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

    // ---------------------------------------------------------------- //
    // Presses, drags and the wheel
    // ---------------------------------------------------------------- //
    // The failure whose pin is within reach of x (px from the strip's
    // left), the nearest, or null.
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

    // A click without a drag: a pin goes to its failure, else the cursor
    // goes there.
    function click(s, x) {
        const pin = pinAt(s, x);
        if (pin) hooks.failure(pin);
        else seekTime(s.r0 + x / s.k);
    }

    // A drag on the bar's box: the window moves with the box under the
    // pointer: at the strip's scale while it fits, else at the minimap's.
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

    // A press on the scrollbar: beside the thumb the strip is brought there
    // (centred on the press), then, as on the thumb, a drag moves it, the
    // window along with it (KleinWindow.stripWindow). Nothing to scroll
    // while the strip shows the whole recording.
    function dragThumb(s, event, x) {
        if (s.fits) return null;
        const { a, kb } = s.bar;
        const geom = { tMin: s.tMin, end: s.end, span: s.win[1] - s.win[0] };
        const goTo = (r0) => W.set(W.stripWindow(geom, r0) - ctx.offline);
        let r0 = s.r0;
        if (!event.target.closest(".ov-thumb")) {
            r0 = a + x / kb - (s.r1 - s.r0) / 2;
            goTo(r0);
        }
        return { move: (e) => goTo(r0 + (e.clientX - event.clientX) / kb), end() {}, panning: true };
    }

    // A press anywhere else: the cursor goes there and a drag scrubs, the
    // window and the long strip held still until the release (the bar's
    // then brings the window to the cursor). A press on a pin waits:
    // released there, it goes to the failure.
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
        const gesture = thumb && event.target.closest(".ov-sb") ? dragThumb(s, event, at(event))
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

    // The wheel pans the window, as the Timeline's sideways wheel does;
    // Ctrl+wheel zooms it around the time under the pointer.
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

    // A moved window moves the box, or the whole zoomed-in strip, at once.
    W.onMove(paint);

    // For the tests: where the strip lies on screen and in time (t0, t1;
    // tMin, tMax the recording's ends, end now; fits: it shows the whole
    // recording), the window it shows (win) and, the bar's, its box (px from
    // the strip's left) and its scrollbar (sb: the span it covers, its
    // thumb's place or null, its tick's), and the failure the cursor is on
    // (at).
    function debug() {
        const s = shown;
        if (!s) return null;
        const left = (e) => parseFloat(e.style.left);
        return {
            left: strip.getBoundingClientRect().left, width, t0: s.r0, t1: s.r1, tMin: s.tMin,
            tMax: s.head, end: s.end, win: s.win, at: ctx.at, fits: s.fits,
            box: box && boxPlace(s),
            sb: thumb && { t0: s.bar.a, t1: s.end, tick: left(sbTick) + 1,
                           thumb: thumb.hidden ? null : { x: left(thumb), w: parseFloat(thumb.style.width) } },
        };
    }

    // app.js's hooks: seek(clock) moves the shared cursor, failure(f) goes
    // to a failure and selects its node.
    function connect(h) {
        hooks = { ...hooks, ...h };
    }

    return { update, debug, range, connect };
}

export { create };

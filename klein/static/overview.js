// overview.js — the overview strips (docs/ui-rules.md §7.8): create(el,
// {zoomed}) makes one in el. The bar's (zoomed out) shows everything kept,
// with the Timeline's window as its box (in the Timeline view, the brush);
// the zoomed-in one, across the Tree view above the bar, shows that window
// itself, with relative ticks under it. Both draw the same things (rules
// §2: red pins are their only colour): the transitions' density as a grey
// line over a quiet fill, red failure pins (KleinRecording.failures; the
// one the cursor is on emphasised), a neutral numbered tab where each tree
// run after the first starts, hatched gaps (offline, the time since last
// seen too: both strips then run on to now, the window shifted with them),
// and the cursor in the accent. A press puts the cursor there and a drag
// scrubs; a press on a pin selects its failing node and goes there; on the
// bar's box a drag pans the window; the wheel pans the window and
// Ctrl+wheel zooms it. The hover tooltip states the stretch under the
// pointer: its time, transitions and failures. The window is KleinWindow's
// (window.js). See docs/architecture.md, "The bar".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import * as W from "./window.js";
import * as F from "./format.js";
import * as KleinRail from "./rail.js";
import { drag, setStyle } from "./ui.js";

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

// A failure's pin node by name (the tooltip), from its segment's layout;
// the names are read once per layout.
const NAMES = new WeakMap();
function nodeName(rec, f) {
    const tree = rec.segment(f.segId)?.layout;
    if (!tree) return `#${f.uid}`;
    if (!NAMES.has(tree)) {
        const names = new Map();
        R.eachNode(tree, (node) => names.set(node.uid, node.name));
        NAMES.set(tree, names);
    }
    return NAMES.get(tree).get(f.uid) ?? `#${f.uid}`;
}

function create(el, { zoomed = false } = {}) {
    el.classList.add("ov", zoomed ? "ov-zoomed" : "ov-bar");
    el.innerHTML = '<div class="ov-strip"><svg class="ov-density" aria-hidden="true">'
        + '<path class="ov-area"></path></svg><div class="ov-marks"></div>'
        + (zoomed ? "" : '<div class="ov-box" hidden></div>')
        + '<div class="ov-cursor" hidden></div></div>'
        + (zoomed ? '<div class="ov-ticks" aria-hidden="true"></div>' : "")
        + '<div class="ov-tip" hidden></div>';
    const strip = el.querySelector(".ov-strip");
    const area = el.querySelector(".ov-area");
    const marks = el.querySelector(".ov-marks");
    const box = el.querySelector(".ov-box");
    const line = el.querySelector(".ov-cursor");
    const ticks = el.querySelector(".ov-ticks");
    const tip = el.querySelector(".ov-tip");

    let rec = null;                 // what update() was last given
    let pos = null;
    let ctx = { offline: 0, fails: [], at: -1 };
    let hooks = { seek() {}, failure() {} };
    let shown = null;               // the layout as last painted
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
    // [r0, r1] at k px per µs; the recording's ends (tMin, head) and now
    // (end: the head, or offline past it), and the cursor's time (at).
    function layout() {
        const win = range();
        if (!win) return null;
        const head = C.headTime(rec), end = head + ctx.offline;
        const r0 = zoomed ? win[0] : Math.min(rec.tMin, win[0]);
        const r1 = zoomed ? win[1] : end;
        return { win, r0, r1, k: width / Math.max(1, r1 - r0), tMin: rec.tMin, head, end,
                 at: C.shownTime(pos, rec) };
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
        if (!changed("marks", [s.r0, s.r1, width, rec.gaps.length, s.end, runs.map((r) => r[0]).join(","),
                               ctx.fails.length, ctx.fails[0]?.seq, ctx.at])) return;
        const x = (t) => (t - s.r0) * s.k;
        const out = [];
        const gap = (from, to, cls) => {
            const left = Math.max(0, x(from)), right = Math.min(width, x(to));
            if (right > left) out.push(`<i class="${cls}" style="left:${px(left)};width:${px(right - left)}"></i>`);
        };
        for (const g of R.gapsIn(rec, s.r0, s.r1)) gap(g.tFrom, g.tTo, "ov-gap");
        if (s.end > s.head) gap(s.head, s.end, "ov-gap ov-offline");
        runs.forEach((run, i) => {
            const t = rec.segment(run[0]).tBegin;
            if (i > 0 && t >= s.r0 && t <= s.r1) {
                out.push(`<i class="ov-run" style="left:${px(x(t))}"><b>${i + 1}</b></i>`);
            }
        });
        // A pin per pixel at most (a tree failing every tick fails thousands
        // of times), the current one always.
        const taken = new Set();
        ctx.fails.forEach((f, i) => {
            const at = Math.round(x(f.t)), current = i === ctx.at;
            if (f.t < s.r0 || f.t > s.r1 || (taken.has(at) && !current)) return;
            taken.add(at);
            out.push(`<i class="ov-pin${current ? " current" : ""}" data-i="${i}" style="left:${px(x(f.t))}"></i>`);
        });
        marks.innerHTML = out.join("");
    }

    // The zoomed-in strip's ticks: relative to now (an opened file: from
    // its start), a nice step at least TICK_GAP px apart.
    function paintTicks(s) {
        const step = niceStep(TICK_GAP / s.k);
        const file = rec.source === "file";
        const base = file ? s.tMin : s.end;
        if (!changed("ticks", [s.r0, s.r1, width, step, base])) return;
        const out = [];
        const first = base + Math.ceil(((file ? Math.max(s.r0, base) : s.r0) - base) / step) * step;
        for (let t = first; t <= s.r1; t += step) {     // a file's: none before it starts
            const x = (t - s.r0) * s.k;
            const label = file ? F.fileTick(t - base, step) : F.tick(t - base, step);
            const edge = x < 20 ? " start" : x > width - 20 ? " end" : "";
            out.push(`<span class="ov-tick${edge}" style="left:${px(x)}">${label}</span>`);
        }
        ticks.innerHTML = out.join("");
    }

    function clear() {
        if (box) box.hidden = true;
        line.hidden = tip.hidden = true;
        if (painted.size) {
            area.setAttribute("d", "");
            marks.textContent = "";
            if (ticks) ticks.textContent = "";
            painted.clear();
        }
    }

    function paint() {
        if (zoomed && KleinRail.view() !== "tree") return;     // shown in the Tree view only
        const s = shown = layout();
        el.classList.toggle("empty", !s);
        if (!s) {
            clear();
            return;
        }
        const x = (t) => (t - s.r0) * s.k;
        paintDensity(s);
        paintMarks(s);
        if (ticks) paintTicks(s);
        if (box) {
            box.hidden = false;
            setStyle(box, "left", px(x(s.win[0])));
            setStyle(box, "width", px(Math.max(2, (s.win[1] - s.win[0]) * s.k)));
        }
        line.hidden = x(s.at) < -1 || x(s.at) > width + 1;
        setStyle(line, "left", px(clamp(x(s.at), 0, width)));
    }

    // What the dashboard shows, from app.js's render(), after
    // KleinWindow.sync: the recording (null without one), the cursor's
    // position and {offline, fails, at}: offline, the time since the robot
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

    // The words for time t: a tab's reload, else the stretch around it (a
    // 50th of the bar's strip, a 25th of the zoomed-in one) and what
    // happened in it.
    function tipText(s, t) {
        const runs = R.treeRuns(rec);
        const reload = runs.findIndex((run, i) => i > 0
            && Math.abs((rec.segment(run[0]).tBegin - t) * s.k) <= PIN_REACH);
        if (reload > 0) {
            const seg = rec.segment(runs[reload][0]);
            return `Tree reloaded · ${R.treeName(seg.layout)} · ${F.rel(seg.tBegin - s.end)}`;
        }
        const w = (s.r1 - s.r0) / (zoomed ? 25 : 50);
        const a = s.r0 + Math.floor((t - s.r0) / w) * w, b = a + w;
        const words = rec.source === "file" ? F.fileRange(a - s.tMin, b - s.tMin)
                                            : F.range(a - s.end, b - s.end);
        return `${words} · ${stretchFacts(s, a, b)}`;
    }

    // What happened in (a, b]: offline or not recorded, else the
    // transitions and the failures with their nodes' names.
    function stretchFacts(s, a, b) {
        if (a >= s.head && s.end > s.head) return "Offline";
        if (b <= s.tMin || a >= s.head || R.gapsIn(rec, a, b).some((g) => g.tFrom <= a && g.tTo >= b)) {
            return "Not recorded";
        }
        const count = R.countIn(rec, [a, b])[0];
        let words = `${count} transition${count === 1 ? "" : "s"}`;
        const fails = ctx.fails.filter((f) => f.t > a && f.t <= b);
        if (fails.length) {
            const names = [...new Set(fails.map((f) => nodeName(rec, f)))];
            words += ` · ${fails.length} failure${fails.length === 1 ? "" : "s"}: `
                + names.slice(0, 3).join(", ") + (names.length > 3 ? ", …" : "");
        }
        return words;
    }

    function showTip(event) {
        const s = shown;
        const r = strip.getBoundingClientRect();
        if (!s || !tipReady || event.clientY > r.bottom + 1 || event.clientY < r.top - 1) {
            tip.hidden = true;
            return;
        }
        tip.textContent = tipText(s, s.r0 + (event.clientX - r.left) / s.k);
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

    // A drag on the bar's box: the window moves with the pointer.
    function panBox(s, event) {
        let panned = false;
        const x0 = event.clientX, t1 = W.get().t1;
        return {
            move: (e) => {
                if (!panned && Math.abs(e.clientX - x0) < SLOP) return;
                panned = true;
                W.set(t1 + (e.clientX - x0) / s.k);
            },
            end: (e, at) => { if (!panned && e.type === "pointerup") click(s, at); },
            panning: true,
        };
    }

    // A press anywhere else: the cursor goes there and a drag scrubs, the
    // window held still until the release (the bar's then brings it to the
    // cursor). A press on a pin waits: released there, it goes to the
    // failure.
    function scrub(s, event, x) {
        const pin = pinAt(s, x);
        let moved = false;
        W.hold(true);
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
        const gesture = box && event.target.closest(".ov-box") ? panBox(s, event) : scrub(s, event, at(event));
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
    // tMin, tMax the recording's ends, end now), the window it shows (win)
    // and, the bar's, its box (px from the strip's left), and the failure
    // the cursor is on (at).
    function debug() {
        const s = shown;
        if (!s) return null;
        return {
            left: strip.getBoundingClientRect().left, width, t0: s.r0, t1: s.r1, tMin: s.tMin,
            tMax: s.head, end: s.end, win: s.win, at: ctx.at,
            box: box && { x: (s.win[0] - s.r0) * s.k, w: (s.win[1] - s.win[0]) * s.k },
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

// scrollbar.js — the long strip's scrollbar (docs/ui-rules.md §7.8), in
// the 8 px under the bar's overview strip (overview.js), shown while the
// pointer is over it: the whole recording, the strip's stretch its thumb
// (none while the strip shows it all), the cursor its tick. A press beside
// the thumb brings the strip there; a drag, there or on the thumb, moves
// it, the window along with it (KleinWindow.stripWindow).
// See docs/architecture.md, "The bar and strips".

import * as W from "./window.js";
import { setStyle } from "./ui.js";

const THUMB = 18;                   // px: the thumb is drawn at least this wide

function clamp(v, lo, hi) {
    return Math.min(Math.max(v, lo), hi);
}

function px(v) {
    return `${v.toFixed(2)}px`;
}

// One in parent, before `before`. Each call takes s, the strip's layout
// (overview.js's: its range [r0, r1], fits, the window, the recording's
// ends tMin and end, the cursor's time at, and bar: the whole recording
// from a at kb px per µs) and width, the strip's in px.
function create(parent, before) {
    const el = document.createElement("div");
    el.className = "ov-sb";
    el.dataset.part = "scrollbar";
    // The data-part hooks are for the tests (tests/harness/probes/).
    el.innerHTML = '<div class="ov-track"></div><div class="ov-thumb" data-part="thumb" hidden></div>'
        + '<div class="ov-sb-tick" data-part="sb-tick"></div>';
    parent.insertBefore(el, before);
    const thumb = el.querySelector(".ov-thumb");
    const tick = el.querySelector(".ov-sb-tick");

    function paint(s, width) {
        const { a, kb } = s.bar;
        thumb.hidden = s.fits;
        if (!s.fits) {
            const l = (s.r0 - a) * kb, r = (s.r1 - a) * kb, w = Math.max(THUMB, r - l);
            setStyle(thumb, "left", px(clamp((l + r - w) / 2, 0, width - w)));
            setStyle(thumb, "width", px(w));
        }
        setStyle(tick, "left", px(clamp((s.at - a) * kb - 1, 0, width - 2)));
    }

    function hide() {
        thumb.hidden = true;
    }

    // Whether a press's target is on the scrollbar.
    function contains(target) {
        return el.contains(target);
    }

    // A press at x px: beside the thumb the strip is brought there (centred
    // on the press), then, as on the thumb, a drag moves it; offline, the
    // strips run on by `offline` µs, the window doesn't. A gesture for
    // overview.js's drag ({move(e), end(), panning}), or null while the
    // strip shows the whole recording.
    function press(s, event, x, offline) {
        if (s.fits) return null;
        const { a, kb } = s.bar;
        const geom = { tMin: s.tMin, end: s.end, span: s.win[1] - s.win[0] };
        const goTo = (r0) => W.set(W.stripWindow(geom, r0) - offline);
        let r0 = s.r0;
        if (!thumb.contains(event.target)) {
            r0 = a + x / kb - (s.r1 - s.r0) / 2;
            goTo(r0);
        }
        return { move: (e) => goTo(r0 + (e.clientX - event.clientX) / kb), end() {}, panning: true };
    }

    // For the tests: the span it covers, its thumb's place (px; null while
    // hidden) and its tick's.
    function debug(s) {
        const left = (e) => parseFloat(e.style.left);
        return { t0: s.bar.a, t1: s.end, tick: left(tick) + 1,
                 thumb: thumb.hidden ? null : { x: left(thumb), w: parseFloat(thumb.style.width) } };
    }

    return { paint, hide, contains, press, debug };
}

export { create };

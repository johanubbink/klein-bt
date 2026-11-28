// format.js — the words the dashboard writes times, lengths, counts and sizes
// in (docs/ui-rules.md §7, §9.4–9.5). Times come in µs, as the recording
// keeps them: robot wall-clock µs for a moment, µs for a length.
//   rel      the bar's clock in the past, relative to now: "now", "−9.6 s", "−2:03.4"
//   file     an opened file's position and length: "0:12.4"
//   since    offline, the time since last seen: "12 s", "2:03"
//   dur      a duration: "340 ms", "9.6 s", "2:03"
//   railLen  the rail's recording length: "2:27", "1.0 h", "12 h"
//   hms      a length in full, for a tooltip: "2:27", "1:02:03"
//   abs      absolute wall time, only ever in a tooltip: "10:28:06.7 · 2026-11-28"
//   tick     a strip's tick, relative to now: "−30 s", "−2:00", "now"
//   fileTick an opened file's strip tick: "0:05"
//   range    a strip's stretch under the pointer: "−32.4 – −31.2 s"
//   fileRange the same in a file: "0:12.4 – 0:13.6"
//   logTime  the Log's time column, seconds to the ms from now: "−9.603";
//            an opened file's from its start: "12.400"
// and the Timeline's and the recorder's older words (formatWindow and the
// rest, below), and escapeHtml for the markup they go into.
// Pure: no DOM. Checked by gjs vectors (tests/make_vectors.py, format_vectors).
// See docs/architecture.md, "The bar and strips".

const MINUS = "−";
const S = 1e6;                      // µs per second

function two(n) {
    return String(n).padStart(2, "0");
}

// Whole seconds as "m:ss", from 1 h "h:mm:ss".
function clockOf(seconds) {
    const h = Math.floor(seconds / 3600), m = Math.floor(seconds / 60) % 60, s = seconds % 60;
    return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

// Tenths of a second as "m:ss.t", from 1 h "h:mm:ss.t".
function tenthsOf(tenths) {
    return `${clockOf(Math.floor(tenths / 10))}.${tenths % 10}`;
}

// The bar's clock in the past: dt (≤ 0) µs from now, to a tenth.
function rel(dt) {
    const tenths = Math.round(Math.max(0, -dt) / 1e5);
    if (tenths === 0) return "now";
    return MINUS + (tenths < 600 ? `${(tenths / 10).toFixed(1)} s` : tenthsOf(tenths));
}

// An opened file's position from its start (and its length), to a tenth.
function file(us) {
    return tenthsOf(Math.round(Math.max(0, us) / 1e5));
}

// Offline: whole seconds since last seen, then m:ss.
function since(us) {
    const seconds = Math.floor(Math.max(0, us) / S);
    return seconds < 60 ? `${seconds} s` : clockOf(seconds);
}

// A duration: ms below 1 s, a tenth of a second below 1 min, then m:ss.
function dur(us) {
    const ms = Math.round(Math.max(0, us) / 1e3);
    if (ms < 1000) return `${ms} ms`;
    const tenths = Math.round(us / 1e5);
    if (tenths < 600) return `${(tenths / 10).toFixed(1)} s`;
    return clockOf(Math.round(us / S));
}

// How long the recording is, in the 40 px rail: m:ss below 1 h, then hours.
function railLen(us) {
    const seconds = Math.floor(Math.max(0, us) / S);
    if (seconds < 3600) return clockOf(seconds);
    const tenths = Math.round(seconds / 360);
    return tenths < 100 ? `${(tenths / 10).toFixed(1)} h` : `${Math.round(seconds / 3600)} h`;
}

// A length in full, for a tooltip: "2:27", "1:02:03".
function hms(us) {
    return clockOf(Math.floor(Math.max(0, us) / S));
}

// Absolute wall time, local, to a tenth, then the date: tooltips only.
function abs(t) {
    const d = new Date(Math.floor(t / 1e3));
    const tenth = Math.floor((t % S) / 1e5);
    return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}.${tenth}`
        + ` · ${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
}

// A count of 10^-digits seconds as "s.ddd" (no unit), from 1 min as
// "m:ss.ddd" (from 1 h "h:mm:ss.ddd"); `digits` 0 drops the fraction.
function secondsOf(n, digits) {
    const q = 10 ** digits, whole = Math.floor(n / q);
    const fraction = digits ? `.${String(n % q).padStart(digits, "0")}` : "";
    return whole < 60 ? `${whole}${fraction}` : `${clockOf(whole)}${fraction}`;
}

// The decimals of a second a tick step of `step` µs needs.
function stepDigits(step) {
    return Math.max(0, Math.ceil(-Math.log10(step / S) - 1e-9));
}

// A strip's tick dt (≤ 0) µs from now, `step` µs from the next (docs/ui-rules.md
// §7.6): "now", "−30 s", "−0.5 s", from 1 min "−1:30".
function tick(dt, step) {
    const digits = stepDigits(step);
    const n = Math.round(Math.max(0, -dt) / S * 10 ** digits);
    if (n === 0 || Math.abs(dt) < step / 2) return "now";
    const text = secondsOf(n, digits);
    return MINUS + (n < 60 * 10 ** digits ? `${text} s` : text);
}

// An opened file's strip tick, `us` from its start: "0:05", "0:12.5".
function fileTick(us, step) {
    const digits = stepDigits(step);
    const n = Math.round(Math.max(0, us) / S * 10 ** digits);
    return Math.floor(n / 10 ** digits) < 60 ? `0:${secondsOf(n, digits).padStart(digits ? 3 + digits : 2, "0")}`
        : secondsOf(n, digits);
}

// The stretch [a, b] (≤ 0 µs from now) under the pointer on a strip:
// "−32.4 – −31.2 s" under a minute, else as the clock writes each end.
function range(a, b) {
    const tenths = (t) => Math.round(Math.max(0, -t) / 1e5);
    const plain = (t) => (tenths(t) ? MINUS : "") + (tenths(t) / 10).toFixed(1);
    if (tenths(a) < 600) return `${plain(a)} – ${plain(b)} s`;
    return `${rel(a)} – ${rel(b)}`;
}

// The same in an opened file, from its start: "0:12.4 – 0:13.6".
function fileRange(a, b) {
    return `${file(a)} – ${file(b)}`;
}

// The Log's time column (docs/ui-rules.md §7.5): dt µs from now (≤ 0) in
// seconds to the ms, "−9.603", "0.000"; an opened file's position from its
// start (≥ 0), "12.400".
function logTime(dt) {
    const ms = Math.round(Math.abs(dt) / 1e3);
    return (dt < 0 && ms ? MINUS : "") + (ms / 1e3).toFixed(3);
}

// ------------------------------------------------------------------ //
// The Timeline's and the recorder's words
// ------------------------------------------------------------------ //
// The Timeline's window length: "10 s", "500 ms", "1.25 s", "200 µs", "10 min".
function formatWindow(us) {
    const short = (v) => String(Number(v.toPrecision(3)));
    if (us < 1e3) return `${Math.round(us)} µs`;
    if (us < 1e6) return `${short(us / 1e3)} ms`;
    if (us < 6e7) return `${short(us / 1e6)} s`;
    return `${short(us / 6e7)} min`;
}

// How much is kept, as the size-limit notes and the dropped-history line
// say it: "42 s", "10 min", "1 h 5 min".
function formatKept(us) {
    const seconds = us / 1e6;
    if (seconds < 60) return `${Math.floor(seconds)} s`;
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h` + (minutes % 60 ? ` ${minutes % 60} min` : "");
}

// A count: no thousands separator below 10 000, then "12.3k", "3.5M".
function formatCount(n) {
    if (n < 1e4) return String(n);
    const k = Math.round(n / 100) / 10;
    if (k < 1000) return `${k.toFixed(1)}k`;
    return `${(Math.round(n / 1e5) / 10).toFixed(1)}M`;
}

// Text made safe inside HTML markup or an attribute: & < > and " escaped.
// The search list and the Timeline's key lanes write their markup with it.
function escapeHtml(text) {
    return String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

function formatBytes(bytes) {
    if (bytes < 500) return "<1 kB";        // rounds to 0 kB: there is something
    if (bytes < 1e6) return `${Math.round(bytes / 1e3)} kB`;
    if (bytes < 1e7) return `${(bytes / 1e6).toFixed(1)} MB`;
    return `${Math.round(bytes / 1e6)} MB`;
}

export {
    rel, file, since, dur, railLen, hms, abs, tick, fileTick, range, fileRange, logTime,
    formatWindow, formatKept, formatCount, formatBytes, escapeHtml,
};

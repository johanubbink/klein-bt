// format.js — the words the dashboard writes times, lengths, counts and sizes
// in (docs/ui-rules.md §7, §9.4–9.5). Times come in µs. A moment shows as the
// time elapsed since the session's start (rec.tOrigin), which eviction never
// moves; the callers pass that difference.
// Pure: no DOM. Checked by gjs vectors (tests/make_vectors/, format_vectors).

const S = 1e6;                      // µs per second

function two(n) {
    return String(n).padStart(2, "0");
}

function clockOf(seconds) {
    const h = Math.floor(seconds / 3600), m = Math.floor(seconds / 60) % 60, s = seconds % 60;
    return h ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

// "2:21.5"; from 1 h (after rounding) the tenth goes: "1:02:21".
function elapsed(us) {
    const tenths = Math.round(Math.max(0, us) / 1e5);
    const text = clockOf(Math.floor(tenths / 10));
    return tenths < 36000 ? `${text}.${tenths % 10}` : text;
}

function since(us) {
    const seconds = Math.floor(Math.max(0, us) / S);
    return seconds < 60 ? `${seconds} s` : clockOf(seconds);
}

function dur(us) {
    const ms = Math.round(Math.max(0, us) / 1e3);
    if (ms < 1000) return `${ms} ms`;
    const tenths = Math.round(us / 1e5);
    if (tenths < 600) return `${(tenths / 10).toFixed(1)} s`;
    return clockOf(Math.round(us / S));
}

function hms(us) {
    return clockOf(Math.floor(Math.max(0, us) / S));
}

// Rounded to a tenth as `elapsed` rounds, so the two agree on a moment.
function wall(t) {
    const tenths = Math.round(t / 1e5), d = new Date(tenths * 100);
    return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}.${tenths % 10}`;
}

function abs(t) {
    const d = new Date(Math.round(t / 1e5) * 100);
    return `${wall(t)} · ${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
}

function stepDigits(step) {
    return Math.max(0, Math.ceil(-Math.log10(step / S) - 1e-9));
}

// docs/ui-rules.md §7.6: "0:05", "0:12.5", "1:00:00".
function elapsedTick(us, step) {
    const digits = stepDigits(step), q = 10 ** digits;
    const n = Math.round(Math.max(0, us) / S * q);
    return clockOf(Math.floor(n / q)) + (digits ? `.${String(n % q).padStart(digits, "0")}` : "");
}

// The Log's time column (docs/ui-rules.md §7.5): "2:20.603".
function logElapsed(us) {
    const ms = Math.round(Math.max(0, us) / 1e3);
    return `${clockOf(Math.floor(ms / 1000))}.${String(ms % 1000).padStart(3, "0")}`;
}

function formatWindow(us) {
    const short = (v) => String(Number(v.toPrecision(3)));
    if (us < 1e3) return `${Math.round(us)} µs`;
    if (us < 1e6) return `${short(us / 1e3)} ms`;
    if (us < 6e7) return `${short(us / 1e6)} s`;
    return `${short(us / 6e7)} min`;
}

function formatKept(us) {
    const seconds = us / 1e6;
    if (seconds < 60) return `${Math.floor(seconds)} s`;
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h` + (minutes % 60 ? ` ${minutes % 60} min` : "");
}

function formatCount(n) {
    if (n < 1e4) return String(n);
    const k = Math.round(n / 100) / 10;
    if (k < 1000) return `${k.toFixed(1)}k`;
    return `${(Math.round(n / 1e5) / 10).toFixed(1)}M`;
}

function escapeHtml(text) {
    return String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

function wrappableHtml(text) {
    return escapeHtml(text).replace(/_|\/|::/g, "$&<wbr>");
}

function formatBytes(bytes) {
    if (bytes < 500) return "<1 kB";        // rounds to 0 kB: there is something
    if (bytes < 1e6) return `${Math.round(bytes / 1e3)} kB`;
    if (bytes < 1e7) return `${(bytes / 1e6).toFixed(1)} MB`;
    return `${Math.round(bytes / 1e6)} MB`;
}

export {
    elapsed, elapsedTick, logElapsed, since, dur, hms, wall, abs,
    formatWindow, formatKept, formatCount, formatBytes, escapeHtml, wrappableHtml,
};

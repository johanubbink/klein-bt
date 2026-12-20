// icons.js — klein's marks as SVG markup: the category glyph a node wears
// (catBody, catMark) and the status mark (statusBody, statusMark), on a
// 14-unit grid, coloured by CSS (canvas.css, "Marks"): a mark's parts carry
// classes, and its status is the data-status (and data-from) of the element
// it sits in, so what is painted is what a test reads; and the buttons'
// 16 px icons (icon) and the bar's mode marks (modeMark). No Unicode
// glyphs. Pure strings: no DOM.
//
// The icons, and the check, cross and dash geometry, follow Lucide
// (https://lucide.dev), ISC License: Copyright (c) for portions of Lucide are held by Cole Bemis
// 2013-2022 as part of Feather (MIT), all other copyright (c) Lucide
// Contributors 2022.

// The category marks (docs/ui-rules.md §2, "Icons"): the notation of
// Colledanchise & Ögren, which Groot2 draws too. Control splits into the
// three a reader tells apart by kind (Sequence, Fallback, Parallel); Action
// is a small filled square, since triangles and chevrons mean folding.
const CAT = {
    Sequence: '<path class="cat-line" d="M2 7h9m-3-3 3 3-3 3"/>',
    Fallback: '<path class="cat-line" d="M4.6 5a2.5 2.5 0 0 1 4.8 1c0 1.6-2.4 2-2.4 3.2"/>'
        + '<circle class="cat-fill" cx="7" cy="11.6" r="1"/>',
    Parallel: '<path class="cat-line" d="M2 4.5h8m-2.5-2.5 2.5 2.5-2.5 2.5M2 9.5h8m-2.5-2.5 2.5 2.5-2.5 2.5"/>',
    Decorator: '<path class="cat-line" d="M7 2 12 7 7 12 2 7Z"/>',
    Condition: '<path class="cat-fill" d="M7 2 12 7 7 12 2 7Z"/>',
    Action: '<rect class="cat-fill" x="3.75" y="3.75" width="6.5" height="6.5" rx="1.25"/>',
    SubTree: '<rect class="cat-line" x="2" y="2" width="7" height="7" rx="1"/>'
        + '<rect class="cat-line" x="5" y="5" width="7" height="7" rx="1"/>',
};

// Control node types the notation draws apart from a Sequence.
const CONTROL_KIND = {
    Fallback: "Fallback", ReactiveFallback: "Fallback", AsyncFallback: "Fallback",
    Parallel: "Parallel", ParallelAll: "Parallel",
};

// The mark for a node's category (as the gateway stamps it) and type, or
// null for "Undefined" (the robot never said).
function markFor(category, type) {
    if (!category || category === "Undefined") return null;
    if (category === "Control") return CONTROL_KIND[type] || "Sequence";
    return CAT[category] ? category : null;
}

// A category mark's inner markup (14 grid), or "" for none.
function catBody(mark) {
    return CAT[mark] || "";
}

// A 12 px category mark as an inline <svg> (HTML), inked by its .cat-*
// class's --cat-ink.
function catMark(category, type) {
    const mark = markFor(category, type);
    if (!mark) return "";
    const cat = category === "Control" ? "Control" : mark;
    return `<svg class="cat-mark cat-${cat}" viewBox="0 0 14 14" aria-hidden="true">${CAT[mark]}</svg>`;
}

// The glyph inside a finished mark, drawn in --on-status.
const GLYPH = {
    SUCCESS: '<path class="mk-glyph" d="m4.3 7.2 1.9 1.9 3.6-3.8"/>',
    FAILURE: '<path class="mk-glyph" d="m4.8 4.8 4.4 4.4m0-4.4-4.4 4.4"/>',
    SKIPPED: '<path class="mk-glyph" d="M4.5 7h5"/>',
};

// A status mark's inner markup (14 grid; docs/ui-rules.md §3, "Status
// mark"): a finished status is its glyph on a filled disc (`cap`: the glyph
// only, the node card fills its cap), Running a ¾ arc on a faint ring (the
// arc is what spins), Idle a ring, and "was X" (`from` X on an Idle node) a
// plain dashed ring in X's colour.
function statusBody(status, from, cap = false) {
    if (from) return '<circle class="mk-was" cx="7" cy="7" r="5"/>';
    if (GLYPH[status]) return (cap ? "" : '<circle class="mk-disc" cx="7" cy="7" r="6"/>') + GLYPH[status];
    if (status === "RUNNING") {
        return '<circle class="mk-track" cx="7" cy="7" r="5"/>'
            + '<path class="mk-arc" d="M7 2a5 5 0 1 1-5 5"/>';
    }
    return '<circle class="mk-ring" cx="7" cy="7" r="5"/>';
}

// Whether a status fills its mark (a finished one).
function isFinished(status) {
    return Boolean(GLYPH[status]);
}

// A status in words, sentence case (docs/ui-rules.md §9): "Running", or
// "was Success" for an Idle node that just finished.
function statusWord(status, from) {
    const word = (s) => s[0] + s.slice(1).toLowerCase();
    return from ? `was ${word(from)}` : word(status);
}

// A 14 px status mark as an inline <svg> (HTML).
function statusMark(status, from = null) {
    const fromAttr = from ? ` data-from="${from}"` : "";
    return `<svg class="mk" viewBox="0 0 14 14" data-status="${status}"${fromAttr}`
        + ` role="img" aria-label="${statusWord(status, from)}">${statusBody(status, from)}</svg>`;
}

// The buttons' icons (docs/ui-rules.md §2, "Icons"): Lucide's, on its
// 24-unit grid, stroked in currentColor (inspector.css .icon).
const ICON = {
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    chevronLeft: '<path d="m15 18-6-6 6-6"/>',
    chevronRight: '<path d="m9 18 6-6-6-6"/>',
    chevronDown: '<path d="m6 9 6 6 6-6"/>',
    timeline: '<path d="M3 6h7M6 12h9M10 18h11"/><path d="M3 3v18"/>',
    tree: '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/>'
        + '<rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M6 16v-4h12v4"/>',
    braces: '<path d="M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5c0 1.1.9 2 2 2h1"/>'
        + '<path d="M16 21h1a2 2 0 0 0 2-2v-5c0-1.1.9-2 2-2a2 2 0 0 1-2-2V5a2 2 0 0 0-2-2h-1"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
    skipBack: '<path d="M19 20 9 12l10-8z"/><path d="M5 19V5"/>',
    play: '<path d="M6 3l14 9-14 9z"/>',
    pause: '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    goLive: '<path d="m5 4 10 8-10 8z"/><path d="M19 5v14"/>',
    pinPrev: '<path d="m10 17-5-5 5-5"/><path d="M17 21v-11"/><circle cx="17" cy="6.5" r="2.5"/>',
    pinNext: '<path d="m14 17 5-5-5-5"/><path d="M7 21v-11"/><circle cx="7" cy="6.5" r="2.5"/>',
    download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5M12 15V3"/>',
    file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7z"/>'
        + '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    minus: '<path d="M5 12h14"/>',
    ellipsis: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
    solo: '<circle cx="12" cy="12" r="3"/><path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2'
        + 'M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/>',
    hide: '<path d="M10.73 5.08a10.74 10.74 0 0 1 11.2 6.57 1 1 0 0 1 0 .7 10.75 10.75 0 0 1-1.44 2.49"/>'
        + '<path d="M14.08 14.16a3 3 0 0 1-4.24-4.24"/>'
        + '<path d="M17.48 17.5a10.75 10.75 0 0 1-15.42-5.15 1 1 0 0 1 0-.7 10.75 10.75 0 0 1 4.45-5.14"/>'
        + '<path d="m2 2 20 20"/>',
    plus: '<path d="M5 12h14M12 5v14"/>',
    fit: '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
    panelLeft: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/>',
    settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08'
        + 'a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74'
        + 'l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1'
        + ' 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08'
        + 'a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74'
        + 'l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0'
        + ' 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
};

// A 16 px icon as an inline <svg> (HTML).
function icon(name) {
    return `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${ICON[name]}</svg>`;
}

// The mode marks (docs/ui-rules.md §3, "Mode mark"), on a 10-unit grid:
// a filled dot (Live and End, and the rail's recorder) and a slashed ring
// (Offline, and a recorder that isn't recording). Coloured by CSS
// (.mode-mark[data-mark]).
const MODE_MARK = {
    dot: '<circle cx="5" cy="5" r="4"/>',
    slashed: '<circle cx="5" cy="5" r="3.75"/><path d="M2.3 7.7 7.7 2.3"/>',
};

function modeMark(kind) {
    return `<svg class="mode-mark" data-mark="${kind}" viewBox="0 0 10 10" aria-hidden="true">`
        + `${MODE_MARK[kind]}</svg>`;
}

export { markFor, catBody, catMark, statusBody, statusMark, statusWord, isFinished, icon, modeMark };

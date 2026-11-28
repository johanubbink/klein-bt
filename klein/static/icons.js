// icons.js — klein's marks as SVG markup: the category glyph a node wears
// (catBody, catMark) and the status mark (statusBody, statusMark), on a
// 14-unit grid, coloured by CSS (styles.css, "Marks"): a mark's parts carry
// classes, and its status is the data-status (and data-from) of the element
// it sits in, so what is painted is what a test reads; and the buttons'
// 16 px icons (icon). No Unicode glyphs. Pure strings: no DOM.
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
// 24-unit grid, stroked in currentColor (styles.css .icon).
const ICON = {
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    chevronLeft: '<path d="m15 18-6-6 6-6"/>',
    chevronRight: '<path d="m9 18 6-6-6-6"/>',
    chevronDown: '<path d="m6 9 6 6 6-6"/>',
    timeline: '<path d="M3 6h7M6 12h9M10 18h11"/><path d="M3 3v18"/>',
    tree: '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/>'
        + '<rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M6 16v-4h12v4"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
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

export { markFor, catBody, catMark, statusBody, statusMark, statusWord, isFinished, icon };

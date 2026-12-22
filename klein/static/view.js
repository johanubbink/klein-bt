// view.js — what the dashboard shows, decided without the DOM: at each render
// the source, the clock, the tree, the status and the blackboard panel's
// input, and the rules of the Timeline, the Log, the canvas and the
// inspector. app.js and the painters compute with it, then apply.
// Pure: no DOM, no d3.
// See docs/architecture.md, "Rendering".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import { formatCount } from "./format.js";

// Eviction goes oldest first, so the oldest kept record is the first
// segment's; just after it, as clicking its Log row does.
function oldestKept(rec) {
    const first = rec.segments[0];
    return C.pause(first.id, Math.min(first.startSeq + 1, first.headSeq));
}

// Before the backfill there is no position. Playing goes live once it
// reaches the head.
function cursor(rec, clock, nowMs) {
    if (!rec || !rec.backfillDone) return { clock, evicted: false, playing: false, pos: null };
    const evicted = C.evicted(clock, nowMs, rec);
    if (evicted) clock = oldestKept(rec);
    const pos = C.cursorPos(clock, nowMs, rec);
    const playing = clock.mode === "playing" && pos !== null;
    if (playing && pos.live) clock = C.live();
    return { clock, evicted, playing: playing && !pos.live, pos };
}

// An ended segment stays the source while the robot is away (its head is the
// last state klein saw); once the robot is back but can't record, its status
// frames are shown instead.
function fromRecording(pos, seg, support) {
    return Boolean(seg) && !(pos.live && seg.tEnd !== null && support === "unsupported");
}

// docs/ui-rules.md §7.10: a cursor in the past is "past" even with the robot
// gone.
function barMode(rec, pos, online) {
    if (rec?.source === "file") return "file";
    if (pos && !pos.live) return "past";
    return online ? "live" : "offline";
}

// `support` is the robot frame's `recording`; the frames are always live at
// their newest sample. noBoards: an opened file without a .bb.jsonl sidecar.
function frame({ rec, clock, nowMs, frames, support, online }) {
    const shown = cursor(rec, clock, nowMs);
    const { pos } = shown;
    const seg = pos && rec.segment(pos.seg);
    const mode = barMode(rec, pos, online);
    if (!fromRecording(pos, seg, support)) {
        return { ...shown, source: "frames", seg: null, tree: frames.tree, status: frames.status,
                 t: frames.track.tLast, clockMode: "live", mode, viewingPast: false,
                 noBoards: false, fails: [], failAt: -1 };
    }
    const fails = R.failures(rec);
    return {
        ...shown, source: "recording", seg, tree: seg.layout, mode,
        status: R.decodeState(R.stateAtSeq(seg, pos.seq), seg.uids),
        t: C.shownTime(pos, rec), clockMode: pos.mode, viewingPast: !pos.live,
        noBoards: rec.source === "file" && seg.bb.tStart === null,
        fails, failAt: failureAt(fails, pos),
    };
}

const NO_BOARDS = {
    none: "No blackboards",
    file: "No blackboard in this file",
    dropped: "Blackboard history dropped",
    early: "No blackboard sample yet",
    waiting: "No values",
};

// A past moment shows no boards, since what is shown belongs to another
// moment: eviction cuts the blackboard at the exact cutoff, transitions by
// whole chunks, so "dropped" and "early" differ. Live keeps what is shown
// (null), or waits for values when the panel last showed the past.
function noBoardsReason(view, wasLive) {
    if (view.noBoards) return "file";
    if (view.viewingPast) return view.seg.bbDropped ? "dropped" : "early";
    return wasLive ? null : "waiting";
}

function boardsAt(view, frames) {
    if (view.source !== "recording") return frames.boards;
    return R.bbAt(view.seg, view.pos.live ? Infinity : view.pos.t);
}

// Null leaves the panel as it is. Live takes the newest sample, even one
// stamped a moment after the last drain's head.
function panel(view, frames, wasLive) {
    const boards = boardsAt(view, frames);
    const reason = boards ? "none" : noBoardsReason(view, wasLive);
    if (reason === null) return null;
    const track = view.source === "recording" ? view.seg.bb : frames.track;
    return { boards: boards || {},
             opts: { track, t: view.t, mode: view.clockMode, empty: NO_BOARDS[reason] } };
}

const BB_SAMPLE = 500e3;        // fresh: changed within one 2 Hz sample
const BB_STREAMING = 4;         // streaming: this many changes in KleinRecording.BB_RECENT
const BB_FADE = 1.8e6;          // the fade's length (styles.css, --fade)

// Streaming wins over news; `over`: a fade it started would have run out.
function changeKind(change, t) {
    const streaming = change.recent >= BB_STREAMING;
    const age = change.tChange === null ? Infinity : t - change.tChange;
    const news = age < BB_SAMPLE && !streaming;
    return { streaming, news, over: age >= BB_FADE };
}

// Moving (live or playing), news fades once, unless the panel was last
// painted in another mode or from another source (`primed` false: a switch
// only primes the rows, so a jump never animates). Paused or with reduced
// motion, news is marked statically and nothing fades.
function paintRule(mode, primed, reducedMotion) {
    const moving = mode === "live" || mode === "playing";
    return { animate: moving && primed && !reducedMotion, still: !moving || reducedMotion };
}

// `seen` is the change the row was last painted for, undefined until its
// first paint, which is not a change: the key is just being seen. A hidden
// row's fade is cleared, as an animation doesn't run under display: none and
// would play on showing, long after the change.
function rowMarks({ change, t, mode, primed, reducedMotion, shown, seen }) {
    const rule = paintRule(mode, primed, reducedMotion);
    const { streaming, news, over } = changeKind(change, t);
    const passing = rule.animate && news && seen !== undefined && change.tChange !== seen;
    let fade = "keep";
    if (passing && shown) fade = "restart";
    else if (rule.still || !shown || streaming || over) fade = "clear";
    return { streaming, marked: rule.still && news, fade };
}

// A repaint with no new input so marks age out: at most once per sample of
// shown time, so a paused panel (t still) and an idle one (no mark) are never
// repainted.
function marksAgeOut(painted, t) {
    return Boolean(painted && painted.marked) && t - painted.t >= BB_SAMPLE;
}

function segmentEnd(rec, i) {
    const s = rec.segments[i], next = rec.segments[i + 1];
    return s.tEnd !== null ? s.tEnd : next ? next.tBegin : C.headTime(rec);
}

function treeBand(s, seg, end) {
    const name = R.treeName(s.layout);
    const title = name === R.treeName(seg.layout) ? `Earlier run of ${name}`
                                                   : `The robot ran another tree: ${name}`;
    return { from: s.tBegin, to: end, kind: "tree", label: `tree: ${name}`, title };
}

function addMarks(per, runs, s, t0, t1) {
    const all = R.intervalsAll(s, s.uids, t0, t1);
    for (const uid of s.uids) {
        const marks = R.timelineMarks(all[uid]);
        if (uid === s.rootUid) runs.push(...marks.bars.map((b) => ({ t0: b.t0, t1: b.t1, seg: s.id })));
        const into = per.get(uid);
        if (!into) per.set(uid, marks);
        else for (const k of Object.keys(marks)) into[k].push(...marks[k]);
    }
}

// The Timeline's window from t0 to t1, drawn for the tree of `seg`. Over
// maxRecords (tooMany) there are no bars, so rebuilding them stays inside a
// frame's budget. A resume after an outage is the same tree, so its
// segments' marks join in `per`.
function timelineWindow(rec, seg, t0, t1, maxRecords) {
    const count = R.countIn(rec, [t0, t1])[0];
    const tooMany = count > maxRecords;
    const per = new Map();
    const runs = [];
    const bands = [];
    rec.segments.forEach((s, i) => {
        const end = segmentEnd(rec, i);
        if (end < t0 || s.tBegin > t1) return;
        if (!R.sameTree(s, seg)) bands.push(treeBand(s, seg, end));
        else if (!tooMany) addMarks(per, runs, s, t0, Math.min(t1, end));
    });
    for (const gap of R.gapsIn(rec, t0, t1)) {
        bands.push({ from: gap.tFrom, to: gap.tTo, kind: "gap", label: gap.kind,
                     title: `Not recorded (${gap.kind})` });
    }
    const edge = rec.tMin >= t0 && rec.tMin <= t1 ? rec.tMin : null;
    return { count, tooMany, per, runs, bands, edge };
}

// Why the recording starts again at a Log row, the first of a segment after
// another's (`prev`, the row listed above it): a new tree, or the same one
// picked up again; null on any other row.
function rowBoundary(rec, row, prev) {
    if (prev === null || prev.seg === row.seg) return null;
    return R.sameTree(rec.segment(row.seg), rec.segment(prev.seg)) ? "resumed" : "new tree";
}

// The index the Log keeps at its top once its rows are listed again, or null
// when that row is gone: the Log then shows its top, as eviction goes oldest
// first, so a dropped row took every row above it.
function anchorAfter(rows, topRow) {
    const index = rows.indexOf(topRow.seg, topRow.seq);
    const row = rows.at(index);
    return row && row.seg === topRow.seg && row.seq === topRow.seq ? index : null;
}

function windowRows(rows, t0, t1) {
    // Times never go down along the list.
    const lowest = (test) => {
        let lo = 0, hi = rows.count;
        while (lo < hi) {
            const mid = (lo + hi) >> 1;
            if (test(rows.at(mid).t)) hi = mid;
            else lo = mid + 1;
        }
        return lo;
    };
    const first = lowest((t) => t >= t0);
    const count = Math.max(0, lowest((t) => t > t1) - first);
    return {
        count, first,
        at: (i) => (i >= 0 && i < count ? rows.at(first + i) : null),
        indexOf: (seg, seq) => Math.min(Math.max(rows.indexOf(seg, seq) - first, 0), count),
    };
}

// px. Where `min` and `rest` (left for the other pane) can't both hold,
// `min` wins.
const SPLITS = {
    side: { min: 320, rest: 460, initial: 0.5 },
    top: { min: 120, rest: 160, initial: 0.4 },
};

function splitSize(which, px, total) {
    const { min, rest } = SPLITS[which];
    return Math.round(Math.max(min, Math.min(px, total - rest)));
}

// What of the views strip gives way when it doesn't fit `room` px, in the
// order docs/ui-rules.md §3, "Views strip" gives; the widths are measured
// once, all shown.
function stripFit({ room, gap, all, views, cut, more, tail }, active, naming = null) {
    const fit = { all: true, views: views.map((_, i) => i), cut: false, over: [] };
    const width = () => {
        const parts = [...(fit.all ? [all] : []), ...fit.views.map((i) => views[i] - (fit.cut && i === active ? cut : 0)),
                       ...(fit.over.length ? [more] : []), tail];
        return parts.reduce((a, b) => a + b, 0) + gap * (parts.length - 1);
    };
    const behind = (item) => {
        fit.views = fit.views.filter((i) => i !== item);
        fit.over = [...fit.over, item].sort((a, b) => (a === "all" ? -1 : b === "all" ? 1 : a - b));
    };
    for (let i = views.length - 1; i >= 0 && width() > room; i--) {
        if (i !== active && i !== naming) behind(i);
    }
    if (width() > room && fit.views.includes(active)) fit.cut = true;
    if (width() > room) {
        fit.all = false;
        behind("all");
    }
    if (width() > room && fit.views.includes(active) && active !== naming) {
        fit.cut = false;
        behind(active);
    }
    return fit;
}

// A card's horizontal parts in px (docs/ui-rules.md §3, "Node").
const CARD = { nameX: 48, padRight: 10, maxWidth: 220 };
const ELLIPSIS = "\u2026";

// A name too long for the widest card keeps the longest start that fits
// beside an end ellipsis.
function cardGeometry(name, measure) {
    const fits = (w) => CARD.nameX + w + CARD.padRight <= CARD.maxWidth;
    let label = name, textWidth = measure(name);
    if (!fits(textWidth)) {
        let n = name.length - 1;
        while (n > 1 && !fits(measure(name.slice(0, n) + ELLIPSIS))) n--;
        label = name.slice(0, n) + ELLIPSIS;
        textWidth = measure(label);
    }
    return { width: Math.ceil(CARD.nameX + textWidth + CARD.padRight), label,
             truncated: label !== name };
}

function foldCount(n) {
    return `+${formatCount(n)}`;
}

// A fold's ring (docs/ui-rules.md §3, "Fold toggle"): "was X" counts as
// Idle.
const FOLD_ORDER = ["FAILURE", "RUNNING", "SUCCESS", "SKIPPED"];

function foldWorst(uids, status) {
    const seen = new Set(uids.map((uid) => status[uid]?.status));
    return FOLD_ORDER.find((s) => seen.has(s)) || "IDLE";
}

// A fold's or pill's ring and tooltip (docs/ui-rules.md §3, "Fold toggle").
// The running names are the frontier: a Running node with none Running
// below it.
const FOLD_NAMES = 4;

function foldSummary(node, status) {
    const inner = [], running = [], failed = [];
    const under = (n) => (n.pill ? n.members : n.children) || [];
    function walk(n) {
        if (n.pill) return under(n).map(walk).some(Boolean);
        const s = status[n.uid]?.status || "IDLE";
        inner.push(n.uid);
        if (s === "FAILURE") failed.push(n.name);
        let below = false;
        for (const child of under(n)) below = walk(child) || below;
        if (s === "RUNNING" && !below) running.push(n.name);
        return below || s === "RUNNING";
    }
    for (const child of under(node)) walk(child);
    const names = (list) => list.slice(0, FOLD_NAMES).join(", ")
        + (list.length > FOLD_NAMES ? ` +${list.length - FOLD_NAMES} more` : "");
    const parts = [node.pill ? `${node.count} hidden: ${names(node.names)}`
        : `+${node.below ?? inner.length} hidden`];
    if (running.length) parts.push(`running: ${names(running)}`);
    if (failed.length) parts.push(`failed: ${names(failed)}`);
    return { worst: foldWorst(inner, status), running: running.length > 0, title: parts.join(" · ") };
}

// A numeric key lane's step heights, 0 to 1; null draws a flat line.
function keyLevels(values) {
    const set = values.filter((v) => v !== null);
    if (!set.length || !set.every((v) => typeof v === "number" && Number.isFinite(v))) return null;
    const lo = Math.min(...set), hi = Math.max(...set);
    return values.map((v) => (v === null ? null : hi > lo ? (v - lo) / (hi - lo) : 0.5));
}

// docs/ui-rules.md §3, "Fold toggle": a column leaves room for a toggle
// beside any card, and widens where a folded card's pill would come within
// `clear` of the next column.
const COLUMN = { gap: 48, stub: 8, clear: 4 };

function columnLefts(cards) {
    const width = [], gap = [];
    for (const c of cards) width[c.depth] = Math.max(width[c.depth] || 0, c.width);
    for (const c of cards) {
        const reach = c.pill ? c.width + COLUMN.stub + c.pill + COLUMN.clear - width[c.depth] : 0;
        gap[c.depth] = Math.max(gap[c.depth] || COLUMN.gap, reach);
    }
    const left = [0];
    for (let i = 1; i < width.length; i++) left[i] = left[i - 1] + width[i - 1] + gap[i - 1];
    return left;
}

// Names stay readable at 11 px of their 14: below this fit scale a new tree
// opens folded.
const READABLE_FIT = 11 / 14;

function eachLayoutNode(node, fn) {
    fn(node);
    for (const child of node.children || []) eachLayoutNode(child, fn);
}

function hasSubtreeBelow(node) {
    return (node.children || []).some((c) => c.is_subtree_root || hasSubtreeBelow(c));
}

// Every SubTree card, or in the horizontal layout only the innermost ones,
// so the canvas isn't left mostly empty.
function defaultFolds(tree, fit, orientation) {
    if (fit >= READABLE_FIT) return [];
    const folds = [];
    eachLayoutNode(tree, (node) => {
        if (!node.is_subtree_root || !node.children?.length) return;
        if (orientation === "horizontal" && hasSubtreeBelow(node)) return;
        folds.push(node.id);
    });
    return folds;
}

// The running path (docs/ui-rules.md §3, "Edge"): a "was Running" is not
// Running, and a pill runs while a node it hides does.
function runningPath(tree, status, folded) {
    const isFolded = new Set(folded);
    const running = (node) => (node.pill ? node.uids.some((uid) => status[uid]?.status === "RUNNING")
        : status[node.uid]?.status === "RUNNING");
    const runsBelow = (node) => (node.children || []).some((c) => running(c) || runsBelow(c));
    const edges = [], stubs = [];
    (function walk(node, parent) {
        if (parent && running(node)) edges.push(node.id);
        if (isFolded.has(node.id)) {
            if (runsBelow(node)) stubs.push(node.id);
            return;
        }
        for (const child of node.children || []) walk(child, node);
    })(tree, null);
    return { edges, stubs };
}

function foldsToRan(tree, ran) {
    const ranSet = new Set(ran);
    const folds = new Set();
    (function walk(node) {
        let open = ranSet.has(node.uid);
        for (const child of node.children || []) open = walk(child) || open;
        if (!open && node.children?.length) folds.add(node.id);
        return open;
    })(tree);
    return folds;
}

// A folded card or a pill with matches below it keeps full strength and
// underlines its count (docs/ui-rules.md §3, "Fold toggle").
function matchesBelow(tree, uids) {
    const hits = new Set(uids);
    const out = new Set();
    (function walk(node) {
        let below = Boolean(node.pill && node.uids.some((uid) => hits.has(uid)));
        for (const child of node.children || []) below = walk(child) || below;
        if (below) out.add(node.id);
        return below || hits.has(node.uid);
    })(tree);
    return out;
}

function againstCursor(f, pos) {
    return f.segId - pos.seg || f.seq - pos.seq;
}

// The strips emphasise a failure's pin only while the cursor is on it.
function failureAt(fails, pos) {
    if (!pos || pos.live) return -1;
    return fails.findIndex((f) => againstCursor(f, pos) === 0);
}

// Live, every failure lies before the cursor.
function failureStep(fails, pos, dir) {
    if (!pos) return null;
    if (pos.live) return dir < 0 ? fails.at(-1) ?? null : null;
    if (dir < 0) return fails.findLast((f) => againstCursor(f, pos) < 0) ?? null;
    return fails.find((f) => againstCursor(f, pos) > 0) ?? null;
}

// The camera's least pan that brings a card into view, one axis at a time;
// centred when it can't fit.
function shortfall(a, b, lo, hi) {
    if (b - a > hi - lo) return (lo + hi - a - b) / 2;
    if (a < lo) return lo - a;
    return b > hi ? hi - b : 0;
}

// {key}, or {=} / = for the port's own name (BT.CPP's isBlackboardPointer and
// getRemappedKey, as klein/layout.py reads them).
function isPointer(text) {
    const t = text.trim();
    return t === "=" || (t.length >= 3 && t[0] === "{" && t.at(-1) === "}");
}

// `ref` follows the node's binding, so a key remapped into a subtree reads
// the board it lives on. `type` is to show, never to decide by: its
// spelling varies by compiler.
function portValues(node, boards) {
    return Object.entries(node.ports || {}).map(([port, text]) => {
        const binding = isPointer(text) && (node.bindings || []).find((b) => b.port === port);
        const ref = binding ? { board: binding.board, key: binding.key } : null;
        const entries = ref && boards?.[ref.board];
        const has = Boolean(entries) && Object.hasOwn(entries, ref.key);
        return { port, text, ref, has, value: has ? entries[ref.key] : null, dir: binding ? binding.dir : "in",
                 type: (binding && binding.type) || null };
    });
}

// Keeps drawing a window's marks inside a frame's budget (docs/testing.md).
const MAX_WINDOW_RECORDS = 20_000;

// The cursor flag (docs/ui-rules.md §7.3) runs right from the cursor, or
// flips to end on it where it would pass the row's end.
function flagPlace(x, w, width) {
    const flip = x - 1 + w > width;
    const left = flip ? x + 1 - w : x - 1;
    return { left: Math.min(Math.max(left, 0), Math.max(0, width - w)), side: flip ? "left" : "right" };
}

export {
    frame, panel, boardsAt, portValues, rowMarks, marksAgeOut, timelineWindow, anchorAfter, windowRows, rowBoundary,
    splitSize, SPLITS,
    cardGeometry, foldCount, columnLefts, defaultFolds, runningPath, shortfall, CARD, COLUMN,
    foldsToRan, matchesBelow, failureAt, failureStep, foldWorst, foldSummary, keyLevels, flagPlace,
    segmentEnd, MAX_WINDOW_RECORDS, stripFit,
};

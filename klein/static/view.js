// view.js — what the dashboard shows, decided without the DOM: at each render
// the source (the recording at the cursor, or the latest frames), the clock
// after the render's rewrites, the tree, the status and the blackboard
// panel's input (frame, panel); each blackboard row's change marks
// (rowMarks) and when they age out (marksAgeOut); what the Timeline's
// window shows (timelineWindow), a folded row's ring (foldWorst) and a
// key lane's levels (keyLevels); which row the Log keeps at its top
// (anchorAfter); the canvas's rules: how wide a card is (cardGeometry),
// what a fold's pill says (foldCount), where the horizontal layout's
// columns start (columnLefts), which cards a new tree opens folded
// (defaultFolds) and which edges the
// running path lights (runningPath), how far the camera pans to bring a
// card into view (shortfall), what V folds (foldsToRan); the failure the
// cursor is on and where Shift+arrows step (failureAt, failureStep); and
// the boards at the moment shown
// (boardsAt) with what a node's ports point at there (portValues), and a
// node's or a key's activity over the window with the facts line under it
// (nodeActivity, nodeFacts, keyActivity, keyFacts, keyKind), for the
// inspector; and where the cursor flag sits (flagPlace). app.js, tree.js, camera.js, blackboard.js,
// timeline.js and log.js compute them and then apply them: the painters, the
// body classes, the banners, the rows' classes, the lanes, the scroll
// position.
// Pure: no DOM, no d3.
// See docs/architecture.md, "Rendering" and "The bar and strips".

import * as R from "./recording.js";
import * as C from "./cursor.js";
import { formatCount, dur, elapsed } from "./format.js";

// ------------------------------------------------------------------ //
// The frame: what one render shows
// ------------------------------------------------------------------ //
// Eviction dropped the moment shown: the oldest kept record (just after it,
// as clicking its Log row does). Eviction goes oldest first, so that is the
// first segment's.
function oldestKept(rec) {
    const first = rec.segments[0];
    return C.pause(first.id, Math.min(first.startSeq + 1, first.headSeq));
}

// The clock a render keeps and the position it shows, once the recording is
// backfilled (before, there is no position). A clock on an evicted moment
// moves to the oldest kept one; playing goes live once it reaches the head,
// and until then asks for the next frame.
function cursor(rec, clock, nowMs) {
    if (!rec || !rec.backfillDone) return { clock, evicted: false, playing: false, pos: null };
    const evicted = C.evicted(clock, nowMs, rec);
    if (evicted) clock = oldestKept(rec);
    const pos = C.cursorPos(clock, nowMs, rec);
    const playing = clock.mode === "playing" && pos !== null;
    if (playing && pos.live) clock = C.live();
    return { clock, evicted, playing: playing && !pos.live, pos };
}

// Whether the recording at pos is the source. An ended segment stays the
// source while the robot is away (its head is the last state klein saw);
// once klein says the robot is back but can't record, its status frames are
// shown instead.
function fromRecording(pos, seg, support) {
    return Boolean(seg) && !(pos.live && seg.tEnd !== null && support === "unsupported");
}

// The bar's mode (docs/ui-rules.md §7.10): an opened file is "file"
// wherever its cursor is; else a cursor in the past is "past" (its Go live
// leaves it), even with the robot gone; else "live", or "offline" while the
// robot or klein is unreachable.
function barMode(rec, pos, online) {
    if (rec?.source === "file") return "file";
    if (pos && !pos.live) return "past";
    return online ? "live" : "offline";
}

// What one render shows. `rec` is the recording klein streams (or null),
// `clock` the shared cursor's, `nowMs` the page's clock (performance.now()),
// `support` the robot frame's `recording` ("on", "off", "unsupported",
// "file", or null before it), `online` whether the robot and klein are
// reachable, and `frames` the latest frames, for when there
// is no recording to show: {tree, status, boards, track}, the `layout`,
// `status` frames' data, the blackboard (null before this tree's snapshot)
// and the blackboard frames' track. Returns
//   clock         the clock from now on (see cursor())
//   evicted       it was moved off an evicted moment: say so
//   playing       still playing: render again on the next frame
//   pos           KleinCursor.cursorPos, or null before the backfill
//   source        "recording" or "frames"
//   seg           the cursor's segment, while the recording is the source
//   tree          the tree to draw: the segment's layout, or the latest layout frame
//   status        {uid: {status, from}}, the state to paint
//   t, clockMode  the time and the cursor's mode ("live", "paused",
//                 "playing") the blackboard is shown at: the frames are
//                 always live at their newest sample
//   mode          the bar's: "live", "past", "offline" or "file" (barMode)
//   viewingPast   the cursor isn't live (body.viewing-past)
//   noBoards      an opened file without a .bb.jsonl sidecar: there is no
//                 blackboard at any moment (body.no-blackboard)
//   fails, failAt the failures shown (KleinRecording.failures; none from
//                 the frames), for the failure buttons and the strips' pins, and
//                 the index of the one the cursor is on (failureAt)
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

// What the blackboard panel says when it lists no board, by why: a sample
// holding none, or nothing to show at this moment.
const NO_BOARDS = {
    none: "No blackboards",
    file: "No blackboard in this file",
    dropped: "Blackboard history dropped",
    early: "No blackboard sample yet",
    waiting: "No values",
};

// Why a frame without boards shows none, or null to leave the panel as it
// is. A past moment shows none, since what is shown belongs to another
// moment: before the segment's kept blackboard, dropped by eviction (which
// cuts the blackboard at the exact cutoff, transitions by whole chunks), or
// a moment before its first sample. Live keeps what is shown, or waits for
// values when the panel last showed the past.
function noBoardsReason(view, wasLive) {
    if (view.noBoards) return "file";
    if (view.viewingPast) return view.seg.bbDropped ? "dropped" : "early";
    return wasLive ? null : "waiting";
}

// The boards at a frame, {board: {key: value}}, or null for none: the
// recording's at the moment shown (live: the newest sample), else the
// latest frames'.
function boardsAt(view, frames) {
    if (view.source !== "recording") return frames.boards;
    return R.bbAt(view.seg, view.pos.live ? Infinity : view.pos.t);
}

// The blackboard panel's input at a frame: KleinBlackboard.render's arguments
// {boards, opts: {track, t, mode, empty}}, or null to leave the panel as it
// is. `wasLive`: the panel last showed live values. Live takes the newest
// sample, even one stamped a moment after the last drain's head; there is
// none before a segment's first sample.
function panel(view, frames, wasLive) {
    const boards = boardsAt(view, frames);
    const reason = boards ? "none" : noBoardsReason(view, wasLive);
    if (reason === null) return null;
    const track = view.source === "recording" ? view.seg.bb : frames.track;
    return { boards: boards || {},
             opts: { track, t: view.t, mode: view.clockMode, empty: NO_BOARDS[reason] } };
}

// ------------------------------------------------------------------ //
// Row marks: a blackboard key's change, as its row shows it
// ------------------------------------------------------------------ //
// A change's marks, in µs like the recording's times.
const BB_SAMPLE = 500e3;        // fresh: changed within one 2 Hz sample
const BB_STREAMING = 4;         // streaming: this many changes in KleinRecording.BB_RECENT
const BB_FADE = 1.8e6;          // the fade's length (styles.css, --fade)

// What a key's change (KleinRecording.bbChange) is at time t. Streaming
// (BB_STREAMING changes in BB_RECENT) wins over news (fresh: changed under
// one sample ago); `over`: a fade it started would have run out.
function changeKind(change, t) {
    const streaming = change.recent >= BB_STREAMING;
    const age = change.tChange === null ? Infinity : t - change.tChange;
    const news = age < BB_SAMPLE && !streaming;
    return { streaming, news, over: age >= BB_FADE };
}

// What a paint in `mode` may do, whatever the row. Moving (live or playing),
// news fades once (`animate`), unless the panel was last painted in another
// mode or from another source (`primed` false: a switch only primes the
// rows, so a jump never animates) or motion is reduced. Paused, or with
// reduced motion (`still`), news is marked statically and nothing fades.
function paintRule(mode, primed, reducedMotion) {
    const moving = mode === "live" || mode === "playing";
    return { animate: moving && primed && !reducedMotion, still: !moving || reducedMotion };
}

// One row's marks at a paint: from its key's `change` (bbChange at the time
// shown, `t`), the paint's `mode`, `primed` and `reducedMotion` (paintRule),
// whether the row is `shown` (its board open, the sidebar expanded), and
// `seen`, the change the row was last painted for (undefined until its first
// paint, which is not a change: the key is just being seen). Returns
//   streaming   the steady streaming mark (data-mark="streaming", a dim edge)
//   marked      the static mark (data-mark="changed")
//   fade        the row's one-shot fade (data-fresh): "restart" it for a
//               change seen as it passes in a shown row, "clear" it
//               (also one a hidden row never played: an animation doesn't
//               run under display: none, and would play on showing, long
//               after the change), or "keep" whatever runs
function rowMarks({ change, t, mode, primed, reducedMotion, shown, seen }) {
    const rule = paintRule(mode, primed, reducedMotion);
    const { streaming, news, over } = changeKind(change, t);
    const passing = rule.animate && news && seen !== undefined && change.tChange !== seen;
    let fade = "keep";
    if (passing && shown) fade = "restart";
    else if (rule.still || !shown || streaming || over) fade = "clear";
    return { streaming, marked: rule.still && news, fade };
}

// Whether a render that has no new blackboard input repaints the panel
// anyway, so its marks age out: `painted` is the last paint, {t, marked}
// (the time shown, and whether a row kept a mark that time ends: streaming
// or the static mark), or null before one; `t` is the time shown now. At
// most once per sample of shown time, so a paused panel (t still) and an
// idle one (no mark) are never repainted.
function marksAgeOut(painted, t) {
    return Boolean(painted && painted.marked) && t - painted.t >= BB_SAMPLE;
}

// ------------------------------------------------------------------ //
// The Timeline's window: what its lanes show from t0 to t1
// ------------------------------------------------------------------ //
// Where segment i of rec ends: its end, else where the next one begins,
// else the time shown at the head (KleinCursor.headTime).
function segmentEnd(rec, i) {
    const s = rec.segments[i], next = rec.segments[i + 1];
    return s.tEnd !== null ? s.tEnd : next ? next.tBegin : C.headTime(rec);
}

// Segment s's stretch, to `end`, as a band over the rows of seg's tree: the
// robot ran another tree, or another run of the same one (a new layout).
function treeBand(s, seg, end) {
    const name = R.treeName(s.layout);
    const title = name === R.treeName(seg.layout) ? `Earlier run of ${name}`
                                                   : `The robot ran another tree: ${name}`;
    return { from: s.tBegin, to: end, kind: "tree", label: `tree: ${name}`, title };
}

// Segment s's marks from t0 to t1 (KleinRecording.timelineMarks), joined
// uid by uid to those per holds already; its root's bars added to runs.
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

// The Timeline's window from t0 to t1, drawn for the tree of segment `seg`
// (the cursor's): what its lanes show, for timeline.js to paint. Returns
//   count     the kept transitions in it (t0 < ts <= t1, as countIn)
//   tooMany   more than maxRecords: no bars ("Zoom in to see bars"), so
//             rebuilding them stays inside a frame's budget
//   per       Map uid -> timelineMarks over every segment of that tree in
//             the window (a resume after an outage is the same tree),
//             oldest first; empty when tooMany
//   runs      the root's bars among them, [{t0, t1, seg}] with the id of
//             the segment each is in (its run number's: KleinRecording.runNumber)
//   bands     [{from, to, kind, label, title}] over every row, the bands
//             the window overlaps: kind "tree" where the robot ran another
//             tree (or another run of it), then kind "gap" for each gap
//             (label its kind: not recorded)
//   edge      where the recording starts (rec.tMin) when that is inside
//             the window, else null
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

// ------------------------------------------------------------------ //
// The Log's anchor: the row at the top, across a new listing
// ------------------------------------------------------------------ //
// Where the row at the top of the Log, topRow {seg, seq}, is once the rows
// (KleinRecording.logRows) are listed again after new records, eviction or
// a new filter: its index, which the Log keeps at the top, or null when it
// is no longer listed. The Log then shows its top, the dropped line
// included: eviction goes oldest first, so a dropped row took every row
// above it.
function anchorAfter(rows, topRow) {
    const index = rows.indexOf(topRow.seg, topRow.seq);
    const row = rows.at(index);
    return row && row.seg === topRow.seg && row.seq === topRow.seq ? index : null;
}

// ------------------------------------------------------------------ //
// The canvas: card widths, first folds, the running path
// ------------------------------------------------------------------ //
// A card's horizontal parts (docs/ui-rules.md §3, "Node"): the 26 px status
// cap, the 12 px category glyph and their gaps put the name at 48; 10 px
// after it; never wider than 220.
const CARD = { nameX: 48, padRight: 10, maxWidth: 220 };
const ELLIPSIS = "\u2026";

// How wide the card for `name` is, by `measure` (text -> px, the card name's
// font): {width, label, truncated}. A name too long for the widest card
// keeps the longest start that fits beside an end ellipsis.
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

// What a folded card's pill says: +N for the N nodes it hides, written as
// every count is (format.js's formatCount, docs/ui-rules.md §9.5).
function foldCount(n) {
    return `+${formatCount(n)}`;
}

// A fold's ring (docs/ui-rules.md §3, "Fold toggle"): the most urgent
// status among the nodes it hides (uids; `status` {uid: {status, from}}),
// Failure, then Running, Success, Skipped; else Idle ("was X" counts as Idle).
const FOLD_ORDER = ["FAILURE", "RUNNING", "SUCCESS", "SKIPPED"];

function foldWorst(uids, status) {
    const seen = new Set(uids.map((uid) => status[uid]?.status));
    return FOLD_ORDER.find((s) => seen.has(s)) || "IDLE";
}

// What a folded card hides (docs/ui-rules.md §3, "Fold toggle"): every node
// under the layout node `node`, by `status` ({uid: {status, from}}): its
// ring (worst, foldWorst), whether one runs, and its tooltip: how many it
// hides, then the running frontier among them (a Running node with none
// Running below it) and the failed ones, by name in tree order, the first
// FOLD_NAMES of each.
const FOLD_NAMES = 4;

function foldSummary(node, status) {
    const inner = [], running = [], failed = [];
    // Whether n, or a node under it, is Running.
    function walk(n) {
        const s = status[n.uid]?.status || "IDLE";
        inner.push(n.uid);
        if (s === "FAILURE") failed.push(n.name);
        let below = false;
        for (const child of n.children || []) below = walk(child) || below;
        if (s === "RUNNING" && !below) running.push(n.name);
        return below || s === "RUNNING";
    }
    for (const child of node.children || []) walk(child);
    const names = (list) => list.slice(0, FOLD_NAMES).join(", ")
        + (list.length > FOLD_NAMES ? ` +${list.length - FOLD_NAMES} more` : "");
    const parts = [`+${inner.length} hidden`];
    if (running.length) parts.push(`running: ${names(running)}`);
    if (failed.length) parts.push(`failed: ${names(failed)}`);
    return { worst: foldWorst(inner, status), running: running.length > 0, title: parts.join(" · ") };
}

// A key lane's step heights (the Timeline): when every value it holds
// (null for unset aside) is a finite number, each value's level from 0
// (the least) to 1 (the most), 0.5 for all equal, null where unset; else
// null (a flat line).
function keyLevels(values) {
    const set = values.filter((v) => v !== null);
    if (!set.length || !set.every((v) => typeof v === "number" && Number.isFinite(v))) return null;
    const lo = Math.min(...set), hi = Math.max(...set);
    return values.map((v) => (v === null ? null : hi > lo ? (v - lo) / (hi - lo) : 0.5));
}

// The horizontal layout's columns, one per depth (docs/ui-rules.md §3,
// "Fold toggle"): a column is as wide as its widest card and COLUMN.gap
// from the next, room for a toggle beside any card; wider where a folded
// card's +N pill, its stub COLUMN.stub long from the card's right edge,
// would otherwise come within COLUMN.clear of the next column.
const COLUMN = { gap: 48, stub: 8, clear: 4 };

// Each column's left edge, from the cards shown: [{depth, width, pill}],
// `pill` the width of a folded card's pill (else 0).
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

// Names stay readable at 11 px of their 14: the smallest fit scale at which
// a new tree opens with nothing folded.
const READABLE_FIT = 11 / 14;

// Each node of a layout tree, in tree order.
function eachLayoutNode(node, fn) {
    fn(node);
    for (const child of node.children || []) eachLayoutNode(child, fn);
}

// Whether a SubTree card sits somewhere below node.
function hasSubtreeBelow(node) {
    return (node.children || []).some((c) => c.is_subtree_root || hasSubtreeBelow(c));
}

// The ids of the cards a new tree opens folded, from its layout `tree`, the
// scale at which the whole unfolded tree just fits the canvas (`fit`) and
// the `orientation`: none when that keeps names readable; otherwise every
// SubTree card, nested ones included, or in the horizontal layout only the
// innermost ones, so the canvas isn't left mostly empty.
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

// The running path at a moment (docs/ui-rules.md §3, "Edge"): `edges`, the
// ids of the cards shown whose incoming edge is lit (the node is Running;
// the root has no edge), and `stubs`, the folded cards shown whose stub into
// their +N is lit (a Running node hides inside). `status` is {uid: {status,
// from}} (a "was Running" is not Running), `folded` the ids of the folded
// nodes. Both in tree order.
function runningPath(tree, status, folded) {
    const isFolded = new Set(folded);
    const running = (node) => status[node.uid]?.status === "RUNNING";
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

// V, "What ran" (docs/ui-rules.md §6): the ids of the containers to fold
// so that the nodes in `ran` (uids, KleinRecording.ranIn's) and their
// ancestors are open and every other container is folded, nested ones too.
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

// A search on the canvas (docs/ui-rules.md §3, "Fold toggle"): the ids of
// the nodes with a match below them, from the matched uids. A folded card
// among them hides matches: it keeps full strength and underlines its +N.
function matchesBelow(tree, uids) {
    const hits = new Set(uids);
    const out = new Set();
    (function walk(node) {
        let below = false;
        for (const child of node.children || []) below = walk(child) || below;
        if (below) out.add(node.id);
        return below || hits.has(node.uid);
    })(tree);
    return out;
}

// ------------------------------------------------------------------ //
// Failures: the one the cursor is on, and where Shift+arrows go
// ------------------------------------------------------------------ //
// A failure (KleinRecording.failures) against the cursor's position, in
// (segment, seq) order: negative before it, 0 on it.
function againstCursor(f, pos) {
    return f.segId - pos.seg || f.seq - pos.seq;
}

// The index in fails of the failure the cursor is on, or -1: the strips
// emphasise its pin only there, so it clears once the cursor moves off it.
function failureAt(fails, pos) {
    if (!pos || pos.live) return -1;
    return fails.findIndex((f) => againstCursor(f, pos) === 0);
}

// The failure Shift+← (dir -1) or Shift+→ (1) goes to from pos, or null.
// Live, every failure lies before the cursor.
function failureStep(fails, pos, dir) {
    if (!pos) return null;
    if (pos.live) return dir < 0 ? fails.at(-1) ?? null : null;
    if (dir < 0) return fails.findLast((f) => againstCursor(f, pos) < 0) ?? null;
    return fails.find((f) => againstCursor(f, pos) > 0) ?? null;
}

// How far to move the span [a, b] so it lies in [lo, hi] (0 when it does),
// or to centre it there when it can't fit: the camera's least pan that
// brings a card into view, one axis at a time.
function shortfall(a, b, lo, hi) {
    if (b - a > hi - lo) return (lo + hi - a - b) / 2;
    if (a < lo) return lo - a;
    return b > hi ? hi - b : 0;
}

// ------------------------------------------------------------------ //
// The inspector: a node's ports with what they point at
// ------------------------------------------------------------------ //
// Whether a port's value names one blackboard entry: a {key} pointer (outer
// spaces allowed), or {=} / = for the port's own name (BT.CPP's
// isBlackboardPointer and getRemappedKey, as klein/layout.py reads them).
function isPointer(text) {
    const t = text.trim();
    return t === "=" || (t.length >= 3 && t[0] === "{" && t.at(-1) === "}");
}

// A node's ports for the inspector, in the order written: [{port, text, ref,
// has, value}]. `text` is the port's value as written; `ref`, {board, key},
// the entry a pointer reaches, by the node's binding for that port (so a key
// remapped into a subtree reads the board it lives on), or null for a
// literal or a script; `has` whether `boards` (KleinView.boardsAt, or null)
// holds that entry, and `value` its value (else null).
function portValues(node, boards) {
    return Object.entries(node.ports || {}).map(([port, text]) => {
        const binding = isPointer(text) && (node.bindings || []).find((b) => b.port === port);
        const ref = binding ? { board: binding.board, key: binding.key } : null;
        const entries = ref && boards?.[ref.board];
        const has = Boolean(entries) && Object.hasOwn(entries, ref.key);
        return { port, text, ref, has, value: has ? entries[ref.key] : null };
    });
}

// ------------------------------------------------------------------ //
// The inspector: a node's or a key's activity over the window
// ------------------------------------------------------------------ //
// The most records a window's marks are drawn for (the Timeline's bars, the
// inspector's strip), so that drawing them stays well inside a frame's
// budget (docs/testing.md).
const MAX_WINDOW_RECORDS = 20_000;
const { RUNNING, SUCCESS, FAILURE, IDLE_TRANSITION, isOutcome } = R;
const WORDS = ["Idle", "Running", "Success", "Failure", "Skipped"];

// What the inspector's facts line says of a node (docs/ui-rules.md §3,
// "Inspector"), from `recent`: its last changes up to the cursor, oldest
// first, each {t0, status} (the status byte it set, 10 + X for Idle after
// X), at most three, behind {t0: null, status} for the kept start's state
// when there are fewer; `ivs`, its intervals over the window, a list per
// segment (KleinRecording.intervalsAll; treeIntervals), or null; t the
// cursor's time and origin the session's start. {lead, ok, bad}:
//   lead     Running: "Running 2.3 s"; an outcome: "Failure after 400 ms"
//            when it ran before it, else the word; Idle: "Last run 1.1 s ·
//            at 2:20.0" (the last run's length and end), "Last run at
//            2:20.0" with its length unknown (one tick, or begun before the
//            kept records), "Was Success" with no run kept, "Not run"
//   ok, bad  the Successes and Failures it entered in the window up to t
//            (a segment's first interval is the state it began in; null
//            without ivs)
function nodeFacts(recent, ivs, t, origin) {
    const entered = (list, status) => list.filter((iv, i) => i > 0 && iv.t0 <= t && iv.status === status);
    const count = (status) => (ivs ? ivs.flatMap((list) => entered(list, status)).length : null);
    return { lead: nodeLead(recent, t, origin), ok: count(SUCCESS), bad: count(FAILURE) };
}

function nodeLead(recent, t, origin) {
    const [cur, prev, prev2] = [...recent].reverse();
    const since = (iv, end) => (iv.t0 === null ? null : end - iv.t0);
    if (cur.status === RUNNING) return cur.t0 === null ? "Running" : `Running ${dur(t - cur.t0)}`;
    if (isOutcome(cur.status)) {
        const ran = prev?.status === RUNNING ? since(prev, cur.t0) : null;
        return WORDS[cur.status] + (ran === null ? "" : ` after ${dur(ran)}`);
    }
    let run = null;
    if (prev?.status === RUNNING) run = { end: cur.t0, length: since(prev, cur.t0) };
    else if (prev && isOutcome(prev.status) && prev.t0 !== null) {
        run = { end: prev.t0, length: prev2?.status === RUNNING ? since(prev2, prev.t0) : null };
    }
    if (!run) return cur.status === 0 ? "Not run" : `Was ${WORDS[cur.status - IDLE_TRANSITION]}`;
    const at = `at ${elapsed(run.end - origin)}`;
    return run.length === null ? `Last run ${at}` : `Last run ${dur(run.length)} · ${at}`;
}

// A node's last changes up to the cursor seq in seg, for nodeFacts.
function recentChanges(seg, uid, seq) {
    const out = [];
    let c = seq + 1;
    while (out.length < 3 && (c = R.nodeChange(seg, uid, c, -1)) !== null) {
        out.unshift({ t0: R.timeAtSeq(seg, c), status: R.stateAtSeq(seg, c)[uid] });
    }
    if (out.length < 3) out.unshift({ t0: null, status: R.stateAtSeq(seg, seg.startSeq)[uid] });
    return out;
}

// A node's intervals over the window [t0, t1] in each segment of seg's tree
// the window overlaps, oldest first, a list per segment: its Timeline row
// joins them (a resume after an outage is the same tree; timelineWindow).
function treeIntervals(rec, seg, uid, t0, t1) {
    const out = [];
    rec.segments.forEach((s, i) => {
        const end = segmentEnd(rec, i);
        if (end < t0 || s.tBegin > t1 || !R.sameTree(s, seg)) return;
        out.push(R.intervalsAll(s, [uid], t0, Math.min(t1, end))[uid]);
    });
    return out;
}

// A node's activity for the inspector, the cursor at pos ({seg, seq, t})
// and the window [t0, t1]: {marks, facts}, its timelineMarks over the
// window, every segment of the cursor's tree joined as its Timeline row
// joins them (null with more than maxRecords records in the window), and
// nodeFacts.
function nodeActivity(rec, pos, uid, t0, t1, maxRecords = MAX_WINDOW_RECORDS) {
    const seg = rec.segment(pos.seg);
    const ivs = R.countIn(rec, [t0, t1])[0] <= maxRecords ? treeIntervals(rec, seg, uid, t0, t1) : null;
    let marks = null;
    for (const list of ivs || []) {
        const m = R.timelineMarks(list);
        if (!marks) marks = m;
        else for (const k of Object.keys(m)) marks[k].push(...m[k]);
    }
    return { marks, facts: nodeFacts(recentChanges(seg, uid, pos.seq), ivs, pos.t, rec.tOrigin) };
}

// What the facts line says of a key: {lead, count}, "Changed at 2:20.0"
// (its last change at or before the cursor, tChange) or "Unchanged", and
// its changes in the window, "23 changes" ("" for none).
function keyFacts(tChange, count, origin) {
    return { lead: tChange === null ? "Unchanged" : `Changed at ${elapsed(tChange - origin)}`,
             count: count ? `${formatCount(count)} change${count === 1 ? "" : "s"}` : "" };
}

// A key's activity for the inspector, the cursor at pos and the window
// [t0, t1]: {lane, end, facts}, its keyLane in the cursor's segment's
// blackboard track over the window, the time shown at the head (where the
// lane ends) and keyFacts.
function keyActivity(rec, pos, board, key, t0, t1) {
    const track = rec.segment(pos.seg).bb;
    const lane = R.keyLane(track, board, key, t0, t1);
    return { lane, end: Math.min(t1, C.headTime(rec)),
             facts: keyFacts(R.bbChange(track, board, key, pos.t).tChange, lane.changes.length, rec.tOrigin) };
}

// The kind of strip a key's values draw (lanes.js keyStrip): "number" when
// every value set is a finite number (keyLevels), "object" when one is an
// object or an array, else "enum" (strings, booleans, nothing set).
function keyKind(values) {
    if (keyLevels(values)) return "number";
    return values.some((v) => v !== null && typeof v === "object") ? "object" : "enum";
}

// The cursor flag (docs/ui-rules.md §7.3), w px wide, for a cursor x px
// along a row width px wide: {left, side}, its left edge on the cursor and
// running right ("right"), or where that would pass the row's end, flipped
// to end on it ("left"); never past either end.
function flagPlace(x, w, width) {
    const flip = x - 1 + w > width;
    const left = flip ? x + 1 - w : x - 1;
    return { left: Math.min(Math.max(left, 0), Math.max(0, width - w)), side: flip ? "left" : "right" };
}

export {
    frame, panel, boardsAt, portValues, rowMarks, marksAgeOut, timelineWindow, anchorAfter,
    cardGeometry, foldCount, columnLefts, defaultFolds, runningPath, shortfall, CARD, COLUMN,
    foldsToRan, matchesBelow, failureAt, failureStep, foldWorst, foldSummary, keyLevels, flagPlace,
    nodeFacts, nodeActivity, keyFacts, keyActivity, keyKind, MAX_WINDOW_RECORDS,
};

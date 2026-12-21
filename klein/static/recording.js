// recording.js — the browser's mirror of the gateway's Recording.
//
// klein streams its recording over the WebSocket (klein/streaming.py): a
// backfill on connect, then every change. A Store ingests those messages and
// holds the same segments, chunks, keyframes, seqs and blackboard history as
// klein/recording.py, so everything a past moment needs (state, blackboard,
// log rows, timeline bars) is computed here and scrubbing never asks the
// gateway anything. The query functions mirror the Python ones exactly; the
// vectors tests/make_vectors/ builds from Python are checked against this
// file under gjs.
//
// No DOM and no d3: plain functions over plain data, so it runs under gjs.
// See docs/architecture.md, "Browser model".

import { nameFilter } from "./search.js";

// Groot2 status bytes, as in klein/groot2_protocol.py.
const IDLE = 0, RUNNING = 1, SUCCESS = 2, FAILURE = 3, SKIPPED = 4;
const IDLE_TRANSITION = 10;
const STATUS_NAMES = ["IDLE", "RUNNING", "SUCCESS", "FAILURE", "SKIPPED"];

// An outcome: the status a finished tick leaves.
function isOutcome(status) {
    return status === SUCCESS || status === FAILURE || status === SKIPPED;
}

// The binary records frame (klein/streaming.py), little-endian.
const RECORDS_CHUNK_START = 1;
const RECORDS_APPEND = 2;
const RECORDS_HEADER_SIZE = 23;     // u8 kind, u32 seg, u32 seq0, u32 first seq, i64 base, u16 keyframe len
const RECORD_SIZE = 9;              // u48 offset from base, u16 uid, u8 status

const REMOVED = undefined;          // a blackboard removal; JSON values are never undefined

// ------------------------------------------------------------------ //
// State encoding
// ------------------------------------------------------------------ //
// The publisher's callback rule: IDLE is stored as 10 + the previous live status.
// An IDLE on a node already idle changes nothing (see apply_transition in
// recording.py: arming replays records the baseline already holds).
function applyTransition(state, uid, status) {
    if (status === IDLE) {
        const current = state[uid];
        if (current > 0 && current < IDLE_TRANSITION) state[uid] = IDLE_TRANSITION + current;
    } else {
        state[uid] = status;
    }
}

function decodeStatus(value) {
    if (value >= IDLE_TRANSITION) {
        const previous = STATUS_NAMES[value - IDLE_TRANSITION];
        return previous === undefined ? ["UNKNOWN", null] : ["IDLE", previous];
    }
    return [STATUS_NAMES[value] || "UNKNOWN", null];
}

// {uid: {status, from}} for uids: the shape groot2_protocol.parse_status sends.
function decodeState(state, uids) {
    const out = {};
    for (const uid of uids) {
        const [status, from] = decodeStatus(state[uid]);
        out[uid] = { status, from };
    }
    return out;
}

// The number of a[lo..hi) that are <= x, a sorted (by key(i)).
function bisectRight(hi, x, key) {
    let lo = 0;
    while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (key(mid) <= x) lo = mid + 1;
        else hi = mid;
    }
    return lo;
}

// ------------------------------------------------------------------ //
// Chunks, segments, blackboard tracks, recordings
// ------------------------------------------------------------------ //
class Chunk {
    constructor(seq0, keyframe) {
        this.seq0 = seq0;
        this.keyframe = keyframe;           // Uint8Array: the state before the first record
        this.length = 0;
        this.ts = new Float64Array(64);     // absolute µs: exact in a double
        this.uid = new Uint16Array(64);
        this.status = new Uint8Array(64);
    }

    push(t, uid, status) {
        if (this.length === this.ts.length) {
            for (const name of ["ts", "uid", "status"]) {
                const grown = new this[name].constructor(this.length * 2);
                grown.set(this[name]);
                this[name] = grown;
            }
        }
        this.ts[this.length] = t;
        this.uid[this.length] = uid;
        this.status[this.length] = status;
        this.length++;
    }
}

// JSON with object keys sorted: equal values compare equal.
function sortedJson(value) {
    return JSON.stringify(value, (key, v) => (v && typeof v === "object" && !Array.isArray(v)
        ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, v[k]])) : v));
}

// Per-key blackboard changes of one segment, as BlackboardTrack in recording.py.
class BlackboardTrack {
    constructor() { this.clear(); }

    clear() {
        this.tStart = null;
        this.tLast = null;                  // the newest sample added
        this.boards = new Map();            // board -> time first seen, in that order
        this.keys = new Map();              // "board\0key" -> {board, key, ts: [], values: []}
    }

    add(t, changes, removed, boards) {
        if (this.tStart === null) this.tStart = t;
        this.tLast = t;
        for (const board of boards) if (!this.boards.has(board)) this.boards.set(board, t);
        const put = (board, key, value) => {
            const name = board + "\0" + key;
            let entry = this.keys.get(name);
            if (!entry) this.keys.set(name, entry = { board, key, ts: [], values: [] });
            entry.ts.push(t);
            entry.values.push(value);
        };
        for (const [board, key, value] of changes) put(board, key, value);
        for (const [board, key] of removed) put(board, key, REMOVED);
    }

    // One whole {board: {key: value}} sample, diffed against the newest
    // values as recording.py's add does: a key missing from a board in the
    // sample is removed; a board missing from it keeps its keys.
    addBoards(t, boards) {
        const changes = [], removed = [];
        for (const [board, entries] of Object.entries(boards)) {
            for (const [key, value] of Object.entries(entries)) {
                const entry = this.keys.get(board + "\0" + key);
                const last = entry ? entry.values[entry.values.length - 1] : REMOVED;
                if (last === REMOVED || sortedJson(last) !== sortedJson(value)) {
                    changes.push([board, key, value]);
                }
            }
        }
        for (const { board, key, values } of this.keys.values()) {
            if (board in boards && !(key in boards[board]) && values[values.length - 1] !== REMOVED) {
                removed.push([board, key]);
            }
        }
        this.add(t, changes, removed, Object.keys(boards));
    }

    at(t) {
        if (this.tStart === null || t < this.tStart) return null;
        const out = {};
        for (const [board, seen] of this.boards) if (seen <= t) out[board] = {};
        for (const { board, key, ts, values } of this.keys.values()) {
            const i = bisectRight(ts.length, t, (j) => ts[j]) - 1;
            if (i >= 0 && values[i] !== REMOVED) out[board][key] = values[i];
        }
        return out;
    }

    // Python's evict_before: drop changes older than t, keeping per key the
    // latest one at or before t.
    evictBefore(t) {
        if (this.tStart === null || t < this.tStart) return;
        this.tStart = t;
        for (const [name, entry] of this.keys) {
            let i = bisectRight(entry.ts.length, t, (j) => entry.ts[j]) - 1;
            if (i >= 0 && entry.values[i] === REMOVED) i++;
            if (i > 0) {
                entry.ts.splice(0, i);
                entry.values.splice(0, i);
            }
            if (entry.ts.length === 0) this.keys.delete(name);
        }
    }
}

class Segment {
    constructor(msg, layout) {
        this.id = msg.seg;
        this.layoutId = msg.layout_id;
        this.layout = layout;               // shared with the previous segment of the same tree
        this.uids = msg.uids;
        this.tBegin = msg.t_begin;
        this.tEnd = null;
        this.tStart = msg.t_begin;          // moved up by eviction
        this.headSeq = msg.start_seq;
        this.state = Uint8Array.from(msg.state);    // the state at the head
        this.chunks = [];
        this.bb = new BlackboardTrack();
        this.bbDropped = false;             // eviction has cut its blackboard history
        // The root's runs (runNumber): when each kept one started (its
        // record entering RUNNING), and how many came before them (dropped
        // by eviction, or in the tree run's earlier segments).
        this.rootUid = layout ? layout.uid ?? null : null;
        this.rootLast = null;               // the root's last status received
        this.runStarts = [];
        this.runsDropped = 0;
    }

    // The first retained seq (stateAtSeq answers from here to headSeq).
    get startSeq() {
        return this.chunks.length ? this.chunks[0].seq0 : this.headSeq;
    }
}

class Recording {
    constructor(msg) {
        this.source = msg.source;           // "robot", or "file" (an opened .btlog)
        this.name = msg.name;
        this.keepUs = msg.keep_us;
        // The session's start, which elapsed times count from: eviction never
        // moves it. Null in a backfill before the first segment, which sets it.
        this.tOrigin = msg.t_origin ?? null;
        this.segments = [];
        this.gaps = [];                     // {tFrom, tTo, kind}
        this.head = null;
        this.bytes = null;
        this.capped = [];
        this.backfillDone = false;
    }

    get tMin() {
        return this.segments.length ? this.segments[0].tStart : null;
    }

    segment(id) {
        return this.segments.find((s) => s.id === id) || null;
    }
}

// ------------------------------------------------------------------ //
// Store: ingests the gateway's recording messages
// ------------------------------------------------------------------ //
class Store {
    constructor() {
        this.recording = null;              // the one recording klein streams, once it said so
    }

    // A (re)connect: the old copy goes. A gateway that records sends its
    // backfill next; one that doesn't (--record-buffer 0) sends none.
    reset() {
        this.recording = null;
    }

    // One WebSocket message: a parsed text frame or a binary ArrayBuffer.
    // Returns true when it was a recording message (and so consumed).
    ingest(msg) {
        if (msg instanceof ArrayBuffer) {
            if (this.recording) ingestRecords(this.recording, msg);
            return true;
        }
        if (msg.type === "rec") {           // a (re)connect: rebuild from scratch
            this.recording = new Recording(msg);
            return true;
        }
        const handler = INGEST[msg.type];
        if (!handler) return false;
        if (this.recording) handler(this.recording, msg);
        return true;
    }
}

// One binary records frame into rec.
function ingestRecords(rec, buffer) {
    const view = new DataView(buffer);
    const kind = view.getUint8(0);
    const seg = rec.segment(view.getUint32(1, true));
    if (!seg) return;
    const seq0 = view.getUint32(5, true);
    const base = Number(view.getBigInt64(13, true));
    const keyframeLength = view.getUint16(21, true);
    let at = RECORDS_HEADER_SIZE;
    let chunk;
    if (kind === RECORDS_CHUNK_START) {
        chunk = new Chunk(seq0, new Uint8Array(buffer.slice(at, at + keyframeLength)));
        seg.chunks.push(chunk);
    } else {
        chunk = seg.chunks[seg.chunks.length - 1];
    }
    at += keyframeLength;
    const n = view.getUint32(at, true);
    at += 4;
    for (let i = 0; i < n; i++, at += RECORD_SIZE) {
        const offset = view.getUint32(at, true) + view.getUint16(at + 4, true) * 2 ** 32;
        const uid = view.getUint16(at + 6, true);
        const status = view.getUint8(at + 8);
        chunk.push(base + offset, uid, status);
        applyTransition(seg.state, uid, status);
        if (uid === seg.rootUid) noteRoot(seg, base + offset, status);
    }
    seg.headSeq += n;
}

// A root record: a new run when it enters RUNNING (runNumber).
function noteRoot(seg, t, status) {
    if (status === RUNNING && seg.rootLast !== RUNNING) seg.runStarts.push(t);
    seg.rootLast = status;
}

// After eviction dropped a segment's leading chunks: its runs that started
// before the oldest kept record are counted, not kept.
function dropRuns(seg) {
    const first = seg.chunks.length && seg.chunks[0].length ? seg.chunks[0].ts[0] : Infinity;
    const n = bisectRight(seg.runStarts.length, first - 1, (j) => seg.runStarts[j]);
    if (!n) return;
    seg.runStarts.splice(0, n);
    seg.runsDropped += n;
}

const INGEST = {
    segment(rec, msg) {
        const previous = rec.segments[rec.segments.length - 1];
        const layout = "layout" in msg ? msg.layout : previous.layout;
        const seg = new Segment(msg, layout);
        // A same-tree restart or resume goes on counting its tree run's runs.
        if (previous && sameTree(previous, seg)) {
            seg.runsDropped = previous.runsDropped + previous.runStarts.length;
        }
        if (seg.rootUid !== null) seg.rootLast = seg.state[seg.rootUid];
        rec.segments.push(seg);
        if (rec.tOrigin === null) rec.tOrigin = msg.t_begin;
    },
    segment_end(rec, msg) {
        const seg = rec.segment(msg.seg);
        if (seg) seg.tEnd = msg.t_end;
    },
    gap(rec, msg) {
        rec.gaps.push({ tFrom: msg.t_from, tTo: msg.t_to, kind: msg.kind });
    },
    bb(rec, msg) {
        const seg = rec.segment(msg.seg);
        if (seg) seg.bb.add(msg.t, msg.changes, msg.removed, msg.boards);
    },
    head(rec, msg) {
        rec.head = msg.t;
        rec.bytes = msg.bytes;              // [transitions, blackboard], for the recorder
        rec.capped = msg.capped;            // histories a size cap has cut short
    },
    // Drop what the gateway dropped: whole segments, leading chunks, old
    // blackboard changes. The frame says what is left; nothing is recomputed.
    evict(rec, msg) {
        const kept = new Map(msg.segments.map((s) => [s[0], s]));
        rec.segments = rec.segments.filter((seg) => kept.has(seg.id));
        for (const seg of rec.segments) {
            const [, startSeq, tStart, bbStart] = kept.get(seg.id);
            while (seg.chunks.length && seg.chunks[0].seq0 < startSeq) seg.chunks.shift();
            dropRuns(seg);
            seg.tStart = tStart;
            const bbBefore = seg.bb.tStart;
            if (bbStart === null) seg.bb.clear();
            else seg.bb.evictBefore(bbStart);
            if (bbBefore !== null && seg.bb.tStart !== bbBefore) seg.bbDropped = true;
        }
        rec.gaps = rec.gaps.filter((gap) => msg.t_min !== null && gap.tTo >= msg.t_min);
    },
    backfill_done(rec) {
        rec.backfillDone = true;
    },
};

// ------------------------------------------------------------------ //
// Queries (mirroring Segment / BlackboardTrack in recording.py)
// ------------------------------------------------------------------ //
// The index of the chunk holding seq (startSeq <= seq < headSeq), and the chunk.
function chunkIndex(seg, seq) {
    return Math.max(0, bisectRight(seg.chunks.length, seq, (j) => seg.chunks[j].seq0) - 1);
}

function chunkOf(seg, seq) {
    return seg.chunks[chunkIndex(seg, seq)];
}

// The state after the first seq records, or null if evicted.
function stateAtSeq(seg, seq) {
    if (seq < seg.startSeq) return null;
    if (seq >= seg.headSeq) return seg.state.slice();
    const chunk = chunkOf(seg, seq);
    const state = chunk.keyframe.slice();
    for (let i = 0; i < seq - chunk.seq0; i++) applyTransition(state, chunk.uid[i], chunk.status[i]);
    return state;
}

// The number of records with ts <= t (meaningful for t >= tStart).
function seqAtTime(seg, t) {
    const i = bisectRight(seg.chunks.length, t, (j) => seg.chunks[j].ts[0]);
    if (i === 0) return seg.startSeq;
    const chunk = seg.chunks[i - 1];
    return chunk.seq0 + bisectRight(chunk.length, t, (j) => chunk.ts[j]);
}

// The state once every record with ts <= t applied, or null if evicted.
function stateAt(seg, t) {
    if (t < seg.tStart) return null;
    return stateAtSeq(seg, seqAtTime(seg, t));
}

// The time the cursor at seq shows: its last applied record's, or tStart.
function timeAtSeq(seg, seq) {
    if (seq <= seg.startSeq) return seg.tStart;
    const chunk = chunkOf(seg, seq - 1);
    return chunk.ts[seq - 1 - chunk.seq0];
}

// [[seq, ts, uid, status]] for the retained seqs in [a, b) (the Log rows).
function recordsRange(seg, a, b) {
    const out = [];
    for (const chunk of seg.chunks) {
        const lo = Math.max(a, chunk.seq0) - chunk.seq0;
        const hi = Math.min(b, chunk.seq0 + chunk.length) - chunk.seq0;
        for (let i = lo; i < hi; i++) {
            out.push([chunk.seq0 + i, chunk.ts[i], chunk.uid[i], chunk.status[i]]);
        }
    }
    return out;
}

// [{t0, t1, status}]: uid's state byte over [t0, t1] (the Timeline bars), one
// entry per value it held, in order. A value held for no time (two records in
// one µs) is a zero-length entry. t0 is clamped to the retained start.
function intervals(seg, uid, t0, t1) {
    return intervalsAll(seg, [uid], t0, t1)[uid];
}

// {uid: intervals(seg, uid, t0, t1)} for every uid in uids, in one pass over
// the records: the Timeline asks for every node at once.
function intervalsAll(seg, uids, t0, t1) {
    t0 = Math.max(t0, seg.tStart);
    const out = {};
    if (t0 > t1) {
        for (const uid of uids) out[uid] = [];
        return out;
    }
    const state = stateAt(seg, t0);
    const start = {};
    for (const uid of uids) {
        out[uid] = [];
        start[uid] = t0;
    }
    const a = seqAtTime(seg, t0), b = seqAtTime(seg, t1);
    for (const chunk of seg.chunks) {
        const lo = Math.max(a, chunk.seq0) - chunk.seq0;
        const hi = Math.min(b, chunk.seq0 + chunk.length) - chunk.seq0;
        for (let i = lo; i < hi; i++) {
            const uid = chunk.uid[i];
            const value = state[uid];
            applyTransition(state, uid, chunk.status[i]);
            if (!(uid in out) || state[uid] === value) continue;
            out[uid].push({ t0: start[uid], t1: chunk.ts[i], status: value });
            start[uid] = chunk.ts[i];
        }
    }
    for (const uid of uids) out[uid].push({ t0: start[uid], t1, status: state[uid] });
    return out;
}

// A layout tree's name: the main tree's ID (the root node's name without one).
function treeName(layout) {
    return layout.root_tree_id || layout.name;
}

// fn(node) for every node of a d3 hierarchy, parents first, folded away or
// not: a folded node keeps its children in _children (tree.js).
function eachNode(root, fn) {
    (function walk(node) {
        fn(node);
        for (const child of node.children || node._children || []) walk(child);
    })(root);
}

// The first node of a tree (a layout, a shown tree or a d3 hierarchy) that
// passes `test`, parents first; null for none, or no tree.
function findNode(root, test) {
    let found = null;
    if (root) eachNode(root, (node) => { if (found === null && test(node)) found = node; });
    return found;
}

// The ids of a shown tree's folded nodes (focus.js's shown, `folded` on
// each node; null: none), in tree order: the one fold set the canvas, the
// Timeline's rows and the tree map draw.
function foldedIds(tree) {
    const ids = [];
    if (tree) eachNode(tree, (node) => { if (node.folded) ids.push(node.id); });
    return ids;
}

// What the Timeline draws for one node's intervals:
//   bars     [{t0, t1, end}]  one per RUNNING interval; end is the outcome
//                             (2 SUCCESS, 3 FAILURE, 4 SKIPPED) that ended it,
//                             or null (still running, or halted to IDLE)
//   marks    [{t, status}]    an outcome reached without RUNNING first: the
//                             node finished in the tick it started
//   failures [t]              every FAILURE it entered (a section header's marks)
//   changes  [t]              every change of its state (a folded row's marks)
// The first interval's value was set before the window, so it is no change.
function timelineMarks(ivs) {
    const out = { bars: [], marks: [], failures: [], changes: [] };
    ivs.forEach((iv, i) => {
        const next = ivs[i + 1];
        if (iv.status === RUNNING) {
            const end = next && isOutcome(next.status) ? next.status : null;
            out.bars.push({ t0: iv.t0, t1: iv.t1, end });
        }
        if (i === 0) return;
        out.changes.push(iv.t0);
        if (iv.status === FAILURE) out.failures.push(iv.t0);
        if (isOutcome(iv.status) && ivs[i - 1].status !== RUNNING) {
            out.marks.push({ t: iv.t0, status: iv.status });
        }
    });
    return out;
}

// The number of the root's run going on at time t in seg (the runs that
// started at or before t), counted over its tree run (treeRuns: a restart or
// a resume goes on counting) from the first one this page received:
// eviction drops kept runs but not their count. 0 before the first. The
// Timeline labels its run bands with it.
function runNumber(seg, t) {
    return seg.runsDropped + bisectRight(seg.runStarts.length, t, (j) => seg.runStarts[j]);
}

// The Timeline's rows for a shown tree (focus.js's shown: `folded` and
// `below` on every node, a pill for each run of hidden siblings): one
// section per subtree, in tree order. The root opens the main tree's
// section and every SubTree node a section of its own; a section is its
// header node's row followed by the rows below it, nested sections
// included where they occur; each row is named after its node, the root's
// too (not the tree's ID). Each item:
//   {id, uid, name, type, category, depth, tint, section, count,
//    expandable, folded, hidden, inner, context, items}
// depth is the tree depth, tint the subtree nesting (0 main tree, as the
// canvas fills); count the items below it (a pill one, as `below`); inner
// the uids below it, a pill's included; hidden the shown tree's count a
// folded row's +N says (its `below`), else 0. A folded node hides what is
// below it. A pill is a row of its own:
//   {id, pill: true, uid: null, names, depth, tint, section: false, count: 0,
//    expandable: false, folded: false, hidden (its count), inner (its uids),
//    context: false, items: []}
// A filter (`query`, the search field's) keeps the nodes whose name or
// subtree name matches it (search.js's nameFilter), as the Log does,
// folded or not, and no pill (the Log lists no hidden node); a section
// kept only for what it holds is `context`. Null when nothing matches.
// `keys` ({board: [key, …]}) lists blackboard keys as rows of their own,
// first under the node that opens their board (its `board`), one level
// deeper: {id, key, board, depth, tint, uid: null, context: false, items}.
// A fold of that node hides them; a filter keeps those whose key name
// matches.
function timelineSections(tree, query = "", keys = {}) {
    const filter = nameFilter(query);
    const matches = (name, subtree) => !filter || filter(name, subtree);
    function walk(node, depth, tint, subtree, shown) {
        if (node.pill) return pillItem(node, depth, Math.min(tint, 3), shown && !filter);
        if (node.is_subtree_root) {
            subtree = node.name;
            tint++;
        }
        const children = node.children || [];
        const isFolded = Boolean(node.folded) && children.length > 0;
        const open = shown && !isFolded;        // the rows below it are shown
        const kids = children.map((c) => walk(c, depth + 1, tint, subtree, open));
        const { count, inner } = below(kids);
        const item = {
            id: node.id, uid: node.uid === undefined ? null : node.uid, name: node.name,
            type: node.type, category: node.category, depth,
            tint: Math.min(tint, 3), section: depth === 0 || Boolean(node.is_subtree_root),
            count, expandable: children.length > 0, folded: isFolded,
            hidden: isFolded ? node.below : 0, inner, context: false, items: [],
            keep: matches(node.name, subtree) && (shown || Boolean(filter)),
            // What follows this node's row: its keys and the rows below it,
            // unless a fold hides them (a filter lists them anyway).
            flat: [...keyRows(node, keys[node.board], depth + 1, Math.min(tint, 3), open, filter),
                   ...(filter || open ? flatten(kids) : [])],
        };
        return item.section ? closeSection(item) : item;
    }
    const root = walk(tree, 0, 0, treeName(tree), true);
    return root.keep ? strip(root) : null;
}

// A pill's row (timelineSections), listed where its nodes would be.
function pillItem(node, depth, tint, keep) {
    return {
        id: node.id, pill: true, uid: null, names: node.names, depth, tint, section: false, count: 0,
        expandable: false, folded: false, hidden: node.count, inner: node.uids, context: false,
        items: [], keep, flat: [],
    };
}

// The key rows under a node opening a board (timelineSections): every key
// while the node's rows below are shown, else (filtered) the matching ones.
function keyRows(node, names, depth, tint, open, filter) {
    return (names || []).filter((key) => (filter ? filter(key, "") : open)).map((key) => ({
        id: `${node.id}#${key}`, key, board: node.board, depth, tint, uid: null, context: false,
        items: [], keep: true, flat: [],
    }));
}

// What a node's children hold below it: count, the items (a pill one);
// inner, their uids (a pill's), in tree order.
function below(kids) {
    const inner = [];
    let count = 0;
    for (const k of kids) {
        count += 1 + k.count;
        if (k.uid !== null) inner.push(k.uid);
        inner.push(...k.inner);
    }
    return { count, inner };
}

// The rows below a node, flattened in tree order: each kept child's row,
// then what follows it (a section's rows are inside it, closeSection).
function flatten(kids) {
    const out = [];
    for (const k of kids) {
        if (k.keep) out.push(k);
        out.push(...k.flat);
    }
    return out;
}

// A section's header holds the rows below it as its items, so in its
// parent's section nothing follows it. Kept only for what it holds, it is
// context (and kept).
function closeSection(item) {
    item.items = item.flat;
    item.flat = [];
    if (!item.keep && item.items.length) {
        item.context = true;
        item.keep = true;
    }
    return item;
}

// Drop timelineSections' working fields.
function strip(item) {
    const { keep, flat, ...rest } = item;
    rest.items = item.items.map(strip);
    return rest;
}

// {board: {key: value}} as of time t, or null before the blackboard's start.
function bbAt(seg, t) {
    return seg.bb.at(t);
}

// How one key of a BlackboardTrack last changed as of time t: {tChange, recent}.
//   tChange  its last change at or before t, or null. A value at or before
//            the track's start (the first sample, or eviction's base) is
//            where the history begins, not a change.
//   recent   the changes in (t - BB_RECENT, t]: many means streaming.
const BB_RECENT = 3e6;              // µs

function bbChange(track, board, key, t) {
    const entry = track.keys.get(board + "\0" + key);
    const out = { tChange: null, recent: 0 };
    if (!entry || track.tStart === null) return out;
    const { ts } = entry;
    const i = bisectRight(ts.length, t, (j) => ts[j]) - 1;
    if (i < 0 || ts[i] <= track.tStart) return out;
    out.tChange = ts[i];
    const from = Math.max(t - BB_RECENT, track.tStart);
    out.recent = i + 1 - bisectRight(ts.length, from, (j) => ts[j]);
    return out;
}

// The time of one key's previous (dir < 0) or next (dir > 0) change in a
// BlackboardTrack from time t: its last change before t, or its first
// after it, as bbChange counts changes (the track's start is none); null
// with none that way. The [ and ] keys' step for a selected key.
function keyChange(track, board, key, t, dir) {
    const entry = track.keys.get(board + "\0" + key);
    if (!entry || track.tStart === null) return null;
    const { ts } = entry;
    if (dir < 0) {
        const i = bisectRight(ts.length, t - 1, (j) => ts[j]) - 1;      // whole µs
        return i >= 0 && ts[i] > track.tStart ? ts[i] : null;
    }
    const i = bisectRight(ts.length, Math.max(t, track.tStart), (j) => ts[j]);
    return i < ts.length ? ts[i] : null;
}

// One key's lane in the Timeline over the window (t0, t1] of a
// BlackboardTrack: {start, from, changes}. start is its value from `from`:
// t0, or the track's start when the window opens before it (its first
// value is drawn from there, not counted as a change); null is unset, or
// before the track's start. changes [{t, value}] each change inside the
// window as bbChange counts changes (the track's start is none), a removal
// as value null.
function keyLane(track, board, key, t0, t1) {
    const entry = track.keys.get(board + "\0" + key);
    const tStart = track.tStart;
    const from = tStart !== null && t0 < tStart && tStart <= t1 ? tStart : t0;
    const out = { start: null, from, changes: [] };
    if (!entry || tStart === null) return out;
    const { ts, values } = entry;
    const value = (i) => (values[i] === REMOVED ? null : values[i]);
    const i0 = bisectRight(ts.length, t0, (j) => ts[j]);
    const iFrom = bisectRight(ts.length, from, (j) => ts[j]);
    if (iFrom > 0 && from >= tStart) out.start = value(iFrom - 1);
    const i1 = bisectRight(ts.length, t1, (j) => ts[j]);
    for (let i = i0; i < i1; i++) {
        if (ts[i] > track.tStart) out.changes.push({ t: ts[i], value: value(i) });
    }
    return out;
}

// ------------------------------------------------------------------ //
// Log rows: one per retained record, optionally filtered by name
// ------------------------------------------------------------------ //
// uid -> {name, subtree} for one layout tree. A node's subtree is the nearest
// SubTree node at or above it (a SubTree card belongs to the region it opens),
// else the main tree's ID. Cached per layout: segments of one tree share it.
// The Log's rows and the overview strips' tooltip (a pin's node) read it.
const NAMES = new WeakMap();

function nodeNames(layout) {
    let names = NAMES.get(layout);
    if (names) return names;
    names = new Map();
    (function walk(node, subtree) {
        if (node.is_subtree_root) subtree = node.name;
        if (node.uid !== null && node.uid !== undefined) names.set(node.uid, { name: node.name, subtree });
        for (const child of node.children || []) walk(child, subtree);
    })(layout, treeName(layout));
    NAMES.set(layout, names);
    return names;
}

// What the search field searches of a layout tree: its nodes with a uid,
// in tree order, each {uid, name, type, category, subtree} (its subtree
// as nodeNames names it).
function searchNodes(layout) {
    const names = nodeNames(layout);
    const out = [];
    (function walk(node) {
        if (node.uid != null) {
            out.push({ uid: node.uid, name: node.name, type: node.type, category: node.category,
                       subtree: names.get(node.uid).subtree });
        }
        for (const child of node.children || []) walk(child);
    })(layout);
    return out;
}

function namesOf(seg, uid) {
    return nodeNames(seg.layout).get(uid) || { name: `uid ${uid}`, subtree: "" };
}

// seg's part of a filtered listing (logRows): the seqs of its kept records
// whose node the filter keeps (by its name and subtree name; null: every
// node) and `drop` (a Set of uids, or null) doesn't hold, as {seqs, head,
// match}. `prev`, seg's part of an earlier listing under the same filter
// and drop, is carried on: what eviction dropped is cut off its front and
// only the records past its head are read, so a listing kept up as records
// arrive costs what arrived, not the whole segment. Its seqs grow in place:
// the earlier listing is stale once carried on.
function seqsMatching(seg, filter, drop, prev) {
    let match = prev?.match, seqs = prev?.seqs || [];
    if (!match) {
        match = new Set();
        for (const [uid, { name, subtree }] of nodeNames(seg.layout)) {
            if ((!filter || filter(name, subtree)) && !drop?.has(uid)) match.add(uid);
        }
    }
    const start = seg.startSeq, from = prev?.head ?? 0;
    if (seqs.length && seqs[0] < start) seqs = seqs.slice(bisectRight(seqs.length, start - 1, (j) => seqs[j]));
    for (const chunk of seg.chunks) {
        if (chunk.seq0 + chunk.length <= from) continue;
        for (let i = Math.max(from - chunk.seq0, 0); i < chunk.length; i++) {
            if (match.has(chunk.uid[i])) seqs.push(chunk.seq0 + i);
        }
    }
    return { seqs, head: seg.headSeq, match };
}

// The status name a node had just before the record at seq: its keyframe
// value with the chunk's earlier records for it applied (≤1023).
function statusBefore(seg, seq, uid) {
    const chunk = chunkOf(seg, seq);
    const state = { [uid]: chunk.keyframe[uid] };
    for (let i = 0; i < seq - chunk.seq0; i++) {
        if (chunk.uid[i] === uid) applyTransition(state, uid, chunk.status[i]);
    }
    return decodeStatus(state[uid])[0];
}

// The cursor seqs just past the records of chunk, among those with seq in
// [lo, hi), that changed uid's state (an IDLE on an idle node changes nothing).
function changesIn(chunk, uid, lo, hi) {
    const out = [];
    const state = { [uid]: chunk.keyframe[uid] };
    const end = Math.min(chunk.length, hi - chunk.seq0);
    for (let i = 0; i < end; i++) {
        if (chunk.uid[i] !== uid) continue;
        const before = state[uid];
        applyTransition(state, uid, chunk.status[i]);
        if (state[uid] !== before && chunk.seq0 + i >= lo) out.push(chunk.seq0 + i + 1);
    }
    return out;
}

// [ and ]: the cursor seq at uid's next change after seq (dir > 0), or its
// previous one before seq (dir < 0), in seg's kept records: the seq just past
// the record that changed its state, so the cursor shows the change. Null
// when there is none.
function nodeChange(seg, uid, seq, dir) {
    const chunks = dir > 0 ? seg.chunks : [...seg.chunks].reverse();
    for (const chunk of chunks) {
        if (dir > 0 ? chunk.seq0 + chunk.length <= seq : chunk.seq0 > seq - 2) continue;
        const found = dir > 0 ? changesIn(chunk, uid, seq, Infinity) : changesIn(chunk, uid, 0, seq - 1);
        if (found.length) return dir > 0 ? found[0] : found.at(-1);
    }
    return null;
}

// Both of uid's neighbouring changes from seq: [previous, next], each a
// nodeChange. The inspector asks on every render whether its ◀ and ▶ have
// one, so the last answer per segment is kept until uid, seq or what the
// segment keeps changes.
const NODE_CHANGES = new WeakMap();      // seg -> {key, steps}

function nodeChanges(seg, uid, seq) {
    const key = `${uid} ${seq} ${seg.startSeq} ${seg.headSeq}`;
    const last = NODE_CHANGES.get(seg);
    if (last?.key === key) return last.steps;
    const steps = [nodeChange(seg, uid, seq, -1), nodeChange(seg, uid, seq, 1)];
    NODE_CHANGES.set(seg, { key, steps });
    return steps;
}

// The Log's rows are listed in parts, [{seg, first, seqs}]: part rows
// first.. come from seg, at seqs (null: every seq from seg.startSeq).
// Row i of `count`, or null past the ends.
function rowAt(parts, count, i) {
    if (i < 0 || i >= count) return null;
    const p = parts[bisectRight(parts.length, i, (j) => parts[j].first) - 1];
    const seg = p.seg;
    const seq = p.seqs ? p.seqs[i - p.first] : seg.startSeq + i - p.first;
    const chunk = chunkOf(seg, seq);
    const k = seq - chunk.seq0;
    const uid = chunk.uid[k];
    const { name, subtree } = namesOf(seg, uid);
    return { seg: seg.id, seq, t: chunk.ts[k], uid, name, subtree,
             from: statusBefore(seg, seq, uid), to: STATUS_NAMES[chunk.status[k]] || "UNKNOWN" };
}

// The index of the first row at or after record (segId, seq), or count.
function rowIndex(parts, count, segId, seq) {
    for (const p of parts) {
        if (p.seg.id < segId) continue;
        if (p.seg.id > segId) return p.first;
        const n = p.seqs ? p.seqs.length : p.seg.headSeq - p.seg.startSeq;
        const k = p.seqs ? bisectRight(n, seq - 1, (j) => p.seqs[j])
                         : Math.min(Math.max(seq - p.seg.startSeq, 0), n);
        if (k < n) return p.first + k;
    }
    return count;
}

// The segments' parts a listing `prev` carries on (logRows) to one of the
// same rec under the same query and hidden nodes (`key`): none otherwise.
function carriedOn(prev, rec, key) {
    return prev && prev.memo.rec === rec && prev.memo.key === key ? prev.memo.bySeg : new Map();
}

// The Log's rows: every retained record of rec (none without one), oldest
// first, or with a filter (the search field's query) only those whose node
// or subtree name matches it (search.js's nameFilter); `hidden`
// ({layout, uids}: a segment's layoutId and uids, any iterable; or null)
// leaves out those uids' records in the segments of that layout only
// (uids are renumbered between trees). `prev`, an earlier listing of the
// same rec (or null), is carried on when its query and hidden were the
// same: only the records since are read (seqsMatching). Listed once, read
// by index:
//   count               how many rows
//   at(i)               row i, {seg, seq, t, uid, name, subtree, from, to},
//                       or null past the ends; from and to are status names
//                       ("IDLE" for "IDLE after X")
//   indexOf(segId, seq) the index of the first row at or after record
//                       (segId, seq): the row for it when it is one, count
//                       when nothing follows
//   memo                what a next listing carries on (pass the listing)
function logRows(rec, query = "", hidden = null, prev = null) {
    const filter = nameFilter(query);
    const hide = new Set(hidden?.uids);
    const key = `${query}\n${hidden?.layout}:${[...hide].sort().join(",")}`;
    const carried = carriedOn(prev, rec, key);
    const parts = [], bySeg = new Map();
    let count = 0;
    for (const seg of rec ? rec.segments : []) {
        const drop = hide.size && seg.layoutId === hidden.layout ? hide : null;
        const listed = filter || drop ? seqsMatching(seg, filter, drop, carried.get(seg)) : null;
        if (listed) bySeg.set(seg, listed);
        const n = listed ? listed.seqs.length : seg.headSeq - seg.startSeq;
        if (n) parts.push({ seg, first: count, seqs: listed && listed.seqs });
        count += n;
    }
    return {
        count,
        at: (i) => rowAt(parts, count, i),
        indexOf: (segId, seq) => rowIndex(parts, count, segId, seq),
        memo: { rec, key, bySeg },
    };
}

// True when two segments ran the same tree (one layout id).
function sameTree(a, b) {
    return a.layoutId === b.layoutId;
}

// The kept segments grouped into tree runs, as their ids: consecutive
// segments of one layout (a restart or an outage resumes the run, a new tree
// starts one), as the gateway's Recording.runs(). One .btlog is saved per run.
function treeRuns(rec) {
    const runs = [];
    rec.segments.forEach((s, i) => {
        if (i > 0 && sameTree(s, rec.segments[i - 1])) runs[runs.length - 1].push(s.id);
        else runs.push([s.id]);
    });
    return runs;
}

// The uids that ran in seg over [t0, t1]: not IDLE at some point, in its
// state at t0 (at its kept start, for a t0 before it) or set to a status
// other than IDLE by a record in (t0, t1]. Empty for a window that ends
// before the segment begins. The canvas's V, over the zoomed-in strip's
// window.
function ranIn(rec, seg, t0, t1) {
    const out = new Set();
    if (t1 < seg.tBegin) return out;
    const a = t0 < seg.tStart ? seg.startSeq : seqAtTime(seg, t0);
    stateAtSeq(seg, a).forEach((value, uid) => {
        if (value !== IDLE && value < IDLE_TRANSITION) out.add(uid);
    });
    for (const [, , uid, status] of recordsRange(seg, a, seqAtTime(seg, t1))) {
        if (status !== IDLE) out.add(uid);
    }
    return out;
}

// V's nodes over a window: the uids that ran in [t0, t1] (ranIn) in each
// segment of the tree whose root id is treeId (an equal root id is the
// same tree), but for one that ended before t0: an ended segment's last
// state did not run in a later window.
function ranInTree(rec, treeId, t0, t1) {
    const ran = new Set();
    for (const seg of rec.segments) {
        if (seg.layout.id !== treeId || (seg.tEnd !== null && seg.tEnd < t0)) continue;
        for (const uid of ranIn(rec, seg, t0, t1)) ran.add(uid);
    }
    return ran;
}

// ------------------------------------------------------------------ //
// Failures: one per failed run of a segment's root
// ------------------------------------------------------------------ //
// A failure is a kept record of the segment's root node going to FAILURE:
// {t, segId, seq, uid}, seq the cursor just past it, and uid the node to
// pin, its cause: from the root down, the child whose FAILURE came last in
// its parent's run (the records after the parent's previous record), to
// the first node none of whose children failed in its run (a leaf, or a
// decorator that failed over a success). Only what is kept counts: a run
// whose start was evicted is read from the kept start. See
// docs/architecture.md, "Selection".
//
// Read as records arrive, per segment, so a call reads only what came since
// the last one (the overview and the failure buttons ask on every render).
const FAILURES = new WeakMap();     // rec -> {scans: Map(segId -> scan), key, list}
const LINKS = new WeakMap();        // layout tree -> {parent: Map(uid -> its parent's uid), inner: Set}

// A layout tree's parent of each uid, and the uids with children.
function linksOf(tree) {
    let links = LINKS.get(tree);
    if (!links) {
        links = { parent: new Map(), inner: new Set() };
        eachNode(tree, (node) => {
            for (const kid of node.children || []) links.parent.set(kid.uid, node.uid);
            if (node.children?.length) links.inner.add(node.uid);
        });
        LINKS.set(tree, links);
    }
    return links;
}

// One segment's reading: the next seq to read and the failures found, each
// {t, segId, seq, at (its record's seq), uid (null until asked), from}.
function newScan(seg) {
    return { seq: seg.startSeq, found: [] };
}

// Read seg's records from scan.seq to the head into scan.
function scanFailures(seg, scan) {
    const root = seg.layout.uid;
    for (const [seq, t, uid, status] of recordsRange(seg, scan.seq, seg.headSeq)) {
        if (uid === root && status === FAILURE) {
            scan.found.push({ t, segId: seg.id, seq: seq + 1, at: seq, uid: null, from: -1 });
        }
    }
    scan.seq = seg.headSeq;
}

// [seq, uid, status] for the kept records in [from, to) of seg, newest first.
function* recordsBack(seg, from, to) {
    for (let j = chunkIndex(seg, to - 1); j >= 0; j--) {
        const chunk = seg.chunks[j];
        for (let i = Math.min(to, chunk.seq0 + chunk.length) - 1 - chunk.seq0; i >= 0; i--) {
            if (chunk.seq0 + i < from) return;
            yield [chunk.seq0 + i, chunk.uid[i], chunk.status[i]];
        }
    }
}

// The cause of the root's FAILURE at seq at, read back from it: a FAILURE of
// the current node's child (the newest first) moves down to that child, and
// a record of the node itself (the start of its run) or a leaf ends the
// walk. Also the oldest seq it read, so the answer holds while that is kept.
function causeOf(seg, at) {
    const { parent, inner } = linksOf(seg.layout);
    let node = seg.layout.uid;
    for (const [seq, uid, status] of recordsBack(seg, seg.startSeq, at)) {
        if (uid === node) return { uid: node, from: seq };
        if (status !== FAILURE || parent.get(uid) !== node) continue;
        node = uid;
        if (!inner.has(node)) return { uid: node, from: seq };
    }
    return { uid: node, from: seg.startSeq };
}

// A kept failure (its root's record kept) as failures() lists it, its cause
// read once and again only when eviction took a record it read.
function keptFailure(seg, f) {
    if (f.uid === null || f.from < seg.startSeq) Object.assign(f, causeOf(seg, f.at));
    const { t, segId, seq, uid } = f;
    return { t, segId, seq, uid };
}

// Every kept failure, oldest first: [{t, segId, seq, uid}]. The same array
// until the recording changes.
function failures(rec) {
    let cache = FAILURES.get(rec);
    if (!cache) FAILURES.set(rec, cache = { scans: new Map(), key: null, list: [] });
    const key = rec.segments.map((s) => `${s.id}:${s.startSeq}:${s.headSeq}`).join(" ");
    if (cache.key === key) return cache.list;
    const scans = new Map();
    const list = [];
    for (const seg of rec.segments) {
        const scan = cache.scans.get(seg.id) || newScan(seg);
        scanFailures(seg, scan);
        scan.found = scan.found.filter((f) => f.seq > seg.startSeq);
        scans.set(seg.id, scan);
        for (const f of scan.found) list.push(keptFailure(seg, f));
    }
    Object.assign(cache, { scans, key, list });
    return list;
}

// The gaps that overlap [t0, t1].
function gapsIn(rec, t0, t1) {
    return rec.gaps.filter((g) => g.tTo >= t0 && g.tFrom <= t1);
}

// The kept transitions between each two neighbouring edges (ascending),
// e[i] < ts <= e[i + 1], over every segment: seqAtTime's convention, so
// neighbouring spans share none. seqAtTime counts the kept records at or
// before any t, so the differences need no clamp to tStart. One bisection
// per edge, only in the segments the edges overlap: the overview asks for
// a few hundred columns at once.
function countIn(rec, edges) {
    const counts = new Array(Math.max(0, edges.length - 1)).fill(0);
    for (const seg of rec.segments) {
        if (seg.tBegin > edges[edges.length - 1]) break;
        let prev = seqAtTime(seg, edges[0]);
        for (let i = 1; i < edges.length && prev < seg.headSeq; i++) {
            const seq = seqAtTime(seg, edges[i]);
            counts[i - 1] += seq - prev;
            prev = seq;
        }
    }
    return counts;
}

// The most kept transitions in one column of the grid (k·d, (k + 1)·d], d
// whole µs: the overview's activity scale. Counted over every kept record
// once per d, then only over the records added since. Eviction can only
// lower the true maximum, and the scale keeps the old one, so heights hold
// still as the oldest go.
const BUSIEST = new WeakMap();      // rec -> {d, most, seg, seq, col, n}

function busiestColumn(rec, d) {
    let s = BUSIEST.get(rec);
    if (!s || s.d !== d) {
        s = { d, most: 0, seg: -1, seq: 0, col: NaN, n: 0 };
        BUSIEST.set(rec, s);
    }
    let { most, col, n, seg: atSeg, seq: atSeq } = s;
    for (const seg of rec.segments) {
        if (seg.id < atSeg) continue;
        const from = seg.id === atSeg ? atSeq : seg.startSeq;
        for (let j = chunkIndex(seg, from); j < seg.chunks.length; j++) {
            const chunk = seg.chunks[j];
            let i = Math.max(0, from - chunk.seq0);
            if (i >= chunk.length) continue;
            const last = Math.ceil(chunk.ts[chunk.length - 1] / d);
            if (Math.ceil(chunk.ts[i] / d) === last) {      // the rest of it in one column
                n = last === col ? n + chunk.length - i : chunk.length - i;
                col = last;
                most = Math.max(most, n);
                continue;
            }
            for (; i < chunk.length; i++) {
                const c = Math.ceil(chunk.ts[i] / d);
                n = c === col ? n + 1 : 1;
                col = c;
                if (n > most) most = n;
            }
        }
        atSeg = seg.id;
        atSeq = seg.headSeq;
    }
    Object.assign(s, { most, col, n, seg: atSeg, seq: atSeq });
    return most;
}

// True once eviction has dropped transitions: a whole segment (ids count up
// from 0, and only eviction removes one) or a segment's leading chunks (its
// retained start moved past its begin). The Log and the Timeline then mark
// where the kept history starts.
function historyDropped(rec) {
    const first = rec.segments[0];
    return Boolean(first) && (first.id > 0 || first.tStart > first.tBegin);
}

// Plain facts about a recording, for window.kleinDebug and the tests.
function describe(rec) {
    const last = rec.segments[rec.segments.length - 1];
    return {
        segments: rec.segments.map((s) => ({ id: s.id, layoutId: s.layoutId, startSeq: s.startSeq,
                                              headSeq: s.headSeq, tBegin: s.tBegin,
                                              tStart: s.tStart, tEnd: s.tEnd })),
        gaps: rec.gaps.map((g) => [g.tFrom, g.tTo, g.kind]),
        head: rec.head,
        tMin: rec.tMin,
        tOrigin: rec.tOrigin,
        stateAtHead: last ? decodeState(last.state, last.uids) : null,
        backfillDone: rec.backfillDone,
    };
}

function createStore() {
    return new Store();
}

function createTrack() {
    return new BlackboardTrack();
}

export {
    decodeState, stateAtSeq, seqAtTime, stateAt, timeAtSeq, recordsRange, intervals,
    bbAt, bbChange, keyChange, BB_RECENT, describe, logRows, intervalsAll, timelineMarks,
    timelineSections, historyDropped, gapsIn, treeName, eachNode, findNode, foldedIds, sameTree, treeRuns,
    nodeChange, nodeChanges, countIn, busiestColumn, createStore, createTrack, ranIn,
    ranInTree, failures, nodeNames, searchNodes, runNumber, keyLane,
    RUNNING, SUCCESS, FAILURE, IDLE_TRANSITION, isOutcome,
};

// recording.js — the browser's mirror of the gateway's Recording.
//
// It holds the same segments, chunks, keyframes and blackboard history as
// klein/recording.py, so a past moment is computed here and scrubbing never
// asks the gateway anything. The queries mirror the Python ones exactly; gjs
// checks them against vectors built from Python (tests/make_vectors/).
// No DOM and no d3.
// See docs/architecture.md, "Browser model".

import { nameFilter } from "./search.js";

// Groot2 status bytes, as in klein/groot2_protocol.py.
const IDLE = 0, RUNNING = 1, SUCCESS = 2, FAILURE = 3, SKIPPED = 4;
const IDLE_TRANSITION = 10;
const STATUS_NAMES = ["IDLE", "RUNNING", "SUCCESS", "FAILURE", "SKIPPED"];

function isOutcome(status) {
    return status === SUCCESS || status === FAILURE || status === SKIPPED;
}

// The binary records frame (klein/streaming.py), little-endian.
const RECORDS_CHUNK_START = 1;
const RECORDS_APPEND = 2;
const RECORDS_HEADER_SIZE = 23;     // u8 kind, u32 seg, u32 seq0, u32 first seq, i64 base, u16 keyframe len
const RECORD_SIZE = 9;              // u48 offset from base, u16 uid, u8 status

const REMOVED = undefined;          // a blackboard removal; JSON values are never undefined

// IDLE is stored as 10 + the previous live status (the publisher's callback
// rule). An IDLE on a node already idle changes nothing: arming replays
// records the baseline already holds (apply_transition in recording.py).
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

// The shape groot2_protocol.parse_status sends.
function decodeState(state, uids) {
    const out = {};
    for (const uid of uids) {
        const [status, from] = decodeStatus(state[uid]);
        out[uid] = { status, from };
    }
    return out;
}

// The number of [0, hi) with key(i) <= x, key ascending.
function bisectRight(hi, x, key) {
    let lo = 0;
    while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (key(mid) <= x) lo = mid + 1;
        else hi = mid;
    }
    return lo;
}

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

function sortedJson(value) {
    return JSON.stringify(value, (key, v) => (v && typeof v === "object" && !Array.isArray(v)
        ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, v[k]])) : v));
}

// As BlackboardTrack in recording.py.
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

    // Diffed as recording.py's add does: a key missing from a board in the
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

    // Python's evict_before: per key, the latest change at or before t stays.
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
        // The root's runs (runNumber): the kept ones' starts, and how many came
        // before them (evicted, or in the tree run's earlier segments).
        this.rootUid = layout ? layout.uid ?? null : null;
        this.rootLast = null;               // the root's last status received
        this.runStarts = [];
        this.runsDropped = 0;
    }

    get startSeq() {
        return this.chunks.length ? this.chunks[0].seq0 : this.headSeq;
    }
}

class Recording {
    constructor(msg) {
        this.source = msg.source;           // "robot", or "file" (an opened .btlog)
        this.name = msg.name;
        this.keepUs = msg.keep_us;
        // Eviction never moves the origin. Null in a backfill until the first
        // segment sets it.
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

class Store {
    constructor() {
        this.recording = null;              // the one recording klein streams, once it said so
    }

    // A gateway that doesn't record (--record-buffer 0) sends no backfill
    // after a (re)connect.
    reset() {
        this.recording = null;
    }

    // True when it was a recording message (and so consumed).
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

function noteRoot(seg, t, status) {
    if (status === RUNNING && seg.rootLast !== RUNNING) seg.runStarts.push(t);
    seg.rootLast = status;
}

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
    // The frame says what is left; nothing is recomputed.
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

function chunkIndex(seg, seq) {
    return Math.max(0, bisectRight(seg.chunks.length, seq, (j) => seg.chunks[j].seq0) - 1);
}

function chunkOf(seg, seq) {
    return seg.chunks[chunkIndex(seg, seq)];
}

function stateAtSeq(seg, seq) {
    if (seq < seg.startSeq) return null;
    if (seq >= seg.headSeq) return seg.state.slice();
    const chunk = chunkOf(seg, seq);
    const state = chunk.keyframe.slice();
    for (let i = 0; i < seq - chunk.seq0; i++) applyTransition(state, chunk.uid[i], chunk.status[i]);
    return state;
}

// Meaningful for t >= tStart.
function seqAtTime(seg, t) {
    const i = bisectRight(seg.chunks.length, t, (j) => seg.chunks[j].ts[0]);
    if (i === 0) return seg.startSeq;
    const chunk = seg.chunks[i - 1];
    return chunk.seq0 + bisectRight(chunk.length, t, (j) => chunk.ts[j]);
}

function stateAt(seg, t) {
    if (t < seg.tStart) return null;
    return stateAtSeq(seg, seqAtTime(seg, t));
}

function timeAtSeq(seg, seq) {
    if (seq <= seg.startSeq) return seg.tStart;
    const chunk = chunkOf(seg, seq - 1);
    return chunk.ts[seq - 1 - chunk.seq0];
}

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

// A value held for no time (two records in one µs) is a zero-length entry.
// t0 is clamped to the retained start.
function intervals(seg, uid, t0, t1) {
    return intervalsAll(seg, [uid], t0, t1)[uid];
}

// One pass over the records: the Timeline asks for every node at once.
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

function treeName(layout) {
    return layout.root_tree_id || layout.name;
}

// Folded away or not: a folded node keeps its children in _children (tree.js).
function eachNode(root, fn) {
    (function walk(node) {
        fn(node);
        for (const child of node.children || node._children || []) walk(child);
    })(root);
}

function findNode(root, test) {
    let found = null;
    if (root) eachNode(root, (node) => { if (found === null && test(node)) found = node; });
    return found;
}

// The one fold set the canvas, the Timeline's rows and the tree map draw.
function foldedIds(tree) {
    const ids = [];
    if (tree) eachNode(tree, (node) => { if (node.folded) ids.push(node.id); });
    return ids;
}

// A bar's end is the outcome that ended it, or null (still running, or halted
// to IDLE); a mark is an outcome reached without RUNNING first. The first
// interval's value was set before the window, so it is no change.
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

// Counted over the tree run (a restart or resume goes on counting) from the
// first run this page received: eviction drops kept runs but not their count.
function runNumber(seg, t) {
    return seg.runsDropped + bisectRight(seg.runStarts.length, t, (j) => seg.runStarts[j]);
}

// The Timeline's rows for a shown tree: one section per subtree, the root's
// and every SubTree node's, each a header row holding the rows below it. A
// filter keeps the nodes whose name or subtree name matches, as the Log does,
// folded or not, and no pill (the Log lists no hidden node); a section kept
// only for what it holds is `context`. A board's keys are rows under the
// node that opens it. Null when nothing matches.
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
            // A filter lists the rows below even when a fold hides them.
            flat: [...keyRows(node, keys[node.board], depth + 1, Math.min(tint, 3), open, filter),
                   ...(filter || open ? flatten(kids) : [])],
        };
        return item.section ? closeSection(item) : item;
    }
    const root = walk(tree, 0, 0, treeName(tree), true);
    return root.keep ? strip(root) : null;
}

function pillItem(node, depth, tint, keep) {
    return {
        id: node.id, pill: true, uid: null, names: node.names, depth, tint, section: false, count: 0,
        expandable: false, folded: false, hidden: node.count, inner: node.uids, context: false,
        items: [], keep, flat: [],
    };
}

function keyRows(node, names, depth, tint, open, filter) {
    return (names || []).filter((key) => (filter ? filter(key, "") : open)).map((key) => ({
        id: `${node.id}#${key}`, key, board: node.board, depth, tint, uid: null, context: false,
        items: [], keep: true, flat: [],
    }));
}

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

function flatten(kids) {
    const out = [];
    for (const k of kids) {
        if (k.keep) out.push(k);
        out.push(...k.flat);
    }
    return out;
}

// A section holds its rows as items, so nothing follows it in its parent's;
// kept only for what it holds, it is context.
function closeSection(item) {
    item.items = item.flat;
    item.flat = [];
    if (!item.keep && item.items.length) {
        item.context = true;
        item.keep = true;
    }
    return item;
}

function strip(item) {
    const { keep, flat, ...rest } = item;
    rest.items = item.items.map(strip);
    return rest;
}

function bbAt(seg, t) {
    return seg.bb.at(t);
}

// A value at or before the track's start (the first sample, or eviction's
// base) is where the history begins, not a change. Many `recent` changes
// means streaming.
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

// Counts changes as bbChange does: the track's start is none.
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

// Over the window (t0, t1]; `from` is the track's start when the window
// opens before it, its first value drawn from there and not counted as a
// change. A removal is value null.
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

// A node's subtree is the nearest SubTree node at or above it (a SubTree
// card belongs to the region it opens), else the main tree's ID. Cached per
// layout: segments of one tree share it.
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

// `prev`, seg's part of an earlier listing under the same filter and drop,
// is carried on: only the records past its head are read, so a listing kept
// up as records arrive costs what arrived. Its seqs grow in place: the
// earlier listing is stale once carried on.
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

function statusBefore(seg, seq, uid) {
    const chunk = chunkOf(seg, seq);
    const state = { [uid]: chunk.keyframe[uid] };
    for (let i = 0; i < seq - chunk.seq0; i++) {
        if (chunk.uid[i] === uid) applyTransition(state, uid, chunk.status[i]);
    }
    return decodeStatus(state[uid])[0];
}

// An IDLE on an idle node changes nothing.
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

// [ and ]: the cursor seq just past the record that changed uid's state, so
// the cursor shows the change.
function nodeChange(seg, uid, seq, dir) {
    const chunks = dir > 0 ? seg.chunks : [...seg.chunks].reverse();
    for (const chunk of chunks) {
        if (dir > 0 ? chunk.seq0 + chunk.length <= seq : chunk.seq0 > seq - 2) continue;
        const found = dir > 0 ? changesIn(chunk, uid, seq, Infinity) : changesIn(chunk, uid, 0, seq - 1);
        if (found.length) return dir > 0 ? found[0] : found.at(-1);
    }
    return null;
}

// The inspector asks on every render, so the last answer per segment is kept
// until uid, seq or what the segment keeps changes.
const NODE_CHANGES = new WeakMap();      // seg -> {key, steps}

function nodeChanges(seg, uid, seq) {
    const key = `${uid} ${seq} ${seg.startSeq} ${seg.headSeq}`;
    const last = NODE_CHANGES.get(seg);
    if (last?.key === key) return last.steps;
    const steps = [nodeChange(seg, uid, seq, -1), nodeChange(seg, uid, seq, 1)];
    NODE_CHANGES.set(seg, { key, steps });
    return steps;
}

// parts: [{seg, first, seqs}], seqs null for every seq from seg.startSeq.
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

function carriedOn(prev, rec, key) {
    return prev && prev.memo.rec === rec && prev.memo.key === key ? prev.memo.bySeg : new Map();
}

// The Log's rows, listed once and read by index. `hidden` ({layout, uids})
// applies to that layout's segments only: uids are renumbered between trees.
// `prev` is carried on when its query and hidden were the same (seqsMatching).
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

function sameTree(a, b) {
    return a.layoutId === b.layoutId;
}

// As the gateway's Recording.runs(): a restart or an outage resumes a run, a
// new tree starts one. One .btlog is saved per run.
function treeRuns(rec) {
    const runs = [];
    rec.segments.forEach((s, i) => {
        if (i > 0 && sameTree(s, rec.segments[i - 1])) runs[runs.length - 1].push(s.id);
        else runs.push([s.id]);
    });
    return runs;
}

// The canvas's V. Ran: not IDLE in the state at t0 (at the kept start, for a
// t0 before it), or set to a non-IDLE status in (t0, t1].
function ranIn(seg, t0, t1) {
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

// Every segment with root id treeId, but one that ended before t0: an ended
// segment's last state did not run in a later window.
function ranInTree(rec, treeId, t0, t1) {
    const ran = new Set();
    for (const seg of rec.segments) {
        if (seg.layout.id !== treeId || (seg.tEnd !== null && seg.tEnd < t0)) continue;
        for (const uid of ranIn(seg, t0, t1)) ran.add(uid);
    }
    return ran;
}

// A failure is a kept record of the root going to FAILURE; its uid, the node
// to pin, is the cause: from the root down, the child whose FAILURE came last
// in its parent's run, to the first node none of whose children failed (a
// leaf, or a decorator that failed over a success). A run whose start was
// evicted is read from the kept start. See docs/architecture.md, "Selection".
// Read incrementally per segment: the overview and the failure buttons ask
// on every render.
const FAILURES = new WeakMap();     // rec -> {scans: Map(segId -> scan), key, list}
const LINKS = new WeakMap();        // layout tree -> {parent: Map(uid -> its parent's uid), inner: Set}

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

function newScan(seg) {
    return { seq: seg.startSeq, found: [] };
}

function scanFailures(seg, scan) {
    const root = seg.layout.uid;
    for (const [seq, t, uid, status] of recordsRange(seg, scan.seq, seg.headSeq)) {
        if (uid === root && status === FAILURE) {
            scan.found.push({ t, segId: seg.id, seq: seq + 1, at: seq, uid: null, from: -1 });
        }
    }
    scan.seq = seg.headSeq;
}

function* recordsBack(seg, from, to) {
    for (let j = chunkIndex(seg, to - 1); j >= 0; j--) {
        const chunk = seg.chunks[j];
        for (let i = Math.min(to, chunk.seq0 + chunk.length) - 1 - chunk.seq0; i >= 0; i--) {
            if (chunk.seq0 + i < from) return;
            yield [chunk.seq0 + i, chunk.uid[i], chunk.status[i]];
        }
    }
}

// Also the oldest seq it read, so the answer holds while that is kept.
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

// The cause is read again only when eviction took a record it read.
function keptFailure(seg, f) {
    if (f.uid === null || f.from < seg.startSeq) Object.assign(f, causeOf(seg, f.at));
    const { t, segId, seq, uid } = f;
    return { t, segId, seq, uid };
}

// The same array until the recording changes.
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

function gapsIn(rec, t0, t1) {
    return rec.gaps.filter((g) => g.tTo >= t0 && g.tFrom <= t1);
}

// e[i] < ts <= e[i + 1], seqAtTime's convention, so neighbouring spans share
// none and need no clamp to tStart. One bisection per edge: the overview asks
// for a few hundred columns.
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

// The overview's activity scale, counted incrementally. Eviction can only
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

// Segment ids count up from 0 and only eviction removes one; a retained
// start past the begin means leading chunks went.
function historyDropped(rec) {
    const first = rec.segments[0];
    return Boolean(first) && (first.id > 0 || first.tStart > first.tBegin);
}

// For window.kleinDebug and the tests.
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

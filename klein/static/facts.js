// facts.js — the inspector's activity strip and facts line, decided without
// the DOM: a node's activity joins every segment of its tree as its Timeline
// row does. inspector.js and lanes.js paint them (docs/ui-rules.md §3,
// "Inspector").
// Pure: no DOM, no d3.

import * as R from "./recording.js";
import * as C from "./cursor.js";
import { formatCount, dur, elapsed } from "./format.js";
import { keyLevels, segmentEnd, MAX_WINDOW_RECORDS } from "./view.js";

const { RUNNING, SUCCESS, FAILURE, IDLE_TRANSITION, isOutcome } = R;
const WORDS = ["Idle", "Running", "Success", "Failure", "Skipped"];

// `recent` is recentChanges' list: a status is 10 + X for Idle after X, and
// t0 null is the kept start's state. ok and bad count the whole window, past
// t too, as the strip does; a segment's first interval is the state it began
// in, not one it entered.
function nodeFacts(recent, ivs, t, origin) {
    const entered = (list, status) => list.filter((iv, i) => i > 0 && iv.status === status);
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

function recentChanges(seg, uid, seq) {
    const out = [];
    let c = seq + 1;
    while (out.length < 3 && (c = R.nodeChange(seg, uid, c, -1)) !== null) {
        out.unshift({ t0: R.timeAtSeq(seg, c), status: R.stateAtSeq(seg, c)[uid] });
    }
    if (out.length < 3) out.unshift({ t0: null, status: R.stateAtSeq(seg, seg.startSeq)[uid] });
    return out;
}

// A resume after an outage is the same tree, so its segments join.
function treeIntervals(rec, seg, uid, t0, t1) {
    const out = [];
    rec.segments.forEach((s, i) => {
        const end = segmentEnd(rec, i);
        if (end < t0 || s.tBegin > t1 || !R.sameTree(s, seg)) return;
        out.push(R.intervalsAll(s, [uid], t0, Math.min(t1, end))[uid]);
    });
    return out;
}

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

function keyFacts(tChange, count, origin) {
    return { lead: tChange === null ? "Unchanged" : `Changed at ${elapsed(tChange - origin)}`,
             count: count ? `${formatCount(count)} change${count === 1 ? "" : "s"}` : "" };
}

function keyActivity(rec, pos, board, key, t0, t1) {
    const track = rec.segment(pos.seg).bb;
    const lane = R.keyLane(track, board, key, t0, t1);
    return { lane, end: Math.min(t1, C.headTime(rec)),
             facts: keyFacts(R.bbChange(track, board, key, pos.t).tChange, lane.changes.length, rec.tOrigin) };
}

// The kind of strip a key's values draw (lanes.js keyStrip).
function keyKind(values) {
    if (keyLevels(values)) return "number";
    return values.some((v) => v !== null && typeof v === "object") ? "object" : "enum";
}

export { nodeFacts, nodeActivity, keyFacts, keyActivity, keyKind };

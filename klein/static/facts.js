// facts.js — the inspector's activity strip and facts line, decided without
// the DOM: a node's activity over the window, every segment of its tree
// joined as its Timeline row joins them, and the facts line under it
// (nodeActivity, nodeFacts); a key's (keyActivity, keyFacts) and the kind
// of strip its values draw (keyKind). inspector.js and lanes.js paint
// them; app.js asks for them on each render (docs/ui-rules.md §3,
// "Inspector").
// Pure: no DOM, no d3.
// See docs/architecture.md, "The bar and strips" (the inspector).

import * as R from "./recording.js";
import * as C from "./cursor.js";
import { formatCount, dur, elapsed } from "./format.js";
import { keyLevels, segmentEnd, MAX_WINDOW_RECORDS } from "./view.js";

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
//   ok, bad  the Successes and Failures it entered in the whole window, as
//            its strip shows them, past t too (a segment's first interval
//            is the state it began in; null without ivs)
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

export { nodeFacts, nodeActivity, keyFacts, keyActivity, keyKind };

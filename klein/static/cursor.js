// cursor.js — the shared cursor: which moment of a recording the dashboard shows.
//
// Live, scrubbing and playing differ only in the clock, plain data that
// cursorPos turns into the position to paint. A clock's optional t is a time
// between seq's record and the next (the playhead dropped between
// transitions). Pure: no DOM, no d3.

import * as R from "./recording.js";

function live() {
    return { mode: "live" };
}

function pause(segId, seq, t) {
    return t === undefined ? { mode: "paused", seg: segId, seq } : { mode: "paused", seg: segId, seq, t };
}

function play(fromSegId, fromSeq, nowMs, t) {
    const clock = { mode: "playing", seg: fromSegId, seq: fromSeq, startMs: nowMs };
    if (t !== undefined) clock.t = t;
    return clock;
}

function headPos(recording) {
    const last = recording.segments[recording.segments.length - 1];
    const t = recording.head !== null ? recording.head : last.tBegin;
    return { seg: last.id, seq: last.headSeq, t, live: true, mode: "live" };
}

// The time a position shows: its own, or live the later of the head and the
// newest blackboard sample.
function shownTime(pos, recording) {
    if (!pos.live) return pos.t;
    const tLast = recording.segment(pos.seg).bb.tLast;
    return tLast !== null && tLast > pos.t ? tLast : pos.t;
}

// shownTime at the head: where the Timeline and the overview end.
function headTime(recording) {
    return shownTime(headPos(recording), recording);
}

// An evicted segment moves to the oldest retained one, an evicted seq to its
// segment's start.
function retained(recording, segId, seq) {
    const seg = recording.segment(segId);
    if (!seg) {
        const first = recording.segments[0];
        return [first, first.startSeq];
    }
    return [seg, Math.min(Math.max(seq, seg.startSeq), seg.headSeq)];
}

function cursorPos(clock, nowMs, recording) {
    if (!recording || recording.segments.length === 0) return null;
    if (clock.mode === "live") return headPos(recording);
    const [from, fromSeq] = retained(recording, clock.seg, clock.seq);
    // A paused clock's own time holds only where eviction moved nothing. A
    // playing one keeps its time: eviction may drop where play started
    // while the moment it has reached is still kept.
    const kept = from.id === clock.seg && fromSeq === clock.seq;
    const start = clock.t !== undefined && (kept || clock.mode === "playing")
        ? clock.t : R.timeAtSeq(from, fromSeq);
    if (clock.mode === "paused") {
        return { seg: from.id, seq: fromSeq, t: start, live: false, mode: "paused" };
    }
    const t = start + Math.floor((nowMs - clock.startMs) * 1000);    // whole µs, as recorded
    if (recording.head !== null && t >= recording.head) return headPos(recording);
    let i = recording.segments.indexOf(from);
    while (i + 1 < recording.segments.length && recording.segments[i + 1].tBegin <= t) i++;
    const seg = recording.segments[i];
    let seq = t < seg.tStart ? seg.startSeq : R.seqAtTime(seg, t);
    if (seg === from) seq = Math.max(seq, fromSeq);
    return { seg: seg.id, seq, t, live: false, mode: "playing" };
}

// Whether eviction dropped the moment a clock shows; cursorPos then shows the
// oldest kept moment, and app.js pauses there and says so.
function evicted(clock, nowMs, recording) {
    if (clock.mode === "live" || !recording || recording.segments.length === 0) return false;
    if (clock.mode === "paused") {
        const seg = recording.segment(clock.seg);
        return !seg || clock.seq < seg.startSeq;
    }
    const pos = cursorPos(clock, nowMs, recording);
    return !pos.live && pos.t < recording.segment(pos.seg).tStart;
}

// A paused clock at robot time t (µs), just after the last transition at or
// before it.
function pauseAt(recording, t) {
    t = Math.min(Math.max(Math.round(t), recording.tMin), headTime(recording));
    let seg = recording.segments[0];
    for (const s of recording.segments) if (s.tBegin <= t) seg = s;
    t = Math.max(t, seg.tStart);
    return pause(seg.id, R.seqAtTime(seg, t), t);
}

// [ and ]: the paused clocks at a selection's previous and next change in
// pos's segment. A node changes at a record, a key at a blackboard sample.
function changeSteps(recording, sel, pos) {
    if (!sel || !pos) return [null, null];
    const seg = recording.segment(pos.seg);
    if (sel.kind === "node") {
        return R.nodeChanges(seg, sel.uid, pos.seq).map((seq) => (seq === null ? null : pause(pos.seg, seq)));
    }
    const t = shownTime(pos, recording);
    return [-1, 1].map((dir) => {
        const at = R.keyChange(seg.bb, sel.board, sel.key, t, dir);
        return at === null ? null : pauseAt(recording, at);
    });
}

export { live, pause, play, cursorPos, shownTime, headTime, pauseAt, evicted, changeSteps };

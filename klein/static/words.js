// words.js — the dashboard's sentences about a recording, where format.js
// words one number.
// Pure: no DOM. Checked by gjs vectors (tests/make_vectors/, words_vectors).

import * as R from "./recording.js";
import * as F from "./format.js";

function keptSpan(rec) {
    return F.formatKept(rec.head - rec.tMin);
}

// The Log's first line and the Timeline's left edge once eviction dropped some.
function droppedNote(rec) {
    return rec && rec.head !== null && R.historyDropped(rec)
        ? `Transitions older than the kept ${keptSpan(rec)} were dropped` : null;
}

// Eviction dropped the moment shown: say so rather than jump silently.
function evictedNote(rec) {
    return `Older than the kept ${keptSpan(rec)}: moved to the oldest kept transition`;
}

function nodeName(rec, f) {
    const tree = rec.segment(f.segId)?.layout;
    return (tree && R.nodeNames(tree).get(f.uid)?.name) ?? `#${f.uid}`;
}

// An overview strip's hover tooltip at t: on a reload's tab, the reload;
// else the stretch round t, on a grid from s.r0, and what happened in it.
// s.end past s.head is offline; stretch and reach are µs.
function stripTip(rec, s, t, { fails, stretch, reach }) {
    const runs = R.treeRuns(rec);
    const reload = runs.findIndex((run, i) => i > 0
        && Math.abs(rec.segment(run[0]).tBegin - t) <= reach);
    if (reload > 0) {
        const seg = rec.segment(runs[reload][0]);
        return `Tree reloaded · ${R.treeName(seg.layout)} · ${F.elapsed(seg.tBegin - rec.tOrigin)}`
            + ` · ${F.wall(seg.tBegin)}`;
    }
    const a = s.r0 + Math.floor((t - s.r0) / stretch) * stretch, b = a + stretch;
    const o = rec.tOrigin;
    return `${F.elapsed(a - o)} – ${F.elapsed(b - o)} · ${F.wall(a)} – ${F.wall(b)}`
        + ` · ${stretchFacts(rec, s, a, b, fails)}`;
}

// What happened in (a, b].
function stretchFacts(rec, s, a, b, fails) {
    if (a >= s.head && s.end > s.head) return "Offline";
    if (b <= s.tMin || a >= s.head || R.gapsIn(rec, a, b).some((g) => g.tFrom <= a && g.tTo >= b)) {
        return "Not recorded";
    }
    const count = R.countIn(rec, [a, b])[0];
    let words = `${count} transition${count === 1 ? "" : "s"}`;
    const inside = fails.filter((f) => f.t > a && f.t <= b);
    if (inside.length) {
        const names = [...new Set(inside.map((f) => nodeName(rec, f)))];
        words += ` · ${inside.length} failure${inside.length === 1 ? "" : "s"}: `
            + names.slice(0, 3).join(", ") + (names.length > 3 ? ", …" : "");
    }
    return words;
}

// Statuses in sentence case (docs/ui-rules.md §9.2): "Idle → Running".
function changeWords(from, to) {
    const word = (s) => s[0] + s.slice(1).toLowerCase();
    return `${word(from)} → ${word(to)}`;
}

function hasRecords(rec) {
    return Boolean(rec) && rec.segments.length > 0 && rec.head !== null;
}

// What a size cap, not the time window, cut short, or "".
function capNote(rec) {
    const notes = [];
    if (rec.capped.includes("transitions")) {
        notes.push(`transitions: last ${keptSpan(rec)} (size limit)`);
    }
    if (rec.capped.includes("blackboard")) {
        const starts = rec.segments.map((s) => s.bb.tStart).filter((t) => t !== null);
        const since = starts.length ? Math.min(...starts) : rec.head;
        notes.push(`blackboard history: last ${F.formatKept(rec.head - since)} (size limit)`);
    }
    return notes.join(" · ");
}

// The length is the span actually kept, head back to the oldest record: a
// slow tree keeps up to a chunk beyond --record-buffer, a size cap less.
// `support`: the gateway's `recording`, null before klein says. The
// recorder's tooltip (docs/ui-rules.md §7.9): {state, text, note}.
function recorderSummary(rec, support, online = true) {
    const records = hasRecords(rec);
    const kept = records ? rec.head - rec.tMin : 0;
    const transitions = rec ? rec.segments.reduce((n, s) => n + s.headSeq - s.startSeq, 0) : 0;
    const counted = [F.hms(kept), `${F.formatCount(transitions)} transitions`];
    if (rec && rec.source === "file") {
        return { state: "file", text: [rec.name, ...(records ? counted : [])].join(" · "), note: "" };
    }
    if (support === "off") return { state: "off", text: "Recording off (--record-buffer 0)", note: "" };
    if (support === "unsupported") {
        return { state: "off", text: "Recording needs BehaviorTree.CPP ≥ 4.3.3", note: "" };
    }
    if (!online) return { state: "offline", text: `Not recording · ${F.hms(kept)}`, note: "" };
    if (!records) return { state: "on", text: "Recording · waiting for the robot", note: "" };
    if (rec.bytes) counted.push(F.formatBytes(rec.bytes[0] + rec.bytes[1]));
    return { state: "on", text: ["Recording", ...counted].join(" · "), note: capNote(rec) };
}

// Save's tooltip, for recorderSummary's `state` and `text`.
function saveTitle(rec, state, text, saves) {
    if (state === "off") return text;
    if (state === "file") return "";
    if (!saves) return "Save needs klein running";
    if (!hasRecords(rec)) return "Nothing recorded yet";
    const runs = R.treeRuns(rec).length;
    const size = rec.bytes ? ` · ${F.formatBytes(rec.bytes[0] + rec.bytes[1])}` : "";
    return `Save recording · ${F.hms(rec.head - rec.tMin)} · ${runs} tree run${runs === 1 ? "" : "s"}${size}`;
}

export { keptSpan, droppedNote, evictedNote, stripTip, changeWords, hasRecords, recorderSummary, saveTitle };

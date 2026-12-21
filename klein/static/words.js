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

export { keptSpan, droppedNote, evictedNote, stripTip, changeWords };

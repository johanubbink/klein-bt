// words.js — the dashboard's sentences about a recording, where format.js
// words one number: how much is kept (keptSpan), the line that marks where
// the kept history starts once eviction dropped some (droppedNote: the
// Log's first line, the Timeline's left edge), the banner for a cursor
// moved off an evicted moment (evictedNote), and an overview strip's hover
// tooltip (stripTip): a tree reload, or a stretch's time with what
// happened in it; and a Log row's change (changeWords).
// Pure: no DOM. Checked by gjs vectors (tests/make_vectors.py, words_vectors).
// See docs/architecture.md, "The bar and strips".

import * as R from "./recording.js";
import * as F from "./format.js";

// The span actually kept, head back to the oldest record: "10 min".
function keptSpan(rec) {
    return F.formatKept(rec.head - rec.tMin);
}

// What marks where the kept history starts, once eviction dropped some;
// null while nothing was dropped.
function droppedNote(rec) {
    return rec && rec.head !== null && R.historyDropped(rec)
        ? `Transitions older than the kept ${keptSpan(rec)} were dropped` : null;
}

// The banner when eviction dropped the moment shown (KleinView.frame's
// `evicted`): it says so, rather than jump silently.
function evictedNote(rec) {
    return `Older than the kept ${keptSpan(rec)}: moved to the oldest kept transition`;
}

// A failure's pin node by name, from its segment's layout.
function nodeName(rec, f) {
    const tree = rec.segment(f.segId)?.layout;
    return (tree && R.nodeNames(tree).get(f.uid)?.name) ?? `#${f.uid}`;
}

// A strip's tooltip at time t. `s` is where the strip lies: its left end
// r0, the recording's ends tMin and head, and now (end: the head, or
// offline past it); `fails` the failures (KleinRecording.failures),
// `stretch` the length of the stretch the tooltip states (µs) and `reach`
// how near a tree run's tab t must be to be on it (µs). On a tab (a tree
// run after the first): the reload, its tree and when; else the stretch
// round t, on a grid from r0, and what happened in it. Times are elapsed
// from the session's start, then on the wall clock.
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

// What happened in (a, b]: offline or not recorded, else the transitions
// and the failures with their nodes' names (three at most).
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

// A Log row's change, its statuses in sentence case (docs/ui-rules.md
// §9.2): "Idle → Running".
function changeWords(from, to) {
    const word = (s) => s[0] + s.slice(1).toLowerCase();
    return `${word(from)} → ${word(to)}`;
}

export { keptSpan, droppedNote, evictedNote, stripTip, changeWords };

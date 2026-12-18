// recorder.js — the rail's recorder (docs/ui-rules.md §7.9): a stack of
// fixed height above the key sheet and the settings, the same in every
// mode: a mark (a steady muted-red dot while klein records, --rec; a
// slashed ring while it doesn't: the robot gone, --record-buffer 0, a robot
// that can't record; a file icon for an opened file) and Save. Its tooltip
// says the rest (summary), Save's the length kept and the size. An opened
// file leaves Save blank, its row kept.
// app.js calls KleinRecorder.show on every render (`saves`: whether there is
// a klein to ask for the file), and connects a hook to show a banner
// (KleinRecorder.connect).
// See docs/architecture.md, "The recorder".

import * as R from "./recording.js";
import * as F from "./format.js";
import { keptSpan } from "./words.js";
import * as KleinIcons from "./icons.js";
import { blurOnClick, setAttr } from "./ui.js";

const recorder = document.getElementById("recorder");
const info = document.getElementById("rec-info");
const markEl = document.getElementById("rec-mark");
const saveButton = document.getElementById("rec-save");
saveButton.innerHTML = KleinIcons.icon("download");

// app.js: show a banner.
let hooks = { showBanner() {} };

// Whether rec holds anything to show yet: a segment, and a head.
function hasRecords(rec) {
    return Boolean(rec) && rec.segments.length > 0 && rec.head !== null;
}

// What a size cap, not the time window, cut short: "transitions: last 3 min
// (size limit) · blackboard history: last 1 min (size limit)", or "".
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

// What the recorder says, from the browser's recording mirror, the
// gateway's `recording` ("on", "off", "unsupported"; null before klein says)
// and whether the robot is reachable (`online`). The length is the span
// actually kept, head back to the oldest record: a slow tree keeps up to a
// chunk beyond --record-buffer, a size cap less.
// Returns {state: "on" | "offline" | "off" | "file", text (the tooltip),
// note (what a size cap cut, or "")}.
function summary(rec, support, online = true) {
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

// The mark for each state.
const MARK = {
    on: () => KleinIcons.modeMark("dot"),
    offline: () => KleinIcons.modeMark("slashed"),
    off: () => KleinIcons.modeMark("slashed"),
    file: () => KleinIcons.icon("file"),
};

// Called on every render, so it writes only what changed.
let markShown = null;
function show(rec, support, online, saves = true) {
    const { state, text, note } = summary(rec, support, online);
    if (recorder.dataset.state !== state) recorder.dataset.state = state;
    if (markShown !== state) markEl.innerHTML = MARK[state]();
    markShown = state;
    setAttr(info, "title", note ? `${text}\n${note}` : text);
    showSave(rec, state, text, saves);
}

// ------------------------------------------------------------------ //
// Save
// ------------------------------------------------------------------ //
// One click is one download: GET /log.zip, everything kept, one .btlog per
// tree run plus its .bb.jsonl blackboard (the gateway builds and names it).
// It's fetched as a blob and saved through an <a download> under the
// gateway's name, so the "Saved …" banner can say that name.
//
// Disabled while klein doesn't record (the tooltip then says why, as the
// recorder's does), has nothing yet, or isn't there to ask (`saves` false:
// a recorded stream played back, the demo); an opened file has none (its
// row is kept blank). The tooltip gives the length kept, counts the tree
// runs (KleinRecording.treeRuns), one .btlog each, and the size.
function showSave(rec, state, text, saves) {
    const empty = !hasRecords(rec);
    saveButton.disabled = state === "off" || state === "file" || empty || !saves;
    saveButton.hidden = state === "file";
    const runs = empty ? 0 : R.treeRuns(rec).length;
    const length = empty ? "" : `${F.hms(rec.head - rec.tMin)} · `;
    const size = rec?.bytes ? ` · ${F.formatBytes(rec.bytes[0] + rec.bytes[1])}` : "";
    setAttr(saveButton, "title", state === "off" ? text
        : state === "file" ? ""
        : !saves ? "Save needs klein running"
        : empty ? "Nothing recorded yet"
        : `Save recording · ${length}${runs} tree run${runs === 1 ? "" : "s"}${size}`);
}

// A gateway that's gone (or answers an error) gets a "Save failed" banner,
// which stays until dismissed or replaced (docs/ui-rules.md §8.3); "Saved
// …", news that needs nothing done, fades.
async function saveZip() {
    let response, blob;
    try {
        response = await fetch("/log.zip");
        if (response.ok) blob = await response.blob();
    } catch (e) { /* below */ }
    if (!blob) {
        hooks.showBanner("saved", "Save failed", { kind: "error" });
        return;
    }
    const name = /filename="([^"]+)"/.exec(
        response.headers.get("Content-Disposition") || "")?.[1] || "klein.zip";
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
    hooks.showBanner("saved", `Saved ${name}`, { timeout: 4000 });
}
saveButton.addEventListener("click", saveZip);
blurOnClick(recorder);

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { show, summary, connect };

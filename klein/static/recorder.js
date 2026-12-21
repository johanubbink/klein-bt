// recorder.js — the rail's recorder (docs/ui-rules.md §7.9): a stack of
// fixed height above the key sheet and the settings, the same in every
// mode: a mark (recording, not recording, or an opened file) and Save. Its
// tooltip says the rest.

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

let hooks = { showBanner() {} };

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
// `support`: the gateway's `recording`, null before klein says.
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

// One click is one download: GET /log.zip, fetched as a blob and saved
// through an <a download> under the gateway's name, so the "Saved …" banner
// can say that name. `saves` false: no klein to ask (a stream played back).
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

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { show, summary, connect };

// recorder.js — the rail's recorder (docs/ui-rules.md §7.9): a stack of
// fixed height above the key sheet and the settings, the same in every
// mode: a mark (recording, not recording, or an opened file) and Save. Its
// tooltip says the rest.

import { hasRecords, recorderSummary, saveTitle } from "./words.js";
import * as KleinIcons from "./icons.js";
import { blurOnClick, setAttr } from "./ui.js";

const recorder = document.getElementById("recorder");
const info = document.getElementById("rec-info");
const markEl = document.getElementById("rec-mark");
const saveButton = document.getElementById("rec-save");
saveButton.innerHTML = KleinIcons.icon("download");

let hooks = { showBanner() {} };

const MARK = {
    on: () => KleinIcons.modeMark("dot"),
    offline: () => KleinIcons.modeMark("slashed"),
    off: () => KleinIcons.modeMark("slashed"),
    file: () => KleinIcons.icon("file"),
};

// Called on every render, so it writes only what changed.
let markShown = null;
function show(rec, support, online, saves = true) {
    const { state, text, note } = recorderSummary(rec, support, online);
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
    saveButton.disabled = state === "off" || state === "file" || !hasRecords(rec) || !saves;
    saveButton.hidden = state === "file";
    setAttr(saveButton, "title", saveTitle(rec, state, text, saves));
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

export { show, connect };

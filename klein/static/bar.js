// bar.js — the bottom bar (docs/ui-rules.md §7.8), one row: the transport
// (oldest, previous failure, previous, play/pause, next, next failure), the
// live box (§7.10: the mode and the way out of it) and − 30 s +, the
// window's length. It makes the shared cursor's moves from the bar and runs
// the cursor keys' actions. No clock: the cursor flag says the time.

import * as C from "./cursor.js";
import * as F from "./format.js";
import * as W from "./window.js";
import * as KleinView from "./view.js";
import * as KleinIcons from "./icons.js";
import { blurOnClick, setText, setAttr } from "./ui.js";

// app.js: stepRow is KleinLog.step (the row, null at either end, false with
// no Log); follow is KleinLog.setFollow.
let hooks = { seek() {}, selectFailing() {}, stepRow: () => false, follow() {} };
let rec = null;
let pos = null;                     // the position last shown, or moved to here since
let shown = { mode: "offline", detail: "", offline: 0, fails: [] };

// From app.js's render(). `context`: {detail (the connection in words),
// offline (µs away), fails, at (-1 for none)}.
function update(recording, position, mode, context) {
    rec = recording || null;
    pos = rec ? position : null;
    shown = { mode, ...context };
    paintBar();
}

// The position is set here too, so a second key press before the next frame
// acts from there.
function setClock(clock) {
    pos = C.cursorPos(clock, performance.now(), rec);
    hooks.seek(clock);
}

// Pause just after the record (segId, seq): a step, or a Log row's click.
function goTo(segId, seq) {
    hooks.follow(false);
    setClock(C.pause(segId, seq + 1));
}

function goLive() {
    hooks.follow(true);
    setClock(C.live());
}

function goToFailure(f) {
    hooks.follow(false);
    setClock(C.pause(f.segId, f.seq));
    hooks.selectFailing(f);
}

function stepFailure(dir) {
    const f = KleinView.failureStep(shown.fails, pos, dir);
    if (f) goToFailure(f);
    return Boolean(f);
}

function goOldest() {
    hooks.follow(false);
    setClock(C.pauseAt(rec, rec.tMin));
}

function stepRow(dir) {
    if (!pos) return false;
    const row = hooks.stepRow(pos, dir);
    if (row) goTo(row.seg, row.seq);
    return row !== false;
}

const bar = document.getElementById("bar");
const oldestButton = document.getElementById("tr-oldest");
const prevButton = document.getElementById("tr-prev");
const nextButton = document.getElementById("tr-next");
const playButton = document.getElementById("tr-play");
const liveBox = document.getElementById("tr-live");
const liveMark = document.getElementById("tr-live-mark");
const liveWord = document.getElementById("tr-live-word");
const spanGroup = document.getElementById("tr-span");
const shorterButton = document.getElementById("tr-shorter");
const longerButton = document.getElementById("tr-longer");
const spanInput = document.getElementById("tr-span-value");
const failPrev = document.getElementById("tr-fail-prev");
const failNext = document.getElementById("tr-fail-next");
let painted = { pos: null, t: null };   // the position the bar last painted, and its time shown

oldestButton.innerHTML = KleinIcons.icon("skipBack");
prevButton.innerHTML = KleinIcons.icon("chevronLeft");
nextButton.innerHTML = KleinIcons.icon("chevronRight");
shorterButton.innerHTML = KleinIcons.icon("minus");
longerButton.innerHTML = KleinIcons.icon("plus");
failPrev.innerHTML = KleinIcons.icon("pinPrev");
failNext.innerHTML = KleinIcons.icon("pinNext");

// A mark goes before the word; an icon, on the two that act, after it.
const LIVE = {
    live: { mark: "dot", word: "Live" },
    end: { mark: "dot", word: "End" },
    offline: { mark: "slashed", word: "Offline" },
    "go-live": { icon: "goLive", word: "Go live" },
    "go-end": { icon: "goLive", word: "Go to end" },
};

// At an opened file's end: nothing comes after it. (Offline, live still
// follows the head, which moves on once the robot is back.)
function atFileEnd() {
    return pos.live && rec.source === "file";
}

// Every render, so only what changed is written: a new text node on every
// frame would have the browser lay the bar out again each time.
function paintBar() {
    const file = rec?.source === "file";
    const playing = pos !== null && (pos.live ? !file : pos.mode === "playing");
    oldestButton.disabled = prevButton.disabled = !pos;
    nextButton.disabled = !pos || pos.live;
    playButton.disabled = !pos || atFileEnd();
    setAttr(oldestButton, "title", file ? "Start Home" : "Oldest Home");
    paintPlay(playing);
    paintFailure(failPrev, -1);
    paintFailure(failNext, 1);
    paintLive();
    paintSpan();
    painted = { pos, t: pos ? C.shownTime(pos, rec) : null };
}

const FAILURE_TITLE = { [-1]: ["Previous failure", "Shift+←"], 1: ["Next failure", "Shift+→"] };
function paintFailure(button, dir) {
    const { fails } = shown;
    const f = KleinView.failureStep(fails, pos, dir);
    const [name, key] = FAILURE_TITLE[dir];
    button.disabled = !f;
    setAttr(button, "title", f ? `${name}, ${fails.indexOf(f) + 1} of ${fails.length} ${key}` : `${name} ${key}`);
}

let playIcon = null;
function paintPlay(playing) {
    const name = playing ? "pause" : "play";
    if (playIcon !== name) playButton.innerHTML = KleinIcons.icon(name);
    playIcon = name;
    setAttr(playButton, "aria-label", playing ? "Pause" : "Play");
    setAttr(playButton, "title", playing ? "Pause Space" : "Play Space");
}

// A file is at its end while live.
function liveState() {
    const { mode } = shown;
    if (mode === "past") return "go-live";
    if (mode === "file") return pos && !pos.live ? "go-end" : "end";
    return mode === "offline" ? "offline" : "live";
}

function liveActs(state) {
    return state === "go-live" || state === "go-end";
}

function liveTitle(state) {
    const { detail, offline } = shown;
    if (liveActs(state)) return `${pos.mode === "playing" ? "Playing" : "Paused"} · End`;
    if (state === "offline") return `Last seen ${F.since(offline)} ago${detail ? `\n${detail}` : ""}`;
    return detail || LIVE[state].word;
}

function paintLive() {
    const state = liveState();
    const { mark, icon, word } = LIVE[state];
    if (liveBox.dataset.mode !== shown.mode) liveBox.dataset.mode = shown.mode;
    if (liveBox.dataset.state !== state) {
        liveBox.dataset.state = state;
        liveMark.innerHTML = mark ? KleinIcons.modeMark(mark) : KleinIcons.icon(icon);
        liveBox.setAttribute("aria-disabled", String(!liveActs(state)));
        liveBox.tabIndex = liveActs(state) ? 0 : -1;
    }
    setText(liveWord, word);
    setAttr(liveBox, "title", liveTitle(state));
}

// Hidden without a window (its slot kept); left alone while being typed.
function paintSpan() {
    const w = W.get();
    spanGroup.toggleAttribute("data-empty", !w);
    const text = w ? F.formatWindow(w.span) : "";
    if (document.activeElement !== spanInput && spanInput.value !== text) spanInput.value = text;
}

// Live, it pauses at the head's seq at the time last painted, so nothing jumps.
function togglePlay() {
    if (!pos || atFileEnd()) return false;
    if (pos.mode === "live") {
        setClock(C.pause(pos.seg, pos.seq, painted.pos === pos ? painted.t : C.shownTime(pos, rec)));
    } else if (pos.mode === "playing") {
        setClock(C.pause(pos.seg, pos.seq, pos.t));
    } else {
        setClock(C.play(pos.seg, pos.seq, performance.now(), pos.t));
    }
    return true;
}

oldestButton.addEventListener("click", () => actions.oldest());
prevButton.addEventListener("click", () => stepRow(-1));
nextButton.addEventListener("click", () => stepRow(1));
playButton.addEventListener("click", togglePlay);
liveBox.addEventListener("click", () => {
    if (liveActs(liveBox.dataset.state)) goLive();
});
shorterButton.addEventListener("click", () => W.step(-1));
longerButton.addEventListener("click", () => W.step(1));
W.onMove(paintSpan);
// Enter applies the typed length (leaving otherwise puts the old one back);
// Esc cancels and stops here, before the dashboard's Esc chain.
let selectOnUp = false;
spanInput.addEventListener("focus", () => {
    spanInput.select();
    selectOnUp = true;
});
spanInput.addEventListener("mouseup", (event) => {
    if (selectOnUp) event.preventDefault();
    selectOnUp = false;
});
spanInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
        const us = W.parseSpan(spanInput.value);
        if (us !== null) W.setSpan(us);
    } else if (event.key !== "Escape") {
        return;
    }
    event.preventDefault();
    event.stopPropagation();
    spanInput.blur();
});
spanInput.addEventListener("blur", paintSpan);
failPrev.addEventListener("click", () => stepFailure(-1));
failNext.addEventListener("click", () => stepFailure(1));
// A mouse click lets go of the focus, so the keys work at once.
blurOnClick(bar);
paintBar();                         // greyed until there is a recording

// Each action says whether it acted: one with nothing to do here is left to
// the browser. Esc's last step is `live`.
const actions = {
    stepBack: () => stepRow(-1),
    stepForward: () => stepRow(1),
    previousFailure: () => stepFailure(-1),
    nextFailure: () => stepFailure(1),
    playPause: () => togglePlay(),
    oldest: () => Boolean(pos) && acted(goOldest),
    live: () => Boolean(pos) && !pos.live && acted(goLive),
};

function acted(fn) {
    fn();
    return true;
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, goTo, goLive, goToFailure, actions, connect };

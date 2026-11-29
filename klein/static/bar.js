// bar.js — the bar (docs/ui-rules.md §7.8), one 32 px row: the transport
// (oldest, previous, play/pause, next), the failure stepper (the pin-shaped
// arrows, the failure mark and the count: "n/N" while the cursor is on
// failure n, else N; its slot kept, empty, with no failures), the live box,
// the clock and − 30 s +; the overview strip after them is overview.js's.
// The live box (§7.10) is one control in one place, the mode and the way
// out of it: `● Live`, Go live in the past, `● End` at a file's end and Go
// to end elsewhere in it, Offline. The clock counts up from the session's
// start (`2:21.5`), in a file over its length, or offline the time since
// last seen; the absolute time is only its tooltip. − 30 s + is the
// window's length (KleinWindow): − and + step its ladder, and the length
// can be typed (KleinWindow.parseSpan; Enter applies, Esc cancels). It
// also has the cursor keys' actions, each doing what its
// button does (app.js's key listener runs them), and makes the shared
// cursor's moves from the bar: a step to the Log's previous or next row as
// filtered, from either view (KleinLog.step), the previous or next failure
// (Shift+arrows, a pin's click: goToFailure), play and pause, Home, back to
// live, and a Log row's click (KleinLog.onPick).
// app.js calls KleinBar.update on every render and connects its seek
// (KleinBar.connect).
// See docs/architecture.md, "The bar and strips".

import * as C from "./cursor.js";
import * as F from "./format.js";
import * as W from "./window.js";
import * as KleinView from "./view.js";
import * as KleinIcons from "./icons.js";
import * as KleinLog from "./log.js";
import { blurOnClick, setText, setAttr } from "./ui.js";

// app.js: move the shared cursor, and select a failure's node.
let hooks = { seek() {}, selectFailing() {} };
let rec = null;                     // the recording last shown
let pos = null;                     // the position last shown, or moved to here since
let shown = { mode: "offline", detail: "", offline: 0, fails: [], at: -1 };   // update()'s context

// What the dashboard shows, from app.js's render(): the recording (null
// without one), the cursor's position (KleinCursor.cursorPos), the bar's
// mode (KleinView.frame's) and {detail, offline, fails, at}: the
// connection in words (the mode word's tooltip), how long klein or the
// robot has been away (µs; the offline clock, which app.js repaints once a
// second), the failures (KleinRecording.failures) and the index of the one
// the cursor is on (KleinView.failureAt, -1 for none).
function update(recording, position, mode, context) {
    rec = recording || null;
    pos = rec ? position : null;
    shown = { mode, ...context };
    paintBar();
}

// ------------------------------------------------------------------ //
// The shared cursor's moves
// ------------------------------------------------------------------ //
// Move the shared cursor. The position is set here too, so a second key
// press before the next frame acts from there.
function setClock(clock) {
    pos = C.cursorPos(clock, performance.now(), rec);
    hooks.seek(clock);
}

// Pause just after the record (segId, seq): a step, or a Log row's click.
function goTo(segId, seq) {
    KleinLog.setFollow(false);
    setClock(C.pause(segId, seq + 1));
}

function goLive() {
    KleinLog.setFollow(true);
    setClock(C.live());
}

// A failure (KleinRecording.failures): paused just after its root's
// record, its node selected. Shift+arrows and a pin's click.
function goToFailure(f) {
    KleinLog.setFollow(false);
    setClock(C.pause(f.segId, f.seq));
    hooks.selectFailing(f);
}

// Shift+← (dir -1) or Shift+→ (1): the previous or next failure from the
// cursor (KleinView.failureStep). False when there is none that way.
function stepFailure(dir) {
    const f = KleinView.failureStep(shown.fails, pos, dir);
    if (f) goToFailure(f);
    return Boolean(f);
}

// Home: paused at the oldest kept moment.
function goOldest() {
    KleinLog.setFollow(false);
    setClock(C.pauseAt(rec, rec.tMin));
}

// One row up (-1) or down (+1) the Log as filtered (KleinLog.step), whichever
// view is shown: the step buttons and ←/→. At either end the cursor stays
// put. False when the key does nothing here.
function stepRow(dir) {
    if (!pos) return false;
    const row = KleinLog.step(pos, dir);
    if (row) goTo(row.seg, row.seq);
    return row !== false;
}

// ------------------------------------------------------------------ //
// The bar
// ------------------------------------------------------------------ //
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
const clockEl = document.getElementById("tr-clock");
const steps = document.getElementById("tr-steps");
const failPrev = document.getElementById("tr-fail-prev");
const failNext = document.getElementById("tr-fail-next");
const failCount = document.getElementById("tr-fail-count");
let painted = { pos: null, t: null };   // the position the bar last painted, and its time

oldestButton.innerHTML = KleinIcons.icon("skipBack");
prevButton.innerHTML = KleinIcons.icon("chevronLeft");
nextButton.innerHTML = KleinIcons.icon("chevronRight");
shorterButton.innerHTML = KleinIcons.icon("minus");
longerButton.innerHTML = KleinIcons.icon("plus");
failPrev.innerHTML = KleinIcons.icon("pinPrev");
failNext.innerHTML = KleinIcons.icon("pinNext");
document.getElementById("tr-fail-mark").innerHTML = KleinIcons.statusMark("FAILURE");

// The live box's states: its mark (a mode mark before the word) or icon
// (after it, on the two that act) and its word.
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
    paintSteps();
    paintLive();
    paintClock();
    paintSpan();
}

// The failure stepper: hidden (its slot kept) with no failures; each arrow
// disabled with nothing that way.
function paintSteps() {
    const { fails, at } = shown;
    steps.toggleAttribute("data-empty", !pos || fails.length === 0);
    setText(failCount, at >= 0 ? `${at + 1}/${fails.length}` : String(fails.length));
    failPrev.disabled = !KleinView.failureStep(fails, pos, -1);
    failNext.disabled = !KleinView.failureStep(fails, pos, 1);
}

let playIcon = null;
function paintPlay(playing) {
    const name = playing ? "pause" : "play";
    if (playIcon !== name) playButton.innerHTML = KleinIcons.icon(name);
    playIcon = name;
    setAttr(playButton, "aria-label", playing ? "Pause" : "Play");
    setAttr(playButton, "title", playing ? "Pause Space" : "Play Space");
}

// The live box's state for the mode: a file is at its end while live.
function liveState() {
    const { mode } = shown;
    if (mode === "past") return "go-live";
    if (mode === "file") return pos && !pos.live ? "go-end" : "end";
    return mode === "offline" ? "offline" : "live";
}

// Whether the live box acts: Go live, Go to end.
function liveActs(state) {
    return state === "go-live" || state === "go-end";
}

// Its tooltip: the connection in words; offline the time since last seen
// first; on the two that act, where the cursor is and the key.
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

// − 30 s +: the window's length, hidden (its slot kept) without one; left
// alone while it is being typed.
function paintSpan() {
    const w = W.get();
    spanGroup.toggleAttribute("data-empty", !w);
    const text = w ? F.formatWindow(w.span) : "";
    if (document.activeElement !== spanInput && spanInput.value !== text) spanInput.value = text;
}

// The clock's words and tooltip for the mode, at the moment shown.
function clockWords() {
    const { mode, offline } = shown;
    const head = rec && rec.head !== null ? C.headTime(rec) : null;
    if (mode === "offline") {
        return [F.since(offline), "",
                head === null ? "" : `Last seen ${F.abs(head)}`];
    }
    if (!pos) return ["", "", ""];              // the latest frames: no recording
    const t = painted.t;
    const o = rec.tOrigin;
    return [F.elapsed(t - o), mode === "file" ? ` / ${F.elapsed(head - o)}` : "", F.abs(t)];
}

function paintClock() {
    painted = { pos, t: pos ? C.shownTime(pos, rec) : null };
    const [time, of, title] = clockWords();
    const html = of ? `${time}<span class="tr-of">${of}</span>` : time;
    if (clockEl.innerHTML !== html) clockEl.innerHTML = html;
    setAttr(clockEl, "title", title);
    if (clockEl.dataset.mode !== shown.mode) clockEl.dataset.mode = shown.mode;
}

// Pause at the moment shown (live: the head's seq at the time last painted,
// so nothing jumps), or play from it. False when there is nothing to play:
// no recording, or an opened file's end.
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
// The typed length: the field selects all on focus (and on the click that
// focused it); Enter applies what it names, anything else puts the old
// length back; Esc cancels. Both leave the field, so the keys work at once,
// and Esc stops here, before the dashboard's Esc chain.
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
KleinLog.onPick(goTo);
// A mouse click on any of the bar's buttons lets go of the focus, so the
// keys work at once.
blurOnClick(bar);
paintBar();                         // greyed until there is a recording

// ------------------------------------------------------------------ //
// The keys' actions
// ------------------------------------------------------------------ //
// Named in keys.js, run by app.js's one key listener. Each does what its
// button does and says whether it acted: one with nothing to do here (no
// recording, → or ↓ from live, End while live) is left to the browser.
// Esc's last step is `live`.
const actions = {
    stepBack: () => stepRow(-1),
    stepForward: () => stepRow(1),
    previousFailure: () => stepFailure(-1),
    nextFailure: () => stepFailure(1),
    playPause: () => togglePlay(),
    oldest: () => Boolean(pos) && acted(goOldest),
    live: () => Boolean(pos) && !pos.live && acted(goLive),
};

// fn(), a move that always acts.
function acted(fn) {
    fn();
    return true;
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, goLive, goToFailure, actions, connect };

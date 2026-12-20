// inspector.js — the inspector (docs/ui-rules.md §3, "Inspector"): a panel
// on the right, from below the top strip down to the bar (in the Timeline
// view docked at the map pane's right edge, down to the Timeline: timeline.css),
// open only while a node or a key is selected (data-kind). Its header, as tall
// as it needs, holds the subject's status mark and name (wrapping after a "_",
// "/" or "::"), faint after it a node's #uid, under it a key's board (as
// the Blackboard panel names it, the full path in the tooltip),
// a node's Solo and Hide (S and H; greyed on the root, "The whole tree"),
// the other view's icon ("Open in Timeline 2" from the Tree view, "Open in
// Tree 1" from the Timeline view) and ✕. Under it a body that scrolls, one
// <section data-section> per section of the subject's kind (sections.js
// decides and writes them): each hidden while its data is null, rewritten
// only when its data changed. ‹ › are the panel's own, made once and set
// round the activity section's strip, so they stay the same buttons while
// the strip moves on. One listener serves every section's buttons
// (data-uid selects a node, data-board / data-key a key, data-step steps,
// the strip's press moves the cursor, onto a pin within reach).
// app.js paints it on every render (show) and connects its hooks
// (connect). See docs/architecture.md, "Selection".

import * as KleinIcons from "./icons.js";
import * as KleinSections from "./sections.js";
import { blurOnClick, el } from "./ui.js";
import { wrappableHtml } from "./format.js";

const PIN_REACH = 4;                // px: a press this close to a pin goes to its failure

// Its width, --inspector-width, which the camera keeps clear while it is
// open (app.js): read from the token, since the camera asks before the
// panel is shown.
function width() {
    return parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--inspector-width"));
}

// app.js: select a node (a path, writer or reader button) or a key (a
// port's {key}), clear the selection (✕), step to the selection's previous
// (-1) or next (+1) change, pause the cursor at a time (the strip), open a
// view and say which view is shown, and solo or hide a node (its uid).
let hooks = { select() {}, clearSelection() {}, step() {}, seekTo() {}, openView() {}, view: () => "tree",
              solo() {}, hide() {} };

const panel = document.getElementById("inspector");
const body = document.getElementById("insp-body");
const head = { cap: document.getElementById("insp-cap"), name: document.getElementById("insp-name"),
               sub: document.getElementById("insp-sub") };
const openButton = document.getElementById("insp-open");
document.getElementById("insp-close").innerHTML = KleinIcons.icon("x");
document.getElementById("insp-close").addEventListener("click", () => hooks.clearSelection());
openButton.addEventListener("click", () => hooks.openView(openButton.dataset.view));
const shapeButtons = { solo: document.getElementById("insp-solo"), hide: document.getElementById("insp-hide") };
for (const [action, button] of Object.entries(shapeButtons)) {
    button.innerHTML = KleinIcons.icon(action);
    button.dataset.title = button.title;
    button.addEventListener("click", () => hooks[action](Number(panel.dataset.uid)));
}
body.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button?.dataset.uid) hooks.select({ kind: "node", uid: Number(button.dataset.uid) });
    else if (button?.dataset.key) hooks.select({ kind: "key", board: button.dataset.board, key: button.dataset.key });
    else if (button?.dataset.step) hooks.step(Number(button.dataset.step));
});
blurOnClick(panel);

// ‹ and ›, enabled while the subject has a previous or a next change.
const stepButtons = [[-1, "insp-prev", "Previous change", "[", "chevronLeft"],
                     [1, "insp-next", "Next change", "]", "chevronRight"]].map(([dir, id, name, key, mark]) => {
    const b = el("button", "icon-button");
    Object.assign(b, { id, type: "button", title: `${name} ${key}`, innerHTML: KleinIcons.icon(mark) });
    b.dataset.step = dir;
    b.setAttribute("aria-label", name);
    return b;
});

// The strip's width, kept current by an observer on the strip shown
// rather than read (a layout) on every render; a new width repaints what
// was last shown.
let stripWidth = 0;
let last = null;
const resized = new ResizeObserver(() => {
    const w = body.querySelector("#insp-strip")?.clientWidth || 0;
    if (w === stripWidth) return;
    stripWidth = w;
    if (last) show(last);
});

// A press on the strip pauses the cursor there, or on the failure within
// reach of it (the window and failures it was drawn for are on it).
body.addEventListener("pointerdown", (event) => {
    const strip = event.target.closest("#insp-strip");
    if (event.button || !strip || !strip.dataset.t0 || !stripWidth) return;
    const t0 = Number(strip.dataset.t0), t1 = Number(strip.dataset.t1);
    const failures = strip.dataset.failures ? strip.dataset.failures.split(" ").map(Number) : [];
    const k = stripWidth / (t1 - t0);
    const x = event.clientX - strip.getBoundingClientRect().left;
    const off = (f) => Math.abs((f - t0) * k - x);
    let pin = null;                 // the nearest within reach
    for (const f of failures) if (off(f) <= PIN_REACH && (pin === null || off(f) < off(pin))) pin = f;
    hooks.seekTo(pin ?? t0 + x / k);
});

let shownKind = null;
let headKey = null;
const sectionKeys = new Map();      // id → the JSON of the data its section shows

// Show the selection, {world, subject} (sections.js describe), or null to
// close the panel.
function show(shown) {
    last = shown;
    const kind = shown?.subject.kind || null;
    const sections = kind ? KleinSections.describe(shown.world, shown.subject, stripWidth) : [];
    if (kind !== shownKind) open(kind, sections);
    if (!kind) return;
    paintHead(header(shown));
    for (const { id, data } of sections) paintSection(kind, id, data);
}

// The panel opened on a kind of subject (or closed, null): an empty section
// per id, hidden until painted.
function open(kind, sections) {
    shownKind = kind;
    headKey = null;
    sectionKeys.clear();
    panel.hidden = !kind;
    document.body.classList.toggle("inspecting", Boolean(kind));
    if (kind) panel.dataset.kind = kind;
    else {
        delete panel.dataset.kind;
        delete panel.dataset.uid;
    }
    body.innerHTML = sections.map(({ id }) => `<section data-section="${id}" hidden></section>`).join("");
    const activity = body.querySelector("[data-section=activity]");
    activity?.append(stepButtons[0], el("div", "insp-activity"), stepButtons[1]);
}

// A section's markup goes in it, the activity's between ‹ and ›, which
// are enabled by its data.
function paintSection(kind, id, data) {
    const section = body.querySelector(`[data-section="${id}"]`);
    section.hidden = data === null;
    if (id === "activity") stepButtons.forEach((b, i) => { b.disabled = !data?.steps[i]; });
    const key = JSON.stringify(data);
    if (data === null || key === sectionKeys.get(id)) return;
    sectionKeys.set(id, key);
    (section.querySelector(".insp-activity") || section).innerHTML = KleinSections.render(kind, id, data);
    const strip = section.querySelector("#insp-strip");
    if (strip) {
        resized.disconnect();
        resized.observe(strip);
    }
}

// What the header says: a node's status, name and #uid, and whether it is
// the root (Solo and Hide would leave nothing); a key's name and board.
function header({ world, subject }) {
    const other = hooks.view() === "timeline" ? "tree" : "timeline";
    if (subject.kind === "key") return { kind: "key", name: subject.key, sub: subject.label, board: subject.board, other };
    const { uid, name } = subject.data;
    const { status, from } = world.status?.[uid] || { status: "IDLE", from: null };
    return { kind: "node", uid, name, sub: `#${uid}`, status, from: from || null, root: !subject.path.length, other };
}

function paintHead(h) {
    const key = JSON.stringify(h);
    if (key === headKey) return;
    headKey = key;
    paintOpen(h.other);
    head.name.innerHTML = wrappableHtml(h.name);
    head.name.title = h.name;
    head.sub.textContent = h.sub;
    const node = h.kind === "node";
    head.name.classList.toggle("insp-mono", !node);
    head.sub.classList.toggle("insp-mono", node);
    head.sub.title = node ? "" : h.board;
    head.cap.innerHTML = node ? KleinIcons.statusMark(h.status, h.from) : "";
    head.cap.title = node ? KleinIcons.statusWord(h.status, h.from) : "";
    if (!node) {
        delete panel.dataset.uid;
        return;
    }
    panel.dataset.uid = h.uid;
    for (const button of Object.values(shapeButtons)) {
        button.disabled = h.root;
        button.title = h.root ? "The whole tree" : button.dataset.title;
    }
}

// The other view's button: its rail icon, and its name and key.
const OPEN = { tree: ["Open in Tree", "1"], timeline: ["Open in Timeline", "2"] };
function paintOpen(view) {
    const [label, key] = OPEN[view];
    openButton.dataset.view = view;
    openButton.innerHTML = KleinIcons.icon(view);
    openButton.setAttribute("aria-label", label);
    openButton.title = `${label} ${key}`;
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { show, connect, width };

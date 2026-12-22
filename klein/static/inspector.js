// inspector.js — the inspector (docs/ui-rules.md §3, "Inspector"): a panel
// on the right, from below the top strip down to the bar. Open only while a
// node or a key is selected (data-kind); its body is one <section
// data-section> per section of the subject's kind (sections.js), each
// rewritten only when its data changed. See docs/architecture.md, "Selection".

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

// ‹ › are made once and set round the activity section's strip, so they
// stay the same buttons while the strip moves on.
const stepButtons = [[-1, "insp-prev", "Previous change", "[", "chevronLeft"],
                     [1, "insp-next", "Next change", "]", "chevronRight"]].map(([dir, id, name, key, mark]) => {
    const b = el("button", "icon-button");
    Object.assign(b, { id, type: "button", title: `${name} ${key}`, innerHTML: KleinIcons.icon(mark) });
    b.dataset.step = dir;
    b.setAttribute("aria-label", name);
    return b;
});

// Kept current by an observer rather than read (a layout) on every render.
let stripWidth = 0;
let last = null;
const resized = new ResizeObserver(() => {
    const w = body.querySelector("#insp-strip")?.clientWidth || 0;
    if (w === stripWidth) return;
    stripWidth = w;
    if (last) show(last);
});

// The window and failures the strip was drawn for are on it.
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

// {world, subject} (sections.js describe), or null to close the panel.
function show(shown) {
    last = shown;
    const kind = shown?.subject.kind || null;
    const sections = kind ? KleinSections.describe(shown.world, shown.subject, stripWidth) : [];
    if (kind !== shownKind) open(kind, sections);
    if (!kind) return;
    paintHead(header(shown));
    for (const { id, data } of sections) paintSection(kind, id, data);
}

function open(kind, sections) {
    shownKind = kind;
    headKey = null;
    sectionKeys.clear();
    panel.hidden = !kind;
    // For the stylesheets, as a body:has() would recheck the page on every DOM change.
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

// `root`: Solo and Hide would leave nothing.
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

const OPEN = { tree: ["Open in Tree", "1"], timeline: ["Open in Timeline", "2"] };
function paintOpen(view) {
    const [label, key] = OPEN[view];
    openButton.dataset.view = view;
    openButton.innerHTML = KleinIcons.icon(view);
    openButton.setAttribute("aria-label", label);
    openButton.title = `${label} ${key}`;
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { show, connect, width };

// inspector.js — the inspector (docs/ui-rules.md §3, "Inspector"): a panel
// on the right, from below the top strip down to the bar (in the Timeline
// view docked at the map pane's right edge, down to the Timeline: timeline.css),
// open only while a node or a key is selected (data-kind). Its header holds the
// subject's status mark and name, faint after it a node's #uid or a key's
// board (as the Blackboard panel names it, the full path in the tooltip),
// a node's Solo and Hide (S and H; greyed on the root, "The whole tree"),
// the other view's icon ("Open in Timeline 2" from the Tree view, "Open in
// Tree 1" from the Timeline view) and ✕. A node: its path (each ancestor a
// button that selects it) and its type when that differs from its name; a
// key: its value at the moment shown with the renderer's detail
// (renderers.js). Then, with a recording shown, the activity strip over the
// shared window (lanes.js: a node's Timeline row with its failure pins, a
// key's sparkline, segments or change ticks) with the cursor line, a press
// on it moving the cursor (onto a pin within reach), and ‹ › at its ends,
// the [ and ] keys' buttons, each disabled with no change that way; under
// it one line of facts (KleinFacts.nodeFacts, keyFacts), a node's with its
// ✓ / ✕ counts in the window. Last a node's ports, with the blackboard
// value each pointer reaches at the moment shown (KleinView.portValues), or
// a key's writers and readers, each a button with the node's status mark
// at the moment shown that selects the node.
// app.js paints it on every render (show) and connects its hooks
// (connect); it rewrites the panel only when what it says changed.
// See docs/architecture.md, "Selection".

import * as KleinIcons from "./icons.js";
import * as KleinView from "./view.js";
import * as KleinLanes from "./lanes.js";
import { renderValue } from "./renderers.js";
import { blurOnClick } from "./ui.js";

const PIN_REACH = 4;                // px: a press this close to a pin goes to its failure

// Its width, --inspector-width, which the camera keeps clear while it is
// open (app.js): read from the token, since the camera asks before the
// panel is shown.
function width() {
    return parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--inspector-width"));
}

// app.js: select a node (a path, writer or reader button), clear the
// selection (✕), step to the selection's previous (-1) or next (+1)
// change, pause the cursor at a time (the strip), open a view and say which
// view is shown, and solo or hide a node (its uid).
let hooks = { select() {}, clearSelection() {}, step() {}, seekTo() {}, openView() {}, view: () => "tree",
              solo() {}, hide() {} };

const panel = document.getElementById("inspector");
const parts = {
    cap: document.getElementById("insp-cap"),
    name: document.getElementById("insp-name"),
    sub: document.getElementById("insp-sub"),
    where: document.getElementById("insp-where"),
    path: document.getElementById("insp-path"),
    type: document.getElementById("insp-type"),
    ports: document.getElementById("insp-ports"),
    portList: document.getElementById("insp-port-list"),
    key: document.getElementById("insp-key"),
    value: document.getElementById("insp-value"),
    detail: document.getElementById("insp-detail"),
    activity: document.getElementById("insp-activity"),
    strip: document.getElementById("insp-strip"),
    lead: document.getElementById("insp-lead"),
    counts: document.getElementById("insp-counts"),
    links: document.getElementById("insp-links"),
    writers: document.getElementById("insp-writers"),
    readers: document.getElementById("insp-readers"),
};

const openButton = document.getElementById("insp-open");
const stepButtons = [document.getElementById("insp-prev"), document.getElementById("insp-next")];
document.getElementById("insp-close").innerHTML = KleinIcons.icon("x");
stepButtons[0].innerHTML = KleinIcons.icon("chevronLeft");
stepButtons[1].innerHTML = KleinIcons.icon("chevronRight");
document.getElementById("insp-close").addEventListener("click", () => hooks.clearSelection());
openButton.addEventListener("click", () => hooks.openView(openButton.dataset.view));
stepButtons.forEach((b, i) => b.addEventListener("click", () => hooks.step(i ? 1 : -1)));
const shapeButtons = { solo: document.getElementById("insp-solo"), hide: document.getElementById("insp-hide") };
for (const [action, button] of Object.entries(shapeButtons)) {
    button.innerHTML = KleinIcons.icon(action);
    button.dataset.title = button.title;
    button.addEventListener("click", () => hooks[action](Number(panel.dataset.uid)));
}
for (const nodes of [parts.path, parts.links]) {
    nodes.addEventListener("click", (event) => {
        const button = event.target.closest("button[data-uid]");
        if (button) hooks.select({ kind: "node", uid: Number(button.dataset.uid) });
    });
}
blurOnClick(panel);

// The strip's width, kept current by an observer rather than read (a
// layout) on every render; a new width repaints what was last shown.
let stripWidth = 0;
let lastSubject = null;
new ResizeObserver(() => {
    const w = parts.strip.clientWidth;
    if (w === stripWidth) return;
    stripWidth = w;
    if (lastSubject) show(lastSubject);
}).observe(parts.strip);

// The window the strip was last drawn for, and its failures (a press near
// one goes there).
let stripTimes = null;

parts.strip.addEventListener("pointerdown", (event) => {
    if (event.button || !stripTimes || !stripWidth) return;
    const { t0, t1, failures } = stripTimes;
    const k = stripWidth / (t1 - t0);
    const x = event.clientX - parts.strip.getBoundingClientRect().left;
    const off = (f) => Math.abs((f - t0) * k - x);
    let pin = null;                 // the nearest within reach
    for (const f of failures) if (off(f) <= PIN_REACH && (pin === null || off(f) < off(pin))) pin = f;
    hooks.seekTo(pin ?? t0 + x / k);
});

// The strip as drawn at stripWidth from an activity ({t0, t1, t} and a
// node's {marks, facts} or a key's {lane, end, facts}; KleinFacts'
// nodeActivity, keyActivity): {kind, html, t0, t1, cursor}, cursor its x
// (null outside the window).
function describeStrip(act, kind) {
    const { t0, t1, t } = act;
    const k = stripWidth / Math.max(1, t1 - t0);
    const drawn = kind === "node"
        ? { kind, html: KleinLanes.nodeStrip(act.marks, t0, k, t) }
        : KleinLanes.keyStrip(act.lane, t0, t1, stripWidth, act.end, t);
    const x = (t - t0) * k;
    return { ...drawn, t0, t1, cursor: x >= 0 && x <= stripWidth ? Math.round(x * 100) / 100 : null };
}

// What the panel says about node (a hierarchy node) in state `entry`
// ({status, from}) with `boards` and `activity` at the moment shown: plain
// data, so a repaint can tell whether anything changed.
function describeNode({ node, entry, boards, activity }) {
    const data = node.data;
    const { status, from } = entry || { status: "IDLE", from: null };
    return {
        kind: "node", uid: data.uid, name: data.name, status, from: from || null, sub: `#${data.uid}`,
        path: node.ancestors().slice(1).reverse().map((a) => ({ uid: a.data.uid, name: a.data.name })),
        type: data.type && data.type !== data.name ? data.type : "",
        ports: KleinView.portValues(data, boards).map((p) => ({
            port: p.port, text: p.text, value: p.has ? renderValue(p.value).summary : null,
        })),
        strip: activity && stripWidth ? describeStrip(activity, "node") : null,
        facts: activity?.facts || null,
    };
}

// What it says about a key: {board, key} with its board's `label`, its
// `writers` and `readers` (blackboard.js keyInfo) with their state in
// `status`, and `boards` and `activity` at the moment shown.
function describeKey({ board, key, label, writers, readers, status, boards, activity }) {
    const shown = renderValue(boards?.[board]?.[key]);
    const live = (nodes) => nodes.map((n) => ({ ...n, state: status?.[n.uid] || null }));
    return { kind: "key", board, name: key, sub: label, writers: live(writers), readers: live(readers),
             value: shown.summary, missing: Boolean(shown.missing), detail: shown.detail,
             strip: activity && stripWidth ? describeStrip(activity, "key") : null,
             facts: activity?.facts || null };
}

let shownKey = null;
let activityKey = null;

// Show the selection: {kind: "node", node, entry, boards, steps, activity}
// or {kind: "key", board, key, label, writers, readers, status, boards,
// steps, activity} (steps: whether it has a previous and a next change;
// activity: KleinFacts' nodeActivity or keyActivity with the window's {t0,
// t1} and the cursor's t, or null without a recording shown), or null to
// close the panel. The strip and its facts, which move on as live time
// does, are repainted apart from the rest.
function show(subject) {
    lastSubject = subject;
    const { strip = null, facts = null, ...shown } = subject
        ? { ...(subject.kind === "key" ? describeKey(subject) : describeNode(subject)),
            other: hooks.view() === "timeline" ? "tree" : "timeline" }
        : {};
    stripTimes = subject?.activity
        ? { t0: subject.activity.t0, t1: subject.activity.t1,
            failures: subject.activity.marks?.failures || [] }
        : null;
    const key = subject ? JSON.stringify(shown) : null;
    if (key !== shownKey) {
        shownKey = key;
        activityKey = null;
        paint(subject ? shown : null);
    }
    const activity = subject && { strip, facts, steps: subject.steps || [false, false] };
    const actKey = JSON.stringify(activity);
    if (subject && actKey !== activityKey) {
        activityKey = actKey;
        paintActivity(activity);
    }
}

function paint(shown) {
    panel.hidden = !shown;
    document.body.classList.toggle("inspecting", Boolean(shown));
    if (!shown) {
        delete panel.dataset.kind;
        delete panel.dataset.uid;
        return;
    }
    panel.dataset.kind = shown.kind;
    paintOpen(shown.other);
    parts.name.textContent = shown.name;
    parts.name.title = shown.name;
    parts.sub.textContent = shown.sub;
    for (const part of [parts.where, parts.ports]) part.hidden = shown.kind !== "node";
    for (const part of [parts.key, parts.links]) part.hidden = shown.kind !== "key";
    if (shown.kind === "key") paintKey(shown);
    else paintNode(shown);
}

function paintNode(shown) {
    panel.dataset.uid = shown.uid;
    const root = !shown.path.length;            // Solo and Hide would leave nothing
    for (const button of Object.values(shapeButtons)) {
        button.disabled = root;
        button.title = root ? "The whole tree" : button.dataset.title;
    }
    parts.name.classList.remove("insp-mono");
    parts.sub.classList.add("insp-mono");
    parts.sub.title = "";
    parts.cap.innerHTML = KleinIcons.statusMark(shown.status, shown.from);
    parts.cap.title = KleinIcons.statusWord(shown.status, shown.from);
    parts.path.replaceChildren(...pathParts(shown.path));
    parts.type.textContent = shown.type;
    parts.type.hidden = !shown.type;
    parts.ports.hidden = !shown.ports.length;
    parts.portList.replaceChildren(...shown.ports.flatMap(portParts));
}

function paintKey(shown) {
    delete panel.dataset.uid;
    parts.name.classList.add("insp-mono");
    parts.sub.classList.remove("insp-mono");
    parts.sub.title = shown.board;
    parts.cap.innerHTML = "";
    parts.cap.title = "";
    parts.value.textContent = shown.value;
    parts.value.classList.toggle("insp-unset", shown.missing);
    parts.detail.hidden = !shown.detail.length;
    parts.detail.replaceChildren(...shown.detail.flatMap(detailParts));
    parts.writers.replaceChildren(...nodeButtons(shown.writers));
    parts.readers.replaceChildren(...nodeButtons(shown.readers));
}

// The strip, the cursor on it, ‹ › and the facts under it; none of it
// without a recording shown.
function paintActivity({ strip, facts, steps }) {
    stepButtons.forEach((b, i) => { b.disabled = !steps[i]; });
    parts.activity.hidden = !facts;
    if (!facts) return;
    parts.strip.dataset.kind = strip?.kind || "";
    parts.strip.dataset.t0 = strip?.t0 ?? "";
    parts.strip.dataset.t1 = strip?.t1 ?? "";
    parts.strip.innerHTML = (strip?.html || "") + (strip?.cursor == null ? ""
        : `<i class="insp-cursor" data-shape="cursor" style="left:${strip.cursor}px"></i>`);
    parts.lead.textContent = facts.lead;
    const counted = facts.ok || facts.bad;
    parts.counts.title = counted ? "In the window" : "";
    if (counted) {
        parts.counts.dataset.ok = facts.ok;
        parts.counts.dataset.bad = facts.bad;
        parts.counts.innerHTML = `${facts.ok}${KleinIcons.statusMark("SUCCESS")}`
            + `<span class="insp-count-gap"></span>${facts.bad}${KleinIcons.statusMark("FAILURE")}`;
    } else {
        delete parts.counts.dataset.ok;
        delete parts.counts.dataset.bad;
        parts.counts.textContent = facts.count || "";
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

// The path: each ancestor a button that selects it, "/" between them.
function pathParts(path) {
    return path.flatMap((a, i) => {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.uid = a.uid;
        button.textContent = a.name;
        if (i === 0) return [button];
        const slash = document.createElement("span");
        slash.className = "insp-slash";
        slash.textContent = "/";
        return [slash, button];
    });
}

// One port's row: its name, then the value its pointer reaches (if set) and
// the port as written, faint, or the literal as written.
function portParts({ port, text, value }) {
    const dt = document.createElement("dt");
    dt.textContent = port;
    const dd = document.createElement("dd");
    dd.dataset.port = port;
    dd.title = value === null ? text : `${value} ${text}`;
    if (value !== null) {
        dd.dataset.value = value;
        const v = dd.appendChild(document.createElement("span"));
        v.className = "insp-value";
        v.textContent = value;
        dd.append(" ");
    }
    const raw = dd.appendChild(document.createElement("span"));
    raw.className = value === null ? "insp-text" : "insp-via";
    raw.textContent = text;
    return [dt, dd];
}

// One entry of a value's detail (renderers.js): a labelled field, or with
// a null label a full-width block (pretty JSON).
function detailParts([label, text]) {
    const dd = document.createElement("dd");
    dd.textContent = text;
    if (label === null) {
        dd.className = "insp-block";
        return [dd];
    }
    const dt = document.createElement("dt");
    dt.textContent = label;
    return [dt, dd];
}

// A key's writers or readers: each a button with the node's status mark
// at the moment shown, its category glyph and name, that selects the node;
// or "None".
function nodeButtons(nodes) {
    if (!nodes.length) {
        const none = document.createElement("span");
        none.className = "insp-none";
        none.textContent = "None";
        return [none];
    }
    return nodes.map((n) => {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.uid = n.uid;
        button.title = `${n.name} #${n.uid}`;
        button.innerHTML = KleinIcons.statusMark(n.state?.status || "IDLE", n.state?.from || null)
            + KleinIcons.catMark(n.category, n.type);
        button.append(n.name);
        return button;
    });
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { show, connect, width };

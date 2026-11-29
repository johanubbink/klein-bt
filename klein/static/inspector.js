// inspector.js — the inspector (docs/ui-rules.md §3, "Panel header"): a
// panel on the right, below the top strip and above the bar, open only
// while a node or a key is selected (data-kind). Its header holds the
// subject's name (a node's after its status cap), the other view's icon
// ("Open in Timeline 2" from the Tree view, "Open in Tree 1" from the
// Timeline view) and ✕. A node: its path (each ancestor a button that
// selects it), its type when that differs from its name, and its uid; its
// ports, with the blackboard value each pointer reaches at the moment
// shown (KleinView.portValues). A key: its value at the moment shown with
// the renderer's detail (renderers.js), its board as the Blackboard panel
// names it (the full path in the tooltip), and its writers and readers,
// each a button that selects the node. Then ◀ Change ▶, the [ and ] keys'
// buttons, each disabled with no change that way.
// app.js paints it on every render (show) and connects its hooks
// (connect); it rewrites the panel only when what it says changed.
// See docs/architecture.md, "Selection".

import * as KleinIcons from "./icons.js";
import * as KleinView from "./view.js";
import { renderValue } from "./renderers.js";
import { blurOnClick } from "./ui.js";

// Its width, --inspector-width, which the camera keeps clear while it is
// open (app.js): read from the token, since the camera asks before the
// panel is shown.
function width() {
    return parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--inspector-width"));
}

// app.js: select a node (a path, writer or reader button), clear the
// selection (✕), step to the selection's previous (-1) or next (+1)
// change, open a view and say which view is shown.
let hooks = { select() {}, clearSelection() {}, step() {}, openView() {}, view: () => "tree" };

const panel = document.getElementById("inspector");
const parts = {
    cap: document.getElementById("insp-cap"),
    name: document.getElementById("insp-name"),
    where: document.getElementById("insp-where"),
    path: document.getElementById("insp-path"),
    meta: document.getElementById("insp-meta"),
    ports: document.getElementById("insp-ports"),
    portList: document.getElementById("insp-port-list"),
    key: document.getElementById("insp-key"),
    value: document.getElementById("insp-value"),
    detail: document.getElementById("insp-detail"),
    board: document.getElementById("insp-board"),
    links: document.getElementById("insp-links"),
    writers: document.getElementById("insp-writers"),
    readers: document.getElementById("insp-readers"),
};

const openButton = document.getElementById("insp-open");
const stepButtons = [document.getElementById("insp-prev"), document.getElementById("insp-next")];
document.getElementById("insp-close").innerHTML = KleinIcons.icon("x");
document.getElementById("insp-prev").innerHTML = KleinIcons.icon("chevronLeft");
document.getElementById("insp-next").innerHTML = KleinIcons.icon("chevronRight");
document.getElementById("insp-close").addEventListener("click", () => hooks.clearSelection());
openButton.addEventListener("click", () => hooks.openView(openButton.dataset.view));
document.getElementById("insp-prev").addEventListener("click", () => hooks.step(-1));
document.getElementById("insp-next").addEventListener("click", () => hooks.step(1));
for (const nodes of [parts.path, parts.links]) {
    nodes.addEventListener("click", (event) => {
        const button = event.target.closest("button[data-uid]");
        if (button) hooks.select({ kind: "node", uid: Number(button.dataset.uid) });
    });
}
blurOnClick(panel);

// What the panel says about node (a hierarchy node) in state `entry`
// ({status, from}) with `boards` at the moment shown: plain data, so a
// repaint can tell whether anything changed.
function describeNode({ node, entry, boards }) {
    const data = node.data;
    const { status, from } = entry || { status: "IDLE", from: null };
    return {
        kind: "node", uid: data.uid, name: data.name, status, from: from || null,
        path: node.ancestors().slice(1).reverse().map((a) => ({ uid: a.data.uid, name: a.data.name })),
        meta: (data.type && data.type !== data.name ? `${data.type} · ` : "") + `#${data.uid}`,
        ports: KleinView.portValues(data, boards).map((p) => ({
            port: p.port, text: p.text, value: p.has ? renderValue(p.value).summary : null,
        })),
    };
}

// What it says about a key: {board, key} with its board's `label`, its
// `writers` and `readers` (blackboard.js keyInfo) and `boards` at the
// moment shown.
function describeKey({ board, key, label, writers, readers, boards }) {
    const shown = renderValue(boards?.[board]?.[key]);
    return { kind: "key", board, name: key, label, writers, readers,
             value: shown.summary, missing: Boolean(shown.missing), detail: shown.detail };
}

let shownKey = null;

// Show the selection: {kind: "node", node, entry, boards, steps} or {kind:
// "key", board, key, label, writers, readers, boards, steps} (steps:
// whether it has a previous and a next change), or null to close the
// panel.
function show(subject) {
    const shown = subject && {
        ...(subject.kind === "key" ? describeKey(subject) : describeNode(subject)),
        steps: subject.steps || [false, false],
        other: hooks.view() === "timeline" ? "tree" : "timeline",
    };
    const key = JSON.stringify(shown);
    if (key === shownKey) return;
    shownKey = key;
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
    for (const part of [parts.where, parts.ports]) part.hidden = shown.kind !== "node";
    for (const part of [parts.key, parts.links]) part.hidden = shown.kind !== "key";
    if (shown.kind === "key") paintKey(shown);
    else paintNode(shown);
    stepButtons.forEach((b, i) => { b.disabled = !shown.steps[i]; });
}

function paintNode(shown) {
    panel.dataset.uid = shown.uid;
    parts.name.classList.remove("insp-mono");
    parts.cap.innerHTML = KleinIcons.statusMark(shown.status, shown.from);
    parts.cap.title = KleinIcons.statusWord(shown.status, shown.from);
    parts.path.replaceChildren(...pathParts(shown.path));
    parts.meta.textContent = shown.meta;
    parts.ports.hidden = !shown.ports.length;
    parts.portList.replaceChildren(...shown.ports.flatMap(portParts));
}

function paintKey(shown) {
    delete panel.dataset.uid;
    parts.name.classList.add("insp-mono");
    parts.cap.innerHTML = "";
    parts.cap.title = "";
    parts.value.textContent = shown.value;
    parts.value.classList.toggle("insp-unset", shown.missing);
    parts.detail.hidden = !shown.detail.length;
    parts.detail.replaceChildren(...shown.detail.flatMap(detailParts));
    parts.board.textContent = shown.label;
    parts.board.title = shown.board;
    parts.writers.replaceChildren(...nodeButtons(shown.writers));
    parts.readers.replaceChildren(...nodeButtons(shown.readers));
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

// A key's writers or readers: each a button with its category glyph and
// name that selects the node, or "None".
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
        button.innerHTML = KleinIcons.catMark(n.category, n.type);
        button.append(n.name);
        return button;
    });
}

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { show, connect, width };

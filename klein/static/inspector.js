// inspector.js — the inspector (docs/ui-rules.md §3, "Panel header"): a
// panel on the right, below the top strip and above the bar, open only
// while a node is selected. Its header holds the node's status cap and name,
// the other view's icon ("Open in Timeline 2" from the Tree view, "Open in
// Tree 1" from the Timeline view) and ✕; then its path (each ancestor a
// button that selects it), its type when that differs from its name, and
// its uid; its ports, with the blackboard value each pointer reaches at
// the moment shown (KleinView.portValues); and ◀ Change ▶, the [ and ]
// keys' buttons, each disabled with no change that way.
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

// app.js: select a node (a path button), close (clear the selection), step
// to the selected node's previous (-1) or next (+1) change, open a view and
// say which view is shown.
let hooks = { select() {}, close() {}, step() {}, openView() {}, view: () => "tree" };

const panel = document.getElementById("inspector");
const parts = {
    cap: document.getElementById("insp-cap"),
    name: document.getElementById("insp-name"),
    path: document.getElementById("insp-path"),
    meta: document.getElementById("insp-meta"),
    ports: document.getElementById("insp-ports"),
    portList: document.getElementById("insp-port-list"),
};

const openButton = document.getElementById("insp-open");
const stepButtons = [document.getElementById("insp-prev"), document.getElementById("insp-next")];
document.getElementById("insp-close").innerHTML = KleinIcons.icon("x");
document.getElementById("insp-prev").innerHTML = KleinIcons.icon("chevronLeft");
document.getElementById("insp-next").innerHTML = KleinIcons.icon("chevronRight");
document.getElementById("insp-close").addEventListener("click", () => hooks.close());
openButton.addEventListener("click", () => hooks.openView(openButton.dataset.view));
document.getElementById("insp-prev").addEventListener("click", () => hooks.step(-1));
document.getElementById("insp-next").addEventListener("click", () => hooks.step(1));
parts.path.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-uid]");
    if (button) hooks.select(Number(button.dataset.uid));
});
blurOnClick(panel);

// What the panel says about node (a hierarchy node) in state `entry`
// ({status, from}) with `boards` at the moment shown, and `steps`, whether
// it has a previous and a next change: plain data, so a repaint can tell
// whether anything changed.
function describe(node, entry, boards, steps = [false, false]) {
    const data = node.data;
    const { status, from } = entry || { status: "IDLE", from: null };
    return {
        uid: data.uid, name: data.name, status, from: from || null, steps,
        other: hooks.view() === "timeline" ? "tree" : "timeline",
        path: node.ancestors().slice(1).reverse().map((a) => ({ uid: a.data.uid, name: a.data.name })),
        meta: (data.type && data.type !== data.name ? `${data.type} · ` : "") + `#${data.uid}`,
        ports: KleinView.portValues(data, boards).map((p) => ({
            port: p.port, text: p.text, value: p.has ? renderValue(p.value).summary : null,
        })),
    };
}

let shownKey = null;

// Show the selected node: {node, entry, boards, steps}, or null to close the
// panel.
function show(subject) {
    const shown = subject ? describe(subject.node, subject.entry, subject.boards, subject.steps)
                          : null;
    const key = JSON.stringify(shown);
    if (key === shownKey) return;
    shownKey = key;
    panel.hidden = !shown;
    document.body.classList.toggle("inspecting", Boolean(shown));
    if (!shown) {
        delete panel.dataset.uid;
        return;
    }
    panel.dataset.uid = shown.uid;
    paintOpen(shown.other);
    parts.cap.innerHTML = KleinIcons.statusMark(shown.status, shown.from);
    parts.cap.title = KleinIcons.statusWord(shown.status, shown.from);
    parts.name.textContent = shown.name;
    parts.name.title = shown.name;
    parts.path.replaceChildren(...pathParts(shown.path));
    parts.meta.textContent = shown.meta;
    parts.ports.hidden = !shown.ports.length;
    parts.portList.replaceChildren(...shown.ports.flatMap(portParts));
    stepButtons.forEach((b, i) => { b.disabled = !shown.steps[i]; });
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

// app.js gives its hooks (above).
function connect(h) {
    hooks = { ...hooks, ...h };
}

export { show, connect, width };

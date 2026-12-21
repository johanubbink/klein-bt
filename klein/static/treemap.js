// treemap.js — the tree map, the Timeline view's top right pane, beside the
// Log (docs/ui-rules.md §3 rows 16 and 18): the drawn tree as a dot and a
// name per node, fitted to the pane. Names are placed once per shown tree
// and size, clear of every dot, pill, edge and other name, so nothing moves
// as the robot runs. It paints only while the Timeline view is shown.

import * as V from "./view.js";
import * as KleinViews from "./views.js";
import { nameFilter } from "./search.js";
import * as R from "./recording.js";
import { statusBody, statusWord } from "./icons.js";
import * as KleinFormat from "./format.js";

const PAD = 18;                     // px round the drawing
const BAND = 32;                    // px: the search field's band, which no name enters
const TOP = 44;                     // px above the root's dot, below that band
const LEVEL = { vertical: 26, horizontal: 28 };     // px per depth, at most
const LEAF = { vertical: Infinity, horizontal: 20 };  // px per leaf, at most
const DOT = 7;                      // px: a dot's half-size, as an obstacle
const GAP = 11;                     // px from a dot's centre to its name
const SAMPLES = 16;                 // per edge, as obstacles for the names
const PILL = { h: 14, pad: 10, gap: 6 };    // px: a fold's pill, its text's padding, from the dot
const MAX_LABELLED = 400;           // nodes: past this, only the root's and SubTrees' names
const SVG = "http://www.w3.org/2000/svg";

const el = document.getElementById("tl-map");
const ruler = document.createElement("canvas").getContext("2d");

// app.js: menu gets a dot's {uid} or a ⋯ N's {pill}.
let hooks = { select() {}, hover() {}, fold() {}, showHidden() {}, menu() {} };
let geometry = null;                // the tree laid out: {key, nodes, byUid, standIn, height}
let painted = {};                   // uid -> the status key last painted
let litKey = null;
let selKey = null;
let linkKey = null;
let dimKey = null;

// One node's place: [x, y] for b (its place among the leaves, a mean for
// a parent) and its depth.
function placer(orientation, leaves, depth, width, maxHeight) {
    if (orientation === "horizontal") {
        const dx = Math.min(LEVEL.horizontal, (width - 2 * PAD - 60) / Math.max(1, depth));
        const dy = Math.min(LEAF.horizontal, (maxHeight - TOP - PAD) / Math.max(1, leaves - 1));
        return (b, d) => [PAD + d * dx, TOP + b * dy];
    }
    const dx = (width - 2 * PAD) / Math.max(1, leaves - 1);
    const dy = Math.min(LEVEL.vertical, (maxHeight - TOP - PAD - PILL.h) / Math.max(1, depth));
    return (b, d) => [leaves > 1 ? PAD + b * dx : width / 2, TOP + d * dy];
}

function layout(tree, folded, orientation, width, maxHeight) {
    const root = d3.hierarchy(tree, (d) => (folded.has(d.id) ? null : d.children));
    let leaf = 0;
    root.eachAfter((d) => {
        d.b = d.children ? d.children.reduce((sum, c) => sum + c.b, 0) / d.children.length : leaf++;
    });
    const at = placer(orientation, leaf, root.height, width, maxHeight);
    const nodes = root.descendants().map((d) => {
        const [x, y] = at(d.b, d.depth);
        const fold = folded.has(d.data.id) && d.data.children?.length ? d.data : null;
        return { d, x, y, uid: d.data.uid ?? null, id: d.data.id, fold, hidden: d.data.pill ? d.data : null };
    });
    const height = Math.ceil(Math.max(...nodes.map((n) => n.y)) + PAD);
    return { nodes, height, width };
}

function edge(p, c, vertical) {
    const ctrl = vertical ? [p.x, (p.y + c.y) / 2, c.x, (p.y + c.y) / 2]
                          : [(p.x + c.x) / 2, p.y, (p.x + c.x) / 2, c.y];
    const bz = (a, b1, b2, z, u) => (1 - u) ** 3 * a + 3 * (1 - u) ** 2 * u * b1
        + 3 * (1 - u) * u * u * b2 + u ** 3 * z;
    const points = [];
    for (let i = 1; i < SAMPLES; i++) {
        const u = i / SAMPLES;
        points.push([bz(p.x, ctrl[0], ctrl[2], c.x, u), bz(p.y, ctrl[1], ctrl[3], c.y, u)]);
    }
    return { d: `M${p.x} ${p.y} C${ctrl.join(" ")} ${c.x} ${c.y}`, points };
}

const box = (x, y, r) => [x - r, y - r, x + r, y + r];
const overlaps = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];

// Right, left, above, below, each kept inside the drawing.
function tries(n, width, mapWidth) {
    const inside = (x0) => Math.max(2, Math.min(x0, mapWidth - 2 - width));
    return [[n.x + GAP, n.y, "start"], [n.x - GAP, n.y, "end"], [n.x, n.y - 14, "middle"],
            [n.x, n.y + 14, "middle"]].map(([x, y, anchor]) => {
        const x0 = anchor === "start" ? x : anchor === "end" ? x - width : inside(x - width / 2);
        return { x: anchor === "middle" ? x0 + width / 2 : x, y, anchor, box: [x0, y - 6, x0 + width, y + 6] };
    }).filter((t) => t.box[0] >= 2 && t.box[2] <= mapWidth - 2 && t.box[1] >= BAND);
}

// Most wanted first: the root's, the SubTree nodes', then the leaves' (a
// big tree: only the first two).
function labelOrder(nodes) {
    nodes = nodes.filter((n) => !n.hidden);
    const rank = (n) => (!n.d.parent ? 0 : n.d.data.is_subtree_root ? 1 : n.d.children ? 9 : 2);
    const most = nodes.length > MAX_LABELLED ? 1 : 2;
    return nodes.map((n) => [rank(n), n]).filter(([r]) => r <= most)
        .sort((a, b) => a[0] - b[0]).map(([, n]) => n);
}

function textWidth(text) {
    return ruler.measureText(text).width;
}

function placeLabels(nodes, obstacles, mapWidth) {
    for (const n of labelOrder(nodes)) {
        const pick = tries(n, textWidth(n.d.data.name), mapWidth)
            .find((t) => !obstacles.some((o) => overlaps(t.box, o)));
        if (!pick) continue;
        n.label = pick;
        obstacles.push(pick.box);
    }
}

function svgEl(tag, attrs, parent) {
    const e = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (parent) parent.appendChild(e);
    return e;
}

function textEl(n, parent) {
    const t = svgEl("text", { x: n.label.x, y: n.label.y, "text-anchor": n.label.anchor,
                              class: "tm-label" }, parent);
    t.textContent = n.d.data.name;
    return t;
}

// The uids under a folded node, a ⋯ N's inside included, stand in for its
// dot (standIn: hover, selection, links).
function pill(n, vertical, parent, standIn) {
    const text = V.foldCount(n.fold.below);
    const w = Math.ceil(textWidth(text)) + PILL.pad;
    const x = vertical ? -w / 2 : DOT + PILL.gap;
    const y = vertical ? DOT + PILL.gap : -PILL.h / 2;
    n.pill = svgEl("g", { class: "tm-fold", "data-part": "fold", transform: `translate(${x} ${y})` }, parent);
    n.pill.dataset.id = n.id;
    svgEl("rect", { width: w, height: PILL.h, rx: PILL.h / 2 }, n.pill);
    svgEl("text", { x: w / 2, y: PILL.h / 2 + 0.5 }, n.pill).textContent = text;
    n.pillTitle = svgEl("title", {}, n.pill);
    n.pillText = text;
    R.eachNode(n.fold, (d) => {
        if (d.pill) for (const uid of d.uids) standIn.set(uid, n);
        else if (d !== n.fold && d.uid !== undefined) standIn.set(d.uid, n);
    });
    return [n.x + x, n.y + y, n.x + x + w, n.y + y + PILL.h];
}

// A ⋯ N pill (focus.js's run of hidden siblings), where its dots would be.
const DOTS = { x: 6, gap: 3.5, r: 1, pad: 23 };

function hiddenPill(n, parent, standIn) {
    const text = KleinFormat.formatCount(n.hidden.count);
    const w = Math.ceil(textWidth(text)) + DOTS.pad;
    n.el = svgEl("g", { class: "tm-node tm-pill", "data-part": "pill",
                        transform: `translate(${n.x} ${n.y})` }, parent);
    n.el.dataset.id = n.id;
    svgEl("rect", { class: "tm-hit", x: -w / 2 - 3, y: -PILL.h / 2 - 3, width: w + 6, height: PILL.h + 6,
                    rx: PILL.h / 2 + 3 }, n.el);
    svgEl("rect", { class: "tm-pill-body", x: -w / 2, y: -PILL.h / 2, width: w, height: PILL.h,
                    rx: PILL.h / 2 }, n.el);
    for (let i = 0; i < 3; i++) {
        svgEl("circle", { class: "tm-pill-dot", cx: -w / 2 + DOTS.x + i * DOTS.gap, cy: 0, r: DOTS.r }, n.el);
    }
    svgEl("text", { class: "tm-pill-count", x: -w / 2 + DOTS.x + 2 * DOTS.gap + 4, y: 0.5 }, n.el)
        .textContent = text;
    n.title = svgEl("title", {}, n.el);
    for (const uid of n.hidden.uids) standIn.set(uid, n);
    return [n.x - w / 2, n.y - PILL.h / 2, n.x + w / 2, n.y + PILL.h / 2];
}

function build(tree, folded, orientation, width, maxHeight) {
    ruler.font = getComputedStyle(el).getPropertyValue("--tm-font").trim() || "11px sans-serif";
    const g = layout(tree, folded, orientation, width, maxHeight);
    const vertical = orientation !== "horizontal";
    const svg = svgEl("svg", { width: g.width, height: g.height, class: "tm" });
    const edges = svgEl("g", {}, svg), dots = svgEl("g", {}, svg), names = svgEl("g", {}, svg);
    const obstacles = g.nodes.map((n) => box(n.x, n.y, DOT));
    const byNode = new Map(g.nodes.map((n) => [n.d, n]));
    g.edges = new Map();
    for (const n of g.nodes) {
        if (!n.d.parent) continue;
        const e = edge(byNode.get(n.d.parent), n, vertical);
        g.edges.set(n.id, svgEl("path", { d: e.d, class: n.hidden ? "tm-link to-pill" : "tm-link" }, edges));
        if (g.nodes.length <= MAX_LABELLED) obstacles.push(...e.points.map(([x, y]) => box(x, y, 2)));
    }
    g.byUid = new Map();
    g.standIn = new Map();
    for (const n of g.nodes) {
        if (n.hidden) {
            obstacles.push(hiddenPill(n, dots, g.standIn));
            continue;
        }
        n.el = svgEl("g", { class: "tm-node", transform: `translate(${n.x} ${n.y})` }, dots);
        if (n.uid !== null) {
            n.el.dataset.uid = n.uid;
            g.byUid.set(n.uid, n);
        }
        svgEl("circle", { r: 9, class: "tm-hit" }, n.el);
        n.mark = svgEl("g", { class: "mk", transform: "translate(-6 -6) scale(0.857)" }, n.el);
        n.title = svgEl("title", {}, n.el);
        if (n.fold) obstacles.push(pill(n, vertical, n.el, g.standIn));
    }
    placeLabels(g.nodes, obstacles, g.width);
    g.obstacles = obstacles;
    for (const n of g.nodes) if (n.label) n.text = textEl(n, names);
    g.names = names;
    el.replaceChildren(svg);
    return g;
}

function paintStatus(status) {
    for (const n of geometry.nodes) {
        if (n.hidden) {
            paintSummary(n.el, n.title, n.hidden, status);
            continue;
        }
        if (n.pill) paintSummary(n.pill, n.pillTitle, n.fold, status);
        const entry = n.uid === null ? null : status[n.uid];
        const s = entry?.status || "IDLE", from = entry?.from || null;
        const key = `${s}:${from}`;
        if (painted[n.id] === key) continue;
        painted[n.id] = key;
        n.mark.setAttribute("data-status", s);
        if (from) n.mark.setAttribute("data-from", from);
        else n.mark.removeAttribute("data-from");
        n.mark.innerHTML = statusBody(s, from);
        n.title.textContent = `${n.d.data.name} · ${statusWord(s, from)}`;
    }
}

function paintSummary(el, title, node, status) {
    const sum = V.foldSummary(node, status);
    el.dataset.worst = sum.worst;
    if (title.textContent !== sum.title) title.textContent = sum.title;
}

function paintPath(tree, status, folded) {
    const { edges } = V.runningPath(tree, status, folded);
    const key = edges.join(",");
    if (key === litKey) return;
    litKey = key;
    const lit = new Set(edges);
    for (const [id, path] of geometry.edges) path.classList.toggle("run", lit.has(id));
}

// A name the selected node had no room for is shown anyway, over the names
// it would cover (hidden while it is).
function paintSelection(uid) {
    const key = String(uid);
    if (key === selKey) return;
    selKey = key;
    geometry.extra?.el.remove();
    geometry.extra = null;
    for (const n of geometry.nodes) {
        n.el.toggleAttribute("data-selected", uid !== null && n.uid === uid);
        if (n.text) {
            n.text.classList.remove("sel");
            n.text.style.visibility = "";
        }
    }
    const n = uid === null ? null : geometry.byUid.get(uid) || geometry.standIn.get(uid);
    if (!n) return;
    if (n.uid !== uid) {                // hidden by a fold: its pill's dot ringed
        n.el.toggleAttribute("data-selected", true);
        return;
    }
    if (n.text) {
        n.text.classList.add("sel");
        return;
    }
    const all = tries(n, textWidth(n.d.data.name), geometry.width);
    const pick = all.find((t) => !geometry.obstacles.some((o) => overlaps(t.box, o))) || all[0];
    if (!pick) return;
    const extra = textEl({ ...n, label: pick }, geometry.names);
    extra.classList.add("sel");
    geometry.extra = { uid, el: extra };
    for (const m of geometry.nodes) {
        if (m.text && overlaps(m.label.box, pick.box)) m.text.style.visibility = "hidden";
    }
}

// Each on its dot or what stands for it (docs/ui-rules.md §5.3).
function paintLinks(links) {
    const key = links ? `${[...links.writers]}|${[...links.readers]}` : "";
    if (key === linkKey) return;
    linkKey = key;
    const roles = new Map();
    const shown = (uid) => geometry.byUid.get(uid) || geometry.standIn.get(uid);
    for (const uid of links?.readers || []) roles.set(shown(uid), "reader");
    for (const uid of links?.writers || []) roles.set(shown(uid), "writer");      // wins
    for (const n of geometry.nodes) {
        const kind = roles.get(n);
        if (kind) n.el.setAttribute("data-link", kind);
        else n.el.removeAttribute("data-link");
    }
}

// A ⋯ N dims too: the rows list no pill under a filter.
function paintFilter(tree, query) {
    if (query === dimKey) return;
    dimKey = query;
    const keep = nameFilter(query);
    const names = keep && R.nodeNames(tree);
    for (const n of geometry.nodes) {
        const info = keep && n.uid !== null ? names.get(n.uid) : null;
        n.el.classList.toggle("dim", Boolean(keep) && !(info && keep(info.name, info.subtree)));
    }
}

// From app.js's render(); nothing while the pane is hidden.
let last = null;                    // update's arguments, for a resize (below)

function update(tree, context) {
    last = [tree, context];
    const { status, selected, links, query, orientation } = context;
    if (KleinViews.view() !== "timeline") return;
    if (!tree) {
        geometry = null;
        el.replaceChildren();
        return;
    }
    const width = el.clientWidth, maxHeight = el.clientHeight;
    if (!width || !maxHeight) return;
    const folded = R.foldedIds(tree);
    const key = `${orientation}|${width}|${maxHeight}`;
    if (!geometry || geometry.tree !== tree || geometry.key !== key) {
        geometry = build(tree, new Set(folded), orientation, width, maxHeight);
        Object.assign(geometry, { tree, key });
        painted = {};
        litKey = selKey = linkKey = dimKey = null;
    }
    paintStatus(status);
    paintPath(tree, status, folded);
    paintSelection(selected);
    paintLinks(links);
    paintFilter(tree, query);
}

new ResizeObserver(() => { if (last) update(...last); }).observe(el);

function hover(uid) {
    if (!geometry) return;
    const n = uid === null ? null : geometry.byUid.get(uid) || geometry.standIn.get(uid);
    for (const m of geometry.nodes) m.el.classList.toggle("hov", m === n);
}

// A double-click's second click does nothing more: one fold, as on the canvas.
el.addEventListener("click", (event) => {
    const hidden = event.target.closest(".tm-pill");
    if (hidden) {
        const n = geometry.nodes.find((m) => m.id === hidden.dataset.id);
        if (event.detail < 2) hooks.showHidden(n.hidden.members.map((m) => m.id));
        return;
    }
    const fold = event.target.closest(".tm-fold");
    if (fold) {
        if (event.detail < 2) hooks.fold(fold.dataset.id);
        return;
    }
    const node = event.target.closest(".tm-node");
    if (node && node.dataset.uid !== undefined) hooks.select({ kind: "node", uid: Number(node.dataset.uid) });
});
// A ⋯ N outlines its pill's row, through a node it hides.
el.addEventListener("mouseover", (event) => {
    const node = event.target.closest(".tm-node");
    const pill = node?.classList.contains("tm-pill") && geometry.nodes.find((m) => m.id === node.dataset.id);
    hooks.hover(pill ? pill.hidden.uids[0] ?? null
        : node && node.dataset.uid !== undefined ? Number(node.dataset.uid) : null);
});
el.addEventListener("mouseleave", () => hooks.hover(null));
el.addEventListener("contextmenu", (event) => {
    const node = event.target.closest(".tm-node");
    if (node?.classList.contains("tm-pill")) hooks.menu(event, { pill: node.dataset.id });
    else if (node && node.dataset.uid !== undefined) hooks.menu(event, { uid: Number(node.dataset.uid) });
});

function debug() {
    if (!geometry) return null;
    const b = el.getBoundingClientRect();
    const flags = (n) => ({ link: n.el.getAttribute("data-link"), hover: n.el.classList.contains("hov"),
                            dim: n.el.classList.contains("dim") });
    const pills = geometry.nodes.filter((n) => n.hidden).map((n) => ({
        id: n.id, uids: n.hidden.uids, count: n.el.querySelector(".tm-pill-count").textContent,
        x: b.left + n.x, y: b.top + n.y, worst: n.el.dataset.worst, title: n.title.textContent, ...flags(n) }));
    const nodes = geometry.nodes.filter((n) => !n.hidden).map((n) => {
        const text = n.text && n.text.style.visibility !== "hidden" ? n.text
            : geometry.extra?.uid === n.uid ? geometry.extra.el : null;
        return { uid: n.uid, id: n.id, x: b.left + n.x, y: b.top + n.y,
                 status: n.mark.getAttribute("data-status"), from: n.mark.getAttribute("data-from"),
                 selected: n.el.hasAttribute("data-selected"), link: n.el.getAttribute("data-link"),
                 hover: n.el.classList.contains("hov"), dim: n.el.classList.contains("dim"),
                 label: text ? text.textContent : null, fold: n.pill ? n.pillText : null,
                 worst: n.pill ? n.pill.dataset.worst : null };
    });
    const lit = [...geometry.edges].filter(([, p]) => p.classList.contains("run")).map(([id]) => id);
    return { nodes, pills, lit, box: { left: b.left, top: b.top, width: b.width, height: geometry.height } };
}

function connect(h) {
    hooks = { ...hooks, ...h };
}

export { update, hover, debug, connect };

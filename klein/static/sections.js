// sections.js — the inspector's sections, decided and written without the
// DOM: one table per kind of subject, each section {id, compute, render}.
// compute(ctx) gives the plain data the section shows (null hides it),
// render(data) its markup; inspector.js puts each into its <section
// data-section> and repaints one only when its data changed. A node: where
// (its path and type), activity (the strip over the shared window and the
// facts line under it; lanes.js, facts.js) and ports
// (Inputs and Outputs, each port's {key} a button that selects the key, the
// value each pointer reaches; view.js portValues). A key: key (its
// value at the moment shown and the renderer's detail; renderers.js),
// activity and links (its writers and readers, each a button with the
// node's status mark). Every robot-supplied string goes through escapeHtml.
// facts.js is the raw analysis; the words and the markup are made here.
// Pure: no DOM, no d3. Checked by gjs vectors (tests/make_vectors/,
// inspector_vectors).
// See docs/architecture.md, "Selection".

import * as F from "./facts.js";
import * as KleinLanes from "./lanes.js";
import { portValues } from "./view.js";
import { exactText, renderValue } from "./renderers.js";
import { catMark, statusMark } from "./icons.js";
import { escapeHtml as esc } from "./format.js";

// What every section is computed from: the world (app.js, once per render:
// {rec, pos, t0, t1, boards, status}; pos null without a recording shown),
// the subject (plain data: {kind: "node", data, path: [{uid, name}],
// steps} or {kind: "key", board, key, label, writers, readers, steps};
// steps, whether it has a previous and a next change), its activity over
// the window (KleinFacts' nodeActivity or keyActivity with the window's
// {t0, t1} and the cursor's t; null without a recording shown) and the
// strip's width in px (0 before it is measured).
function context(world, subject, width) {
    const { rec, pos, t0, t1 } = world;
    let act = null;
    if (pos) {
        act = { t0, t1, t: pos.t,
                ...(subject.kind === "node" ? F.nodeActivity(rec, pos, subject.data.uid, t0, t1)
                    : F.keyActivity(rec, pos, subject.board, subject.key, t0, t1)) };
    }
    return { ...world, subject, act, width };
}

// The strip as drawn at ctx.width: {kind, t0, t1, html, cursor}, cursor
// its x (null outside the window); null before the width is known.
function strip({ act, subject, width }) {
    if (!width) return null;
    const { t0, t1, t } = act;
    const k = width / Math.max(1, t1 - t0);
    const drawn = subject.kind === "node"
        ? { kind: "node", html: KleinLanes.nodeStrip(act.marks, t0, k, t) }
        : KleinLanes.keyStrip(act.lane, t0, t1, width, act.end, t);
    const x = (t - t0) * k;
    return { ...drawn, t0, t1, cursor: x >= 0 && x <= width ? Math.round(x * 100) / 100 : null };
}

// The strip and the facts line under it, a node's with its ✓ / ✕ counts
// in the window, a key's with its count of changes; its data says whether
// there is a previous and a next change, for the panel's ‹ › at the
// strip's ends. The strip carries its window and failures for a press on
// it.
const activity = {
    id: "activity",
    compute(ctx) {
        if (!ctx.act) return null;
        const { lead, ok = null, bad = null, count = "" } = ctx.act.facts;
        return { steps: ctx.subject.steps, strip: strip(ctx), failures: ctx.act.marks?.failures || [],
                 lead, ok, bad, count };
    },
    render({ strip: s, failures, lead, ok, bad, count }) {
        const cursor = s?.cursor == null ? ""
            : `<i class="insp-cursor" data-shape="cursor" style="left:${s.cursor}px"></i>`;
        const counted = ok || bad;
        const counts = counted
            ? `<span id="insp-counts" title="In the window" data-ok="${ok}" data-bad="${bad}">`
              + `${ok}${statusMark("SUCCESS")}<span class="insp-count-gap"></span>${bad}${statusMark("FAILURE")}</span>`
            : `<span id="insp-counts">${esc(count || "")}</span>`;
        return `<div id="insp-strip" data-kind="${s?.kind || ""}" data-t0="${s?.t0 ?? ""}" data-t1="${s?.t1 ?? ""}" `
            + `data-failures="${failures.join(" ")}">${s?.html || ""}${cursor}</div>`
            + `<div id="insp-facts"><span id="insp-lead">${esc(lead)}</span>${counts}</div>`;
    },
};

// A node's or a key's buttons that select a node: its status mark at the
// moment shown, its category glyph and name; or "None".
function nodeButtons(nodes) {
    if (!nodes.length) return `<span class="insp-none">None</span>`;
    return nodes.map((n) => `<button type="button" data-uid="${n.uid}" title="${esc(n.name)} #${n.uid}">`
        + `${statusMark(n.status, n.from)}${catMark(n.category, n.type)}${esc(n.name)}</button>`).join("");
}

// A pointer's value line: the value its entry holds at the moment shown, or
// the renderer's "(not shown)" when it holds none or isn't there; the
// tooltip says why, and the type the port declares.
function pointerValue(p) {
    const shown = renderValue(p.has ? p.value : null);
    const title = [shown.missing ? exactText(null) : "", p.type ? `type: ${p.type}` : ""];
    return { value: shown.summary, missing: Boolean(shown.missing), title: title.filter(Boolean).join("\n") };
}

// A group of ports under its label, each on two lines: the port's name
// (left out when it is its key's) and its {key}, a button that selects the
// key; then its value, a literal muted, a missing one faint.
function portGroup(label, ports) {
    if (!ports) return "";
    return `<span class="insp-label">${label}</span><div class="insp-ports">${ports.map((p) => {
        const key = p.key === undefined ? ""
            : `<button type="button" class="insp-key" data-board="${esc(p.board)}" data-key="${esc(p.key)}">`
              + `{${esc(p.key)}}</button>`;
        const name = p.port === p.key ? key : esc(p.port) + (key && ` ${key}`);
        const at = `data-port="${esc(p.port)}"`;
        const title = p.title ? ` title="${esc(p.title)}"` : "";
        let value;
        if (p.key === undefined) value = `<div class="insp-port-value insp-literal" ${at}>${esc(p.literal)}</div>`;
        else if (p.missing) value = `<div class="insp-port-value insp-unset" ${at}${title}>${esc(p.value)}</div>`;
        else value = `<div class="insp-port-value" ${at} data-value="${esc(p.value)}"${title}>${esc(p.value)}</div>`;
        return `<div class="insp-port"><div class="insp-port-name">${name}</div>${value}</div>`;
    }).join("")}</div>`;
}

const NODE = [
    // The path, each ancestor a button that selects it, " / " between them
    // (where a line breaks); the type when it differs from the name.
    {
        id: "where",
        compute: ({ subject: { data, path } }) => ({
            path, type: data.type && data.type !== data.name ? data.type : "",
        }),
        render: ({ path, type }) => `<nav id="insp-path" aria-label="Path">`
            + path.map((a, i) => `${i ? ` <span class="insp-slash">/</span> ` : ""}`
                + `<button type="button" data-uid="${a.uid}">${esc(a.name)}</button>`).join("")
            + `</nav><span id="insp-type"${type ? "" : " hidden"}>${esc(type)}</span>`,
    },
    activity,
    // The ports in two groups, Inputs (inout among them) and Outputs, a
    // group with none left out: a pointer's {port, board, key, value,
    // missing, title} (pointerValue), a literal's or a script's {port, literal}.
    {
        id: "ports",
        compute({ subject, boards }) {
            const groups = {};
            for (const p of portValues(subject.data, boards)) {
                const shown = p.ref ? { port: p.port, ...p.ref, ...pointerValue(p) }
                    : { port: p.port, literal: p.text };
                (groups[p.dir === "out" ? "outputs" : "inputs"] ??= []).push(shown);
            }
            return groups.inputs || groups.outputs ? groups : null;
        },
        render: ({ inputs, outputs }) => portGroup("Inputs", inputs) + portGroup("Outputs", outputs),
    },
];

const KEY = [
    // The value at the moment shown, then the renderer's detail: labelled
    // fields, or with a null label a full-width block (pretty JSON).
    {
        id: "key",
        compute({ subject, boards }) {
            const shown = renderValue(boards?.[subject.board]?.[subject.key]);
            return { value: shown.summary, missing: Boolean(shown.missing), detail: shown.detail };
        },
        render: ({ value, missing, detail }) => `<div id="insp-value"${missing ? ` class="insp-unset"` : ""}>`
            + `${esc(value)}</div><dl id="insp-detail"${detail.length ? "" : " hidden"}>`
            + detail.map(([label, text]) => (label === null ? `<dd class="insp-block">${esc(text)}</dd>`
                : `<dt>${esc(label)}</dt><dd>${esc(text)}</dd>`)).join("") + `</dl>`,
    },
    activity,
    // The nodes that write the key and those that read it.
    {
        id: "links",
        compute({ subject, status }) {
            const live = (nodes) => nodes.map((n) => ({ ...n, status: status?.[n.uid]?.status || "IDLE",
                                                         from: status?.[n.uid]?.from || null }));
            return { writers: live(subject.writers), readers: live(subject.readers) };
        },
        render: ({ writers, readers }) => `<span class="insp-label">Writers</span>`
            + `<div id="insp-writers">${nodeButtons(writers)}</div>`
            + `<span class="insp-label">Readers</span><div id="insp-readers">${nodeButtons(readers)}</div>`,
    },
];

const SECTIONS = { node: NODE, key: KEY };

// What the inspector says of subject in world, its strip `width` px wide:
// [{id, data}] in the panel's order, data null for a section hidden; with
// `only` (a list of ids), just those.
function describe(world, subject, width, only = null) {
    const ctx = context(world, subject, width);
    return SECTIONS[subject.kind].filter((s) => !only || only.includes(s.id))
        .map((s) => ({ id: s.id, data: s.compute(ctx) }));
}

// The markup of a subject kind's section `id` showing `data`.
function render(kind, id, data) {
    return SECTIONS[kind].find((s) => s.id === id).render(data);
}

export { describe, render };

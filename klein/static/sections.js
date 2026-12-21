// sections.js — the inspector's sections, decided and written without the
// DOM: one table per kind of subject, each section {id, compute, render}.
// compute gives plain data (null hides the section), so inspector.js repaints
// one only when its data changed. facts.js is the raw analysis; the words and
// the markup are made here. Every robot-supplied string goes through escapeHtml.
// Pure: no DOM, no d3. Checked by gjs vectors (tests/make_vectors/,
// inspector_vectors).
// See docs/architecture.md, "Selection".

import * as F from "./facts.js";
import * as KleinLanes from "./lanes.js";
import { portValues } from "./view.js";
import { exactText, renderValue } from "./renderers.js";
import { catMark, statusMark } from "./icons.js";
import { escapeHtml as esc } from "./format.js";

// world: {rec, pos, t0, t1, boards, status}, pos null without a recording
// shown; width in px, 0 before it is measured.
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

// The strip carries its window and failures for a press on it.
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

function nodeButtons(nodes) {
    if (!nodes.length) return `<span class="insp-none">None</span>`;
    return nodes.map((n) => `<button type="button" data-uid="${n.uid}" title="${esc(n.name)} #${n.uid}">`
        + `${statusMark(n.status, n.from)}${catMark(n.category, n.type)}${esc(n.name)}</button>`).join("");
}

function pointerValue(p) {
    const shown = renderValue(p.has ? p.value : null);
    const title = [shown.missing ? exactText(null) : "", p.type ? `type: ${p.type}` : ""];
    return { value: shown.summary, missing: Boolean(shown.missing), title: title.filter(Boolean).join("\n") };
}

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
    // inout ports count as Inputs.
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
    // A detail with a null label is a full-width block (pretty JSON).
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

function describe(world, subject, width, only = null) {
    const ctx = context(world, subject, width);
    return SECTIONS[subject.kind].filter((s) => !only || only.includes(s.id))
        .map((s) => ({ id: s.id, data: s.compute(ctx) }));
}

function render(kind, id, data) {
    return SECTIONS[kind].find((s) => s.id === id).render(data);
}

export { describe, render };

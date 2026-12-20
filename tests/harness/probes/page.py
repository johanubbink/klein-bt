"""The page-side JavaScript the probes and the UI tests evaluate: the one copy
of each read of the dashboard's DOM, for tests that combine it with another
in one JS task.
"""

# The theme a page shows, "dark" (Dim) or "light" (Crisp): its color-scheme.
THEME = "() => getComputedStyle(document.documentElement).colorScheme"
# An init script: the data-theme <html> has once the page is parsed, before any
# deferred or module script runs (null for Auto), read by PARSED_THEME.
RECORD_PARSED_THEME = """document.addEventListener("readystatechange", () => {
    if (document.readyState === "interactive")
        window.kleinParsedTheme = document.documentElement.dataset.theme || null;
});"""
PARSED_THEME = "() => window.kleinParsedTheme"


# Installed before the dashboard's own scripts: remembers the last status frame
# the page received, so a test can read the DOM and the frame it should show in
# one synchronous evaluate (JS runs one task at a time, so the two agree).
_CAPTURE_WS = """
(() => {
  const Native = window.WebSocket;
  const cap = window.__kleinProbe = { frames: 0, types: {}, lastStatus: null, statuses: [] };
  function Tapped(...args) {
    const ws = new Native(...args);
    ws.addEventListener("message", (ev) => {
      if (typeof ev.data !== "string") return;
      try {
        const m = JSON.parse(ev.data);
        cap.frames++;
        cap.types[m.type] = (cap.types[m.type] || 0) + 1;
        if (m.type === "status") {
          cap.lastStatus = m.data;
          cap.statuses.push(m.data);          // the last few, for lag-tolerant checks
          if (cap.statuses.length > 50) cap.statuses.shift();
        }
      } catch (e) { /* not JSON: not ours to judge */ }
    });
    return ws;
  }
  Tapped.prototype = Native.prototype;
  for (const k of ["CONNECTING", "OPEN", "CLOSING", "CLOSED"]) Tapped[k] = Native[k];
  window.WebSocket = Tapped;
})();
"""

# Every node card, straight from the DOM. The uid is read from the d3 datum the
# card is bound to; everything else is what the user sees: the name, the
# state the card is painted in (its data-status and data-from, which
# canvas.css paints the outline and the cap by) with the words its cap says,
# and whether it wears the selection's ring (data-selected).
_READ_NODES = """
() => [...document.querySelectorAll("#canvas g.node")].map((g) => {
  const d = (g.__data__ && g.__data__.data) || {};
  const name = g.querySelector(".node-name"), cap = g.querySelector(".node-cap");
  return {
    uid: d.uid === undefined ? null : d.uid,
    id: d.id === undefined ? null : d.id,
    name: name ? name.textContent : null,
    status: g.dataset.status === undefined ? null : g.dataset.status,
    from: g.dataset.from === undefined ? null : g.dataset.from,
    label: cap ? cap.getAttribute("aria-label") : null,
    selected: g.hasAttribute("data-selected"),
    classes: g.getAttribute("class"),
  };
})
"""

# The search on each card: data-match, the card's opacity, its underlined
# characters, its +N's mark for hidden matches, the preview's outline.
_READ_CARD_SEARCH = """
() => [...document.querySelectorAll("#canvas g.node:not(.pill)")].map((g) => {
  const hits = g.querySelector(".fold-toggle.folded .fold-hits");
  return { uid: g.__data__.data.uid, match: g.dataset.match ?? null,
           opacity: Number(getComputedStyle(g).opacity),
           underlined: Number(g.querySelector(".hit-u").dataset.chars || 0),
           hidesMatches: Boolean(hits) && getComputedStyle(hits).display !== "none",
           preview: g.hasAttribute("data-preview") };
})
"""

# The canvas's pills: app.js's shown tree's, in tree order (its key, the
# uids it hides, its count), and the ones drawn, by key: the count and the
# tooltip they say, whether the count is underlined (a search's matches
# hidden in it) and whether it is the search list's preview.
_READ_PILLS = """
() => {
  const model = [];
  if (shownTree) KleinRecording.eachNode(shownTree, (n) => {
    if (n.pill) model.push({ id: n.id, uids: n.uids, count: n.count }); });
  const drawn = Object.fromEntries([...document.querySelectorAll("#canvas g.node.pill")].map((g) => {
    const hits = g.querySelector(".fold-hits");
    const link = g.querySelector(".node-link").classList;
    return [g.__data__.data.id, { count: g.querySelector(".fold-count").textContent,
      title: g.querySelector("title").textContent, hits: getComputedStyle(hits).display !== "none",
      preview: g.hasAttribute("data-preview"), box: g.querySelector(".fold-pill").getBoundingClientRect().toJSON(),
      link: link.contains("write") ? "write" : link.contains("read") ? "read" : null }];
  }));
  return { model, drawn };
}
"""

# The inspector as shown, or null while it is closed: what it shows
# (data-kind "node" or "key"), its name (a node's, or a key's) and what
# follows it ([text, tooltip]: a node's "#uid", a key's board and its full
# path), ‹ and › enabled (false while there are none), Solo and Hide
# ([enabled, tooltip] each, a node's), the other view's button ([view,
# tooltip]), its box, whether its body shows all it holds (no scrolling
# inside) and what in it, the activity strip aside, is wider than its box
# (cut, or spilling out: each one as "<its section or header> <its id, class
# or tag>"); with a recording shown, its strip (else null): its kind
# (data-kind "node", "number", "enum", "object"), the window it spans
# (data-t0, data-t1), its box, each shape ([data-shape, its data-status or data-value or null]),
# whether a pin is current and the cursor's x (null when off it); and the
# facts under it: the lead, and a node's [✓, ✕] counts (null when none
# shown) or a key's count of changes. A node: its uid (data-uid), the words
# its status cap says, its path ([uid, name] per ancestor button), its type
# (null when it is its name) and each port ([name, the value shown for it or
# null, its value line's text, whether that line shows all it holds]). A
# key: its value as shown, the value's detail ([label or null, text] per
# entry) and the uids of its writers and readers, each a button, with the
# status each one's mark says.
_READ_INSPECTOR = """
() => {
  const p = document.getElementById("inspector");
  if (p.hidden) return null;
  const id = (i) => document.getElementById(i);
  const uids = (i) => [...id(i).querySelectorAll("button[data-uid]")].map((b) => Number(b.dataset.uid));
  const strip = id("insp-strip"), counts = id("insp-counts"), on = !p.querySelector("[data-section=activity]").hidden;
  const cursor = strip?.querySelector("[data-shape=cursor]");
  const shown = {
    kind: p.dataset.kind, name: id("insp-name").textContent,
    sub: [id("insp-sub").textContent, id("insp-sub").title],
    steps: ["insp-prev", "insp-next"].map((b) => Boolean(id(b)) && !id(b).disabled),
    shape: ["insp-solo", "insp-hide"].map((b) => [!id(b).disabled, id(b).title]),
    open: [id("insp-open").dataset.view, id("insp-open").title],
    box: p.getBoundingClientRect().toJSON(), fits: id("insp-body").scrollHeight <= id("insp-body").clientHeight,
    wide: [...p.querySelectorAll("*")].filter((e) => e.scrollWidth > e.clientWidth && !e.closest("[data-section=activity]"))
      .map((e) => `${e.closest("section")?.dataset.section ?? "header"} ${e.id || e.getAttribute("class") || e.tagName}`),
    strip: on ? { kind: strip.dataset.kind, t0: Number(strip.dataset.t0), t1: Number(strip.dataset.t1),
                  box: strip.getBoundingClientRect().toJSON(),
                  shapes: [...strip.querySelectorAll("[data-shape]:not([data-shape=cursor])")]
                    .map((e) => [e.dataset.shape, e.dataset.status ?? e.dataset.value ?? null]),
                  current: Boolean(strip.querySelector("[data-current]")),
                  cursor: cursor ? parseFloat(cursor.style.left) : null } : null,
    facts: on ? { lead: id("insp-lead").textContent,
                  counts: p.dataset.kind === "key" ? counts.textContent
                    : "ok" in counts.dataset ? [Number(counts.dataset.ok), Number(counts.dataset.bad)] : null }
              : null,
  };
  if (p.dataset.kind === "key") {
    const marks = (i) => [...id(i).querySelectorAll("button[data-uid] [aria-label]")]
      .map((m) => m.getAttribute("aria-label"));
    return { ...shown, value: id("insp-value").textContent,
      detail: [...id("insp-detail").querySelectorAll("dd")].map((d) =>
        [d.previousElementSibling?.tagName === "DT" ? d.previousElementSibling.textContent : null,
         d.textContent]),
      writers: uids("insp-writers"), readers: uids("insp-readers"),
      marks: [...marks("insp-writers"), ...marks("insp-readers")] };
  }
  return { ...shown, uid: Number(p.dataset.uid),
    status: p.querySelector("#insp-cap [aria-label]").getAttribute("aria-label"),
    path: [...p.querySelectorAll("#insp-path button[data-uid]")]
      .map((b) => [Number(b.dataset.uid), b.textContent]),
    type: id("insp-type").hidden ? null : id("insp-type").textContent,
    ports: [...p.querySelectorAll("[data-section=ports] [data-port]")]
      .map((d) => [d.dataset.port, d.dataset.value ?? null, d.textContent, d.scrollWidth <= d.clientWidth]) };
}
"""

# The Blackboard panel as shown, from its data hooks, in one task: its
# header's title and count; per board (data-board) its count and per key
# (data-key) the value shown; the keys marked as just changed (data-mark
# "changed"), the rows fading (data-fresh), the selected key ([board, key],
# aria-current), the boards open (aria-expanded) and the empty line (null
# while hidden). Also a part of other one-task reads.
# The inspector's ‹ › and its strip, remembered; whether ‹ › are still
# those buttons.
_MARK_STEPS = ("() => { window.marked = {steps: ['insp-prev', 'insp-next'].map((i) => document.getElementById(i)),"
               " strip: document.getElementById('insp-strip')}; }")
_SAME_STEPS = ("() => ['insp-prev', 'insp-next'].every((i, k) =>"
               " document.getElementById(i) === window.marked.steps[k])")

BOARDS = """() => {
  const boards = {}, counts = {}, open = {}, marked = [];
  let selected = null;
  for (const g of document.querySelectorAll("#bb-groups [data-board]")) {
    const name = g.dataset.board;
    boards[name] = {};
    counts[name] = g.querySelector('[data-part="count"]').textContent;
    open[name] = g.querySelector("[aria-expanded]").getAttribute("aria-expanded") === "true";
    for (const r of g.querySelectorAll("[data-key]")) {
      boards[name][r.dataset.key] = r.querySelector('[data-part="value"]').textContent;
      if (r.dataset.mark === "changed") marked.push([name, r.dataset.key]);
      if (r.hasAttribute("aria-current")) selected = [name, r.dataset.key];
    }
  }
  const empty = document.getElementById("bb-empty");
  return { title: document.querySelector('#sidebar [data-part="title"]').textContent,
           count: document.getElementById("bb-count").textContent,
           boards, counts, open, marked, selected,
           fading: document.querySelectorAll("#bb-groups [data-fresh]").length,
           empty: empty.hidden ? null : empty.textContent };
}"""

# The screen box of a uid's card (its body, data-part="card").
_CARD_BOX = """(u) => [...document.querySelectorAll("#canvas g.node")]
  .find((g) => g.__data__.data.uid === u).querySelector('[data-part="card"]')
  .getBoundingClientRect().toJSON()"""

# No card or edge has a d3 transition left: d3 deletes ``__transition`` from
# an element when its last one ends (the enter ones run 250 ms).
CARDS_SETTLED = ("![...document.querySelectorAll('#canvas g.node, #canvas path.link')]"
                 ".some(el => el.__transition)")
# The canvas is still: the cards and edges, and the camera, whose every move
# is a d3 transition on ``#canvas``. A JS expression, for a test that waits
# for it together with something else (``BrowserProbe.settle`` alone).
SETTLED = f"!document.getElementById('canvas').__transition && {CARDS_SETTLED}"

# The bar's mode ("live", "past", "offline", "file") and its live box's
# tooltip.
_READ_CONNECTION = """
() => {
  const box = document.getElementById("tr-live");
  return { mode: box ? box.dataset.mode : null, detail: box ? box.title : null };
}
"""
# The bar's mode as a JS expression; undefined while a reloaded page is
# still parsing, before the bar exists (a wait polls it then, and a throw
# there is reported as a page error).
MODE = "document.getElementById('tr-live')?.dataset.mode"
# Whether the live box is a button (Go live, Go to end), as a JS expression.
GO_SHOWN = "['go-live', 'go-end'].includes(document.getElementById('tr-live').dataset.state)"


# The Timeline's rows as listed, from their data hooks: a node's (uid) or a
# key's (board, key), its id, whether it is a section's header, kept only
# for the rows under it (the filter), folded, a container (its chevron), its
# +N (a pill's row, ``pill``: its ⋯ N's count) and that ring's status, the
# label's tooltip, selected, and a selected key's link to it.
_TIMELINE_ROWS = """() => [...document.querySelectorAll('#tl-rows .tl-row')].map(r => {
  const fold = r.querySelector('[data-part=fold]') || r.querySelector('[data-part=pill]');
  return { id: r.dataset.id, uid: r.dataset.uid === undefined ? null : Number(r.dataset.uid),
           board: r.dataset.board ?? null, key: r.dataset.key ?? null,
           header: r.hasAttribute('data-header'), context: r.hasAttribute('data-context'),
           folded: r.hasAttribute('data-folded'), expandable: !!r.querySelector('[data-part=chevron]'),
           fold: fold ? fold.textContent : null, worst: fold ? fold.dataset.worst : null,
           pill: r.hasAttribute('data-pill'), title: r.querySelector('.tl-label').title,
           selected: r.hasAttribute('data-selected'), link: r.dataset.link ?? null,
           hover: r.hasAttribute('data-hover') };
})"""

# Every Timeline row's shapes on screen, from their data hooks: its uid, id,
# whether it heads a section, its tint, its row's middle (y), and per kind
# (bars, caps, marks: data-shape) [left, right, status], the changes below
# a folded row (kids) and a header's failures inside it (fails) [left, right].
_TIMELINE_SHAPES = """() => [...document.querySelectorAll('#tl-rows [data-id]')].map(r => {
  const shapes = (kind) => [...r.querySelectorAll(`[data-shape="${kind}"]`)].map(e => {
    const b = e.getBoundingClientRect();
    return [b.left, b.right, e.dataset.status === undefined ? null : Number(e.dataset.status)]; });
  const box = r.getBoundingClientRect();
  return { uid: r.dataset.uid === undefined ? null : Number(r.dataset.uid), name: r.dataset.id,
           header: r.hasAttribute('data-header'), tint: r.dataset.tint, y: box.top + box.height / 2,
           bars: shapes('bar'), caps: shapes('cap'), marks: shapes('mark'), kids: shapes('kid'),
           fails: shapes('fail') };
})"""

# The Log's rows in view, top to bottom, from their data hooks: record (seg,
# seq), node uid, time text, the selected node's fill, the cursor's bar, and
# whether the row shows whole below the sticky head; and how many Timeline
# rows show whole below the axis.
_ROWS_IN_VIEW = """() => {
  const whole = (b, box) => b.top >= box.top - 0.5 && b.bottom <= box.bottom + 0.5;
  const body = document.getElementById('log-body').getBoundingClientRect();
  const logBox = { top: document.querySelector('.log-head').getBoundingClientRect().bottom,
                   bottom: body.bottom };
  const log = [...document.querySelectorAll('#log-rows .log-row:not([hidden])')].map(r => {
    const b = r.getBoundingClientRect();
    return { seg: Number(r.dataset.seg), seq: Number(r.dataset.seq), uid: Number(r.dataset.uid),
             time: r.querySelector('.log-time').textContent, selected: r.hasAttribute('data-selected'),
             cursor: r.hasAttribute('data-cursor'), top: b.top, whole: whole(b, logBox) };
  }).filter(r => r.top < body.bottom && r.top + 1 > body.top).sort((a, b) => a.top - b.top);
  const tlBox = { top: document.querySelector('.tl-head').getBoundingClientRect().bottom,
                  bottom: document.getElementById('tl-panel').getBoundingClientRect().bottom };
  const timeline = [...document.querySelectorAll('#tl-rows .tl-row')]
    .filter(r => whole(r.getBoundingClientRect(), tlBox)).length;
  return { log, timeline };
}"""

# The two overview strips as drawn, in one task, and the Timeline's debug
# (its window, the cursor): per strip ("bar", the bar's; "zoomed", the
# zoomed-in one) its own debug (place and range), the box's and the cursor
# line's boxes (null when hidden), every gap's, offline hatch's, run tab's,
# pin's and start mark's [left, right], the run tabs' numbers, the current
# pin's, every pin's box, and the ticks' labels. From the strips' data hooks (data-part, data-mark).
OVERVIEW = """() => {
  const strip = (id, name) => {
    const el = document.getElementById(id);
    const box = (part) => { const e = el.querySelector(`[data-part="${part}"]`);
                            return !e || e.hidden ? null : e.getBoundingClientRect().toJSON(); };
    const marks = (sel) => [...el.querySelectorAll(sel)].map(e => {
      const b = e.getBoundingClientRect(); return [b.left, b.right]; });
    return { ov: strips[name].debug(), box: box('box'), cursor: box('cursor'),
             gaps: marks('[data-mark="gap"]'), offline: marks('[data-mark="offline"]'),
             runs: marks('[data-mark="run"]'),
             numbers: [...el.querySelectorAll('[data-mark="run"]')].map(e => e.dataset.run),
             pins: marks('[data-mark="pin"]'), current: marks('[data-mark="pin"][data-current]'),
             start: marks('[data-mark="start"]'),
             pinBoxes: [...el.querySelectorAll('[data-mark="pin"]')].map(e => e.getBoundingClientRect().toJSON()),
             ticks: [...el.querySelectorAll('[data-part="tick"]')].map(t => t.textContent) };
  };
  return { bar: strip('overview', 'bar'), zoomed: strip('zoomed', 'zoomed'),
           tl: KleinTimeline.debug() };
}"""
# The overview strips' elements, by the name the probes use.
STRIPS = {"bar": "overview", "zoomed": "zoomed"}

# The cursor flag of the view shown (data-time: the zoomed-in strip's in the
# Tree view, the Timeline ruler's in the Timeline view), as a JS expression.
_FLAG = ("document.querySelector(document.body.dataset.view === 'timeline'"
         " ? '#tl-flag' : '#zoomed [data-time]')")
# The time shown for the cursor (the flag's text, "" while it is hidden: live,
# offline) and its tooltip (the wall clock), as JS expressions: tests read the
# shown time only through these, ``bar()``'s ``time`` / ``timeTip`` and
# ``flag()``.
SHOWN_TIME = f"({_FLAG}.hidden ? '' : {_FLAG}.textContent)"
SHOWN_TIME_TIP = f"({_FLAG}.hidden ? '' : {_FLAG}.title)"

# The cursor flag as shown: null while hidden, else its text, its tooltip,
# the side of the cursor it runs to (data-side: "right", or "left" flipped
# at the row's end), the view it is in, its box, the box of the row it sits
# in (its strip, or the Timeline's ruler track) and the boxes of the tick
# labels it leaves shown.
FLAG = f"""() => {{
  const f = {_FLAG};
  if (f.hidden) return null;
  const tl = f.id === 'tl-flag';
  const row = document.querySelector(tl ? '#tl-ruler-track' : '#zoomed [data-part="strip"]');
  const ticks = [...document.querySelectorAll(tl ? '#tl-ruler-track [data-part="tick"]'
                                                 : '#zoomed [data-part="tick"]')];
  return {{ text: f.textContent, title: f.title, side: f.dataset.side, view: tl ? 'timeline' : 'tree',
           box: f.getBoundingClientRect().toJSON(), row: row.getBoundingClientRect().toJSON(),
           ticks: ticks.filter(t => !t.hasAttribute('data-covered'))
                       .map(t => t.getBoundingClientRect().toJSON()) }};
}}"""

# The long strip's scrollbar as drawn (``BrowserProbe.scrollbar``).
SCROLLBAR = """() => {
  const el = document.getElementById('overview');
  const box = (sel) => { const e = el.querySelector(sel);
                         return e.hidden ? null : e.getBoundingClientRect().toJSON(); };
  return { shown: getComputedStyle(el.querySelector('[data-part="scrollbar"]')).opacity === '1',
           track: box('[data-part="scrollbar"]'), thumb: box('[data-part="thumb"]'),
           ov: strips.bar.debug() }; }"""

# The canvas's zoom buttons as drawn (``BrowserProbe.zoom_buttons``): the
# group's box (null when hidden), each button's tooltip and disabled state,
# and the boxes of what it must stay clear of (null while not shown).
ZOOM_BUTTONS = """() => {
  const shown = (e) => e && !e.closest('[hidden]') && getComputedStyle(e).visibility !== 'hidden';
  const box = (e) => shown(e) ? e.getBoundingClientRect().toJSON() : null;
  const group = document.querySelector('[data-part="zoom"]');
  const button = (name) => { const b = group.querySelector(`[data-part="zoom-${name}"]`);
                             return { title: b.title, disabled: b.disabled }; };
  const id = (i) => document.getElementById(i);
  return { box: box(group), out: button('out'), fit: button('fit'), in: button('in'),
           clear: { inspector: box(id('inspector')), zoomed: box(id('zoomed')), bar: box(id('bar')) } };
}"""

# The bar as shown: its mode (data-mode), the live box (its data-state:
# "live", "go-live", "offline", "end", "go-end"; its word and tooltip), the
# time shown and its tooltip (the cursor flag's), whether the live box is a button (Go live, Go
# to end), the window's length in − 30 s + ("" without a recording), the
# failure buttons in the transport (each one's disabled state, tooltip and
# whether its icon is failure-red), and the boxes of the bar and its parts
# in order.
_READ_BAR = f"""() => {{
  const id = (i) => document.getElementById(i);
  const box = (e) => e.getBoundingClientRect().toJSON();
  const live = id('tr-live'), span = id('tr-span');
  const red = document.createElement('span');
  red.style.color = 'var(--color-FAILURE)';
  id('bar').append(red);
  const failure = getComputedStyle(red).color;
  red.remove();
  const fail = (i) => {{ const b = id(i);
    return {{ disabled: b.disabled, title: b.title, red: getComputedStyle(b).color === failure }}; }};
  return {{
    mode: live.dataset.mode,
    live: {{ state: live.dataset.state, word: id('tr-live-word').textContent, title: live.title }},
    time: {SHOWN_TIME}, timeTip: {SHOWN_TIME_TIP}, goLive: {GO_SHOWN},
    span: span.hasAttribute('data-empty') ? '' : id('tr-span-value').value,
    failures: {{ prev: fail('tr-fail-prev'), next: fail('tr-fail-next') }},
    pastEdge: getComputedStyle(id('past-edge')).display !== 'none',
    box: box(id('bar')),
    parts: Object.fromEntries([['transport', 'transport'], ['live', 'tr-live'], ['span', 'tr-span'],
                               ['overview', 'overview']].map(([name, i]) => [name, box(id(i))])),
  }};
}}"""

# The rail's recorder as shown: its state (data-state), its mark
# (data-mark, or "icon" for an opened file's icon), whether the mark is the
# recorder's red (--rec), its tooltip, Save, the heights of its two rows and
# the boxes of the recorder, Save and the rail.
_READ_RECORDER = """() => {
  const id = (i) => document.getElementById(i);
  const r = id('recorder'), save = id('rec-save');
  const mark = id('rec-mark');
  const box = (e) => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.width, b.height]; };
  const red = document.createElement('span');
  red.style.color = 'var(--rec)';
  r.append(red);
  const rec = getComputedStyle(red).color;
  red.remove();
  const svg = mark.querySelector('svg');
  return {
    state: r.dataset.state,
    mark: mark.querySelector('[data-mark]')?.dataset.mark ?? (svg ? 'icon' : null),
    red: Boolean(svg) && getComputedStyle(svg).color === rec,
    title: id('rec-info').title,
    save: { shown: save.getClientRects().length > 0, disabled: save.disabled, hidden: save.hidden,
            title: save.title },
    rows: ['rec-mark', 'rec-save-slot'].map(i => id(i).getBoundingClientRect().height),
    boxes: [r, save, id('rail')].map(box),
  };
}"""

# Resolves once the next frame has been painted (the first rAF reaches the
# frame, the second runs after it rendered).
NEXT_FRAME = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"

# The bar's live box: Go live in the past.
BACK_TO_LIVE = "#tr-live"
# The bar's − and + (a shorter, a longer window).
SHORTER, LONGER = "#tr-shorter", "#tr-longer"
# The transport's previous and next failure buttons, and how they read
# (``BrowserProbe.bar``'s ``failures``) without a failure: both disabled,
# their tooltips name and key only.
PREV_FAILURE, NEXT_FAILURE = "#tr-fail-prev", "#tr-fail-next"
NO_FAILURES = {"prev": {"disabled": True, "title": "Previous failure Shift+←", "red": False},
               "next": {"disabled": True, "title": "Next failure Shift+→", "red": False}}

# Recording frames handed straight to the page's store, then one render.
_FEED = """(frames) => { for (const f of frames) {
    if (f.text) { recordingStore.ingest(JSON.parse(f.text)); continue; }
    recordingStore.ingest(Uint8Array.from(atob(f.b64), c => c.charCodeAt(0)).buffer); }
    requestRender({ boards: true }); }"""

# What the blackboard panel prints for each value: the dashboard's own
# renderer (its formatting is tested elsewhere; callers check which value).
_SUMMARIES = """(boards) => Object.fromEntries(Object.entries(boards).map(([name, entries]) =>
  [name, Object.fromEntries(Object.entries(entries).map(([k, v]) =>
    [k, KleinRenderers.renderValue(v).summary]))]))"""


# Open every folded node of the tree on the canvas, as one step; how many
# were folded.
UNFOLD_ALL = "() => unfoldAll()"

# A recording of ``n`` records of the tree in ``window.__synthTree`` (its
# ``uids`` in turn), built in the page itself (the records frame of
# klein/streaming.py, one chunk start per 1024 records), so two million don't
# ship 18 MB through Playwright; 10k records a second, from 1759300000 s.
SYNTH_RECORDS = """([n, uids]) => {
  const T0 = 1759300000000000;
  recordingStore.ingest({ type: 'rec', source: 'robot', name: 'synthetic',
                          keep_us: 6e8, t_origin: T0 });
  const tree = window.__synthTree;
  const size = Math.max(...uids) + 1;
  recordingStore.ingest({ type: 'segment', seg: 0, layout_id: 1, t_begin: T0,
                          max_uid: size - 1, uids, start_seq: 0, state: new Array(size).fill(0),
                          layout: tree });
  for (let seq0 = 0; seq0 < n; seq0 += 1024) {
    const count = Math.min(1024, n - seq0);
    const buf = new ArrayBuffer(23 + size + 4 + 9 * count);
    const v = new DataView(buf);
    v.setUint8(0, 1); v.setUint32(1, 0, true);
    v.setUint32(5, seq0, true); v.setUint32(9, seq0, true);
    v.setBigInt64(13, BigInt(T0 + seq0 * 100), true); v.setUint16(21, size, true);
    v.setUint32(23 + size, count, true);
    for (let i = 0; i < count; i++) {
      const at = 23 + size + 4 + 9 * i;
      v.setUint32(at, i * 100, true);
      v.setUint16(at + 6, uids[(seq0 + i) % uids.length], true);
      v.setUint8(at + 8, 1 + (seq0 + i) % 3);
    }
    recordingStore.ingest(buf);
  }
  recordingStore.ingest({ type: 'head', seg: 0, t: T0 + (n - 1) * 100,
                          bytes: [n * 11, 0], capped: [] });
  recordingStore.ingest({ type: 'backfill_done' });
  requestRender({ boards: true });
}"""

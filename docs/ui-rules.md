# klein UI rules

These rules hold for every screen of the dashboard (`klein/static/`). Every
change under `klein/static/` is reviewed against them. Where a design brief or
mockup disagrees on a generic rule, this document wins; change it here first
if a rule has to move.

## 1. Principles

1. **Data is loud, chrome is quiet.** Saturated colour, weight and motion belong to the robot's state. Controls are grey until you use them.
2. **One gesture means one thing everywhere.** Click selects, a container folds, a drag moves the view, Ctrl+wheel zooms, on every surface.
3. **One selection, one cursor.** Every view shows the same selected thing at the same moment.
4. **You always know when and what you're looking at.** The mode (Live, Paused, Offline, File) is always on screen, and away from live the moment's time, in words and shapes, not colour alone.
5. **Nothing moves unless you asked.** Layout, folds and camera change only because of your action, and only as much as needed.

## 2. Visual tokens

All tokens live in `klein/static/css/styles.css`; the components' rules are in
the stylesheets by area beside it (`index.html` links them in cascade order). Dim is the default `:root`
block; Crisp is the light block (`:root[data-theme=light]`), repeated for Auto
under `@media (prefers-color-scheme: light)` as
`:root:not([data-theme=dark])`. The theme setting (`klein.theme`: `auto`,
`light`, `dark`; Auto by default) sets `data-theme` on `<html>`, or leaves it
off for Auto. **Only the theme blocks contain colour literals**;
`scripts/check.py` enforces it (§10.2), and `tests/unit/test_tokens.py`
checks the contrast below and that the two Crisp blocks agree.

The values, generated from the theme blocks (`scripts/docs.py`):

<!-- gen:tokens -->
**Type, size and motion** (both themes):

| Token | Value | For |
| --- | --- | --- |
| `--font-ui` | `system-ui, -apple-system, "Segoe UI", Roboto, sans-serif` |  |
| `--font-mono` | `ui-monospace, "SF Mono", "Cascadia Mono", "DejaVu Sans Mono", monospace` |  |
| `--fs-1` | `11px` | meta: uid, ticks, counts, tooltips |
| `--fs-2` | `12px` | default: controls, rows, values |
| `--fs-3` | `14px` | emphasis: node names |
| `--sp-1` | `4px` |  |
| `--sp-2` | `8px` |  |
| `--sp-3` | `12px` |  |
| `--sp-4` | `16px` |  |
| `--sp-6` | `24px` |  |
| `--ctl` | `24px` | every button, field and segmented control |
| `--row` | `22px` | list, table and Timeline rows |
| `--bar` | `32px` | panel headers and the bottom bar |
| `--r-1` | `4px` | controls |
| `--r-2` | `6px` | nodes, popovers, panels |
| `--t-fast` | `100ms` | a colour or state change |
| `--t-move` | `200ms` | a fold, a layout change, a popover |
| `--t-camera` | `300ms` | the camera |
| `--fade` | `1.8s` | A change's fade: the blackboard row's (view.js BB_FADE). |
| `--rail` | `40px` | The rail down the left edge (rail.js). |
| `--sidebar-width` | `320px` | Set by splits.js: the sidebar's shown width (0 when folded), which the banner stack and the past's edge sit right of (--side). |
| `--bar-row` | `40px` | The bar: 8 px, its 24 px row, its long strip's 8 px scrollbar. |
| `--bar-edge` | `calc(var(--bar-row) + 1px)` |  |
| `--zoom-strip` | `49px` | The zoomed-in strip above the bar in the Tree view, its border included: 8 px, its 24 px band, its 16 px row of ticks. |
| `--split-side` | `620px` |  |
| `--split-top` | `340px` |  |
| `--inspector-width` | `300px` | Set by splits.js: the inspector's width in both views, which the camera keeps clear while it is open (inspector.js). |
| `--find-width` | `276px` | The search field's width (find.js), the same in both views. |

**Colours** (Dim is `:root`, Crisp `:root[data-theme=light]`):

| Token | Dim | Crisp | For |
| --- | --- | --- | --- |
| `--bg-color` | `#22272e` | `#eef1f5` | canvas, page |
| `--panel-bg` | `#2b3139` | `#ffffff` | panels, popovers |
| `--border-color` | `#444c56` | `#d0d7de` | around controls |
| `--rule` | `#38404a` | `#e4e8ee` | between regions |
| `--link-color` | `#6e7a88` | `#7d8590` | the tree's edges, and a fold's stub |
| `--text-main` | `#d5dee8` | `#1f2328` | text |
| `--text-muted` | `#aab5c1` | `#59636e` | secondary text |
| `--text-faint` | `#909ca8` | `#656e78` | meta text, the overview's waveform |
| `--accent` | `#5aa5f5` | `#0969da` | focus, selection, the cursor, the past, matches, changes |
| `--color-IDLE` | `#949fac` | `#6e7781` | status: Idle |
| `--color-RUNNING` | `#e0913a` | `#b35900` | status: Running |
| `--color-SUCCESS` | `#4cb865` | `#1a7f37` | status: Success |
| `--color-FAILURE` | `#f47a72` | `#cf222e` | status: Failure |
| `--color-SKIPPED` | `#74a2f2` | `#0550ae` | status: Skipped |
| `--rec` | `#d9837d` | `#b4434b` | the recorder's steady dot: a muted red, not Failure |
| `--color-TRANSITION` | `#56606b` | `#afb8c1` | a "was X" outline |
| `--on-status` | `#16191d` | `#ffffff` | a glyph or word on a filled status mark |
| `--type-Control` | `#c4b5fd` | `#6639ba` | category glyph only |
| `--type-Decorator` | `#f6d06a` | `#7d4e00` | category glyph only |
| `--type-Condition` | `#6ce0cc` | `#0b6e66` | category glyph only |
| `--type-Action` | `#cbd5e1` | `#424a53` | category glyph only |
| `--type-SubTree` | `#f4a6d0` | `#a3306f` | category glyph only, and the SubTree ring |
| `--subtree-fill-0` | `#323943` | `#ffffff` | every node's body |
| `--subtree-fill-1` | `#41394a` | `#fbf0f6` | Timeline section, depth 1 |
| `--subtree-fill-2` | `#4f3f57` | `#f6e1ee` | Timeline section, depth 2 |
| `--subtree-fill-3` | `#5c4563` | `#f0d2e5` | Timeline section, depth 3 |
| `--shadow` | `rgba(0, 0, 0, 0.35)` | `rgba(31, 35, 40, 0.12)` | popovers |

**Derived** (`color-mix` of the above, both themes):

| Token | Value | For |
| --- | --- | --- |
| `--hover` | `color-mix(in srgb, var(--text-main) 7%, transparent)` |  |
| `--pressed` | `color-mix(in srgb, var(--text-main) 12%, transparent)` |  |
| `--selected` | `color-mix(in srgb, var(--accent) 16%, transparent)` |  |
| `--changed` | `var(--accent)` | A blackboard value that just changed. |
| `--node-fill` | `var(--subtree-fill-0)` |  |
| `--live-bg` | `color-mix(in srgb, var(--color-SUCCESS) 16%, var(--panel-bg))` | The live box in Live and at a file's End (rules §2.5): success-tinted. |
| `--live-line` | `color-mix(in srgb, var(--color-SUCCESS) 35%, var(--panel-bg))` |  |
| `--live-ink` | `color-mix(in srgb, var(--color-SUCCESS) 45%, var(--text-main))` |  |
| `--cap-SUCCESS` | `color-mix(in srgb, var(--color-SUCCESS) 75%, var(--node-fill))` | A finished Success cap, toned down so Running and Failure dominate, yet dark enough (light enough in Dim) for its --on-status check. |
| `--density` | `color-mix(in srgb, var(--text-faint) 30%, transparent)` | The overview's activity: an area and its line. |
| `--density-line` | `color-mix(in srgb, var(--text-faint) 85%, transparent)` |  |
| `--hatch` | `repeating-linear-gradient(135deg, color-mix(in srgb, var(--color-IDLE) 22%, transparent) 0 4px, transparent 4px 9px)` | Not recorded: the hatch of the Timeline's gap bands and the Log's "dropped" line, so "nothing here" reads the same in both tabs. |
<!-- /gen:tokens -->

**Type:** one size per role (`--fs-1` meta, `--fs-2` default, `--fs-3`
emphasis, weight 600), no uppercase tracking, no web fonts; `--font-mono` for
keys, values, times, `#uid` and ports. Weights 400 and 500 in chrome, 600 for
emphasis only. Numbers always `tabular-nums`.

**Size:**
1. The 4 px grid, `--sp-*` (no `--sp-5`). No other padding values.
2. `--ctl` for every button, field and segmented control; `--row` for list,
   table and Timeline rows; `--bar` for panel headers and the bottom bar row.
   Nodes are 28 px, a layout constant in `tree.js` (no `--node`).
3. Radii: `--r-1` for controls, `--r-2` for nodes, popovers and panels, 999 px
   for dots and counts only.
4. Lines: 1 px in chrome (`--rule` between regions, `--border-color` around
   controls); 1.5 px on the canvas (node outline, edges); 2 px for focus,
   selection and the running path only.
5. Icons: 16 px Lucide geometry, 1.75 stroke, `currentColor`, inline SVG, ISC
   licence in a header comment. Status marks 14 px, category glyphs 12 px,
   both SVG. No Unicode glyphs or emoji as icons.
6. Category glyphs point nowhere unless they mean flow: Action is a small
   filled square. Triangles and chevrons are reserved for folding.

**Contrast:** every text and mark pair meets 4.5:1 (text) or 3:1 (marks, the
density line) on its background in both themes (`tests/unit/test_tokens.py`).
Gaps are hatched with `--hatch` alone. Existing token names stay; no renames.

**Colour budget.** Only these may use saturated colour:
1. Status: marks, node outlines, Timeline bars, failure pins, edges on the running path.
2. Accent: focus, selection, time cursor, playhead and cursor flag, the past (Go live, Go to end, the view's frame), search matches, changed values, the active view, the one primary button.
3. Category ink: on the 12 px glyph only, never on text or fills.
4. Subtree pink: the Timeline's region fills and the SubTree ring only. Node bodies are neutral; a Success cap is toned down (`--cap-SUCCESS`) so Running outlines and Failure dominate.
5. Success tint: the live box in Live and at a file's End (§7.10), the one tinted control.
6. Recorder red: the steady muted-red recorder dot (`--rec`, §7.9), the one red that isn't Failure.

Everything else is neutral: run tabs, chrome. No new hues, no gradients, no other tinted chrome.

## 3. Components

Every interactive component has these states:
- **Rest.**
- **Hover:** `--hover` fill, text to `--text-main`.
- **Active:** `--pressed`.
- **Focus:** 2 px `--accent` ring, `:focus-visible` only.
- **Disabled:** 40 % opacity, no hover.
- **Selected:** `--selected` fill, accent text or icon.

Hover never changes size, weight, border width or content.

| # | Component | Size | Specifics | Use it when / instead of |
|---|---|---|---|---|
| 1 | **Icon button** | 24×24, 16 px icon, r4, no border | Tooltip gives name and key: "Previous transition ←"; a count goes after the name: "Previous failure, 2 of 3 Shift+←" | Frequent action with a well-known icon (transport, Save, fit, close, panel toggle). Otherwise a text button. |
| 2 | **Text button** | 24 high, padding 0 8, fs-2/500, no border | Same states | Rare or unclear action. 1–3 words. |
| 3 | **Primary button** | as text button, `--accent` fill, `--panel-bg` text | One on screen at a time | Only the live box's **Go live** in the past and **Go to end** in a file (§7.10). |
| 4 | **Boxed group** | buttons edge to edge in one box: 1 px `--border-color`, r4; 4 px between groups | — | Small control groups in the bar: transport, `− 30 s +`, the live box; and one outside it, the Tree canvas's `− ⤢ +` in its bottom-right corner, above the zoomed-in strip and clear of the inspector. No other boxed cards. |
| 5 | **Segmented control** | 24 high, 2 px inset, r4, `--bg-color` track; chosen segment `--panel-bg` + 1 px border | Arrows move within it (ARIA radio group) | 2–3 exclusive options. **Only inside the settings popover**, so arrow keys never get trapped elsewhere: Theme (Auto, Light, Dark; default Auto) and Layout (Vertical, Horizontal; default Horizontal). |
| 6 | **Text field** | 24 high, padding 0 8, r4, `--bg-color`, 1 px `--border-color`; leading search icon | Hover: border `--text-faint`. Focus: border + 1 px accent ring. Filled: ✕ clear icon. Match count ("1/5") inside on the right, fs-1 faint. Key chip (`/`) only while empty and unfocused. | Search and Filter. One-word placeholder. |
| 7 | **Badge** | 16 high, padding 0 6, r999, `--hover` fill, fs-1 muted | Never coloured | Counts only ("3", "+6"). |
| 8 | **Key chip** (`kbd`) | 14 high, mono fs-1, 1 px border | — | Only in tooltips, the `?` sheet, the empty search field and a menu's rows (right-aligned). |
| 9 | **Status mark** | 14 px in rows, 26 px cap on nodes | **Filled disc = finished:** Success ✓, Failure ✕, Skipped –. **Empty:** Running = ¾ arc, spinning only live with fresh data; Idle = ring. "was X" = a plain dashed ring in X's colour. | Wherever a status is shown. Never a filled text pill. |
| 10 | **Mode mark** | 10 px dot + word, fs-2/500 | Live and End = filled success dot. Offline = muted slashed ring. | The live box (§7.10) and the recorder (§7.9). |
| 11 | **List row** | 22 high, padding 0 8, indent 14 per level | Hover; selected = `--selected` fill; selected with keyboard focus = plus 1 px accent inset; search non-match = 35 % opacity | Blackboard keys, search results (grouped under `Nodes` / `Keys`), Timeline labels. |
| 12 | **Table row** | 22, mono times right-aligned, status mark column | As list row, plus a **cursor row** marked by a 2 px accent bar on the left | The Log: Time (from the session's start, `2:20.603`), the new status's mark, Node, Change ("Idle → Running"), a sticky head row. The selected node's rows are filled; selected rows and cursor row can differ. |
| 13 | **Panel header** | 32 high, padding 0 4 0 12, fs-2/600, then count badge, flexible space, icon buttons; 1 px `--rule` below | No uppercase, no boxed cards; sections inside a panel are divided by 1 px `--rule` | Every panel (Blackboard, Inspector, Log). One header per panel. In the Timeline view only the Log has one (its count: the rows in the window; then, faint fs-1, the rows of hidden nodes it leaves out of the window, `201 hidden`, a plain count). |
| 14 | **Tooltip** | fs-1, padding 4 8, r4, inverted (`--text-main` bg, `--panel-bg` text), max 240 px | After **500 ms**, gone on leave; never interactive | Names, keys, absolute times, full text of truncated labels, sizes. |
| 15 | **Popover** | `--panel-bg`, 1 px border, r6, `--shadow`, padding 8 | Click popover only (settings, `?` sheet, search list, a menu, row 23): stays until Esc, outside click or the same trigger. **No hover popovers**; node details live in the inspector. | Details or choices that would otherwise be permanent clutter. |
| 16 | **Node** | 28 high, as wide as its name (truncated), r6, 1.5 px outline, neutral body (`--node-fill`) | Outline in status colour (`--border-color` Idle, `--color-TRANSITION` "was X"). Cap left (filled only when finished; Success toned to `--cap-SUCCESS`), then category glyph and name; nothing else on the card (type, when it differs from the name, `#uid` and ports are in the inspector). **"was X":** a plain dashed ring in X's colour on an empty cap. **Selected:** 2 px accent ring, 2 px gap. **Writer / reader:** 1.5 px accent outline, solid / dashed. **Match:** accent underline on matched characters. **Non-match:** 35 %. **Stale / offline:** 20 % saturation, 70 % opacity, edges too. **SubTree:** pink outer ring. **Truncated name:** full name in a 500 ms tooltip. | The canvas only. The tree map uses dot + name with the same states. |
| 17 | **Fold toggle** | 16 px, on the parent's outgoing connector (bottom centre vertical, right middle horizontal), inside the gap between levels | **Open:** a `−` knob, shown on hover or while the parent is selected. **Folded:** `+N`, always shown, ringed in the worst status inside, same spot; accent underline when search matches are hidden inside (the count stays in the search list). A click toggles both ways and never selects. Tooltip: `+N hidden`, then the running and failed nodes inside. **First folds:** a new tree opens unfolded when the whole of it fits the canvas with names at 11 px or more; otherwise its SubTree cards fold (horizontal: only the innermost). Timeline rows keep the left chevron and show the same ringed `+N` after the name when folded; the tree map shows the same ringed `+N` pill beyond the folded dot; the same count and tooltip in all three. One shape for all three (§4.5). | Every container on the canvas. |
| 18 | **Edge** | 1.5 px `--link-color`; dashed stub into a `+N` | **Running path:** edges whose child is Running (root to every running node, and into a `+N` hiding one) in `--color-RUNNING` at 2 px, at the cursor's moment (live: now). Static: no flowing dashes, no pulse. Stale: desaturated with the nodes. | The canvas and the Timeline tree map. |
| 19 | **Inspector** | 300 wide (its left edge a splitter, row 20: 260 to 560 and at most 40 % of the window, one width in both views, remembered; a double-click sets 300 back), a full-height column from the top strip to the bar (never shrinks to its content; in the Timeline view docked at the map pane's right edge, down to the Timeline, hidden while the top is folded); panel header (row 13) | **Header:** as tall as it needs (from 32), the buttons at its top right: status mark, name in full, wrapping (after `_`, `/` or `::`; inside a word only when it alone is too wide), faint mono `#uid` after it (a key: the key name mono, its board faint on its own line under it), a node's Solo and Hide (S and H; greyed on the root, tooltip "The whole tree"), open in the other view, ✕. **Node:** the path, ` / ` between names, wrapping between them (type faint under it when it differs from the name); a 24 px activity strip over the shared window: the node's Timeline-row marks, red failure pins as on the bar's strips (the cursor's current), the accent cursor line; a press moves the cursor (onto a pin within 4 px); ‹ › icon buttons at its two ends ("Previous change [", "Next change ]"); no word, no end times; one line of facts ("Failure after 400 ms", "Running 2.3 s", "Last run 1.1 s · at 2:20.0", elapsed times as §7, never "ago") with `4 ✓ 1 ✕` (status marks) for the whole window, past the cursor too; then the ports under the labels Inputs (inout among them) and Outputs, a group with none left out, each on two mono lines: the port's name faint and its `{key}` a button that selects the key (the name left out when it is the key's), then its value at the cursor in full, wrapping, never cut (a literal muted; a key with no value "(not shown)" faint, as the Blackboard panel says it, its tooltip why and the port's declared type, which a value's tooltip also shows). **Key:** the value at the cursor; the value strip (a number: step sparkline; enum or string: neutral segments labelled where they fit; anything else: change ticks); "Changed at 2:20.0 · 23 changes"; writers and readers, each with its status mark, its name in full, wrapping. | The selected node or key, in both views. |
| 20 | **Splitter** | a 10 px grip straddling a pane's border, a 4 × 36 px `--color-IDLE` pill in its middle (`--text-muted` on hover); `col-resize` / `row-resize` | Drag resizes within its clamps, remembered per browser; a double-click halves (the Log \| map), resets (the inspector, to 300) or folds (the top \| Timeline, to the Log's 32 px header; the map and the docked inspector hide, the selection stays) | The sidebar's edge, the inspector's left edge and the Timeline view's two splitters. |
| 21 | **Hidden pill** | 22 high (a row), r999, three 12 px dots then the count (fs-2/600), in its nodes' place among their siblings; a dashed edge into it | A run of hidden siblings (S, H): one pill for the run, its count every node it hides. Ringed in the worst status inside and pulsing while a node in it runs, live, as the `+N` (one rule set); accent underline under the count when search matches are hidden inside, and the list's preview outlines it. A click shows its nodes (one step) and never selects; the camera pans only if they are out of view. Tooltip: `5 hidden: a, b, …`, then the running and failed nodes inside, as the `+N`'s. A key's hidden writer or reader outlines it (§5.3). | The canvas; a Timeline row (the ringed `⋯ N`, then its nodes' names faint; its lane the folded row's marks and the failures inside; a click anywhere on its label shows them; a filter lists no pill); the tree map (a small ringed `⋯ N` where its dots would be, a dashed edge into it, lit while a node in it runs). The Log leaves out its nodes' rows (row 13). |
| 22 | **Views strip** | text buttons (row 2) in the search field's band, top left up to the field; 2 px apart: `All`, a tag per saved view, a 1 px `--rule` (16 high, 4 px each side), `Save` | **All**: every node shown and every fold open, one step; pressed only while that is the shape and no view is chosen, so a tree that opens folded opens with All not pressed. **A view's tag** (its name, at most 160 px, then `…`; full name in the tooltip): a click chooses it, one step (every node as saved). The chosen tag is pressed, with its ✕ (Delete, tooltip "Delete view") 2 px after the name in the same fill, and a faint `edited` after the name while the shape differs from the view's. Right-click: the view menu (row 23). **Save**, always there: saves the shape as a new view, `View N`, chosen, and opens its **name field** in the tag's place (24 high, `--bg-color`, accent border and ring): Enter or leaving it keeps the name typed, Esc the name it had (the field's own Esc, never the Esc chain); the view and its name are one undo step. Save is greyed, tooltip `Same as Brewing` (or `Same as All`), while the shape is a view's or All's, and while a name field is open. **Too narrow**, in this order: the last views (but the chosen one and one being named) go behind a `+N` text button before the rule, then the chosen name is cut to 64 px, then All goes behind `+N`, then the chosen view (`+N` then pressed); the rule and Save are never clipped. `+N`'s click lists what it holds (a menu, row 23: `All` and the views, the chosen one in the accent); a view's row opens its view menu on a right-click. **Delete** removes the view at once (the chosen one: every node shown, folds kept, none chosen) and shows a banner `Deleted Brewing` with an `Undo` text button (§8.3), fading after 6 s; its Undo puts back that view in its place, as Ctrl+Z does, and the next change or a new tree takes the banner away. | Both views: over the canvas, and over the tree map in the Timeline view (hidden while the top is folded). Views are kept per main tree ID, by node name (§4.5 shares the shape). |
| 23 | **Menu** | a popover (row 15) at the pointer, padding 8; list rows (row 11), the label left, its key chip right-aligned; a 1 px `--rule` between groups | Opened by a right-click (§4), one at a time: opening it closes the rail's popover and the search list, and opening one of those closes it. A row's click acts and closes it; so do Esc (§5.6), a press outside it, a wheel and any key but its own, which then acts as usual. ↑ / ↓ move between the rows, Enter acts; a row's key acts on its row. A row that would change nothing is greyed, never left out, so the rows never move. | The **node menu** (a card, a Timeline row, a tree map dot, a Log row, a search result; a pill on the canvas, its Timeline row, the tree map): Solo `S`, Hide `H`, a pill's `Show N` (its click), a rule, All; the same rows in that order everywhere, acting on the right-clicked node, the selection unchanged unless it is hidden. Solo and Hide greyed on the root (tooltip "The whole tree") and on a pill; Solo on a node soloed already; All while it is the shape. The **view menu** (a view's tag, its row in the strip's `+N` list): Rename (its name field, row 22), Update (the view takes the shape; greyed unless it is the chosen view and edited), Delete. |

## 4. Interaction grammar

The basic split: **data items select, containers fold.** Data items: nodes, keys, Log rows, Timeline bars, pins. Containers: group headers, chevrons, the fold toggle (`−` / `+N`).

| Gesture | Means | Tree node | Blackboard key | Log row | Timeline row / bar | Overview strip | Container (`+N`, chevron, group header) |
|---|---|---|---|---|---|---|---|
| **Click** | Select what's under the pointer; if it's a moment, the cursor goes there too | select node | select key | select node + seek | label: select node; bar: select + seek; empty lane: seek | seek; pin: select failing node + seek | fold / unfold |
| **Double-click** | Fold/unfold the item if it has children, keeping the previous selection; otherwise as click | toggle fold, selection unchanged | — | — | label or bar: toggle fold (a bar keeps its seek) | — | — |
| **Hover** | Preview, never commit: outline linked items wherever visible; tooltip after 500 ms | outline its keys; show its `−` toggle; full name if truncated | outline writers and readers | outline its node | outline its node | tooltip (range, transitions, failures; "Tree reloaded" on a reload tab) | tooltip "+6 hidden" |
| **Click empty space** | Clear the selection | canvas background | — | — | — | — | — |
| **Drag** | Move the view; on a time axis, scrub | pan canvas | — | — | lanes: pan time; ruler/playhead: scrub | box: pan window; elsewhere: scrub | — |
| **Wheel** | Scroll / pan (Shift = sideways) | pan | scroll | scroll | scroll rows; Shift: pan time | pan window | — |
| **Ctrl/Cmd+wheel, pinch** | Zoom around the pointer | zoom | — | — | zoom time | zoom window | — |
| **Right-click** | Open the item's menu (§3 row 23); every item is also a key or a button. Elsewhere the browser's own. A saved view's tag: the view menu | node menu | browser's | node menu | label: node menu | browser's | pill: its menu; a fold toggle: its card's |
| **Edge drag / double-click** | Resize / collapse a pane; the Timeline view's Log \| map splitter splits in half, its top \| Timeline one folds the top to a 32 px strip | | | | | | |

Rules:
1. A click never folds a data item. Only a container (the fold toggle, a chevron, a group header) or a double-click folds; a click on the toggle never selects, and a double-click restores the selection the first click changed.
2. An unfolded parent shows its `−` toggle on its outgoing connector on hover or while selected. A folded one always shows `+N` in the same spot.
3. d3's `dblclick.zoom` is off. Canvas wheel pans and Ctrl+wheel zooms, so canvas, Timeline and strip agree and trackpad pinch works.
4. A 3 px threshold separates click from drag on every surface.
5. **Folds and hides are shared:** one shape for the canvas, the Timeline's rows and the tree map, and the Log leaves out the hidden nodes' rows. Folding or hiding a node anywhere does so everywhere, in both layouts, and a reconnect to the same tree keeps it. Selecting reveals in the view shown, and the other view reveals the selection when it is opened (§5.2); the hidden canvas's camera stays put.
6. No gesture is the only route: every hover and double-click action is also on a key, in the inspector, or both.
7. **Dropped:** the Timeline header's zoom. The one visible time zoom is the bar's `− 30 s +` (§7.8). Ctrl+wheel and R remain; no fit button on a time axis (R fits). The Tree canvas has `− ⤢ +` (§3 row 4): one Ctrl+wheel notch round the canvas's centre, and R's fit.
8. **A pill is a container:** its click (a card's, a Timeline row's, the tree map's) shows the nodes it hides, as a `+N`'s click opens a fold, one step, and never selects.

## 5. Selection, focus and cross-linking

1. **One selection**, a node or a key, shared by Tree view, Timeline view, tree map, Log, blackboard, search and inspector.
2. **Selecting reveals, once.** It shows the target if hidden and unfolds its ancestors (the one fold set, §4.5; a key's row: its board's node too), the least that takes, one undo step, and brings it into the view shown: its card on the canvas, its row in the Timeline. Those unfolds stay; nothing re-folds them later, including Esc after a search.
3. **The camera moves only if the target is off-screen**: 300 ms ease, panning and zooming only as much as needed. Lists scroll only if the row is out of view. A key's target is its row: committing a key from the search opens its board if closed and scrolls its row into view; selecting a key unfolds no card and moves no camera (its writers and readers are outlined where shown, a folded one on its `+N` card, a hidden one on its pill: on the canvas, its Timeline row and the tree map), and the cards the opening inspector covers stay covered, for a key as for a node; R fits beside the inspector.
4. **Selection survives time.** Scrubbing, playing and going live keep it. A node that no longer exists (new tree) drops the selection silently.
5. **Hover previews, click commits.** A hover outline disappears on leave; a selection outline stays until replaced or cleared. The search list's ↑ / ↓ preview the same way: the match is outlined (on the `+N` card that hides it, if folded) and brought into view if off-screen, but nothing is selected and nothing unfolds; Enter or a row's click commits it, which selects and so reveals it.
6. **Esc, in this fixed order, one step per press:**
   1. close the node menu, the open popover, sheet or search list;
   2. clear the search query and leave the field;
   3. clear the selection;
   4. go live.
7. **Focus:** `blurOnClick` on every button in every pane, so keys reach the app after a mouse click. Focus ring only on keyboard focus. Tab moves between regions, Enter activates.
8. "Open in Timeline" / "Open in Tree" and the view keys keep the selection and cursor, and scroll the selected row into view.
9. Blackboard boards have no locate button: search and a key's writer and reader links find the nodes.

## 6. Keyboard

**When keys work:** everywhere except text fields and an open segmented control, including the side panel and inspector. The search field is a text field with an exception: Esc (the chain in §5.6, so Esc clears it), and Enter, Shift+Enter, ↑ and ↓ (its own, below) reach the app; a second Ctrl/Cmd+F in it is the browser's find. Match on `event.key`, so `/ ? [ ] \` work on AltGr and Shift layouts. Ctrl/Cmd+key belongs to the browser except Ctrl/Cmd+F, Ctrl/Cmd+Z, Shift+Ctrl/Cmd+Z and Ctrl+Y; in a text field Ctrl+Z is the field's own undo.

**Modifiers:** plain = next event; **Shift = next failure**; `[` `]` = next change of the selection. No Alt with arrows (Alt+← is browser Back).

The keys, generated from `KEYS` in `keys.js`, the table the `?` sheet is
built from:

<!-- gen:keys -->
| Group | Keys | Action (the `?` sheet's words) |
| --- | --- | --- |
| Time | `←` `→` `↑` `↓` | Transition |
| Time | `Shift+←` `Shift+→` | Failure |
| Time | `[` `]` | Change |
| Time | `Space` | Play, pause |
| Time | `Home` | Oldest |
| Time | `End` | Live |
| Time | `Esc` | Close, clear, live |
| Tree | `F` | Follow |
| Tree | `R` | Show all |
| Tree | `V` | What ran |
| Tree | `S` | Solo |
| Tree | `H` | Hide |
| Tree | `Ctrl+Z` | Undo |
| Tree | `Shift+Ctrl+Z` `Ctrl+Y` | Redo |
| Tree | `1` | Tree |
| Tree | `2` | Timeline |
| Tree | `B` | Blackboard |
| Tree | `?` | Keys |
| Search | `/` `Ctrl+F` | Search |
| Search | `Enter` | Next match (in the search field) |
| Search | `Shift+Enter` | Previous match (in the search field) |
| Search | `↑` `↓` | Preview (in the search field) |
| Search | `N` `Shift+N` | Next, previous |
<!-- /gen:keys -->

What some of them do exactly:
- ←/→ (and ↑/↓) step through transitions; `[` `]` through the changes of the
  selected node or key. Home/End: oldest/live (a file: start/end). Esc: the
  chain in §5.6. Space keeps going to a focused button.
- **F** follows the action: the camera to the running node; in the Timeline
  view the running rows scroll into view, the canvas's camera untouched. It
  opens no fold and shows nothing hidden (V does): a folded card, a pill or
  a row stands for what runs in it.
- **R** shows everything in the current view (Tree: fit; Timeline: the whole
  recording).
- **V**, "What ran", folds the tree down to what ran in the zoomed-in strip's
  window (live: the last window; past/file: the window around the cursor).
  Ran = any status but Idle inside the window. Ran nodes and their ancestors
  stay open; every other container folds; the camera refits once. A second
  press with the same window changes nothing. The same in the Timeline view
  (the folds are shared).
- **S** (Solo) hides every sibling of the selected node and of each of its
  ancestors, in one step; nothing inside the node changes, folds included.
  S again changes nothing; S on a node inside narrows further. There is no
  unsolo: Ctrl+Z, a pill's click or All. **H** (Hide) hides the selected
  node: it joins its hidden siblings' pill, and the selection clears.
  Neither acts on the root. V shows every node again (V always wins); a
  selection reveals a hidden node. While the node menu is open, S and H
  act on its node, not the selection, and close it; any other key closes
  it first, then does what it does.
- **Ctrl/Cmd+Z** undoes what the tree shows: V, S, H, All, a pill's click,
  a fold (card, row or tree map), what a selection revealed, and the saved
  views' actions (choose, Save with its name, Update, Rename, Delete), one
  step each; Shift+Ctrl/Cmd+Z or
  Ctrl+Y redoes. R, F, selecting, time and the camera are not steps. An undo
  that hides or folds away the selected node clears the selection. A new tree arriving
  live starts with nothing to undo.
- **`/`, Ctrl/Cmd+F** focus search (Ctrl+F again in the field goes to the
  browser). One field, one query in both views: Search (ranked results) in
  the Tree view, Filter (the Timeline's and the Log's rows, by node or
  subtree name, with the same fuzzy matcher and smart case; `is:` filters
  nothing there) in the Timeline view. Enter / Shift+Enter in it go to the
  next / previous match and leave the field, so n / N and every other key
  work at once; ↑ / ↓ move through the list and preview.

**Not bound:** T (theme lives in settings), P, `\` (merged into R), Ctrl+K, regex and case toggles, Alt+Enter.

**Rules:**
1. The `?` sheet (plus tooltips, and a menu's rows, each its key right-aligned as desktop menus do) is the only place that lists keys.
2. No hint bar, watermark or legend on screen.
3. A key with nothing to do does nothing and is left to the browser (no preventDefault). **Exception:** ←/↑ at the first Log row and →/↓ at the last stay preventDefaulted, so holding an arrow doesn't scroll the Log.
4. Each key does exactly what a visible control does.
5. The rail's view icons only switch views. Under them, after a 16 px `--rule`, the Blackboard icon `{ }` (tooltip "Blackboard B") folds and opens the Tree view's side panel, as B does; it is pressed while the panel is open, and disabled in the Timeline view, where B does nothing. The panel's header button and a double-click on its edge fold it too. A collapsed side panel takes 0 px; there is no collapsed strip. The Timeline view has no side panel: its top (the Log and the tree map) folds to the Log's 32 px header by a double-click on its splitter.

## 7. Time and mode

1. **Time counts up from the session's start** in `m:ss`, one decimal: `2:21.5`; from 1 h `1:02:21`. The session starts at klein's first recorded moment (a new klein process is a new session; an opened file: its start). Eviction never moves it, so a time once shown never changes.
2. **Wall-clock time** (`10:28:06.7 · 2026-11-28`) only in tooltips, never in the bar or on axes; rounded to a tenth like the elapsed time beside it.
3. **The cursor flag replaces the clock:** in Past and File an accent flag at the cursor shows its time (fs-1 mono, `--panel-bg` text, its corner on the cursor), in the zoomed strip's tick row (Tree view) or the ruler over the grip (Timeline view); the tick labels under it hide. It runs right of the cursor, flips to end on it at the right edge, never runs past either edge, and never covers a pin (pins stand in the band above it). Its tooltip is the wall-clock time. Live and Offline show no time; the long strip's tooltip gives the total length (`· 4:32.0 recorded`).
4. **Offline:** the time since last seen only in the live box's tooltip (`Last seen 12 s ago`).
5. **Log times:** from the session's start to the ms (`2:20.603`); column header `Time`.
6. **Axes and ticks:** from the session's start (`0:05`, `2:00`, `0:12.5` when the span needs it); none before the start. The Timeline numbers the root's runs above its ticks (no `#`).
7. **Durations:** `340 ms` below 1 s, `9.6 s` below 1 min, `2:03` above.
8. **The bar**, one row of 24 px controls, the same in both views: boxed transport `|◁ ‹✕ ‹ ▷ › ✕›` (oldest, previous failure, previous transition, play/pause, next transition, next failure; the failure buttons pin-shaped and failure-red, always there and off with no failure that way, so nothing shifts) · the live box · `− 30 s +` · the long strip to the right edge, its thin scrollbar in the 8 px under it; 4 px gaps, 24 px buttons. Both strips are a 24 px band on one solid background, the waveform starting at a dashed start mark where the recording starts. The long strip shows the whole recording while it is at most 8 windows long (an opened file always); longer, it shows 8 windows and scrolls, the box sweeping it as a minimap's does; a scrub holds it still. The scrollbar, shown while the pointer is over the strip, is the whole recording: its thumb the long strip's stretch (drag it to pan, press beside it to jump), its tick the cursor. `− 30 s +`: − and + step the ladder; the value is a field: `45`, `45s`, `500ms`, `2m`, `1h`, `1:30`, held to 200 µs … 1 h; Enter applies, anything it can't read puts the old value back, Esc cancels (the field's own, never the Esc chain); each leaves the field. The bar's window box always equals the zoomed-in strip's range; in the Timeline view it is the brush. The zoomed-in strip spans the whole width above the bar (Tree view only). There is no failure count in the bar: each failure button's tooltip counts the failure it goes to ("Next failure, 3 of 7 Shift+→"). A cursor moved out of the window in the past or a file (a step, a failure, a Log row) brings the window along with the cursor two thirds into it, so a stepped-to pin is never on the edge; playing re-centres it. A failure's pin stands for its cause: from the root down, the child whose failure came last, to the node whose children didn't fail (docs/architecture.md, "Failures").
9. **The recorder lives in the rail**, a fixed-height stack above `?` and settings: dot (steady muted red, `--rec`, while recording: the one red that isn't Failure) · Save icon. No length readout: the recorder's tooltip and Save's give the length kept, Save's the size too. Offline: slashed ring, tooltip "Not recording · 2:27". File: file icon (name in the tooltip), the Save row blank but reserved. With no klein to ask (the demo, a recorded stream played back) Save is off, tooltip "Save needs klein running".
10. **The live box:** one fixed 94 px box, in the same place in every mode, that is both the mode and the action to leave it. A word plus a mark, so colour is never the only cue. Live and End are success-tinted and inert; Go live and Go to end are filled accent (the primary button). The past is drawn in the accent, never in Running's amber.

| Mode | Live box | Time | Other cues |
|---|---|---|---|
| Live | `● Live`, success tint, inert | none | running caps spin |
| Past | **Go live** (tooltip "Paused · End", playing "Playing · End") | flag `2:21.5` | accent inset frame round the view shown (the canvas, or all the Timeline view's panes, the docked inspector's too); spin stops |
| Offline | `Offline` with the slashed ring, neutral | none (the live box's tooltip "Last seen 12 s ago", then the connection) | canvas stale styling; outage hatch grows; rail recorder shows the slashed ring; at the head the play button stays ⏸ (the cursor still follows the head, and pausing there works) |
| File | `● End` at the end (success tint, inert), else **Go to end** | flag `2:21.5` | opens at the start, ▶ ready; no spin; no recorder |

## 8. Feedback and states

1. **Loading / waiting:** the canvas shows one muted line, `Waiting for robot · tcp://host:port`, nothing else.
2. **Empty:** a few words where the content would be (`No matches`, `Nothing recorded`). No instructions.
3. **Error:** the mode word carries persistent states (Offline). A banner only for a one-off event that needs a reaction (save failed): one line, a dismiss ✕, stays until dismissed or replaced. **Exception:** purely informational banners, which ask for nothing (a new tree loaded, older history dropped, a file saved), fade after a few seconds. A banner may carry one action, a text button before its ✕ (`Deleted Brewing  Undo`). The stack sits below the views strip's band, centred over the view.
4. **Stale** (offline or frozen frame): data at 20 % saturation and 70 % opacity; layout and colours unchanged.
5. **Motion:**

   | What | Duration | Token |
   |---|---|---|
   | Colour or state change | 100 ms | `--t-fast` |
   | Fold, layout, popover | 200 ms ease-out | `--t-move` |
   | Camera | 300 ms ease-out | `--t-camera` |
   | Value-changed fade | 1.8 s | `--fade` |
   | Tooltip delay | 500 ms | |

6. **Animate only to show cause and effect** (unfolded, camera moved, value changed). Nothing animates at rest.
7. **Pulse and spin only for genuinely running things** (a running cap, the `+N` hiding one), only live with fresh data. They stop in past, offline, file and stale states.
8. `prefers-reduced-motion`: all durations 0, static ¾ arc, fade off.
9. **No layout shift:** changing numbers (the cursor flag, window length, counts) get tabular figures and a fixed `min-width`; hover and state never change a control's width; optional parts reserve their space or appear at the end of a row.
10. **Undo, not confirm:** klein has no destructive actions; never a confirmation dialog. Save writes immediately; its tooltip or banner names the file.

## 9. Copy

1. **Sentence case everywhere:** "Blackboard", "Open in Timeline", "Live". No ALL-CAPS labels.
2. **Status words in the UI are sentence case:** Running, Success, Failure, Idle, Skipped; "Idle → Running" in the Log. Raw caps only where BT.CPP's own text is quoted (`is:failure` is case-insensitive).
3. **Labels 1–3 words**, no sentences, periods or "please" in the chrome. Tooltips: "Name ⟨key⟩", facts only, never an instruction ("click to …").
4. **Units:** a space before the unit (`9.6 s`, `340 ms`, `107 kB`), SI symbols. `#12` for a uid; run numbers without `#`. `+6` for hidden nodes.
5. **Numbers:** tabular figures; no thousands separator below 10 000; then `12.3k`.
6. **Truncation:** names get an end ellipsis `…` at the component's max width; paths and file names a middle ellipsis (a key's board shows as in the panel, the full path in the tooltip); never truncate numbers, times or status; full text always in the tooltip.
7. **Placeholders** are one word: `Search`, `Filter`.

## 10. Don'ts

1. A filled colour pill or chip for a normal state (Running, Recording), or red for anything but Failure. The exceptions: the live box's success tint (§2) and the recorder's steady dot (§7.9).
2. A hex, rgb or hsl literal outside the theme blocks of `styles.css`. `python scripts/check.py` fails on one, with or without `--diff`.
3. A new hue or colour family, a gradient, or category/subtree colour on text.
4. Text or hover that changes a control's width.
5. The same gesture meaning different things on different surfaces, or a click that folds a data item.
6. An explanatory sentence, hint bar, watermark, legend or onboarding paragraph in the UI.
7. A key that silently stops working because focus is in a pane.
8. Absolute wall time outside a tooltip.
9. Motion that doesn't explain a change, or a pulse on something not running now.
10. Unicode glyphs or emoji as icons, a second icon set, or a web font.
11. A sixth control height, a fourth type size, or padding off the 4 px grid.
12. Colour as the only signal for a status or mode.
13. A hover popover; node and key details live in the inspector.

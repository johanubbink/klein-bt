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

All tokens live in `klein/static/styles.css`. Dim is the default `:root`
block; Crisp is the light block (`:root[data-theme=light]`), repeated for Auto
under `@media (prefers-color-scheme: light)` as
`:root:not([data-theme=dark])`. The theme setting (`klein.theme`: `auto`,
`light`, `dark`; Auto by default) sets `data-theme` on `<html>`, or leaves it
off for Auto. **Only the theme blocks contain colour literals**;
`scripts/check.py` enforces it (§10.2), and `tests/unit/test_tokens.py`
checks the contrast below and that the two Crisp blocks agree.

**Type** (one size per role, no uppercase tracking):
1. `--font-ui`: `system-ui, -apple-system, "Segoe UI", Roboto, sans-serif`. No web fonts.
2. `--font-mono`: `ui-monospace, "SF Mono", "Cascadia Mono", "DejaVu Sans Mono", monospace`, for keys, values, times, `#uid`, ports.
3. `--fs-1` 11 px / 16: meta (uid, axis ticks, counts, tooltips).
4. `--fs-2` 12 px / 16: default (controls, rows, values).
5. `--fs-3` 14 px / 18, weight 600: emphasis (node names, the one view title).
6. Weights 400 and 500 in chrome, 600 for emphasis only. Numbers always `tabular-nums`.

**Size:**
1. 4 px grid: `--sp-1` to `--sp-4` and `--sp-6` = 4, 8, 12, 16, 24 (no `--sp-5`). No other padding values.
2. `--ctl` 24: every button, field and segmented control.
3. `--row` 22: list, table and Timeline rows.
4. `--bar` 32: panel headers and the bottom bar row. Nodes are 28 px.
5. Radii: `--r-1` 4 for controls, `--r-2` 6 for nodes, popovers and panels, 999 px for dots and counts only.
6. Lines: 1 px in chrome (`--rule` between regions, `--border-color` around controls); 1.5 px on the canvas (node outline, edges); 2 px for focus, selection and the running path only.
7. Icons: 16 px Lucide geometry, 1.75 stroke, `currentColor`, inline SVG, ISC licence in a header comment. Status marks 14 px, category glyphs 12 px, both SVG. No Unicode glyphs or emoji as icons.
8. Category glyphs point nowhere unless they mean flow: Action is a small filled square. Triangles and chevrons are reserved for folding.

**Colour roles** (Crisp / Dim):

| Role | Tokens | Crisp | Dim |
|---|---|---|---|
| Canvas, page | `--bg-color` | #eef1f5 | #22272e |
| Panels, popovers | `--panel-bg` | #ffffff | #2b3139 |
| Node body (neutral, every node) | `--node-fill` = `--subtree-fill-0` | #fff | #323943 |
| Subtree region fill (the Timeline's sections; on the canvas a subtree shows by its SubTree card's ring alone) | `--subtree-fill-1..3` | #fbf0f6 → #f0d2e5 | #41394a → #5c4563 |
| Control border | `--border-color` | #d0d7de | #444c56 |
| Region divider | `--rule` | #e4e8ee | #38404a |
| Edges, fold stub | `--link-color` | #7d8590 | #6e7a88 |
| Text | `--text-main` / `--text-muted` / `--text-faint` | #1f2328 / #59636e / #656e78 | #d5dee8 / #aab5c1 / #909ca8 |
| Accent | `--accent` | #0969da | #5aa5f5 |
| Status | `--color-RUNNING/SUCCESS/FAILURE/SKIPPED/IDLE` | #b35900 #1a7f37 #cf222e #0550ae #6e7781 | #e0913a #4cb865 #f47a72 #74a2f2 #949fac |
| "was X" outline | `--color-TRANSITION` | #afb8c1 | #56606b |
| Glyph on a filled mark | `--on-status` | #ffffff | #16191d |
| Category ink | `--type-Control/Decorator/Condition/Action/SubTree` | #6639ba #7d4e00 #0b6e66 #424a53 #a3306f | #c4b5fd #f6d06a #6ce0cc #cbd5e1 #f4a6d0 |
| Popover shadow | `--shadow` | rgba(31,35,40,.12) | rgba(0,0,0,.35) |

Derived (shared by both themes, `color-mix` of the above): `--hover` = text
7 %, `--pressed` = text 12 %, `--selected` = accent 16 %; `--changed` =
`--accent`; `--cap-SUCCESS` = Success 75 % on `--node-fill` (so the
`--on-status` check on it clears 3:1 in both themes); `--density` =
`--text-faint` 30 %, `--density-line` = `--text-faint` 85 %; `--hatch` as today.

- **Dropped:** `--font-symbol` once no chevron needs it (the canvas's glyphs are SVG; the Timeline's chevrons still use it); `--drawer-height` went with the drawer (the bar is `--bar`, and what it covers `--bar-edge`).
- **Not tokens:** the node's 28 px height is a layout constant in `tree.js`, which places the cards, so there is no `--node`; gaps are hatched with `--hatch` alone (no separate `--hatch-ink` until something draws a hatch in SVG).
- **Kept as is:** `--fade`, `--sidebar-width`. Existing token names stay; no renames.
- **Retired:** the Classic theme (the old dark palette).
- **Contrast:** every text and mark pair above meets 4.5:1 (text) or 3:1 (marks, density line) on its background in both themes.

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
| 5 | **Segmented control** | 24 high, 2 px inset, r4, `--bg-color` track; chosen segment `--panel-bg` + 1 px border | Arrows move within it (ARIA radio group) | 2–3 exclusive options. **Only inside the settings popover**, so arrow keys never get trapped elsewhere. |
| 6 | **Text field** | 24 high, padding 0 8, r4, `--bg-color`, 1 px `--border-color`; leading search icon | Hover: border `--text-faint`. Focus: border + 1 px accent ring. Filled: ✕ clear icon. Match count ("1/5") inside on the right, fs-1 faint. Key chip (`/`) only while empty and unfocused. | Search and Filter. One-word placeholder. |
| 7 | **Badge** | 16 high, padding 0 6, r999, `--hover` fill, fs-1 muted | Never coloured | Counts only ("3", "+6"). |
| 8 | **Key chip** (`kbd`) | 14 high, mono fs-1, 1 px border | — | Only in tooltips, the `?` sheet and the empty search field. |
| 9 | **Status mark** | 14 px in rows, 26 px cap on nodes | **Filled disc = finished:** Success ✓, Failure ✕, Skipped –. **Empty:** Running = ¾ arc, spinning only live with fresh data; Idle = ring. "was X" = a plain dashed ring in X's colour. | Wherever a status is shown. Never a filled text pill. |
| 10 | **Mode mark** | 10 px dot + word, fs-2/500 | Live and End = filled success dot. Offline = muted slashed ring. | The live box (§7.10) and the recorder (§7.9). |
| 11 | **List row** | 22 high, padding 0 8, indent 14 per level | Hover; selected = `--selected` fill; selected with keyboard focus = plus 1 px accent inset; search non-match = 35 % opacity | Blackboard keys, search results (grouped under `Nodes` / `Keys`), Timeline labels. |
| 12 | **Table row** | 22, mono times right-aligned, status mark column | As list row, plus a **cursor row** marked by a 2 px accent bar on the left | The Log: Time (from the session's start, `2:20.603`), the new status's mark, Node, Change ("Idle → Running"), a sticky head row. The selected node's rows are filled; selected rows and cursor row can differ. |
| 13 | **Panel header** | 32 high, padding 0 4 0 12, fs-2/600, then count badge, flexible space, icon buttons; 1 px `--rule` below | No uppercase, no boxed cards; sections inside a panel are divided by 1 px `--rule` | Every panel (Blackboard, Inspector, Log). One header per panel. In the Timeline view only the Log has one (its count: the rows in the window). |
| 14 | **Tooltip** | fs-1, padding 4 8, r4, inverted (`--text-main` bg, `--panel-bg` text), max 240 px | After **500 ms**, gone on leave; never interactive | Names, keys, absolute times, full text of truncated labels, sizes. |
| 15 | **Popover** | `--panel-bg`, 1 px border, r6, `--shadow`, padding 8 | Click popover only (settings, `?` sheet, search list): stays until Esc, outside click or the same trigger. **No hover popovers**; node details live in the inspector. | Details or choices that would otherwise be permanent clutter. |
| 16 | **Node** | 28 high, as wide as its name (truncated), r6, 1.5 px outline, neutral body (`--node-fill`) | Outline in status colour (`--border-color` Idle, `--color-TRANSITION` "was X"). Cap left (filled only when finished; Success toned to `--cap-SUCCESS`), then category glyph and name; nothing else on the card (type, when it differs from the name, `#uid` and ports are in the inspector). **"was X":** a plain dashed ring in X's colour on an empty cap. **Selected:** 2 px accent ring, 2 px gap. **Writer / reader:** 1.5 px accent outline, solid / dashed. **Match:** accent underline on matched characters. **Non-match:** 35 %. **Stale / offline:** 20 % saturation, 70 % opacity, edges too. **SubTree:** pink outer ring. **Truncated name:** full name in a 500 ms tooltip. | The canvas only. The tree map uses dot + name with the same states. |
| 17 | **Fold toggle** | 16 px, on the parent's outgoing connector (bottom centre vertical, right middle horizontal), inside the gap between levels | **Open:** a `−` knob, shown on hover or while the parent is selected. **Folded:** `+N`, always shown, ringed in the worst status inside, same spot; accent underline when search matches are hidden inside (the count stays in the search list). A click toggles both ways and never selects. Tooltip: `+N hidden`, then the running and failed nodes inside. **First folds:** a new tree opens unfolded when the whole of it fits the canvas with names at 11 px or more; otherwise its SubTree cards fold (horizontal: only the innermost). Timeline rows keep the left chevron and show the same ringed `+N` after the name when folded; the tree map shows the same ringed `+N` pill beyond the folded dot. One fold set for all three (§4.5). | Every container on the canvas. |
| 18 | **Edge** | 1.5 px `--link-color`; dashed stub into a `+N` | **Running path:** edges whose child is Running (root to every running node, and into a `+N` hiding one) in `--color-RUNNING` at 2 px, at the cursor's moment (live: now). Static: no flowing dashes, no pulse. Stale: desaturated with the nodes. | The canvas and the Timeline tree map. |
| 19 | **Inspector** | 300 wide, a full-height column from the top strip to the bar (never shrinks to its content; in the Timeline view docked at the map pane's right edge, down to the Timeline, hidden while the top is folded); panel header (row 13) | **Header:** status mark, name, faint mono `#uid` (a key: the key name mono, its board faint in the uid's place), flexible space, open in the other view, ✕. **Node:** the path (type faint after it when it differs from the name); a 24 px activity strip over the shared window: the node's Timeline-row marks, red failure pins as on the bar's strips (the cursor's current), the accent cursor line; a press moves the cursor (onto a pin within 4 px); ‹ › icon buttons at its two ends ("Previous change [", "Next change ]"); no word, no end times; one line of facts ("Failure after 400 ms", "Running 2.3 s", "Last run 1.1 s · at 2:20.0", elapsed times as §7, never "ago") with `4 ✓ 1 ✕` (status marks) for the window; then the ports with their values at the cursor. **Key:** the value at the cursor; the value strip (a number: step sparkline; enum or string: neutral segments labelled where they fit; anything else: change ticks); "Changed at 2:20.0 · 23 changes"; writers and readers, each with its status mark. | The selected node or key, in both views. |
| 20 | **Splitter** | a 10 px grip straddling a pane's border, a 4 × 36 px `--color-IDLE` pill in its middle (`--text-muted` on hover); `col-resize` / `row-resize` | Drag resizes within its clamps, remembered per browser; a double-click halves (the Log \| map) or folds (the top \| Timeline, to the Log's 32 px header; the map and the docked inspector hide, the selection stays) | The sidebar's edge and the Timeline view's two splitters. |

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
| **Right-click** | Browser default; no context menus | | | | | | |
| **Edge drag / double-click** | Resize / collapse a pane; the Timeline view's Log \| map splitter splits in half, its top \| Timeline one folds the top to a 32 px strip | | | | | | |

Rules:
1. A click never folds a data item. Only a container (the fold toggle, a chevron, a group header) or a double-click folds; a click on the toggle never selects, and a double-click restores the selection the first click changed.
2. An unfolded parent shows its `−` toggle on its outgoing connector on hover or while selected. A folded one always shows `+N` in the same spot.
3. d3's `dblclick.zoom` is off. Canvas wheel pans and Ctrl+wheel zooms, so canvas, Timeline and strip agree and trackpad pinch works.
4. A 3 px threshold separates click from drag on every surface.
5. **Folds are shared:** one fold set for the canvas, the Timeline's rows and the tree map. Folding a node anywhere folds it everywhere, in both layouts, and a reconnect to the same tree keeps it. Selecting reveals in the view shown, and the other view reveals the selection when it is opened (§5.2); the hidden canvas's camera stays put.
6. No gesture is the only route: every hover and double-click action is also on a key, in the inspector, or both.
7. **Dropped:** the Timeline header's zoom. The one visible time zoom is the bar's `− 30 s +` (§7.8). Ctrl+wheel and R remain; no fit button on a time axis (R fits). The Tree canvas has `− ⤢ +` (§3 row 4): one Ctrl+wheel notch round the canvas's centre, and R's fit.

## 5. Selection, focus and cross-linking

1. **One selection**, a node or a key, shared by Tree view, Timeline view, tree map, Log, blackboard, search and inspector.
2. **Selecting reveals, once.** It unfolds the target's ancestors (the one fold set, §4.5; a key's row: its board's node too) and brings it into the view shown: its card on the canvas, its row in the Timeline. Those unfolds stay; nothing re-folds them later, including Esc after a search.
3. **The camera moves only if the target is off-screen**: 300 ms ease, panning and zooming only as much as needed. Lists scroll only if the row is out of view. A key's target is its row: committing a key from the search opens its board if closed and scrolls its row into view; selecting a key unfolds no card and moves no camera (its writers and readers are outlined where shown, a folded one on its `+N` card), and the cards the opening inspector covers stay covered, for a key as for a node; R fits beside the inspector.
4. **Selection survives time.** Scrubbing, playing and going live keep it. A node that no longer exists (new tree) drops the selection silently.
5. **Hover previews, click commits.** A hover outline disappears on leave; a selection outline stays until replaced or cleared. The search list's ↑ / ↓ preview the same way: the match is outlined (on the `+N` card that hides it, if folded) and brought into view if off-screen, but nothing is selected and nothing unfolds; Enter or a row's click commits it, which selects and so reveals it.
6. **Esc, in this fixed order, one step per press:**
   1. close the open popover, sheet or search list;
   2. clear the search query and leave the field;
   3. clear the selection;
   4. go live.
7. **Focus:** `blurOnClick` on every button in every pane, so keys reach the app after a mouse click. Focus ring only on keyboard focus. Tab moves between regions, Enter activates.
8. "Open in Timeline" / "Open in Tree" and the view keys keep the selection and cursor, and scroll the selected row into view.
9. Blackboard boards have no locate button: search and a key's writer and reader links find the nodes.

## 6. Keyboard

**When keys work:** everywhere except text fields and an open segmented control, including the side panel and inspector. The search field is a text field with an exception: Esc (the chain in §5.6, so Esc clears it), and Enter, Shift+Enter, ↑ and ↓ (its own, below) reach the app; a second Ctrl/Cmd+F in it is the browser's find. Match on `event.key`, so `/ ? [ ] \` work on AltGr and Shift layouts. Ctrl/Cmd+key belongs to the browser except Ctrl/Cmd+F.

**Modifiers:** plain = next event; **Shift = next failure**; `[` `]` = next change of the selection. No Alt with arrows (Alt+← is browser Back).

| Key | Action |
|---|---|
| ← / → (↑ / ↓ the same) | previous / next transition |
| Shift+← / Shift+→ | previous / next failure |
| `[` / `]` | previous / next change of the selected node or key |
| Space | play / pause (a focused button keeps Space) |
| Home / End | oldest / live (file: start / end) |
| Esc | the chain in §5.6 |
| F | follow the action (camera to the running node; Timeline view: the running rows unfolded and scrolled into view, the canvas's camera untouched) |
| R | show everything in the current view (Tree: fit; Timeline: the whole recording) |
| V | "What ran": fold the tree down to what ran in the zoomed-in strip's window (live: the last window; past/file: the window around the cursor). Ran = any status but Idle inside the window. Ran nodes and their ancestors stay open; every other container folds; the camera refits once. A second press with the same window changes nothing. The same in the Timeline view (the folds are shared) |
| `/`, Ctrl/Cmd+F | focus search (Ctrl+F again in the field goes to the browser). One field, one query in both views: Search (ranked results) in the Tree view, Filter (the Timeline's and the Log's rows, by node or subtree name, with the same fuzzy matcher and smart case; `is:` filters nothing there) in the Timeline view |
| Enter / Shift+Enter (in search) | next / previous match, which leaves the field (so n / N and every other key work at once) |
| ↑ / ↓ (in search) | move through the list and preview |
| n / N | next / previous match while a search is committed |
| 1 / 2 | Tree view / Timeline view |
| ? | the key sheet |

**Not bound:** T (theme lives in settings), P, `\` (merged into R), Ctrl+K, regex and case toggles, Alt+Enter.

**Rules:**
1. The `?` sheet (plus tooltips) is the only place that lists keys.
2. No hint bar, watermark or legend on screen.
3. A key with nothing to do does nothing and is left to the browser (no preventDefault). **Exception:** ←/↑ at the first Log row and →/↓ at the last stay preventDefaulted, so holding an arrow doesn't scroll the Log.
4. Each key does exactly what a visible control does.
5. Clicking the active view's rail icon toggles that view's side panel (Tree: the Blackboard, tooltip "Blackboard"). A collapsed side panel takes 0 px; there is no collapsed strip. The Timeline view has no side panel: its top (the Log and the tree map) folds to the Log's 32 px header by a double-click on its splitter.

## 7. Time and mode

1. **Time counts up from the session's start** in `m:ss`, one decimal: `2:21.5`; from 1 h `1:02:21`. The session starts at klein's first recorded moment (a new klein process is a new session; an opened file: its start). Eviction never moves it, so a time once shown never changes.
2. **Wall-clock time** (`10:28:06.7 · 2026-11-28`) only in tooltips, never in the bar or on axes; rounded to a tenth like the elapsed time beside it.
3. **The cursor flag replaces the clock:** in Past and File an accent flag at the cursor shows its time (fs-1 mono, `--panel-bg` text, its corner on the cursor), in the zoomed strip's tick row (Tree view) or the ruler over the grip (Timeline view); the tick labels under it hide. It runs right of the cursor, flips to end on it at the right edge, never runs past either edge, and never covers a pin (pins stand in the band above it). Its tooltip is the wall-clock time. Live and Offline show no time; the long strip's tooltip gives the total length (`· 4:32.0 recorded`).
4. **Offline:** the time since last seen only in the live box's tooltip (`Last seen 12 s ago`).
5. **Log times:** from the session's start to the ms (`2:20.603`); column header `Time`.
6. **Axes and ticks:** from the session's start (`0:05`, `2:00`, `0:12.5` when the span needs it); none before the start. The Timeline numbers the root's runs above its ticks (no `#`).
7. **Durations:** `340 ms` below 1 s, `9.6 s` below 1 min, `2:03` above.
8. **The bar**, one row of 24 px controls, the same in both views: boxed transport `|◁ ‹✕ ‹ ▷ › ✕›` (oldest, previous failure, previous transition, play/pause, next transition, next failure; the failure buttons pin-shaped and failure-red, always there and off with no failure that way, so nothing shifts) · the live box · `− 30 s +` · the long strip to the right edge, its thin scrollbar in the 8 px under it; 4 px gaps, 24 px buttons. Both strips are a 24 px band on one solid background, the waveform starting at a dashed start mark where the recording starts. The long strip shows the whole recording while it is at most 8 windows long (an opened file always); longer, it shows 8 windows and scrolls, the box sweeping it as a minimap's does; a scrub holds it still. The scrollbar, shown while the pointer is over the strip, is the whole recording: its thumb the long strip's stretch (drag it to pan, press beside it to jump), its tick the cursor. `− 30 s +`: − and + step the ladder; the value is a field: `45`, `45s`, `500ms`, `2m`, `1h`, `1:30`, held to 200 µs … 1 h; Enter applies, anything it can't read puts the old value back, Esc cancels (the field's own, never the Esc chain); each leaves the field. The bar's window box always equals the zoomed-in strip's range; in the Timeline view it is the brush. The zoomed-in strip spans the whole width above the bar (Tree view only). There is no failure count in the bar: each failure button's tooltip counts the failure it goes to ("Next failure, 3 of 7 Shift+→"). A cursor moved out of the window in the past or a file (a step, a failure, a Log row) brings the window along with the cursor two thirds into it, so a stepped-to pin is never on the edge; playing re-centres it. A failure's pin stands for its cause: from the root down, the child whose failure came last, to the node whose children didn't fail (docs/architecture.md, "Failures").
9. **The recorder lives in the rail**, a fixed-height stack above `?` and settings: dot (steady muted red, `--rec`, while recording: the one red that isn't Failure) · Save icon. No length readout: the recorder's tooltip and Save's give the length kept, Save's the size too. Offline: slashed ring, tooltip "Not recording · 2:27". File: file icon (name in the tooltip), the Save row blank but reserved.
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
3. **Error:** the mode word carries persistent states (Offline). A banner only for a one-off event that needs a reaction (save failed): one line, a dismiss ✕, stays until dismissed or replaced. **Exception:** purely informational banners, which ask for nothing (a new tree loaded, older history dropped, a file saved), fade after a few seconds.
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

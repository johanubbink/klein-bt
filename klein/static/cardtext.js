// cardtext.js — the text on the canvas's cards (tree.js): how wide a
// string is in the card's own font (measureText), and a search's matches
// painted on the cards (paintMatches, docs/ui-rules.md §3): a card that
// doesn't match, and the edge into it, at 35 %; a matching card's matched
// characters underlined (those its truncated label still shows); a folded
// card hiding matches keeps full strength and underlines its +N
// (data-hits on its fold toggle).
// See docs/architecture.md, "Search".

import * as KleinView from "./view.js";

// Text widths in a canvas font of --font-ui, the card name's (600 14px,
// canvas.css .node-name) by default.
let measureContext = null;
function measureText(text, font = "600 14px") {
    if (!measureContext) {
        measureContext = document.createElement("canvas").getContext("2d");
        measureContext.family = getComputedStyle(document.documentElement).getPropertyValue("--font-ui");
    }
    const full = `${font} ${measureContext.family}`;
    if (measureContext.font !== full) measureContext.font = full;
    return measureContext.measureText(text).width;
}

// widths[i]: how wide the name's first i characters are on a card.
function prefixWidths(name) {
    const widths = [0];
    for (let i = 1; i <= name.length; i++) widths.push(measureText(name.slice(0, i)));
    return widths;
}

// A 2 px accent bar under each run of matched characters (positions in
// the name, ascending, all shown by its label), as one path. The name's
// prefix widths are measured once per card (d._widths).
function underlines(d, pos) {
    if (!pos.length) return "";
    const widths = d._widths || (d._widths = prefixWidths(d.data.name));
    const left = -d.w / 2 + KleinView.CARD.nameX;
    let path = "";
    for (let i = 0; i < pos.length; i++) {
        const start = pos[i];
        while (pos[i + 1] === pos[i] + 1) i++;
        const x = left + widths[start], w = widths[pos[i] + 1] - widths[start];
        path += `M${x.toFixed(1)} 7h${w.toFixed(1)}v2h${(-w).toFixed(1)}Z`;
    }
    return path;
}

// The search's hits (uid -> the matched positions in its name, or null
// without a query) on these cards (d3's g.node, pills included) and edges
// (path.link) of the tree `tree` (its layout). A card repaints only when
// what it shows changed (`_hitKey`, on the element).
function paintMatches(cards, links, tree, hits) {
    const below = hits ? KleinView.matchesBelow(tree, hits.keys()) : null;
    links.classed("dim", d => Boolean(hits) && !hits.has(d.target.data.uid));
    cards.each(function(d) {
        const own = hits ? hits.get(d.data.uid) : undefined;
        const hidden = hidesMatches(d, below);
        const key = !hits ? "" : `${own ? own.join(",") : "-"}|${hidden}`;
        if (this._hitKey === key) return;
        this._hitKey = key;
        const card = d3.select(this)
            .attr("data-match", !hits ? null : own || hidden ? "yes" : "no");
        (d.data.pill ? card : card.select(".fold-toggle")).attr("data-hits", hidden ? "" : null);
        if (!d.data.pill) underlineName(card, d, own || []);
    });
}

// Whether a card is a folded card or a pill that hides matches (`below`,
// KleinView.matchesBelow's ids, or null without a query): its count is
// underlined.
function hidesMatches(d, below) {
    return Boolean(below && (d._children || d.data.pill) && below.has(d.data.id));
}

// A card's matched characters (positions in its name), those its label
// shows, underlined.
function underlineName(card, d, own) {
    const shown = own.filter((p) => p < (d.truncated ? d.label.length - 1 : d.data.name.length));
    card.select(".hit-u").attr("d", underlines(d, shown) || null)
        .attr("data-chars", shown.length || null);
}

export { measureText, paintMatches };

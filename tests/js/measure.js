// A monospace stand-in for the canvas's text measure (tree.js measures with
// a 2D canvas), so view.js's card geometry runs under gjs: every character
// is `advance` px wide, the ellipsis included.
import * as KleinView from "../../klein/static/view.js";

export function cardGeometry(name, advance) {
    return KleinView.cardGeometry(name, (text) => text.length * advance);
}

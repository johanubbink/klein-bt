// keysheet.js — the key sheet (?), the rail's popover that lists the keys
// (docs/ui-rules.md §6): keys.js's table by group (KleinKeys.sheet), each
// row its key chips and words; then the status marks and the category
// marks, named. No sentences. rail.js opens it (build).
// See docs/architecture.md, "The key sheet and the settings".

import * as KleinIcons from "./icons.js";
import * as KleinKeys from "./keys.js";
import { el } from "./ui.js";

const STATUSES = ["RUNNING", "SUCCESS", "FAILURE", "SKIPPED", "IDLE"];
const CATEGORIES = [["Control", "Sequence"], ["Control", "Fallback"], ["Control", "Parallel"],
                    ["Decorator"], ["Condition"], ["Action"], ["SubTree"]];

function build() {
    const sheet = el("div", "key-sheet");
    for (const { group, rows } of KleinKeys.sheet()) {
        const column = sheet.appendChild(el("div", "key-group"));
        column.appendChild(el("h3", "", group));
        const list = column.appendChild(el("div", "key-rows"));
        for (const { keys, label } of rows) {
            const chips = list.appendChild(el("span", "key-chips"));
            for (const key of keys) chips.appendChild(el("kbd", "", key));
            list.appendChild(el("span", "key-label", label));
        }
    }
    const statuses = STATUSES.map((s) => [KleinIcons.statusMark(s), KleinIcons.statusWord(s)]);
    statuses.push([KleinIcons.statusMark("IDLE", "SUCCESS"), "Was success"]);
    const categories = CATEGORIES.map(([cat, type]) => [KleinIcons.catMark(cat, type), type || cat]);
    for (const marks of [statuses, categories]) {
        const row = sheet.appendChild(el("div", "key-marks"));
        for (const [mark, word] of marks) {
            const item = row.appendChild(el("span", "", word));
            item.insertAdjacentHTML("afterbegin", mark);
        }
    }
    return sheet;
}

export { build };

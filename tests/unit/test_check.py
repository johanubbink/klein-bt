"""scripts/check.py's colour check (literals only inside the theme blocks)
and scripts/docs.py's rules (a module's summary, a reference to a heading)."""
import importlib.util
import re
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "check", Path(__file__).resolve().parents[2] / "scripts" / "check.py")
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)
_DOCS = importlib.util.spec_from_file_location(
    "docs", Path(__file__).resolve().parents[2] / "scripts" / "docs.py")
docs = importlib.util.module_from_spec(_DOCS)
_DOCS.loader.exec_module(docs)

CSS = """\
:root {
    --accent: #5aa5f5;
    --shadow: rgba(0, 0, 0, .35);
}
:root[data-theme=light] { --accent: #0969da; }
@media (prefers-color-scheme: light) {
    :root:not([data-theme=dark]) { --accent: #0969da; }
}
#add-key, #face, #bb-groups { color: var(--accent); }
.dot {
    background: #ef4444;  /* was #64748b */
}
@media (max-width: 600px) {
    .row:hover { background: rgba(255, 255, 255, 0.05); }
}
"""

JS = """\
const el = document.querySelector("#bb-groups, #add-key");
const id = "#" + uid;
label.text(`#${uid}`);
ctx.fillStyle = "#fff";
"""


class ColourLiteralsTest(unittest.TestCase):
    def test_colour_literals_only_in_theme_blocks(self):
        with self.subTest("css"):
            self.assertEqual(check.colour_literals("styles.css", CSS),
                             [(11, "#ef4444"), (14, "rgba(")])
        with self.subTest("js"):
            self.assertEqual(check.colour_literals("tree.js", JS), [(4, "#fff")])



class DocsTest(unittest.TestCase):
    def test_a_module_header_summarises_in_its_first_clause_or_two(self):
        cases = {
            "tree.js — the tree canvas: a card per node (docs/ui-rules.md §4)":
                "the tree canvas: a card per node",
            "find.js — the search field (docs/ui-rules.md §3), top right in both views. More":
                "the search field, top right in both views",
            "klein.btlog — FileLogger2 ``.btlog`` files, read and written in memory.\n\nMore":
                "FileLogger2 `.btlog` files, read and written in memory",
            "window.js — the window: the stretch it shows, (t1 - span, t1]":
                "the window: the stretch it shows",
        }
        for header, summary in cases.items():
            with self.subTest(header):
                self.assertEqual(docs.first_clause(header), summary)

    def test_a_reference_names_a_heading_whole_or_without_its_number_or_tail(self):
        names = {"6. Keyboard", "Lint and complexity — `scripts/check.py`", "Search"}
        for name, found in [("Keyboard", True), ("Lint and complexity", True),
                            ("Search", True), ("Folds", False), ("Lint", False)]:
            with self.subTest(name):
                self.assertEqual(docs.names_heading(name, names), found)
        refs = docs.HEADING_REF.findall(docs.unwrap(
            '// see docs/architecture.md, "Rendering", "Selection"\n// and "The camera".'))
        self.assertEqual(refs[0][0], "architecture")
        self.assertEqual(re.findall(r'"([^"]+)"', refs[0][1]),
                         ["Rendering", "Selection", "The camera"])


if __name__ == "__main__":
    unittest.main()

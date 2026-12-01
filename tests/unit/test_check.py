"""scripts/check.py's colour check: literals only inside the theme blocks."""
import importlib.util
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "check", Path(__file__).resolve().parents[2] / "scripts" / "check.py")
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)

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


if __name__ == "__main__":
    unittest.main()

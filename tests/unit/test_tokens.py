"""The dashboard's colour tokens (klein/static/css/styles.css, docs/ui-rules.md §2):
every text and mark pair is readable in both themes, Dim (`:root`) and Crisp
(`:root[data-theme=light]`, repeated for Auto under prefers-color-scheme).

WCAG contrast, written out here so it depends on nothing in klein: text needs
4.5:1, a mark 3:1. A translucent token (a color-mix with transparent) is
composited over the surface it is drawn on."""
import re
import unittest
from pathlib import Path

STYLES = Path(__file__).resolve().parents[2] / "klein" / "static" / "css" / "styles.css"

STATUSES = ("RUNNING", "SUCCESS", "FAILURE", "SKIPPED", "IDLE")
FINISHED = ("SUCCESS", "FAILURE", "SKIPPED")
TINTS = (1, 2, 3)                  # --subtree-fill-N: the Timeline sections' tints
NEED = {"text": 4.5, "mark": 3.0}


def theme_blocks(css):
    """{(media, selector): {token: value}} for every rule of the stylesheet,
    media being the enclosing @media's condition ("" at the top level)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    blocks, stack, start = {}, [], 0
    for m in re.finditer(r"[{}]", css):
        head = css[start:m.start()]
        if m.group() == "{":
            stack.append(" ".join(head.replace('"', "").split()))
        else:
            selector = stack.pop() if stack else ""
            media = stack[-1] if stack else ""
            decls = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", head))
            if decls:
                blocks.setdefault((media, selector), {}).update(decls)
        start = m.end()
    return blocks


def themes(css):
    """(Dim, the Crisp block, Auto's light block, Crisp): the tokens as each
    theme sees them. Crisp overrides Dim's colours; the size, motion and
    derived tokens are Dim's."""
    blocks = theme_blocks(css)
    dark = blocks[("", ":root")]
    light_only = blocks[("", ":root[data-theme=light]")]
    auto_only = blocks[("@media (prefers-color-scheme: light)", ":root:not([data-theme=dark])")]
    return dark, light_only, auto_only, {**dark, **light_only}


def colour(value, tokens):
    """(r, g, b, a), 0..1, of a hex, rgb(a), var(), transparent or
    color-mix(in srgb, A p%, B) value."""
    v = value.strip()
    if v == "transparent":
        return (0.0, 0.0, 0.0, 0.0)
    m = re.fullmatch(r"var\((--[\w-]+)\)", v)
    if m:
        return colour(tokens[m.group(1)], tokens)
    m = re.fullmatch(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})", v)
    if m:
        h = m.group(1)
        h = "".join(c * 2 for c in h) if len(h) == 3 else h
        return (*(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)), 1.0)
    m = re.fullmatch(r"rgba?\(([^)]*)\)", v)
    if m:
        p = [float(x) for x in re.split(r"[,\s/]+", m.group(1).strip()) if x]
        return (p[0] / 255, p[1] / 255, p[2] / 255, p[3] if len(p) > 3 else 1.0)
    m = re.fullmatch(r"color-mix\(in srgb,\s*(.+?)\s+([\d.]+)%,\s*(.+)\)", v)
    if m:
        a, pa, b = colour(m.group(1), tokens), float(m.group(2)) / 100, colour(m.group(3), tokens)
        wa, wb = a[3] * pa, b[3] * (1 - pa)
        alpha = wa + wb
        if alpha == 0:
            return (0.0, 0.0, 0.0, 0.0)
        return (*((a[i] * wa + b[i] * wb) / alpha for i in range(3)), alpha)
    raise ValueError(f"unparsed colour: {value}")


def over(fg, bg):
    return (*(fg[i] * fg[3] + bg[i] * (1 - fg[3]) for i in range(3)), 1.0)


def luminance(c):
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c[:3]]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(fg, bg):
    hi, lo = sorted((luminance(over(fg, bg)), luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def pairs():
    """(what, kind, fg token, bg token): the name and marks on a node (every
    node has the one neutral body), the status caps, a Timeline section's
    name at every subtree tint, then text and marks on the chrome."""
    out = [("name on node", "text", "--text-main", "--node-fill")]
    for s in STATUSES:
        if s in FINISHED:       # the glyph on the filled cap, as canvas.css fills it
            cap = "--cap-SUCCESS" if s == "SUCCESS" else f"--color-{s}"
            out.append((f"cap glyph, {s}", "mark", "--on-status", cap))
        else:
            out.append((f"cap, {s}", "mark", f"--color-{s}", "--node-fill"))
    out += [(f"was-{s} ring", "mark", f"--color-{s}", "--node-fill") for s in FINISHED]
    out += [(f"name on a Timeline section header, tint {d}", "text", "--text-main",
             f"--subtree-fill-{d}") for d in TINTS]
    return out + [
        ("muted on panel", "text", "--text-muted", "--panel-bg"),
        ("faint on panel", "text", "--text-faint", "--panel-bg"),
        ("faint on canvas", "text", "--text-faint", "--bg-color"),
        ("edge on canvas", "mark", "--link-color", "--bg-color"),
        ("accent on panel", "text", "--accent", "--panel-bg"),
        ("primary button text", "text", "--panel-bg", "--accent"),
        ("the live box's word in Live and End", "text", "--live-ink", "--live-bg"),
        ("the live box's dot", "mark", "--color-SUCCESS", "--live-bg"),
        ("the recorder's dot", "mark", "--rec", "--panel-bg"),
        ("density line on canvas", "mark", "--density-line", "--bg-color"),
        ("failure pin on canvas", "mark", "--color-FAILURE", "--bg-color"),
    ]


class TokensTest(unittest.TestCase):
    def test_every_text_and_mark_pair_meets_contrast_in_both_themes(self):
        dark, light_only, auto_only, light = themes(STYLES.read_text())
        with self.subTest("Auto in a light system is Crisp"):
            self.assertEqual(auto_only, light_only)
        for theme, tokens in (("Dim", dark), ("Crisp", light)):
            for what, kind, fg, bg in pairs():
                with self.subTest(theme=theme, pair=what):
                    r = ratio(colour(tokens[fg], tokens), colour(tokens[bg], tokens))
                    self.assertGreaterEqual(round(r, 2), NEED[kind], f"{fg} on {bg}")


if __name__ == "__main__":
    unittest.main()

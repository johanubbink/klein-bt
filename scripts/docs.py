"""Docs that can't drift: the sections of the docs that copy the code are
generated from it, and every reference to a doc's section must resolve.

    .venv/bin/python scripts/docs.py            # rewrite the generated sections
    .venv/bin/python scripts/docs.py --check    # only report what is stale

A generated section sits between ``<!-- gen:NAME -->`` and ``<!-- /gen:NAME
-->`` in a Markdown file; edit its source, not the section. The sources:

- ``modules``: docs/architecture.md's module map, from each module's header (a Python
  module's docstring, a dashboard module's leading ``//`` comment): its first
  clause or two (``first_clause``).
- ``cli-flags``: docs/usage.md's flag table, from ``klein.cli.build_parser``.
- ``probes``, ``targets``, ``oracles``: docs/testing.md's harness index, from
  ``tests/harness``'s classes, functions and their docstrings' first lines.
- ``keys``: docs/ui-rules.md §6's key table, from ``KEYS`` in keys.js (the
  table the ``?`` sheet is built from).
- ``tokens``: docs/ui-rules.md §2's token values, from styles.css's theme
  blocks and their trailing comments.

References checked: ``docs/NAME.md, "Heading"`` (and ``"A" and "B"`` after
it), ``NAME.md#anchor`` and ``(#anchor)`` links, and ``docs/ui-rules.md §N``
/ ``§N.M``, in klein/, tests/, scripts/, docs/, .claude/ and the top-level
Markdown files. scripts/check.py runs ``--check``; a Claude Code hook
(.claude/hooks/docs_edited.py) runs the rewrite after every edit.
"""
import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MARKER = re.compile(r"(<!-- gen:([\w-]+) -->\n)(.*?)(<!-- /gen:\2 -->)", re.S)


# --------------------------------------------------------------- sources

def first_clause(text):
    """A header's summary: after ``name — `` and without its ``(docs/…)``
    asides, up to the first ``:``, `` (``, ``;`` or sentence end, or the
    second one when the first is short; RST ``literals`` become Markdown."""
    text = re.sub(r"^\S+ — ", "", " ".join(text.split()))
    text = re.sub(r" \((?:docs/|see )[^)]*\)", "", text)
    stops = [m.start() for m in re.finditer(r":\s|\s\(|;\s|\.(\s|$)", text)] + [len(text)]
    end = stops[0] if stops[0] >= 30 or len(stops) == 1 else stops[1]
    return text[:end].rstrip(",;: ").replace("``", "`")


def js_header(path):
    lines = []
    for line in path.read_text().splitlines():
        if not line.startswith("//"):
            break
        lines.append(line[2:].strip())
    return " ".join(lines)


def py_header(path):
    return ast.get_docstring(ast.parse(path.read_text())) or ""


def gen_modules():
    """docs/architecture.md's module map: the Python package, then the dashboard."""
    out = []
    for path in sorted((ROOT / "klein").glob("*.py")):
        if path.name != "__init__.py":
            out.append(f"- `klein/{path.name}` — {first_clause(py_header(path))}.")
    out.append("- `klein/static/` — the dashboard, native ES modules, no build step; "
               "`index.html` sets the theme and loads D3, then `app.js`:")
    for path in sorted((ROOT / "klein" / "static").glob("*.js")):
        if not path.name.startswith("d3."):
            out.append(f"  - `{path.name}` — {first_clause(js_header(path))}.")
    return "\n".join(out)


def gen_cli_flags():
    from klein.cli import build_parser
    rows = ["| Flag | Default | Meaning |", "| --- | --- | --- |"]
    for action in build_parser()._actions:
        if not action.option_strings or action.dest in ("help", "version"):
            continue
        flag = action.option_strings[-1]
        if action.metavar and action.nargs != 0:
            flag += f" {action.metavar}"
        default = re.search(r"\(default: ([^,)]+)", action.help or "")
        meaning = re.sub(r"\s*\(default:.*\)$", "", action.help or "")
        rows.append(f"| `{flag}` | {f'`{default.group(1)}`' if default else ''} | {meaning} |")
    return "\n".join(rows)


def signature(node, skip_self=False):
    args = node.args
    names = [a.arg for a in args.posonlyargs + args.args]
    if skip_self and names[:1] == ["self"]:
        names = names[1:]
    defaults = [None] * (len(names) - len(args.defaults)) + list(args.defaults)
    parts = [n if d is None else f"{n}={ast.unparse(d)}" for n, d in zip(names, defaults)]
    if args.vararg:
        parts.append(f"*{args.vararg.arg}")
    if args.kwarg:
        parts.append(f"**{args.kwarg.arg}")
    return f"{node.name}({', '.join(parts)})"


def doc_line(node):
    """A docstring's first sentence, unwrapped."""
    doc = " ".join((ast.get_docstring(node) or "").split("\n\n")[0].split())
    end = re.search(r"\.(\s|$)", doc)
    return (doc[:end.start() + 1] if end else doc).replace("``", "`")


def harness_index(module):
    """A Markdown list of a harness module's public classes and functions:
    each with its docstring's first sentence, a class with its public
    methods' names (their docstrings say the rest)."""
    tree = ast.parse((ROOT / "tests" / "harness" / module).read_text())
    out = []
    for node in tree.body:
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef)) or node.name.startswith("_"):
            continue
        if isinstance(node, ast.FunctionDef):
            out.append(f"- `{signature(node)}`: {doc_line(node)}".rstrip(": "))
            continue
        methods = [m for m in node.body if isinstance(m, ast.FunctionDef)]
        init = next((m for m in methods if m.name == "__init__"), None)
        head = signature(init, True).replace("__init__", node.name) if init else node.name
        names = ", ".join(f"`{m.name}`" for m in methods if not m.name.startswith("_"))
        line = f"- **`{head}`**: {doc_line(node)}"
        out.append(f"{line} Methods: {names}." if names else line)
    return "\n".join(out)


KEY_ROW = re.compile(r'\{\s*press: "((?:[^"\\]|\\.)*)",\s*action: "(\w+)",\s*group: "(\w+)",\s*'
                     r'label: "([^"]+)"(,\s*field: true)?\s*\}')
KEY_NAMES = {"ArrowLeft": "←", "ArrowRight": "→", "ArrowUp": "↑", "ArrowDown": "↓",
             " ": "Space", "Escape": "Esc"}


def key_name(press):
    """keys.js's keyName, for the docs."""
    for mod in ("Shift+", "Ctrl+"):
        if press.startswith(mod):
            return mod + key_name(press[len(mod):])
    return KEY_NAMES.get(press) or (press.upper() if len(press) == 1 else press)


def gen_keys():
    """keys.js's table as the ? sheet groups it: a row per group and label."""
    text = (ROOT / "klein" / "static" / "keys.js").read_text()
    found = KEY_ROW.findall(text)
    if len(found) != len(re.findall(r"\{\s*press:", text)):
        raise SystemExit("scripts/docs.py: a KEYS row in keys.js no longer reads as "
                         "{ press, action, group, label[, field] }")
    rows = {}
    for press, _action, group, label, field in found:
        name = key_name(press.replace('\\"', '"'))
        where = f"{label} (in the search field)" if field else label
        rows.setdefault((group, where), []).append(name)
    out = ["| Group | Keys | Action (the `?` sheet's words) |", "| --- | --- | --- |"]
    for (group, label), keys in rows.items():
        chips = " ".join(f"`{k}`" for k in keys)
        out.append(f"| {group} | {chips} | {label} |")
    return "\n".join(out)


# A token's declaration, with the comment just above it and the one after it.
THEME_DECL = re.compile(r"(?:/\*((?:(?!\*/)[^;])*)\*/[ \t]*\n[ \t]*)?(--[\w-]+)\s*:\s*([^;]+);"
                        r"[ \t]*(?:/\*[ \t]*([^\n]*?)[ \t]*\*/)?")


def theme_blocks():
    """The top-level ``:root`` blocks of styles.css in order, and the Crisp
    block: [(selector, [(token, value, comment)])]."""
    css = (ROOT / "klein" / "static" / "css" / "styles.css").read_text()
    blocks = []
    for m in re.finditer(r"^(:root[^{\n]*)\{\n(.*?)^\}", css, re.S | re.M):
        decls = [(token, value, " ".join((after or above).split()))
                 for above, token, value, after in THEME_DECL.findall(m.group(2))]
        blocks.append((m.group(1).strip(), decls))
    return blocks


def gen_tokens():
    """The size tokens, then the colours by theme, then the derived ones."""
    blocks = theme_blocks()
    sizes, dim = blocks[0][1], blocks[1][1]
    crisp = {t: v for t, v, _ in dict(blocks)[":root[data-theme=light]"]}
    derived = blocks[3][1]
    cell = lambda v: f"`{' '.join(v.split())}`"  # noqa: E731
    out = ["**Type, size and motion** (both themes):", "",
           "| Token | Value | For |", "| --- | --- | --- |"]
    out += [f"| `{t}` | {cell(v)} | {c} |" for t, v, c in sizes]
    out += ["", "**Colours** (Dim is `:root`, Crisp `:root[data-theme=light]`):", "",
            "| Token | Dim | Crisp | For |", "| --- | --- | --- | --- |"]
    out += [f"| `{t}` | {cell(v)} | {cell(crisp.get(t, v))} | {c} |" for t, v, c in dim]
    out += ["", "**Derived** (`color-mix` of the above, both themes):", "",
            "| Token | Value | For |", "| --- | --- | --- |"]
    out += [f"| `{t}` | {cell(v)} | {c} |" for t, v, c in derived]
    return "\n".join(out)


GENERATORS = {
    "modules": gen_modules,
    "cli-flags": gen_cli_flags,
    "probes": lambda: "\n".join(harness_index(f"probes/{part}.py")
                                for part in ("wire", "gateway", "browser")),
    "targets": lambda: harness_index("targets.py"),
    "oracles": lambda: harness_index("oracles.py"),
    "keys": gen_keys,
    "tokens": gen_tokens,
}
GENERATED_IN = ["docs/architecture.md", "docs/usage.md", "docs/testing.md", "docs/ui-rules.md"]


def regenerate(text):
    """The text with every generated section rewritten."""
    def fill(m):
        body = GENERATORS[m.group(2)]().rstrip("\n") + "\n"
        return m.group(1) + body + m.group(4)
    return MARKER.sub(fill, text)


# ----------------------------------------------------------- references

def slug(heading):
    """GitHub's anchor for a heading."""
    text = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return text.replace(" ", "-")


def headings(path):
    """{text} and {anchor} of a Markdown file's headings (code blocks aside)."""
    text = re.sub(r"^```.*?^```", "", path.read_text(), flags=re.S | re.M)
    names = [m.group(1).strip() for m in re.finditer(r"^#+ +(.+)$", text, re.M)]
    return set(names), {slug(n) for n in names}


def numbered(path):
    """{"N", "N.M"} of docs/ui-rules.md: its ``## N.`` sections and their
    numbered items."""
    found, section = set(), None
    for line in path.read_text().splitlines():
        h = re.match(r"## (\d+)\. ", line)
        if h:
            section = h.group(1)
            found.add(section)
        elif section and (item := re.match(r"(\d+)\. ", line)):
            found.add(f"{section}.{item.group(1)}")
    return found


SCANNED = ["klein", "tests", "scripts", "docs", ".claude"]
SUFFIXES = {".py", ".js", ".css", ".html", ".md"}
HEADING_REF = re.compile(r'docs/([\w-]+)\.md,?\s+((?:"[^"]+"(?:,?\s+and\s+|,\s+)?)+)')
LINK = re.compile(r"\]\(([^)\s]*)#([\w-]+)\)")       # a Markdown link with an anchor
BARE_ANCHOR = re.compile(r"\b([\w-]+)\.md#([\w-]+)")  # docs/x.md#anchor in code
SECTION_REF = re.compile(r"ui-rules(?:\.md)?,?\s+((?:§\d+(?:\.\d+)?(?:[,–\s]+(?:and\s+)?)?)+)")


def scanned_files():
    files = [ROOT / "CLAUDE.md", ROOT / "README.md", ROOT / "CHANGELOG.md"]
    for top in SCANNED:
        for path in (ROOT / top).rglob("*"):
            if path.suffix in SUFFIXES and "d3." not in path.name and ".build" not in path.parts:
                files.append(path)
    return [f for f in files if f.is_file()]


def unwrap(text):
    """Comment prefixes at line starts dropped, so a reference that wraps
    reads as one line."""
    return re.sub(r"\n[ \t]*(?://|#|\*|<!--)?[ \t]*", " ", text)


def names_heading(name, names):
    """Whether a quoted name is one of the headings: the whole heading, or
    it without its number ("6. Keyboard") or its tail (" (klein ↔
    dashboard)", " — `scripts/check.py`")."""
    for heading in names:
        bare = re.sub(r"^\d+\. ", "", heading)
        if name == bare or re.match(re.escape(name) + r" [(—]", bare):
            return True
    return False


def anchors(path, text):
    """[(doc, anchor)] a file links to: Markdown links in a .md file (a bare
    ``#anchor`` is the file's own), ``name.md#anchor`` anywhere else."""
    if path.suffix != ".md":
        return BARE_ANCHOR.findall(text)
    own = path.stem if path.parent.name == "docs" else None
    out = []
    for target, anchor in LINK.findall(text):
        if not target:
            out.append((own, anchor))
        elif target.endswith(".md"):
            out.append((Path(target).stem, anchor))
    return out


def heading_refs(text, docs):
    """The quoted section names a text cites that no heading of their doc has."""
    for doc, names in HEADING_REF.findall(text):
        for name in re.findall(r'"([^"]+)"', names):
            if doc in docs and not names_heading(name, docs[doc][0]):
                yield f'docs/{doc}.md, "{name}"'


def section_refs(text, sections):
    """The ui-rules §N / §N.M a text cites that don't exist."""
    for refs in SECTION_REF.findall(text):
        for ref in re.findall(r"§(\d+(?:\.\d+)?)", refs):
            if ref not in sections:
                yield f"ui-rules §{ref}"


def broken_references():
    """["file: reference"] for every reference that doesn't resolve."""
    docs = {p.stem: headings(p) for p in (ROOT / "docs").glob("*.md")}
    sections = numbered(ROOT / "docs" / "ui-rules.md")
    broken = []
    for path in scanned_files():
        rel = path.relative_to(ROOT).as_posix()
        text = unwrap(path.read_text(errors="replace"))
        found = list(heading_refs(text, docs)) + list(section_refs(text, sections))
        found += [f"{doc}.md#{anchor}" for doc, anchor in anchors(path, text)
                  if doc in docs and anchor not in docs[doc][1]]
        broken += [f"{rel}: {ref}" for ref in found]
    return sorted(set(broken))


# ----------------------------------------------------------------- main

def stale_files():
    """{path: regenerated text} for every file whose sections are stale."""
    out = {}
    for name in GENERATED_IN:
        path = ROOT / name
        text = path.read_text()
        new = regenerate(text)
        if new != text:
            out[path] = new
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true",
                        help="report stale sections and broken references; write nothing")
    args = parser.parse_args()
    stale = stale_files()
    for path, text in stale.items():
        rel = path.relative_to(ROOT)
        if args.check:
            print(f"  stale: {rel} (run scripts/docs.py)")
        else:
            path.write_text(text)
            print(f"  regenerated {rel}")
    broken = broken_references()
    for ref in broken:
        print(f"  broken reference: {ref}")
    sys.exit(1 if broken or (args.check and stale) else 0)


if __name__ == "__main__":
    main()

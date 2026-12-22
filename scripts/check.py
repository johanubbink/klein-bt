"""Lint and complexity gate for klein: ruff on the Python, cognitive complexity
(complexipy) on klein's own Python, cyclomatic complexity (lizard) on the
dashboard's JS, and colour literals outside the theme blocks of styles.css
(docs/ui-rules.md), and the docs' generated sections and references
(scripts/docs.py --check), and a size report. Tools come from ``pip install -e '.[dev]'``; see
docs/testing.md, "Lint and complexity".

    .venv/bin/python scripts/check.py                 # ruff + hotspots + colour literals
    .venv/bin/python scripts/check.py --diff main     # gate a branch against main

Without ``--diff`` it fails only on ruff and lists the functions over the
limits (hotspots: candidates for a refactor, not failures). With ``--diff
REF`` the complexity limits are a ratchet on the changed files: a function
over its limit fails if it is new or got more complex than at the merge base
with REF. Functions that got simpler are listed too. A colour literal outside
the theme blocks, a stale generated doc section or a broken doc reference
fails in both modes. The size report (lines per category and test tier,
comment share, test lines per source line, bytes served) shows the net change
against REF with ``--diff``, and warns there over a ``SIZE_BUDGETS`` entry; it
never fails the check.
"""
import argparse
import ast
import csv
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PY_COGNITIVE_MAX = 15   # complexipy's default
JS_CCN_MAX = 15

LINT_PATHS = ["klein", "tests", "scripts"]
PY_COMPLEXITY_DIRS = ("klein/", "scripts/")      # tests are long on purpose
JS_DIR = "klein/static/"
JS_EXCLUDE = ("d3.",)                             # vendored

# A colour literal (docs/ui-rules.md §10.2). A hex colour is 3, 4, 6 or 8 hex
# digits not followed by a name character, so ids like #add-key or #bb-groups
# don't count.
COLOUR = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])"
                    r"|\brgba?\(|\bhsla?\(")
# A theme block's selector: :root, optionally qualified by data-theme.
THEME_SELECTOR = re.compile(r":root(?:\[data-theme[^\]]*\]|:not\(\[data-theme[^\]]*\]\))*")
CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)
# Going over one warns: a prompt to look at what grew, not a gate. The test
# budgets are the 2026-12 cleanup's values (1.30, 7344 lines) plus about 5%.
SIZE_BUDGETS = {"comment share py": 0.18, "comment share js": 0.13,
                "comment share css": 0.07, "docs lines": 2090,
                "tests/source ratio": 1.36, "tests ui": 7700}
DOCS = ("docs/", "README.md", "CLAUDE.md")         # CHANGELOG.md grows by design
JS_COMMENT = re.compile(r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|/\*.*?\*/|//[^\n]*""", re.S)
CSS_PART = re.compile(r"[^{};]*[{};]?")


def tool(name):
    """The tool beside this interpreter (the venv's), else on PATH."""
    local = Path(sys.executable).parent / name
    found = str(local) if local.exists() else shutil.which(name)
    if not found:
        sys.exit(f"check.py: {name} not found; pip install -e '.[dev]'")
    return found


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout


def is_py(path):
    return path.endswith(".py") and path.startswith(PY_COMPLEXITY_DIRS)


def is_js(path):
    name = path.rsplit("/", 1)[-1]
    return path.startswith(JS_DIR) and path.endswith(".js") and not name.startswith(JS_EXCLUDE)


def scores(paths, cwd):
    """{(path, function): score} for the given repo-relative paths under cwd;
    Python by cognitive complexity, JS by CCN. Same-named functions in a file
    (JS anonymous ones) keep their highest score."""
    out = {}

    def keep(key, score):
        out[key] = max(score, out.get(key, 0))

    py = [p for p in paths if is_py(p) and (cwd / p).exists()]
    js = [p for p in paths if is_js(p) and (cwd / p).exists()]
    if py:
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "c.json"
            subprocess.run([tool("complexipy"), *py, "--output-format", "json",
                            "--output", str(report), "-q", "-i"],
                           cwd=cwd, check=True, capture_output=True)
            for row in json.loads(report.read_text()):
                keep((row["path"], row["function_name"]), row["complexity"])
    if js:
        text = subprocess.run([tool("lizard"), "--csv", *js], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout
        for row in csv.reader(io.StringIO(text)):
            keep((row[6], row[7]), int(row[1]))
    return out


def is_static(path):
    name = path.rsplit("/", 1)[-1]
    return (path.startswith(JS_DIR) and path.endswith((".css", ".js", ".html"))
            and not name.startswith(JS_EXCLUDE))


def _is_theme(selector):
    parts = [p.strip() for p in selector.split(",")]
    return all(THEME_SELECTOR.fullmatch(p) for p in parts)


def _css_declarations(text):
    """(offset, text) of each piece of CSS outside selectors and theme
    blocks: the declarations a colour literal must not appear in."""
    stack = []
    for m in CSS_PART.finditer(text):
        part, end = m.group(), m.group()[-1:]
        if end == "{":
            stack.append(_is_theme(part[:-1].strip()))
        else:
            if not any(stack):
                yield m.start(), part
            if end == "}" and stack:
                stack.pop()


def colour_literals(path, text):
    """[(line, literal)] for the colour literals in a static file that sit
    outside the theme blocks (CSS comments and selectors don't count)."""
    if path.endswith(".css"):
        text = CSS_COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), text)
        pieces = _css_declarations(text)
    else:
        pieces = [(0, text)]
    return [(text.count("\n", 0, start + m.start()) + 1, m.group())
            for start, piece in pieces for m in COLOUR.finditer(piece)]


def colours():
    """Fail on any colour literal outside the theme blocks, listing each."""
    paths = [p for p in git("ls-files", "--cached", "--others", "--exclude-standard",
                            JS_DIR).split() if is_static(p) and (ROOT / p).exists()]
    found = [(p, line, lit) for p in paths
             for line, lit in colour_literals(p, (ROOT / p).read_text())]
    print(f"\nColour literals outside the theme blocks: {len(found)}")
    for path, line, lit in found:
        print(f"  FAIL {path}:{line}  {lit}")
    return not found


def limit(path):
    return PY_COGNITIVE_MAX if path.endswith(".py") else JS_CCN_MAX


def over(table):
    return {k: v for k, v in table.items() if v > limit(k[0])}


def ruff():
    result = subprocess.run([tool("ruff"), "check", *LINT_PATHS], cwd=ROOT)
    return result.returncode == 0


def hotspots():
    paths = git("ls-files", "klein", "scripts").split()
    found = sorted(over(scores(paths, ROOT)).items(), key=lambda kv: -kv[1])
    print(f"\nComplexity hotspots (Python cognitive > {PY_COGNITIVE_MAX}, "
          f"JS CCN > {JS_CCN_MAX}): {len(found)}")
    for (path, name), score in found:
        print(f"  {score:3d}  {path}  {name}")


def changed_files(base):
    tracked = git("diff", "--name-only", base).split()
    untracked = git("ls-files", "--others", "--exclude-standard").split()
    return sorted(set(tracked + untracked))


def scores_at(commit, paths):
    """scores() of the paths as they were at commit (new files: absent)."""
    with tempfile.TemporaryDirectory() as tmp:
        old_root = Path(tmp)
        for p in paths:
            shown = subprocess.run(["git", "show", f"{commit}:{p}"], cwd=ROOT,
                                   capture_output=True)
            if shown.returncode == 0:
                (old_root / p).parent.mkdir(parents=True, exist_ok=True)
                (old_root / p).write_bytes(shown.stdout)
        return scores(paths, old_root)


def ratchet(ref):
    """Fail on changed functions over a limit that are new or got worse."""
    base = git("merge-base", ref, "HEAD").strip()
    paths = [p for p in changed_files(base) if is_py(p) or is_js(p)]
    old, new = scores_at(base, paths), scores(paths, ROOT)
    worse = {k: v for k, v in over(new).items() if v > old.get(k, 0)}
    better = {k: (old[k], v) for k, v in new.items() if k in old and v < old[k]}
    print(f"\nComplexity ratchet vs {ref} (merge base {base[:8]}), "
          f"{len(paths)} changed source file(s):")
    for (path, name), score in sorted(worse.items(), key=lambda kv: -kv[1]):
        was = old.get((path, name))
        how = "new" if was is None else f"was {was}"
        print(f"  FAIL {score:3d} > {limit(path)}  {path}  {name}  ({how})")
    for (path, name), (was, now) in sorted(better.items()):
        print(f"  better  {was} -> {now}  {path}  {name}")
    if not worse:
        print("  ok: no changed function is over its limit and worse than before")
    return not worse


def docs():
    """Fail on a stale generated doc section or a broken doc reference
    (scripts/docs.py --check)."""
    print("docs (scripts/docs.py --check):")
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "docs.py"), "--check"],
                            cwd=ROOT, capture_output=True, text=True)
    print(result.stdout.rstrip() or "  ok: generated sections fresh, references resolve")
    if result.returncode and result.stderr:
        print(result.stderr.rstrip())
    return result.returncode == 0


def _docstrings(tree):
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr):
            value = body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                yield value


def _py_lines(text):
    comment, code = set(), set()
    for doc in _docstrings(ast.parse(text)):
        comment.update(range(doc.lineno, doc.end_lineno + 1))
    skip = (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER)
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            comment.add(tok.start[0])
        elif tok.type not in skip and not (tok.type == tokenize.STRING and tok.start[0] in comment):
            code.update(range(tok.start[0], tok.end[0] + 1))
    return comment, code


def _c_lines(text, pattern):
    comment, code, last = set(), set(), 0
    gaps = []
    for m in pattern.finditer(text):
        if m.lastindex:                          # a JS string: code
            continue
        gaps.append((last, m.start()))
        last = m.end()
        start = text.count("\n", 0, m.start()) + 1
        comment.update(range(start, start + m.group().count("\n") + 1))
    gaps.append((last, len(text)))
    for a, b in gaps:
        first = text.count("\n", 0, a) + 1
        code.update(first + i for i, line in enumerate(text[a:b].split("\n")) if line.strip())
    return comment, code


def comment_lines(path, text):
    """(comment lines, code lines) of a source file: a line is a comment line
    when comments (Python: docstrings too) are all it holds."""
    if path.endswith(".py"):
        comment, code = _py_lines(text)
    else:
        comment, code = _c_lines(text, CSS_COMMENT if path.endswith(".css") else JS_COMMENT)
    return len(comment - code), len(code)


def size_report(files, read):
    """{category: number} for the repo's files, read through read(path)."""
    out = {}
    def add(key, n):
        out[key] = out.get(key, 0) + n
    for path in files:
        lang = path.rsplit(".", 1)[-1]
        if "/d3." in path or lang not in ("py", "js", "css", "md", "html"):
            continue
        text = read(path)
        lines = text.count("\n")
        if path.startswith("klein/") and lang in ("py", "js", "css"):
            add(f"source {lang}", lines)
            comment, code = comment_lines(path, text)
            add(f"comment {lang}", comment)
            add(f"code {lang}", code)
        elif path.startswith("tests/") and lang in ("py", "js"):
            add("tests", lines)
            add(_test_tier(path), lines)
        elif path.endswith(".md") and path.startswith(DOCS):
            add("docs lines", lines)
        if path.startswith("klein/static/"):
            add("static bytes, no D3", len(text.encode()))
    return _shares(out)


def _test_tier(path):
    parts = path.split("/")
    return f"tests {parts[1] if len(parts) > 2 else 'top'}"


def _shares(out):
    """Add the ratios to a size report: comment share per language, test lines per source line."""
    for lang in ("py", "js", "css"):
        total = out.get(f"comment {lang}", 0) + out.get(f"code {lang}", 0)
        out[f"comment share {lang}"] = round(out.get(f"comment {lang}", 0) / max(total, 1), 3)
    source = sum(out.get(f"source {lang}", 0) for lang in ("py", "js", "css"))
    out["tests/source ratio"] = round(out.get("tests", 0) / max(source, 1), 2)
    return out


def size(ref=None):
    """Print the size report; with ref, the net change since its merge base,
    and a warning over a SIZE_BUDGETS entry."""
    # The working tree: new files not yet added count, deleted ones don't.
    files = git("ls-files", "--cached", "--others", "--exclude-standard").split()
    now = size_report([p for p in files if (ROOT / p).is_file()],
                      lambda p: (ROOT / p).read_text())
    print("\nsize (scripts/check.py SIZE_BUDGETS):")
    if not ref:
        for key in sorted(now):
            if not key.startswith("code "):
                print(f"  {key:20} {now[key]}")
        return
    base = git("merge-base", ref, "HEAD").strip()
    was = size_report(git("ls-tree", "-r", "--name-only", base).split(),
                      lambda p: git("show", f"{base}:{p}"))
    for key in sorted(now):
        if key.startswith("code "):
            continue
        budget = SIZE_BUDGETS.get(key)
        over = budget is not None and now[key] > budget
        delta = round(now[key] - was.get(key, 0), 3)
        print(f"  {'WARN ' if over else ''}{key:20} {now[key]}  ({delta:+})"
              + (f"  budget {budget}" if budget is not None else ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--diff", metavar="REF",
                        help="gate the complexity of files changed since the merge base with REF")
    args = parser.parse_args()
    ok = ruff()
    if args.diff:
        ok = ratchet(args.diff) and ok
    else:
        hotspots()
    ok = colours() and ok
    ok = docs() and ok
    size(args.diff)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

"""Fail unless every change under klein/ since BASE only touched comments.

    python .claude/skills/slim/verify_comments.py [BASE]     # BASE defaults to HEAD

Python files must have equal ASTs once docstrings are dropped; JS and CSS
files must be equal once comments and whitespace are stripped (strings and
template literals are kept, so a "//" inside one is code). Other files are
listed as unchecked.
"""
import ast
import re
import subprocess
import sys
from pathlib import Path

TOKEN = re.compile(r'''("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)'''
                   r"|(/\*.*?\*/)|(//[^\n]*)", re.S)


def at(base, path):
    return subprocess.run(["git", "show", f"{base}:{path}"], capture_output=True, text=True).stdout


def python_shape(source):
    tree = ast.parse(source)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (isinstance(body, list) and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str)):
            node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree)


def c_shape(source, css=False):
    def keep(match):
        if match.group(1):
            return match.group(1)
        if css and match.group(3):       # "//" is not a comment in CSS
            return match.group(3)
        return " "
    return re.sub(r"\s+", " ", TOKEN.sub(keep, source)).strip()


SHAPES = {".py": python_shape, ".js": c_shape, ".css": lambda s: c_shape(s, css=True)}


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
    paths = subprocess.run(["git", "diff", "--name-only", base, "--", "klein"],
                           capture_output=True, text=True).stdout.split()
    changed = 0
    for path in paths:
        shape = SHAPES.get(Path(path).suffix)
        if not Path(path).exists():
            print("DELETED", path)
            changed += 1
        elif shape is None:
            print("unchecked", path)
        elif shape(at(base, path)) != shape(Path(path).read_text()):
            print("CODE CHANGED", path)
            changed += 1
    print(f"{len(paths)} files checked, {changed} with code changes")
    sys.exit(1 if changed else 0)


if __name__ == "__main__":
    main()

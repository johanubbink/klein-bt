"""PostToolUse hook: after Claude edits a file of klein's, rerun
scripts/docs.py so the generated doc sections follow their sources (module
headers, docstrings, KEYS, tokens, CLI flags). What it rewrote, and any doc
reference that no longer resolves, goes back to Claude as context; a missing
venv or a file outside the sources is a silent no-op."""
import json
import os
import subprocess
import sys
from pathlib import Path

SOURCES = ("klein/", "tests/harness/", "scripts/", "docs/", "CLAUDE.md")


def find_python(root):
    for venv in (root / ".venv", root.parent / ".venv"):
        candidate = venv / "bin" / "python"
        if candidate.exists():
            return str(candidate)
    return None


def main():
    event = json.load(sys.stdin)
    path = (event.get("tool_input") or {}).get("file_path", "")
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".").resolve()
    try:
        rel = Path(path).resolve().relative_to(root).as_posix()
    except ValueError:
        return 0
    python = find_python(root)
    if not python or not rel.startswith(SOURCES):
        return 0
    result = subprocess.run([python, "scripts/docs.py"], cwd=root,
                            capture_output=True, text=True, timeout=25)
    report = (result.stdout + result.stderr).strip()
    if report:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": "scripts/docs.py (re-read a file it regenerated "
                                 f"before editing it):\n{report}"}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())

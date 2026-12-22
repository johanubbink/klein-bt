"""Write ``klein/static/d3.klein.min.js``: the D3 modules the dashboard uses,
at the versions pinned below, from the npm registry. Run it by hand to
update D3, then run the UI tier.

    .venv/bin/python scripts/vendor_d3.py

Each module's UMD build adds itself to the global ``d3``, so they are
concatenated in dependency order. A module the dashboard starts to use
(``grep -o 'd3\\.[a-zA-Z]*' klein/static/*.js``) goes in ``MODULES``, with its
dependencies before it.
"""
import io
import tarfile
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "klein" / "static" / "d3.klein.min.js"
MODULES = [                         # (name, exact version), each after what it imports
    ("d3-dispatch", "3.0.2"),
    ("d3-selection", "3.0.1"),
    ("d3-color", "3.1.1"),
    ("d3-interpolate", "3.0.2"),
    ("d3-ease", "3.0.2"),
    ("d3-timer", "3.0.2"),
    ("d3-transition", "3.0.2"),     # selection.transition(), for the tree's moves
    ("d3-drag", "3.0.1"),
    ("d3-zoom", "3.0.1"),
    ("d3-hierarchy", "3.1.3"),
]


def package_files(name, version, *paths):
    """The files at ``paths`` in the npm package ``name@version``."""
    url = f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz"
    with urllib.request.urlopen(url, timeout=30) as response:
        data = response.read()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as package:
        return [package.extractfile(f"package/{path}").read().decode() for path in paths]


def main():
    scripts, licences = [], {}
    for name, version in MODULES:
        script, licence = package_files(name, version, f"dist/{name}.min.js", "LICENSE")
        scripts.append(script.strip())
        licences.setdefault(licence.strip(), []).append(name)
    header = ["// The D3 modules klein uses (scripts/vendor_d3.py writes this file):",
              "// " + ", ".join(f"{name} {version}" for name, version in MODULES) + "."]
    for licence, names in licences.items():    # each asks for its notice in every copy
        header += ["//", f"// {', '.join(names)}:"]
        header += [f"// {line}".rstrip() for line in licence.splitlines()]
    OUT.write_text("\n".join(header + scripts) + "\n")
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

"""Debian packages of klein that need no Python on the machine: one per
architecture, each with its own interpreter under /opt/klein-bt.

    python scripts/build_deb.py                 # build/deb/klein-bt_<version>_{amd64,arm64}.deb
    python scripts/build_deb.py --arch arm64    # just one

The interpreter is a python-build-standalone CPython (pinned below, its
archive checked against the pinned SHA-256); klein's wheel and its
dependencies' manylinux wheels go into its site-packages. Both architectures
build on any Linux machine: pip fetches the target's wheels, nothing of the
target's runs. `/usr/bin/klein-bt` and `/usr/bin/klein-bt-mock` start the
bundled interpreter isolated (`-I`), so a ROS `PYTHONPATH` can't reach it.
The package's postinst byte-compiles it with the bundled interpreter, on the
target; its prerm removes the bytecode again. Needs Python 3.11+ (tomllib),
pip and dpkg-deb.
"""
import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PBS_RELEASE = "20261201"
PYTHON = "3.13.18"
ARCHES = {
    # Debian arch: (python-build-standalone triple, manylinux arch, archive SHA-256)
    "amd64": ("x86_64-unknown-linux-gnu", "x86_64",
              "6b9a3ca15bd1a14613d89ad374d7bd2e020e7a5ac7df2ad0159fd10d8605a182"),
    "arm64": ("aarch64-unknown-linux-gnu", "aarch64",
              "13df21530cd9a7b6eb08dc9ee3d8a20ddfc68bf4ab8b06c209d026d59a893291"),
}
# The oldest glibc whose manylinux wheels are accepted: pyzmq's wheels
# need 2.28 (Debian 10, Ubuntu 20.04), so the package says so.
GLIBC = "2.28"
PREFIX = "/opt/klein-bt"
LAUNCHERS = {"klein-bt": "klein.cli:main_cli", "klein-bt-mock": "klein.mock_robot:main"}
# Parts of the interpreter klein never uses: Tk, IDLE, pip, headers, build config.
PRUNE = ["include", "share", "lib/pkgconfig", "lib/tcl*", "lib/tk*", "lib/itcl*",
         "lib/thread*", "lib/libtcl*", "lib/libtk*", "bin/idle*", "bin/pip*",
         "bin/pydoc*", "bin/2to3*", "bin/*-config", "lib/python3.*/idlelib",
         "lib/python3.*/tkinter", "lib/python3.*/turtledemo", "lib/python3.*/ensurepip",
         "lib/python3.*/pydoc_data", "lib/python3.*/config-3.*",
         "lib/python3.*/lib-dynload/_tkinter*", "lib/python3.*/site-packages/pip*"]
# Maintainer scripts: bytecode compiled on install (by the target's own
# interpreter, so any build machine will do) and removed before removal.
POSTINST = f"""#!/bin/sh
set -e
if [ "$1" = configure ]; then
    {PREFIX}/bin/python3 -I -m compileall -q -j0 {PREFIX}/lib >/dev/null || true
fi
"""
PRERM = f"""#!/bin/sh
set -e
find {PREFIX} -type d -name __pycache__ -prune -exec rm -rf {{}} +
"""


def version():
    text = (ROOT / "klein" / "__init__.py").read_text()
    return re.search(r'__version__ = "(.+?)"', text).group(1)


def fetch_python(arch, cache):
    """The interpreter archive for ``arch``, downloaded once into ``cache``
    and refused unless its SHA-256 is the pinned one."""
    triple, _, sha256 = ARCHES[arch]
    name = f"cpython-{PYTHON}+{PBS_RELEASE}-{triple}-install_only_stripped.tar.gz"
    path = cache / name
    if not path.exists():
        url = (f"https://github.com/astral-sh/python-build-standalone/releases/"
               f"download/{PBS_RELEASE}/{name.replace('+', '%2B')}")
        print(f"downloading {url}")
        cache.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url) as reply, open(f"{path}.part", "wb") as out:
            shutil.copyfileobj(reply, out)
        Path(f"{path}.part").rename(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != sha256:
        path.unlink()
        sys.exit(f"{name}: SHA-256 {digest}, expected {sha256}")
    return path


def build_wheel(work):
    """klein's own wheel (pure Python), built from the checkout."""
    out = work / "wheel"
    shutil.rmtree(out, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "pip", "wheel", "--quiet", "--no-deps",
                    "--wheel-dir", out, ROOT], check=True)
    return next(out.glob("klein_bt-*.whl"))


def install_python(archive, prefix):
    """The interpreter unpacked into ``prefix``, then pruned."""
    with tarfile.open(archive) as tar:
        tar.extractall(prefix.parent, filter="tar")
    (prefix.parent / "python").rename(prefix)
    for pattern in PRUNE:
        for path in prefix.glob(pattern):
            shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()


def install_klein(wheel, prefix, arch):
    """klein and its dependencies into the bundled site-packages, as the
    target's wheels (``--platform``), whatever this machine is."""
    minor = ".".join(PYTHON.split(".")[:2])
    site = prefix / "lib" / f"python{minor}" / "site-packages"
    machine = ARCHES[arch][1]
    glibc = GLIBC.replace(".", "_")
    platforms = [f"manylinux_{glibc}_{machine}", f"manylinux2014_{machine}",
                 f"manylinux_2_17_{machine}"]
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet",
                    "--disable-pip-version-check", "--target", site,
                    "--only-binary=:all:", "--implementation", "cp",
                    "--python-version", minor, "--abi", f"cp{minor.replace('.', '')}",
                    *[arg for p in platforms for arg in ("--platform", p)],
                    "--no-compile", wheel], check=True)
    for path in site.glob("*/direct_url.json"):
        path.unlink()  # the build machine's wheel path


def write_launchers(root):
    """``/usr/bin/klein-bt`` and ``klein-bt-mock``: console scripts run by
    the bundled interpreter in isolated mode (no PYTHON* variables, no user
    site-packages, no script directory on the path)."""
    bindir = root / "usr" / "bin"
    bindir.mkdir(parents=True)
    for name, target in LAUNCHERS.items():
        module, func = target.split(":")
        script = bindir / name
        script.write_text(f"#!{PREFIX}/bin/python3 -I\n"
                          f"import sys\nfrom {module} import {func}\n"
                          f"sys.exit({func}())\n")
        script.chmod(0o755)


def write_metadata(root, arch):
    """DEBIAN/ (control, from pyproject.toml, and the maintainer scripts)
    and the copyright file."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    author = project["authors"][0]
    doc = root / "usr" / "share" / "doc" / "klein-bt"
    doc.mkdir(parents=True)
    shutil.copy(ROOT / "LICENSE", doc / "copyright")
    size = sum(p.lstat().st_size for p in root.rglob("*") if not p.is_dir())
    debian = root / "DEBIAN"
    debian.mkdir()
    for name, text in (("postinst", POSTINST), ("prerm", PRERM)):
        (debian / name).write_text(text)
        (debian / name).chmod(0o755)
    (debian / "control").write_text(
        f"Package: klein-bt\n"
        f"Version: {version()}\n"
        f"Architecture: {arch}\n"
        f"Maintainer: {author['name']} <{author['email']}>\n"
        f"Installed-Size: {size // 1024}\n"
        f"Depends: libc6 (>= {GLIBC})\n"
        f"Section: devel\n"
        f"Priority: optional\n"
        f"Homepage: {project['urls']['Homepage']}\n"
        f"Description: live browser dashboard for BehaviorTree.CPP v4 trees\n"
        f" {project['description']}\n"
        f" .\n"
        f" Bundles its own Python {PYTHON} in {PREFIX}: no system Python needed.\n")


def build(arch, wheel, work, out):
    """One architecture's package, ``out/klein-bt_<version>_<arch>.deb``."""
    root = work / arch
    shutil.rmtree(root, ignore_errors=True)
    prefix = root / PREFIX.lstrip("/")
    prefix.parent.mkdir(parents=True)
    install_python(fetch_python(arch, work / "cache"), prefix)
    install_klein(wheel, prefix, arch)
    write_launchers(root)
    write_metadata(root, arch)
    deb = out / f"klein-bt_{version()}_{arch}.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", root, deb],
                   check=True)
    return deb


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--arch", action="append", choices=sorted(ARCHES),
                    help="architecture to build (repeatable; default: all)")
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "deb",
                    help="where the .deb files go (default: build/deb)")
    args = ap.parse_args()
    work = ROOT / "build" / "deb-work"
    args.out.mkdir(parents=True, exist_ok=True)
    wheel = build_wheel(work)
    for arch in args.arch or sorted(ARCHES):
        print(build(arch, wheel, work, args.out))


if __name__ == "__main__":
    main()

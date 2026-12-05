"""Copy the Python packages a plugin carries (its python_packages.json) into the plugin folder.

A plugin cannot install Python packages: one that needs a package published apart (such as cluster_refine)
carries a copy of a pinned version, made by this tool, and adds its folder to sys.path. The copy is
read-only: change the package in its own repository, publish a tag, update the pin, run this tool again.

python_packages.json, in the plugin folder:
    {"cluster_refine": {"github": "SamGG/cluster_refine", "ref": "v0.1.0", "path": "src/cluster_refine"}}
`ref` is a tag (or a commit while there is no release). `path` is the package folder in the repository.

Usage:
    python tools/vendor_python.py plugins/<id>                        # from github.com (HTTPS archive)
    python tools/vendor_python.py plugins/<id> --local ../cluster_refine   # from a local clone (git archive)
    python tools/vendor_python.py plugins/<id> --check                # is the copy the pinned version?
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

PIN_FILE = "python_packages.json"
STAMP = "VENDORED.json"


def read_pins(plugin: Path) -> dict:
    pins = json.loads((plugin / PIN_FILE).read_text(encoding="utf-8"))
    for name, pin in pins.items():
        if Path(name).name != name or not all(pin.get(k) for k in ("github", "ref", "path")):
            raise ValueError(f"{PIN_FILE}: {name} needs github, ref and path")
    return pins


def _extract(members, read, path: str, dest: Path) -> int:
    """Write the files under `path` (inside the archive, after its top folder if any) into dest."""
    prefix = PurePosixPath(path)
    count = 0
    for name in members:
        parts = PurePosixPath(name).parts
        for skip in (0, 1):           # git archive has no top folder, a GitHub zip has one
            rel = PurePosixPath(*parts[skip:]) if len(parts) > skip else None
            if rel is not None and rel != prefix and prefix in rel.parents:
                inner = rel.relative_to(prefix)
                if ".." in inner.parts or "__pycache__" in inner.parts:
                    break
                data = read(name)
                if data is None:
                    break
                target = dest / Path(*inner.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                count += 1
                break
    return count


def fetch(pin: dict, dest: Path, local: Path | None) -> str:
    """Write the package into dest; returns the commit when known."""
    if local:
        commit = subprocess.run(["git", "-C", str(local), "rev-parse", f"{pin['ref']}^{{commit}}"],
                                capture_output=True, text=True, check=True).stdout.strip()
        data = subprocess.run(["git", "-C", str(local), "archive", "--format=tar", commit, pin["path"]],
                              capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            files = {m.name: m for m in tar.getmembers() if m.isfile()}
            n = _extract(files, lambda name: tar.extractfile(files[name]).read(), pin["path"], dest)
    else:
        url = f"https://github.com/{pin['github']}/archive/{pin['ref']}.zip"
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read()
        commit = ""
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            n = _extract([i.filename for i in z.infolist() if not i.is_dir()], z.read, pin["path"], dest)
    if not n:
        raise RuntimeError(f"No file under {pin['path']} at {pin['ref']}")
    return commit


def vendor(plugin: Path, local: Path | None) -> None:
    for name, pin in read_pins(plugin).items():
        target = plugin / name
        with tempfile.TemporaryDirectory() as tmp:
            staged = Path(tmp) / name
            commit = fetch(pin, staged, local)
            (staged / STAMP).write_text(json.dumps({**pin, "commit": commit}, indent=1) + "\n", encoding="utf-8")
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(staged, target)
        print(f"{name}: {pin['ref']} {commit[:10]} -> {target}")


def check(plugin: Path) -> list[str]:
    problems = []
    for name, pin in read_pins(plugin).items():
        stamp = plugin / name / STAMP
        if not stamp.is_file():
            problems.append(f"{name}: no copy (run this tool)")
            continue
        got = json.loads(stamp.read_text(encoding="utf-8"))
        if any(got.get(k) != pin[k] for k in ("github", "ref", "path")):
            problems.append(f"{name}: the copy is {got.get('ref')}, the pin asks {pin['ref']}")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("plugin", type=Path)
    ap.add_argument("--local", type=Path, help="a local clone to take the files from")
    ap.add_argument("--check", action="store_true", help="only check that the copy is the pinned version")
    a = ap.parse_args(argv)
    if a.check:
        problems = check(a.plugin)
        for p in problems:
            print(p, file=sys.stderr)
        return 1 if problems else 0
    vendor(a.plugin, a.local)
    return 0


if __name__ == "__main__":
    sys.exit(main())

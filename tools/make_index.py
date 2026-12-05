#!/usr/bin/env python3
"""Zip every plugin and write index.json (run on each release; CI can do it later).

Usage: python tools/make_index.py --base-url https://github.com/ORG/cytoflowplugins/releases/download/TAG/
  -> dist/<id>-<version>.zip   (upload these to the GitHub release TAG)
  -> index.json                (commit to the main branch; holds "r_packages" from r_packages.json if any)
Zips are reproducible (fixed timestamps), so unchanged plugins keep the same SHA-256.
"""
import argparse
import hashlib
import json
import re
import sys
import tomllib
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vendor_python  # noqa: E402 - next to this file

ap = argparse.ArgumentParser()
ap.add_argument("--r-packages", default="r_packages.json", help="optional: GitHub sources of R packages")
ap.add_argument("--base-url", required=True)
ap.add_argument("--plugins", default="plugins")
ap.add_argument("--dist", default="dist")
ap.add_argument("--index", default="index.json")
a = ap.parse_args()


def vkey(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


# R packages published on GitHub (not on CRAN): {"cytoElements": {"github": "owner/repo", "tag": "v0.3.0",
# "version": "0.3.0"}}. The app installs the tag only when a plugin's minimum version is not met.
r_packages = {}
if Path(a.r_packages).is_file():
    r_packages = json.loads(Path(a.r_packages).read_text(encoding="utf-8"))
    for name, e in r_packages.items():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9._-]*", str(e.get("github", ""))) \
                or not re.fullmatch(r"v?\d+([.-]\d+)*", str(e.get("tag", ""))) \
                or not re.fullmatch(r"\d+([.-]\d+)*", str(e.get("version", ""))):
            raise SystemExit(f"{a.r_packages}: bad entry for {name} (need github 'owner/repo', a release "
                             "tag like v0.3.0 -- not a branch -- and the package version)")

dist = Path(a.dist)
dist.mkdir(exist_ok=True)
entries = []
for folder in sorted(p for p in Path(a.plugins).iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
    d = tomllib.loads((folder / "plugin.toml").read_text(encoding="utf-8"))
    if d.get("user") is True:
        raise SystemExit(f"{folder.name}: 'user = true' in plugin.toml marks a plugin created in the "
                         "application; remove that line before publishing it")
    req = d.get("requires", {})
    for spec in [*req.get("r", []), *req.get("bioc", [])]:        # "pkg" or "pkg>=1.2.3"
        m = re.fullmatch(r"\s*([A-Za-z][A-Za-z0-9.]*[A-Za-z0-9])\s*(?:>=\s*(\d+(?:[.-]\d+)*))?\s*", str(spec))
        if not m:
            raise SystemExit(f"{folder.name}: invalid R requirement {spec!r}")
        src = r_packages.get(m[1])
        if m[2] and src and vkey(m[2]) > vkey(src["version"]):
            raise SystemExit(f"{folder.name}: needs {m[1]} >= {m[2]} but {a.r_packages} publishes "
                             f"{src['version']} ({src['tag']}): release a newer tag first")
    # Python packages carried by the plugin: a copy of a release tag, the one pinned
    if (folder / vendor_python.PIN_FILE).is_file():
        for name, pin in vendor_python.read_pins(folder).items():
            if not re.fullmatch(r"v?\d+([.-]\d+)*", pin["ref"]):
                raise SystemExit(f"{folder.name}: {name} is pinned to {pin['ref']}: pin a release tag "
                                 "like v0.1.0 before publishing")
        problems = vendor_python.check(folder)
        if problems:
            raise SystemExit(f"{folder.name}: " + "; ".join(problems) + " (run tools/vendor_python.py)")
    zpath = dist / f"{d['id']}-{d['version']}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
                zi = zipfile.ZipInfo(f.relative_to(folder).as_posix(), (2020, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                z.writestr(zi, f.read_bytes())
    entries.append({
        "id": d["id"], "name": d["name"], "version": d["version"],
        "api_version": d["api_version"], "min_app": d.get("requires", {}).get("app", "0.0.0"),
        "url": a.base_url.rstrip("/") + "/" + zpath.name,
        "sha256": hashlib.sha256(zpath.read_bytes()).hexdigest(),
        "notes": d.get("notes", ""),
    })
    print("packed", zpath)
index = {"schema": 1, "plugins": entries}
if r_packages:
    index["r_packages"] = r_packages
Path(a.index).write_text(json.dumps(index, indent=2), encoding="utf-8")
print("wrote", a.index)

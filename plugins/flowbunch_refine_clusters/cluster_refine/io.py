"""Input folder and result files of cluster_refine. The formats are described in FORMAT.md."""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FORMAT = 1
META = "meta.json"
INTENSITIES = "intensities.f32"
MAX_CODE = 32767          # codes are int16; 0 = unassigned
STATUSES = ("applied", "cancelled")
AUTOSAVE, AUTOSAVE_CODES = "autosave.json", "autosave.i16"


class InputError(ValueError):
    """The input folder is incomplete or inconsistent."""


@dataclass
class Marker:
    name: str
    channel: str
    lo: float             # display and binning limits, transformed scale
    hi: float


@dataclass
class Clustering:
    name: str
    codes: np.ndarray     # (n_cells,) int16, 0 = unassigned
    labels: dict[int, str] = field(default_factory=dict)


@dataclass
class Embedding:
    name: str
    axes: tuple[str, str]
    xy: np.ndarray        # (2, n_cells) float32, NaN = cell not embedded


@dataclass
class Inputs:
    folder: Path | None
    markers: list[Marker]
    x: np.ndarray         # (n_markers, n_cells) float32, transformed scale
    clusterings: list[Clustering]
    embeddings: list[Embedding] = field(default_factory=list)
    title: str = ""

    @property
    def n(self) -> int:
        return self.x.shape[1]

    @property
    def names(self) -> list[str]:
        return [m.name for m in self.markers]

    @property
    def lo(self) -> np.ndarray:
        return np.array([m.lo for m in self.markers], np.float32)

    @property
    def hi(self) -> np.ndarray:
        return np.array([m.hi for m in self.markers], np.float32)

    def clustering(self, name: str) -> Clustering:
        for c in self.clusterings:
            if c.name == name:
                return c
        raise KeyError(name)


# ---- reading ------------------------------------------------------------------------------------------

def _file(folder: Path, name, what: str) -> Path:
    if not isinstance(name, str) or not name or Path(name).name != name or name in (".", ".."):
        raise InputError(f"{what}: {name!r} must be a plain file name inside the input folder")
    path = folder / name
    if not path.is_file():
        raise InputError(f"{what}: {name} is missing")
    return path


def _read(path: Path, dtype: str, count: int, what: str) -> np.ndarray:
    size = np.dtype(dtype).itemsize * count
    if path.stat().st_size != size:
        raise InputError(f"{what}: {path.name} holds {path.stat().st_size} bytes, {size} expected")
    return np.fromfile(path, dtype=dtype)


def read_inputs(folder) -> Inputs:
    """Read and check an input folder."""
    folder = Path(folder)
    try:
        meta = json.loads((folder / META).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise InputError(f"No {META} in {folder}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise InputError(f"{META} cannot be read: {e}") from None
    if not isinstance(meta, dict) or meta.get("format") != FORMAT:
        raise InputError(f"{META}: format {meta.get('format') if isinstance(meta, dict) else None!r} "
                         f"is not supported (expected {FORMAT})")
    try:
        n = int(meta["n_cells"])
        markers = [Marker(str(m["name"]), str(m.get("channel", m["name"])), float(m["min"]), float(m["max"]))
                   for m in meta["markers"]]
        clusterings_meta = list(meta["clusterings"])
        embeddings_meta = list(meta.get("embeddings", []))
    except (KeyError, TypeError, ValueError) as e:
        raise InputError(f"{META}: a field is missing or invalid ({type(e).__name__}: {e})") from None
    if n <= 0 or not markers:
        raise InputError(f"{META}: no cells or no markers")
    names = [m.name for m in markers]
    if len(set(names)) != len(names):
        raise InputError(f"{META}: marker names must be unique")
    for m in markers:
        if not (np.isfinite(m.lo) and np.isfinite(m.hi) and m.hi > m.lo):
            raise InputError(f"{META}: marker {m.name}: min must be below max")
    p = len(markers)

    x = _read(_file(folder, meta.get("intensities", INTENSITIES), "intensities"), "<f4", n * p, "intensities")
    x = x.astype(np.float32, copy=False).reshape(p, n)
    bad = [names[j] for j in range(p) if not np.isfinite(x[j]).all()]
    if bad:
        raise InputError(f"intensities: missing or infinite values for {', '.join(bad)}")

    clusterings = []
    for c in clusterings_meta:
        try:
            name, labels = str(c["name"]), {int(k): str(v) for k, v in dict(c.get("labels", {})).items()}
        except (KeyError, TypeError, ValueError) as e:
            raise InputError(f"{META}: invalid clustering entry ({e})") from None
        codes = _read(_file(folder, c.get("file"), f"clustering {name}"), "<i2", n, f"clustering {name}")
        codes = codes.astype(np.int16, copy=False)
        if codes.min() < 0:
            raise InputError(f"clustering {name}: codes must be 0 (unassigned) or positive")
        clusterings.append(Clustering(name, codes, labels))
    if not clusterings:
        raise InputError(f"{META}: at least one clustering is needed")
    if len({c.name for c in clusterings}) != len(clusterings):
        raise InputError(f"{META}: clustering names must be unique")

    embeddings = []
    for e in embeddings_meta:
        try:
            name = str(e["name"])
            axes = tuple(str(a) for a in e.get("axes", (f"{name} 1", f"{name} 2")))
        except (KeyError, TypeError) as err:
            raise InputError(f"{META}: invalid embedding entry ({err})") from None
        if len(axes) != 2:
            raise InputError(f"embedding {name}: two axes are needed")
        xy = _read(_file(folder, e.get("file"), f"embedding {name}"), "<f4", 2 * n, f"embedding {name}")
        embeddings.append(Embedding(name, axes, xy.astype(np.float32, copy=False).reshape(2, n)))

    return Inputs(folder, markers, x, clusterings, embeddings, str(meta.get("title", "")))


# ---- writing --------------------------------------------------------------------------------------------

def _atomic_json(path: Path, doc) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _atomic_array(path: Path, a: np.ndarray) -> None:
    tmp = path.with_name(path.name + ".tmp")
    a.tofile(tmp)
    os.replace(tmp, path)


def _codes(codes, n: int, what: str) -> np.ndarray:
    codes = np.asarray(codes)
    if codes.shape != (n,) or not np.issubdtype(codes.dtype, np.integer):
        raise ValueError(f"{what}: {n} integer codes expected")
    if len(codes) and (codes.min() < 0 or codes.max() > MAX_CODE):
        raise ValueError(f"{what}: codes must be between 0 and {MAX_CODE}")
    return codes.astype("<i2")


def default_limits(values: np.ndarray) -> tuple[float, float]:
    lo, hi = np.quantile(values, [0.001, 0.999]) if len(values) else (0.0, 1.0)
    pad = 0.05 * (hi - lo) if hi > lo else 0.5
    return float(lo - pad), float(hi + pad)


def write_inputs(folder, intensities, markers, clusterings, *, labels=None, embeddings=None, limits=None,
                 channels=None, title="") -> Path:
    """Write an input folder from arrays.

    intensities: (n_cells, n_markers), already transformed. markers: their names. clusterings:
    {name: codes} with codes (n_cells,) integers, 0 = unassigned. labels: {clustering: {code: label}}.
    embeddings: {name: (n_cells, 2)}, NaN for cells without coordinates. limits: {marker: (min, max)};
    by default the 0.1 % and 99.9 % quantiles, widened by 5 %. channels: {marker: channel name}.
    """
    folder = Path(folder)
    x = np.asarray(intensities)
    if x.ndim != 2 or x.shape[1] != len(markers):
        raise ValueError("intensities: one column per marker expected")
    if len(set(markers)) != len(markers):
        raise ValueError("marker names must be unique")
    if not clusterings:
        raise ValueError("at least one clustering is needed")
    n = x.shape[0]
    folder.mkdir(parents=True, exist_ok=True)
    limits, channels, labels = dict(limits or {}), dict(channels or {}), dict(labels or {})
    meta_markers = []
    with open(folder / INTENSITIES, "wb") as f:
        for j, name in enumerate(markers):
            col = np.ascontiguousarray(x[:, j], dtype="<f4")
            if not np.isfinite(col).all():
                raise ValueError(f"marker {name}: missing or infinite values")
            lo, hi = limits.get(name) or default_limits(col)
            meta_markers.append({"name": str(name), "channel": str(channels.get(name, name)),
                                 "min": float(lo), "max": float(hi)})
            col.tofile(f)
    meta_clusterings = []
    for i, (name, codes) in enumerate(clusterings.items()):
        file = f"clustering_{i + 1}.i16"
        _codes(codes, n, f"clustering {name}").tofile(folder / file)
        meta_clusterings.append({"name": str(name), "file": file,
                                 "labels": {str(k): str(v) for k, v in labels.get(name, {}).items()}})
    meta_embeddings = []
    for i, (name, xy) in enumerate((embeddings or {}).items()):
        xy = np.asarray(xy, dtype="<f4")
        if xy.shape != (n, 2):
            raise ValueError(f"embedding {name}: (n_cells, 2) expected")
        file = f"embedding_{i + 1}.f32"
        np.ascontiguousarray(xy.T).tofile(folder / file)
        meta_embeddings.append({"name": str(name), "file": file, "axes": [f"{name} 1", f"{name} 2"]})
    _atomic_json(folder / META, {"format": FORMAT, "title": str(title), "n_cells": n, "markers": meta_markers,
                                 "intensities": INTENSITIES, "clusterings": meta_clusterings,
                                 "embeddings": meta_embeddings})
    return folder


# ---- result ---------------------------------------------------------------------------------------------

def write_result(path, status: str, *, codes=None, source: str = "", labels=None, history=(),
                 settings=None) -> Path:
    """Write the result: for 'applied', the codes file first, then the JSON file (both atomically), so a
    JSON file that exists always describes complete codes."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    path = Path(path)
    doc = {"format": FORMAT, "status": status}
    if status == "applied":
        codes = _codes(codes, len(codes), "result")
        codes_file = path.with_suffix(".i16")
        _atomic_array(codes_file, codes)
        doc.update(codes_file=codes_file.name, n_cells=len(codes), source=str(source),
                   labels={str(k): str(v) for k, v in (labels or {}).items()},
                   history=[str(h) for h in history], settings=dict(settings or {}))
    _atomic_json(path, doc)
    return path


def digest(codes: np.ndarray) -> str:
    """Fingerprint of a clustering, to recognise the one an autosave started from."""
    return hashlib.sha1(np.ascontiguousarray(codes, dtype="<i2").tobytes()).hexdigest()


# ---- autosave -------------------------------------------------------------------------------------------

def write_autosave(folder, codes, *, source: str, source_digest: str, markers, labels=None, history=(),
                   next_code: int = 1) -> Path:
    """Save the working copy in a folder: codes first, then the JSON file, both atomically."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    codes = _codes(codes, len(codes), "autosave")
    _atomic_array(folder / AUTOSAVE_CODES, codes)
    _atomic_json(folder / AUTOSAVE, {
        "format": FORMAT, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "n_cells": len(codes), "codes_file": AUTOSAVE_CODES, "source": str(source),
        "source_digest": str(source_digest), "markers": [str(m) for m in markers],
        "labels": {str(k): str(v) for k, v in (labels or {}).items()}, "history": [str(h) for h in history],
        "next_code": int(next_code)})
    return folder


def read_autosave(folder) -> dict | None:
    """The autosave of a folder, with its codes; None when there is none or it cannot be read."""
    path = Path(folder) / AUTOSAVE
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("format") != FORMAT:
            return None
        n = int(doc["n_cells"])
        doc["codes"] = _read(_file(path.parent, doc["codes_file"], "autosave"), "<i2", n,
                             "autosave").astype(np.int16, copy=False)
        doc["labels"] = {int(k): str(v) for k, v in dict(doc.get("labels", {})).items()}
        doc["history"] = [str(h) for h in doc.get("history", [])]
        doc["next_code"] = int(doc.get("next_code", 1))
        return doc
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def remove_autosave(folder) -> None:
    for name in (AUTOSAVE, AUTOSAVE_CODES):
        try:
            (Path(folder) / name).unlink()
        except FileNotFoundError:
            pass


def read_result(path) -> dict:
    """The result as written, with the codes as an array in 'codes' when it was applied."""
    path = Path(path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("status") == "applied":
        doc["codes"] = _read(_file(path.parent, doc["codes_file"], "result"), "<i2", int(doc["n_cells"]),
                             "result").astype(np.int16, copy=False)
        doc["labels"] = {int(k): v for k, v in doc.get("labels", {}).items()}
    return doc

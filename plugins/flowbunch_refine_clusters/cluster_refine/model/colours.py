"""Colours of the clusters that differ along the spanning tree: two neighbours (and, less strictly, clusters two
edges apart) get colours far apart in CIELAB."""
from __future__ import annotations

import numpy as np

from .orders import neighbours


def lab(rgb: np.ndarray) -> np.ndarray:
    """(n x 3) sRGB 0-255 -> CIELAB (D65)."""
    c = np.asarray(rgb, np.float64) / 255
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)


def distinct(edges: np.ndarray, k: int, candidates: np.ndarray, fixed: dict[int, int] | None = None) -> np.ndarray:
    """A candidate (index into candidates, n x 3 RGB, n >= k) for each of the k nodes of a tree, each used once,
    so that neighbours differ most. fixed: node -> candidate already given (kept). Nodes are coloured in
    breadth-first order; each takes the free candidate farthest from the colours of its neighbours (weight 1) and of
    the nodes two edges away (weight 0.5)."""
    pts = lab(candidates[:, :3])
    nb = neighbours(edges, k)
    out = np.full(k, -1, np.int64)
    used = np.zeros(len(candidates), bool)
    for node, c in (fixed or {}).items():
        out[node] = c
        used[c] = True
    todo = [i for i in range(k) if out[i] < 0]
    if not todo:
        return out
    # breadth-first from a coloured node, or from node 0
    start = next((i for i in range(k) if out[i] >= 0), todo[0])
    order, seen, front = [start], {start}, [start]
    while front:
        nxt = [v for u in front for v in nb[u] if v not in seen]
        seen.update(nxt)
        order += nxt
        front = nxt
    order += [i for i in range(k) if i not in seen]
    for u in order:
        if out[u] >= 0:
            continue
        free = np.flatnonzero(~used)
        if not len(free):                      # more nodes than candidates: reuse
            used[:] = False
            free = np.arange(len(candidates))
        score = np.full(len(free), 1e9)
        near = {v: 1.0 for v in nb[u]}
        for v in nb[u]:
            for w in nb[v]:
                if w != u:
                    near.setdefault(w, 0.5)
        for v, weight in near.items():
            if out[v] >= 0:
                d = np.linalg.norm(pts[free] - pts[out[v]], axis=1) / weight
                score = np.minimum(score, d)
        best = int(free[np.argmax(score)]) if np.isfinite(score).any() and score.max() < 1e9 else int(free[0])
        out[u] = best
        used[best] = True
    return out

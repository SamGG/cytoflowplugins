"""Minimum spanning tree of the clusters and its layout in 2D.

The tree joins the cluster medians (on the markers in use, each divided by its IQR_marker) with the shortest
total Euclidean length (Prim). It is drawn by stress majorisation (SMACOF) on the number of edges between nodes,
so every edge has about the same length; a new layout starts from the previous positions (new nodes next to a
neighbour already placed) and is then turned and shifted onto them, so nodes stay where they were after an edit.
"""
from __future__ import annotations

import numpy as np


def mst(points: np.ndarray) -> np.ndarray:
    """Edges (k - 1, 2) of a minimum spanning tree of the points (k x d), Euclidean distances; ties: lowest
    index. Each edge is (node in the tree, node added)."""
    k = len(points)
    if k < 2:
        return np.empty((0, 2), np.int64)
    sq = (points ** 2).sum(1)
    d = np.sqrt(np.maximum(sq[:, None] + sq[None, :] - 2 * points @ points.T, 0))
    inside = np.zeros(k, bool)
    inside[0] = True
    best, parent = d[0].copy(), np.zeros(k, np.int64)
    best[0] = np.inf
    edges = np.empty((k - 1, 2), np.int64)
    for e in range(k - 1):
        j = int(np.argmin(np.where(inside, np.inf, best)))
        edges[e] = (parent[j], j)
        inside[j] = True
        closer = ~inside & (d[j] < best)
        best[closer], parent[closer] = d[j][closer], j
    return edges


def hops(edges: np.ndarray, k: int) -> np.ndarray:
    """(k x k) number of edges between every two nodes of a tree (k nodes)."""
    nb: list[list[int]] = [[] for _ in range(k)]
    for a, b in edges:
        nb[a].append(int(b))
        nb[b].append(int(a))
    out = np.full((k, k), np.inf)
    for s in range(k):
        out[s, s] = 0
        front = [s]
        while front:
            nxt = []
            for u in front:
                for v in nb[u]:
                    if out[s, v] == np.inf:
                        out[s, v] = out[s, u] + 1
                        nxt.append(v)
            front = nxt
    return out


def classical_mds(D: np.ndarray) -> np.ndarray:
    """(k x 2) coordinates whose distances best match D (Torgerson)."""
    k = len(D)
    if k == 1:
        return np.zeros((1, 2))
    J = np.eye(k) - 1.0 / k
    B = -0.5 * J @ (D ** 2) @ J
    w, v = np.linalg.eigh(B)
    order = np.argsort(w)[::-1][:2]
    xy = v[:, order] * np.sqrt(np.maximum(w[order], 0))
    if xy.shape[1] < 2:
        xy = np.hstack([xy, np.zeros((k, 2 - xy.shape[1]))])
    return xy


def distances(xy: np.ndarray) -> np.ndarray:
    sq = (xy ** 2).sum(1)
    return np.sqrt(np.maximum(sq[:, None] + sq[None, :] - 2 * xy @ xy.T, 0))


def stress(D: np.ndarray, xy: np.ndarray) -> float:
    W = np.where(D > 0, 1.0 / np.maximum(D, 1e-12) ** 2, 0)
    return float((W * (distances(xy) - D) ** 2).sum() / 2)


def smacof(D: np.ndarray, xy: np.ndarray, iters: int = 200, tol: float = 1e-4) -> np.ndarray:
    """Stress majorisation with the weights 1 / D^2 (near nodes count more), from xy."""
    k = len(D)
    if k < 3:
        return xy
    W = np.where(D > 0, 1.0 / np.maximum(D, 1e-12) ** 2, 0)
    WD = W * D
    V = -W
    V[np.diag_indices(k)] = W.sum(1)
    J = np.full((k, k), 1.0 / k)
    Vp = np.linalg.inv(V + J) - J              # pseudo-inverse of a connected graph's Laplacian
    old = None
    for _ in range(iters):
        d = distances(xy)
        new = float((W * (d - D) ** 2).sum() / 2)
        if old is not None and old - new < tol * max(old, 1e-12):
            break
        old = new
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(d > 1e-9, WD / d, 0)
        Bm = -r
        Bm[np.diag_indices(k)] = r.sum(1)
        xy = Vp @ (Bm @ xy)
    return xy


def layout(edges: np.ndarray, k: int, previous: np.ndarray | None = None) -> np.ndarray:
    """(k x 2) positions of the nodes. previous (k x 2, NaN for a node without a position) is the start; the
    nodes without one start next to a placed neighbour (or from classical MDS when none is placed)."""
    if k == 0:
        return np.empty((0, 2))
    D = hops(edges, k)
    known = None if previous is None else np.isfinite(previous).all(axis=1)
    if known is None or not known.any():
        xy = classical_mds(D)
    else:
        xy = previous.astype(np.float64).copy()
        placed = np.isfinite(xy).all(axis=1)
        rng = np.random.default_rng(0)
        while not placed.all():
            for a, b in edges:                 # new nodes next to a placed neighbour, a little aside
                for u, v in ((a, b), (b, a)):
                    if placed[u] and not placed[v]:
                        xy[v] = xy[u] + rng.normal(scale=0.3, size=2)
                        placed[v] = True
            if not placed.all() and not any(placed[a] != placed[b] for a, b in edges):
                left = ~placed                 # a part of the tree without any placed node
                xy[left] = np.nanmean(xy[placed], axis=0) + rng.normal(scale=1, size=(left.sum(), 2))
                placed[:] = True
    xy = smacof(D, xy)
    if known is not None and known.sum() >= 2:
        xy = align(xy, previous, known)
    return xy


def align(xy: np.ndarray, target: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """xy turned (rotation, maybe a mirror) and shifted to best match target on the rows (Procrustes, no
    scaling)."""
    a, b = xy[rows], target[rows]
    ca, cb = a.mean(0), b.mean(0)
    u, _, vt = np.linalg.svd((a - ca).T @ (b - cb))
    return (xy - ca) @ (u @ vt) + cb

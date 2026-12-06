"""Orders of the clusters for the heatmap rows: along the minimum spanning tree, or the leaves of a hierarchical
clustering (average linkage) of their medians."""
from __future__ import annotations

import numpy as np


def neighbours(edges: np.ndarray, k: int) -> list[list[int]]:
    nb: list[list[int]] = [[] for _ in range(k)]
    for a, b in edges:
        nb[int(a)].append(int(b))
        nb[int(b)].append(int(a))
    return nb


def _farthest(nb: list[list[int]], start: int) -> tuple[int, list[int]]:
    """The node farthest from start (in edges), and the parent of every node on the way."""
    parent = [-1] * len(nb)
    seen = [False] * len(nb)
    seen[start] = True
    front, last = [start], start
    while front:
        nxt = []
        for u in front:
            for v in nb[u]:
                if not seen[v]:
                    seen[v], parent[v] = True, u
                    nxt.append(v)
        if nxt:
            last = min(nxt)
        front = nxt
    return last, parent


def tree_order(edges: np.ndarray, k: int, points: np.ndarray | None = None) -> np.ndarray:
    """Nodes of a tree in depth-first order, from one end of its longest path; at each node the shorter branches
    come first and the branch that leads farthest comes last, so the longest path reads in one run."""
    if k == 0:
        return np.empty(0, np.int64)
    nb = neighbours(edges, k)
    a, _ = _farthest(nb, 0)
    # depth of the deepest node below each node, the tree hanging from a
    _, parent = _farthest(nb, a)
    order_bfs, front, seen = [a], [a], {a}
    while front:
        nxt = [v for u in front for v in nb[u] if v not in seen]
        seen.update(nxt)
        order_bfs += nxt
        front = nxt
    height = [0] * k
    for u in reversed(order_bfs):
        if parent[u] >= 0:
            height[parent[u]] = max(height[parent[u]], height[u] + 1)
    out, stack = [], [a]
    while stack:
        u = stack.pop()
        out.append(u)
        children = [v for v in nb[u] if v != parent[u]]
        # pushed so that the tallest branch is visited last (pushed first)
        children.sort(key=lambda v: (height[v], -v), reverse=True)
        stack += children
    return np.asarray(out, np.int64)


def hclust_order(points: np.ndarray) -> np.ndarray:
    """Leaves of an average-linkage hierarchical clustering (Euclidean distances), left to right; of two groups
    joined, the larger comes first."""
    k = len(points)
    if k < 3:
        return np.arange(k)
    sq = (points ** 2).sum(1)
    D = np.sqrt(np.maximum(sq[:, None] + sq[None, :] - 2 * points @ points.T, 0))
    np.fill_diagonal(D, np.inf)
    groups: list[list[int] | None] = [[i] for i in range(k)]
    size = np.ones(k)
    active = np.ones(k, bool)
    for _ in range(k - 1):
        flat = int(np.argmin(D))
        i, j = divmod(flat, k)
        if i > j:
            i, j = j, i
        a, b = groups[i], groups[j]
        groups[i] = (a + b) if len(a) >= len(b) else (b + a)
        groups[j] = None
        # average linkage: distance to the union, weighted by the sizes
        new = (D[i] * size[i] + D[j] * size[j]) / (size[i] + size[j])
        size[i] += size[j]
        D[i, :], D[:, i] = new, new
        D[i, i] = np.inf
        D[j, :], D[:, j] = np.inf, np.inf
        active[j] = False
    return np.asarray(groups[int(np.flatnonzero(active)[0])], np.int64)

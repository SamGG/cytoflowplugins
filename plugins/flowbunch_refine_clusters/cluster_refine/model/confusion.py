"""Confusion matrix between the clustering being edited and a reference one, ordered so that matching clusters
fall on the diagonal (Hungarian assignment, maximum number of shared cells)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def assignment(w: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Rows and columns of a matching of maximum total weight (rectangular allowed): each row is matched to at
    most one column and the reverse. Pairs of weight 0 or less are left out. Shortest augmenting paths,
    O(n^3) for n = max(rows, columns)."""
    w = np.asarray(w, np.float64)
    r, c = w.shape
    n = max(r, c)
    if not n or not (w > 0).any():
        return np.empty(0, np.int64), np.empty(0, np.int64)
    cost = np.zeros((n, n))
    cost[:r, :c] = w
    cost = cost.max() - cost                       # minimise; padding rows and columns weigh 0
    u, v = np.zeros(n + 1), np.zeros(n + 1)
    p = np.zeros(n + 1, np.int64)                  # p[j]: row (1-based) matched to column j; 0 = none
    way = np.zeros(n + 1, np.int64)
    for i in range(1, n + 1):
        p[0], j0 = i, 0
        minv = np.full(n + 1, np.inf)
        used = np.zeros(n + 1, bool)
        while True:
            used[j0] = True
            i0 = p[j0]
            free = ~used[1:]
            cur = cost[i0 - 1] - u[i0] - v[1:]
            better = free & (cur < minv[1:])
            minv[1:][better] = cur[better]
            way[1:][better] = j0
            cand = np.where(free, minv[1:], np.inf)
            j1 = int(np.argmin(cand)) + 1
            delta = cand[j1 - 1]
            u[p[used]] += delta
            v[used] -= delta
            minv[~used] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    rows, cols = p[1:] - 1, np.arange(n)
    keep = (rows < r) & (cols < c)
    rows, cols = rows[keep], cols[keep]
    keep = w[rows, cols] > 0
    order = np.argsort(rows[keep], kind="stable")
    return rows[keep][order], cols[keep][order]


@dataclass
class Confusion:
    rows: np.ndarray        # codes of the edited clustering, in display order (unassigned last)
    cols: np.ndarray        # codes of the reference clustering, in display order (unassigned last)
    counts: np.ndarray      # (len(rows), len(cols)) shared cells
    matched: int            # the first `matched` rows and columns are matched pairs, on the diagonal

    def row_percent(self) -> np.ndarray:
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.nan_to_num(100 * self.counts / self.counts.sum(axis=1, keepdims=True))

    def col_percent(self) -> np.ndarray:
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.nan_to_num(100 * self.counts / self.counts.sum(axis=0, keepdims=True))


def confusion(a: np.ndarray, b: np.ndarray) -> Confusion:
    """Cells shared by every cluster of a (rows) and of b (columns), codes with cells only. Matched pairs come
    first, in the order of the codes of a, then the clusters of a and b left unmatched, then the unassigned
    (code 0) of each."""
    a = np.asarray(a, np.int64)
    b = np.asarray(b, np.int64)
    na, nb = int(a.max(initial=0)) + 1, int(b.max(initial=0)) + 1
    full = np.bincount(a * nb + b, minlength=na * nb).reshape(na, nb)
    ra = np.flatnonzero(full[1:].sum(axis=1)) + 1
    cb = np.flatnonzero(full[:, 1:].sum(axis=0)) + 1
    i, j = assignment(full[np.ix_(ra, cb)])
    rows = np.concatenate([ra[i], np.setdiff1d(ra, ra[i]), [0] if full[0].sum() else []]).astype(np.int64)
    cols = np.concatenate([cb[j], np.setdiff1d(cb, cb[j]), [0] if full[:, 0].sum() else []]).astype(np.int64)
    return Confusion(rows, cols, full[np.ix_(rows, cols)], len(i))

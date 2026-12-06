"""First two principal components of the cells of some clusters.

The axes are fitted on a balanced sample: at most `cap` cells per cluster, the first ones in the drawing order
(a fixed random order), so rare clusters weigh as much as large ones and the sample does not change from one
fit to the next. Each marker is centred and divided by its IQR_marker. All the cells of the clusters are then
projected on the axes. A new fit keeps the direction of the previous axes (no flip between updates).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

CAP, TOTAL = 5000, 100_000        # cells per cluster, and in all, for a fit


def balanced(codes: np.ndarray, cap: int) -> np.ndarray:
    """Positions of the first `cap` items of every code in codes (in their order), sorted."""
    if not len(codes):
        return np.empty(0, np.int64)
    idx = np.argsort(codes, kind="stable")
    sc = codes[idx]
    _, start, inverse = np.unique(sc, return_index=True, return_inverse=True)
    rank = np.arange(len(sc)) - start[inverse]
    return np.sort(idx[rank < cap])


def cap_for(n_clusters: int, cap: int = CAP, total: int = TOTAL) -> int:
    return max(1, min(cap, total // max(n_clusters, 1)))


@dataclass
class Fit:
    markers: np.ndarray           # marker indices
    center: np.ndarray            # per marker
    scale: np.ndarray             # per marker (IQR_marker)
    axes: np.ndarray              # markers x 2, unit columns
    variance: np.ndarray          # fraction of the variance on each axis
    cells: int                    # size of the sample
    corr: np.ndarray | None = None   # markers x 2: correlation of each marker with each axis, on the sample

    def loadings(self, p: int) -> np.ndarray:
        """p x 2: the axes over all the markers (0 for a marker not used)."""
        full = np.zeros((p, 2))
        full[self.markers] = self.axes
        return full


def fit(x: np.ndarray, cells: np.ndarray, markers, scale: np.ndarray, previous: Fit | None = None) -> Fit | None:
    """Fit on the cells (indices into the columns of x, markers x cells). None without markers or cells."""
    markers = np.asarray(markers, np.int64)
    if not len(markers) or len(cells) < 2:
        return None
    X = np.empty((len(cells), len(markers)))
    center = np.empty(len(markers))
    sc = np.asarray(scale, np.float64)[markers]
    for k, j in enumerate(markers):
        col = x[j, cells].astype(np.float64)
        center[k] = col.mean()
        X[:, k] = (col - center[k]) / sc[k]
    cov = X.T @ X / (len(cells) - 1)
    w, v = np.linalg.eigh(cov)
    order = np.argsort(w)[::-1]
    w, v = np.maximum(w[order], 0), v[:, order]
    axes = np.zeros((len(markers), 2))
    k = min(2, len(markers))
    axes[:, :k] = v[:, :k]
    total = w.sum()
    variance = np.zeros(2)
    if total > 0:
        variance[:k] = w[:k] / total
    for a in range(k):                       # a fixed sign: the largest loading is positive
        if axes[np.argmax(np.abs(axes[:, a])), a] < 0:
            axes[:, a] *= -1
    f = Fit(markers, center, sc, axes, variance, len(cells))
    if previous is not None:
        align(f, previous, x.shape[0])
    # corr(marker j, axis a) = loading * sqrt(eigenvalue) / sd of the scaled marker
    sd = np.sqrt(np.diag(cov))
    lam = np.zeros(2)
    lam[:k] = w[:k]
    with np.errstate(invalid="ignore", divide="ignore"):
        f.corr = np.nan_to_num(f.axes * np.sqrt(lam)[None, :] / sd[:, None])
    return f


def best_axes(f: Fit) -> tuple[int, int] | None:
    """The marker most correlated (in absolute value) with axis 1, and another one most correlated with axis
    2; None with fewer than two markers."""
    if f.corr is None or len(f.markers) < 2:
        return None
    c = np.abs(f.corr)
    i = int(np.argmax(c[:, 0]))
    second = c[:, 1].copy()
    second[i] = -1
    return int(f.markers[i]), int(f.markers[int(np.argmax(second))])


def top_markers(f: Fit, per_axis: int = 2) -> list[int]:
    """Markers with the largest absolute loading on each axis (per_axis each; a marker shared by both axes
    appears once), in the order axis 1 then axis 2."""
    out: list[int] = []
    for k in range(2):
        if not np.abs(f.axes[:, k]).any():
            continue
        best = np.argsort(-np.abs(f.axes[:, k]), kind="stable")[:per_axis]
        out += [int(f.markers[i]) for i in best if int(f.markers[i]) not in out]
    return out


def align(new: Fit, old: Fit, p: int) -> None:
    """Flip the axes of new that point away from those of old."""
    a, b = new.loadings(p), old.loadings(p)
    for k in range(2):
        if a[:, k] @ b[:, k] < 0:
            new.axes[:, k] *= -1


def project(x: np.ndarray, cells: np.ndarray, f: Fit) -> tuple[np.ndarray, np.ndarray]:
    """Coordinates of the cells on the two axes (float32)."""
    if len(cells) * 8 > x.shape[1]:
        # many cells: one matrix product over all of them, cheaper than gathering the cells of each marker
        w = np.zeros((x.shape[0], 2), np.float32)
        w[f.markers] = f.axes / f.scale[:, None]
        offset = (f.center / f.scale) @ f.axes
        y = w.T @ x
        return y[0, cells] - np.float32(offset[0]), y[1, cells] - np.float32(offset[1])
    out = np.zeros((2, len(cells)), np.float32)        # few cells: one marker at a time
    for k, j in enumerate(f.markers):
        col = (x[j, cells] - np.float32(f.center[k])) / np.float32(f.scale[k])
        out[0] += col * np.float32(f.axes[k, 0])
        out[1] += col * np.float32(f.axes[k, 1])
    return out[0], out[1]

"""Violins and boxes of the parallel coordinates, read from the histograms of the binned markers.

A violin is a histogram of NB levels cut into coarser bins, smoothed, and scaled so that its widest point is 1.
The background violin of a marker is the histogram of all the cells, or the balanced one: every cluster counts
for at most `cap` cells (its histogram times cap / its size), which is the expected histogram of a sample of
`cap` cells per cluster, without the noise of a sample.
"""
from __future__ import annotations

import numpy as np

COARSE = 8           # levels per bin of a violin: 1024 levels -> 128 bins
CAP = 500            # cells per cluster in the balanced background


def coarse(h: np.ndarray, step: int = COARSE) -> np.ndarray:
    """Sum groups of `step` levels along the last axis."""
    n = h.shape[-1] // step * step
    return h[..., :n].reshape(*h.shape[:-1], -1, step).sum(-1)


def smooth(h: np.ndarray, sigma: float = 1.0) -> np.ndarray:
    """Gaussian smoothing along the last axis (in bins)."""
    if sigma <= 0:
        return h.astype(np.float64)
    r = int(np.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.pad(h.astype(np.float64), [(0, 0)] * (h.ndim - 1) + [(r, r)])
    out = np.zeros(h.shape, np.float64)
    for i, w in enumerate(k):
        out += w * pad[..., i:i + h.shape[-1]]
    return out


def shape(h: np.ndarray, step: int = COARSE, sigma: float = 1.0) -> np.ndarray:
    """Violin widths (..., bins) from histograms (..., levels): coarse, smoothed, the widest point at 1 (0 for
    an empty histogram)."""
    v = smooth(coarse(h, step), sigma)
    top = v.max(axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(top > 0, v / np.where(top > 0, top, 1), 0)


def background(H: np.ndarray, counts: np.ndarray, balanced: bool, cap: int = CAP) -> np.ndarray:
    """(markers, levels): histogram of all the cells; balanced: every code counts for at most cap cells."""
    if not balanced:
        return H.sum(axis=1).astype(np.float64)
    w = np.minimum(1.0, cap / np.maximum(counts[:H.shape[1]], 1))
    return np.einsum("pcl,c->pl", H, w)


def selection_hist(bins: np.ndarray, mask: np.ndarray, markers, nb: int) -> np.ndarray:
    """(len(markers), nb): histogram of the selected cells on each marker."""
    idx = np.flatnonzero(mask)
    out = np.empty((len(markers), nb), np.int64)
    for k, j in enumerate(markers):
        out[k] = np.bincount(bins[j, idx], minlength=nb)[:nb]
    return out


def cells_in_boxes(x: np.ndarray, boxes: dict[int, tuple[float, float]]) -> np.ndarray:
    """Cells (indices) whose value lies in every box: {marker: (low, high)}; all the cells without a box."""
    mask = None
    for j, (lo, hi) in boxes.items():
        col = x[j]
        m = (col >= lo) & (col <= hi)
        mask = m if mask is None else (mask & m)
    if mask is None:
        return np.arange(x.shape[1])
    return np.flatnonzero(mask)


def clusters_in_boxes(median: np.ndarray, present: np.ndarray, boxes: dict[int, tuple[float, float]]) -> list[int]:
    """Clusters (of present) whose median lies in every box."""
    keep = np.ones(len(present), bool)
    for j, (lo, hi) in boxes.items():
        m = median[present, j]
        keep &= (m >= lo) & (m <= hi)
    return [int(c) for c in present[keep]]

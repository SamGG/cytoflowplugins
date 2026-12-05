"""Per-cluster statistics read from histograms of binned marker values.

Each marker is cut once into NB levels between its limits. The histogram of every cluster and marker then
gives quantiles (median, spread) and later violins, and an edit only updates the cells that changed.
"""
from __future__ import annotations

import numpy as np

NB = 1024


def bin_markers(x: np.ndarray, lo: np.ndarray, hi: np.ndarray, nb: int = NB) -> np.ndarray:
    """(n_markers, n_cells) uint16 levels; values beyond the limits go to the first or last level."""
    p, n = x.shape
    bins = np.empty((p, n), np.uint16)
    for j in range(p):
        v = (x[j] - np.float32(lo[j])) * np.float32(nb / (hi[j] - lo[j]))
        np.clip(v, 0, nb - 1, out=v)
        bins[j] = v                       # truncation: floor of a value >= 0
    return bins


class Stats:
    """Histograms H[marker, code, level] of one clustering."""

    def __init__(self, bins: np.ndarray, codes: np.ndarray, lo, hi, nb: int = NB, headroom: int = 128):
        self.bins, self.nb, self.headroom = bins, nb, headroom
        self.lo, self.hi = np.asarray(lo, np.float64), np.asarray(hi, np.float64)
        self._full(codes)

    def _full(self, codes: np.ndarray) -> None:
        self.rows = int(codes.max(initial=0)) + 1 + self.headroom
        p = self.bins.shape[0]
        self.H = np.empty((p, self.rows, self.nb), np.int32)
        base = codes.astype(np.int64) * self.nb
        for j in range(p):
            self.H[j] = np.bincount(base + self.bins[j], minlength=self.rows * self.nb).reshape(self.rows, self.nb)

    def change(self, idx: np.ndarray, old: np.ndarray, codes: np.ndarray) -> None:
        """The cells idx had the codes old and now have codes[idx] (codes is already updated)."""
        new = codes[idx]
        if len(idx) > len(codes) // 4 or (len(new) and int(new.max()) >= self.rows):
            self._full(codes)             # cheaper, or more rows are needed
            return
        size = self.rows * self.nb
        o = old.astype(np.int64) * self.nb
        w = new.astype(np.int64) * self.nb
        for j in range(self.H.shape[0]):
            b = self.bins[j, idx]
            self.H[j] -= np.bincount(o + b, minlength=size).reshape(self.rows, self.nb).astype(np.int32)
            self.H[j] += np.bincount(w + b, minlength=size).reshape(self.rows, self.nb).astype(np.int32)

    def counts(self) -> np.ndarray:
        """Cells of each code (index = code)."""
        return self.H[0].sum(axis=1)

    def quantiles(self, qs) -> np.ndarray:
        """(len(qs), rows, n_markers) on the marker scale, interpolated within a level; NaN for empty codes."""
        cum = np.cumsum(self.H, axis=2, dtype=np.int32)           # markers, rows, levels
        tot = cum[:, :, -1].astype(np.float64)
        width = ((self.hi - self.lo) / self.nb)[:, None]
        out = np.empty((len(qs), self.rows, self.H.shape[0]))
        for k, q in enumerate(qs):
            target = q * tot
            i = np.minimum((cum < target[..., None]).sum(axis=2), self.nb - 1)
            prev = np.where(i > 0, np.take_along_axis(cum, np.maximum(i - 1, 0)[..., None], 2)[..., 0], 0)
            cnt = np.take_along_axis(self.H, i[..., None], 2)[..., 0]
            with np.errstate(invalid="ignore", divide="ignore"):
                frac = np.clip((target - prev) / cnt, 0, 1)
            v = self.lo[:, None] + (i + np.nan_to_num(frac)) * width
            v[tot == 0] = np.nan
            out[k] = v.T
        return out

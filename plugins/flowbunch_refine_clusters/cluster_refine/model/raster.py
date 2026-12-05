"""Cells drawn as an image, and polygon gates."""
from __future__ import annotations

import numpy as np


def raster(xs: np.ndarray, ys: np.ndarray, rect, w: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    """Map cells to the pixels of a w x h image covering rect = (x0, y0, x1, y1); row 0 is at y0.

    Returns owner, the index (in xs) of the cell drawn in each pixel, -1 where none (the last cell wins: draw
    in a random order so that overlaps are fair), and pix, the pixel of every cell that falls in the image.
    Cells with NaN coordinates are never drawn."""
    x0, y0, x1, y1 = rect
    ix = (xs - np.float32(x0)) * np.float32(w / (x1 - x0))
    iy = (ys - np.float32(y0)) * np.float32(h / (y1 - y0))
    keep = np.flatnonzero((ix >= 0) & (ix < w) & (iy >= 0) & (iy < h))
    pix = iy[keep].astype(np.int32) * w + ix[keep].astype(np.int32)
    owner = np.full(w * h, -1, np.int32)
    owner[pix] = keep
    return owner, pix


def in_polygon(xs: np.ndarray, ys: np.ndarray, poly) -> np.ndarray:
    """Indices of the cells inside the polygon (even-odd rule); the bounding box is tested first."""
    poly = np.asarray(poly, np.float64)
    if len(poly) < 3:
        return np.empty(0, np.int64)
    (xmin, ymin), (xmax, ymax) = poly.min(0), poly.max(0)
    cand = np.flatnonzero((xs >= xmin) & (xs <= xmax) & (ys >= ymin) & (ys <= ymax))
    x, y = xs[cand].astype(np.float64), ys[cand].astype(np.float64)
    inside = np.zeros(len(cand), bool)
    for (xi, yi), (xj, yj) in zip(poly, np.roll(poly, -1, 0)):
        if yi == yj:
            continue
        crosses = (yi > y) != (yj > y)
        crosses &= x < (xj - xi) * (y - yi) / (yj - yi) + xi
        inside ^= crosses
    return cand[inside]

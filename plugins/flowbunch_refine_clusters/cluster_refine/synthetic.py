"""Synthetic cells for demonstrations and tests (no real data)."""
from __future__ import annotations

import numpy as np


def make(n: int = 20_000, p: int = 12, k: int = 15, seed: int = 1) -> dict:
    """Keyword arguments of io.write_inputs: n cells, p markers, k clusters of uneven sizes, a second
    clustering (some clusters merged, some split) and a 2D embedding."""
    rng = np.random.default_rng(seed)
    w = rng.lognormal(0, 1.2, k)
    sizes = np.maximum(np.round(w / w.sum() * n).astype(int), min(20, n // k))
    sizes[np.argmax(sizes)] += n - sizes.sum()
    codes = np.repeat(np.arange(1, k + 1, dtype=np.int16), sizes)
    rng.shuffle(codes)

    positive = rng.random((k, p)) < 0.35
    centers = np.where(positive, rng.uniform(2.5, 5.5, (k, p)), rng.uniform(0, 1.0, (k, p)))
    sds = rng.uniform(0.25, 0.7, (k, p))
    x = np.empty((n, p), np.float32)
    for j in range(p):
        x[:, j] = centers[codes - 1, j] + sds[codes - 1, j] * rng.standard_normal(n, dtype=np.float32)

    other = codes.copy()
    for a in range(1, k, 9):
        other[other == a + 1] = a
    for a in range(3, k + 1, 11):
        idx = np.flatnonzero(codes == a)
        other[idx[x[idx, 0] > np.median(x[idx, 0])]] = k + a

    cxy = rng.uniform(-12, 12, (k, 2))
    spread = rng.uniform(0.3, 1.0, k)
    xy = (cxy[codes - 1] + spread[codes - 1, None] * rng.standard_normal((n, 2))).astype(np.float32)

    return {"intensities": x, "markers": [f"M{j + 1:02d}" for j in range(p)],
            "clusterings": {"reference": codes, "computed": other},
            "labels": {"reference": {c: f"pop {c}" for c in range(1, k + 1)}},
            "embeddings": {"umap": xy}, "title": f"synthetic {n} cells"}

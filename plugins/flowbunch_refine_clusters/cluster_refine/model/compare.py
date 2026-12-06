"""Spread of the clusters and comparison of the selected clusters.

Spread: the distance between two quantiles of a cluster, q25-q75 (the IQR, default), q10-q90 or q05-q95. It is raised to
at least `floor` (0.5 by default, on the transformed scale) before any use, so that a marker that is zero in most
cells cannot make the ratios explode.

IQR_marker: one reference spread per marker, the median of the (floored) spreads of the clusters of the starting
clustering. It is computed when a clustering is chosen or the spread setting changes, never from the selection.
A marker is flagged when the median of its spreads is below the floor before flooring: its IQR_marker is the
floor itself.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SPREADS = {"q25-q75": (0.25, 0.75), "q10-q90": (0.10, 0.90), "q05-q95": (0.05, 0.95)}
DEFAULT_SPREAD, DEFAULT_FLOOR = "q25-q75", 0.5


def spread(q_lo: np.ndarray, q_hi: np.ndarray, floor: float) -> np.ndarray:
    """Floored distance between two quantiles (NaN stays NaN: an empty cluster)."""
    d = q_hi - q_lo
    return np.where(np.isnan(d), np.nan, np.maximum(d, floor))


def iqr_marker(raw: np.ndarray, rows: np.ndarray, floor: float) -> tuple[np.ndarray, np.ndarray]:
    """(IQR_marker, flagged) from the raw spreads (rows = codes, columns = markers) of the clusters in rows."""
    p = raw.shape[1]
    if not len(rows):
        return np.full(p, max(floor, 1e-12)), np.zeros(p, bool)
    with np.errstate(all="ignore"):
        med_raw = np.nanmedian(raw[rows], axis=0)
        ref = np.nanmedian(np.maximum(raw[rows], floor), axis=0)      # NaN (no cell) stays out
    ref = np.where(np.isfinite(ref) & (ref > 0), ref, max(floor, 1e-12))
    return ref, ~(med_raw >= floor)


@dataclass
class Comparison:
    """The selected clusters (rows) on some markers (columns)."""
    clusters: np.ndarray          # codes, in row order
    markers: np.ndarray           # marker indices, in column order
    reference: np.ndarray         # per marker: mean of the medians of the clusters, or all cells for one cluster
    reference_name: str           # "mean of the clusters" or "all cells"
    median: np.ndarray            # clusters x markers
    diff: np.ndarray              # median - reference
    ratio: np.ndarray             # spread / IQR_marker
    scaled: np.ndarray            # (median - reference) / IQR_marker
    flagged: np.ndarray           # per marker: IQR_marker is the floor


def compare(median, spreads, ref_spread, flagged, clusters, markers, all_median) -> Comparison:
    """Compare clusters (codes; the reference is the plain mean of their medians, or all the cells when there is
    only one) on markers. median and spreads have one row per code, ref_spread and all_median one value per
    marker."""
    clusters = np.asarray(clusters, np.int64)
    markers = np.asarray(markers, np.int64)
    m = median[np.ix_(clusters, markers)]
    if len(clusters) > 1:
        ref, name = m.mean(axis=0), "mean of the clusters"
    else:
        ref, name = np.asarray(all_median, np.float64)[markers], "all cells"
    diff = m - ref
    scale = ref_spread[markers]
    return Comparison(clusters, markers, ref, name, m, diff, spreads[np.ix_(clusters, markers)] / scale,
                      diff / scale, flagged[markers])


def marker_order(scaled: np.ndarray) -> np.ndarray:
    """Columns sorted by their largest absolute difference, largest first (stable for ties)."""
    if not scaled.size:
        return np.arange(scaled.shape[1] if scaled.ndim == 2 else 0)
    return np.argsort(-np.nanmax(np.abs(scaled), axis=0), kind="stable")

"""State of a session: the clustering in use, its statistics, the selection and the markers in use.

No Qt here: views subscribe with a callback that receives what changed ("clustering", "selection",
"markers")."""
from __future__ import annotations

from typing import Callable

import numpy as np

from ..io import Inputs
from .stats import Stats, bin_markers

CLUSTERING, SELECTION, MARKERS = "clustering", "selection", "markers"


class Session:
    def __init__(self, inputs: Inputs, seed: int = 0):
        self.inputs = inputs
        self.bins = bin_markers(inputs.x, inputs.lo, inputs.hi)
        rng = np.random.default_rng(seed)
        self.order = rng.permutation(inputs.n).astype(np.int32)   # drawing order shared by the 2D views
        self.markers_on = list(range(len(inputs.markers)))
        self.clusters: set[int] = set()
        self._listeners: list[Callable[[str], None]] = []
        self.set_clustering(inputs.clusterings[0].name, notify=False)

    # ---- notifications
    def subscribe(self, fn: Callable[[str], None]) -> None:
        self._listeners.append(fn)

    def _notify(self, what: str) -> None:
        for fn in list(self._listeners):
            fn(what)

    # ---- clustering
    def set_clustering(self, name: str, notify: bool = True) -> None:
        c = self.inputs.clustering(name)
        self.clustering = c
        self.codes = c.codes.copy()                  # edits will change this copy only
        self.labels = dict(c.labels)
        self.ocodes = self.codes[self.order]
        self.stats = Stats(self.bins, self.codes, self.inputs.lo, self.inputs.hi)
        self.clusters = set()
        self._update_stats()
        if notify:
            self._notify(CLUSTERING)

    def _update_stats(self) -> None:
        self.counts = self.stats.counts()
        self.median = self.stats.quantiles([0.5])[0]          # rows = codes, columns = markers
        self.present = np.flatnonzero(self.counts[1:] > 0) + 1  # codes with cells, unassigned excluded

    def label(self, code: int) -> str:
        return self.labels.get(int(code), "")

    # ---- selection
    def select_clusters(self, clusters, add: bool = False) -> None:
        clusters = {int(c) for c in clusters}
        self.clusters = (self.clusters ^ clusters) if add else clusters
        self._notify(SELECTION)

    def clear_selection(self) -> None:
        self.clusters = set()
        self._notify(SELECTION)

    # ---- markers shared by the views
    def set_markers(self, idx) -> None:
        idx = sorted({int(i) for i in idx})
        if any(i < 0 or i >= len(self.inputs.markers) for i in idx):
            raise IndexError("marker index out of range")
        self.markers_on = idx
        self._notify(MARKERS)

    # ---- result
    def result(self) -> dict:
        """Arguments of io.write_result for an applied session."""
        return {"codes": self.codes, "source": self.clustering.name,
                "labels": {c: self.labels[c] for c in self.present if c in self.labels},
                "history": [], "settings": {"markers": [self.inputs.names[i] for i in self.markers_on]}}

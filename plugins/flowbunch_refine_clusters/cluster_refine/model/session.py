"""State of a session: the working copy of a clustering and its edits, its statistics, the selection and the
markers in use.

The clustering chosen is copied; edits (merge, new cluster, unassign) change the copy only, and each one can be
undone (the cells it changed and their previous codes are kept, for the last UNDO_LIMIT edits).

No Qt here: views subscribe with a callback that receives what changed ("clustering", "selection",
"markers", "spread", "rows"). An edit sends "clustering" then "selection"."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from ..io import MAX_CODE, Inputs, digest
from .compare import DEFAULT_FLOOR, DEFAULT_SPREAD, SPREADS, Comparison, compare, iqr_marker, spread
from .orders import hclust_order, tree_order
from .stats import Stats, bin_markers
from .tree import mst

CLUSTERING, SELECTION, MARKERS, SPREAD, ROWS = "clustering", "selection", "markers", "spread", "rows"
ROW_ORDERS = ("number", "tree", "hierarchical")              # order of the clusters in the heatmap and sizes
COMBINE = ("replace", "add", "remove", "intersect")       # how a gate changes the selection
UNDO_LIMIT = 20
LISTED = 6                                                 # clusters named in the text of an edit


@dataclass
class Edit:
    text: str
    cells: np.ndarray            # int32, the cells whose code changed
    old: np.ndarray              # their codes before the edit
    labels: dict[int, str]       # the labels before the edit


def listing(codes) -> str:
    codes = [int(c) for c in codes]
    if len(codes) > LISTED:
        return f"{len(codes)} clusters"
    return ("cluster " if len(codes) == 1 else "clusters ") + ", ".join(map(str, codes))


class Session:
    def __init__(self, inputs: Inputs, seed: int = 0, spread: str = DEFAULT_SPREAD,
                 floor: float = DEFAULT_FLOOR):
        self.inputs = inputs
        self.bins = bin_markers(inputs.x, inputs.lo, inputs.hi)
        rng = np.random.default_rng(seed)
        self.order = rng.permutation(inputs.n).astype(np.int32)   # drawing order shared by the 2D views
        self.rank = np.empty(inputs.n, np.int32)                  # position of each cell in that order
        self.rank[self.order] = np.arange(inputs.n, dtype=np.int32)
        self.marker_order = list(range(len(inputs.markers)))     # order of the markers in the views
        self.markers_on = list(self.marker_order)
        self.row_order = "tree"
        self._rows_key, self._rows = None, None
        self.clusters: set[int] = set()
        self.cell_mask: np.ndarray | None = None    # cell mode: the selected cells; None in cluster mode
        self.combine = "replace"
        self.sel_version = 0                        # changes with the selection or the codes
        self.codes_version = 0                      # changes with the codes (another clustering, an edit)
        self.gate_epoch = 0                         # changes when the gates drawn so far no longer apply
        self._last_gate = None                      # (selection it found, how, sel_version it made)
        self._listeners: list[Callable[[str], None]] = []
        self._check_spread(spread, floor)
        self.spread_name, self.floor = spread, float(floor)
        self.all_median = None
        self.set_clustering(inputs.clusterings[0].name, notify=False)

    # ---- notifications
    def subscribe(self, fn: Callable[[str], None]) -> None:
        self._listeners.append(fn)

    def _notify(self, what: str) -> None:
        for fn in list(self._listeners):
            fn(what)

    # ---- clustering
    def set_clustering(self, name: str, notify: bool = True) -> None:
        """Copy a clustering as the working copy; the edits of the previous one are dropped."""
        c = self.inputs.clustering(name)
        self.clustering = c
        self.codes = c.codes.copy()                  # edits change this copy only
        self.labels = dict(c.labels)
        self.undo_stack: list[Edit] = []
        self.history: list[str] = []                # the edits applied, in order (the undone ones removed)
        self.next_code = int(self.codes.max(initial=0)) + 1      # new clusters: never a code used before
        self._rebuild()
        self.clusters = set()                       # a cell selection does not depend on the clustering
        if self.all_median is None:                             # all the cells: the same for any clustering
            self.all_median = self.stats.overall([0.5])[0]
        self._reference()
        if notify:
            self._notify(CLUSTERING)

    def _rebuild(self) -> None:
        self.ocodes = self.codes[self.order]
        self.stats = Stats(self.bins, self.codes, self.inputs.lo, self.inputs.hi)
        self.sel_version += 1
        self.codes_version += 1
        self._update_stats()

    @property
    def edited(self) -> bool:
        return bool(self.history)

    def _update_stats(self) -> None:
        """Statistics that follow the clustering and every edit."""
        self.counts = self.stats.counts()
        q_lo, q_hi = SPREADS[self.spread_name]
        q = self.stats.quantiles([0.5, q_lo, q_hi])
        self.median = q[0]                                      # rows = codes, columns = markers
        self.q_low, self.q_high = q[1], q[2]                    # quantiles of the spread
        self.spread_raw = q[2] - q[1]
        self.spread = spread(q[1], q[2], self.floor)
        self.present = np.flatnonzero(self.counts[1:] > 0) + 1  # codes with cells, unassigned excluded

    def _reference(self) -> None:
        """IQR_marker: from the clustering copied (never from its edits), recomputed only when another one is
        copied or the spread changes."""
        raw, present = self.spread_raw, self.present
        if self.edited or not np.array_equal(self.codes, self.clustering.codes):
            st = Stats(self.bins, self.clustering.codes, self.inputs.lo, self.inputs.hi, headroom=0)
            q_lo, q_hi = SPREADS[self.spread_name]
            q = st.quantiles([q_lo, q_hi])
            raw, present = q[1] - q[0], np.flatnonzero(st.counts()[1:] > 0) + 1
        self.iqr_marker, self.flagged = iqr_marker(raw, present, self.floor)

    def label(self, code: int) -> str:
        return self.labels.get(int(code), "")

    # ---- spread setting
    @staticmethod
    def _check_spread(name: str, floor: float) -> None:
        if name not in SPREADS:
            raise ValueError(f"spread must be one of {', '.join(SPREADS)}")
        if not floor >= 0:
            raise ValueError("the floor of the spread must be 0 or more")

    def set_spread(self, name: str | None = None, floor: float | None = None) -> None:
        name = self.spread_name if name is None else name
        floor = self.floor if floor is None else float(floor)
        self._check_spread(name, floor)
        if (name, floor) == (self.spread_name, self.floor):
            return
        self.spread_name, self.floor = name, floor
        self._update_stats()
        self._reference()
        self._notify(SPREAD)

    # ---- comparison of the selected clusters
    def selected(self) -> np.ndarray:
        """Selected clusters that have cells, unassigned excluded, in code order."""
        return np.array([c for c in sorted(self.clusters)
                         if 0 < c < len(self.counts) and self.counts[c] > 0], np.int64)

    def comparison(self, markers=None) -> Comparison | None:
        rows = self.selected()
        cols = self.markers_on if markers is None else markers
        if not len(rows) or not len(cols):
            return None
        return compare(self.median, self.spread, self.iqr_marker, self.flagged, rows, cols, self.all_median)

    def cells_of(self, clusters) -> np.ndarray:
        """Cells of the clusters, in the drawing order."""
        return self.order[np.isin(self.ocodes, np.asarray(list(clusters), np.int64))]

    # ---- selection: clusters (cluster mode) or any cells (cell mode)
    @property
    def mode(self) -> str:
        return "clusters" if self.cell_mask is None else "cells"

    def select_clusters(self, clusters, add: bool = False) -> None:
        """Cluster mode. add: toggle these clusters in the current cluster selection."""
        clusters = {int(c) for c in clusters}
        if self.cell_mask is not None:
            add = False
        self.clusters = (self.clusters ^ clusters) if add else clusters
        self.cell_mask = None
        self._selection_changed(gates_end=True)

    def clear_selection(self) -> None:
        self.clusters = set()
        self.cell_mask = None
        self._selection_changed(gates_end=True)

    def set_combine(self, how: str) -> None:
        if how not in COMBINE:
            raise ValueError(f"combine must be one of {', '.join(COMBINE)}")
        self.combine = how

    def select_cells(self, cells, how: str | None = None) -> None:
        """Cell mode: combine these cells (indices) with the current selection, whatever its mode (the cells of
        the selected clusters count). how: replace, add, remove or intersect; default self.combine."""
        how = self.combine if how is None else how
        if how not in COMBINE:
            raise ValueError(f"combine must be one of {', '.join(COMBINE)}")
        cur = self.selection_mask()
        self.clusters = set()
        self.cell_mask = self._combined(cur, cells, how)
        self._selection_changed(gates_end=how == "replace")
        self._last_gate = (cur, how, self.sel_version)

    def _combined(self, cur: np.ndarray | None, cells, how: str) -> np.ndarray:
        new = np.zeros(self.inputs.n, bool)
        new[np.asarray(cells, np.int64)] = True
        if how == "replace" or cur is None:
            return new if how in ("replace", "add") else np.zeros_like(new)
        if how == "add":
            return cur | new
        if how == "remove":
            return cur & ~new
        return cur & new

    def gate_token(self) -> int | None:
        """While the selection is the one made by the last select_cells (or reselect_cells), a token that
        reselect_cells accepts; None otherwise."""
        last = self._last_gate
        return last[2] if last is not None and last[2] == self.sel_version else None

    def reselect_cells(self, token: int, cells) -> bool:
        """Redo the last gate with other cells (the gate was edited): combined as it was with the selection
        it found. False, and nothing changes, when the token is no longer valid."""
        if token is None or token != self.gate_token():
            return False
        cur, how, _ = self._last_gate
        self.clusters = set()
        self.cell_mask = self._combined(cur, cells, how)
        self._selection_changed(gates_end=False)
        self._last_gate = (cur, how, self.sel_version)
        return True

    def _selection_changed(self, gates_end: bool) -> None:
        self.sel_version += 1
        if gates_end:
            self.gate_epoch += 1
        self._notify(SELECTION)

    def selection_mask(self) -> np.ndarray | None:
        """Selected cells (bool per cell), None when nothing is selected."""
        if self.cell_mask is not None:
            return self.cell_mask
        if self.clusters:
            return np.isin(self.codes, np.asarray(sorted(self.clusters), np.int64))
        return None

    def selected_counts(self) -> np.ndarray:
        """Selected cells of every code (index = code)."""
        m = self.selection_mask()
        if m is None:
            return np.zeros(len(self.counts), np.int64)
        return np.bincount(self.codes[m], minlength=len(self.counts))[:len(self.counts)]

    # ---- markers shared by the views
    def set_markers(self, idx) -> None:
        """The markers in use, in the order of marker_order."""
        idx = {int(i) for i in idx}
        if any(i < 0 or i >= len(self.inputs.markers) for i in idx):
            raise IndexError("marker index out of range")
        self.markers_on = [j for j in self.marker_order if j in idx]
        self._notify(MARKERS)

    def set_marker_order(self, order) -> None:
        """Order of all the markers in the views (a permutation of their indices)."""
        order = [int(j) for j in order]
        if sorted(order) != list(range(len(self.inputs.markers))):
            raise ValueError("the order must hold every marker once")
        if order == self.marker_order:
            return
        self.marker_order = order
        self.set_markers(self.markers_on)

    def move_marker(self, j: int, position: int) -> None:
        """Move the marker j (in use) to this position among the markers in use (the others keep their order)."""
        on = [k for k in self.markers_on if k != j]
        order = [k for k in self.marker_order if k != j]
        if position >= len(on):
            at = order.index(on[-1]) + 1 if on else len(order)
        else:
            at = order.index(on[max(position, 0)])
        order.insert(at, j)
        self.set_marker_order(order)

    # ---- order of the clusters in the heatmap and the sizes
    def set_row_order(self, how: str) -> None:
        if how not in ROW_ORDERS:
            raise ValueError(f"row order must be one of {', '.join(ROW_ORDERS)}")
        if how != self.row_order:
            self.row_order = how
            self._rows_key = None
            self._notify(ROWS)

    def rows(self) -> np.ndarray:
        """The clusters with cells in the order chosen: by number, along the spanning tree, or by a hierarchical
        clustering (average linkage) of their medians on the markers in use, each divided by IQR_marker."""
        key = (self.row_order, self.codes_version, tuple(self.markers_on), self.spread_name, self.floor)
        if key != self._rows_key:
            codes, cols = self.present, self.markers_on
            if self.row_order == "number" or len(codes) < 3 or not cols:
                self._rows = codes
            else:
                points = self.median[codes][:, cols] / self.iqr_marker[cols]
                if self.row_order == "tree":
                    self._rows = codes[tree_order(mst(points), len(codes), points)]
                else:
                    self._rows = codes[hclust_order(points)]
            self._rows_key = key
        return self._rows

    # ---- edits of the working copy
    def can_merge(self) -> bool:
        return self.cell_mask is None and len(self.selected()) >= 2

    def can_change_cells(self) -> bool:
        m = self.selection_mask()
        return m is not None and bool(m.any())

    def merge(self) -> int:
        """Merge the selected clusters into the one with the smallest code, which keeps its colour and its label
        (or the first label of the others when it has none). Selects it."""
        if not self.can_merge():
            raise ValueError("select two clusters or more to merge them")
        clusters = [int(c) for c in self.selected()]
        target, others = clusters[0], clusters[1:]
        labels = {c: v for c, v in self.labels.items() if c not in others}
        if not labels.get(target):
            first = next((self.labels[c] for c in others if self.labels.get(c)), "")
            if first:
                labels[target] = first
        cells = np.flatnonzero(np.isin(self.codes, others))
        self._edit(f"merged {listing(clusters)} into {target}", cells, target, labels)
        self.select_clusters([target])
        return target

    def new_cluster(self) -> int:
        """Put the selected cells (or the cells of the selected clusters) into one new cluster, numbered after
        every code used so far. Selects it."""
        mask = self.selection_mask()
        if mask is None or not mask.any():
            raise ValueError("select cells or clusters first")
        if self.next_code > MAX_CODE:
            raise ValueError(f"no code left (the largest is {MAX_CODE})")
        code = self.next_code
        cells = np.flatnonzero(mask)
        source = np.flatnonzero(np.bincount(self.codes[cells]))
        self._edit(f"new cluster {code}: {len(cells):,} cells from {listing(source)}", cells, code)
        self.next_code += 1
        self.select_clusters([code])
        return code

    def unassign(self) -> int:
        """Mark the selected cells (or the cells of the selected clusters) unassigned (code 0). Clears the
        selection. Returns the number of cells changed."""
        mask = self.selection_mask()
        if mask is None or not mask.any():
            raise ValueError("select cells or clusters first")
        cells = np.flatnonzero(mask & (self.codes != 0))
        if not len(cells):                          # already unassigned: nothing to record
            self.clear_selection()
            return 0
        source = np.flatnonzero(np.bincount(self.codes[cells]))
        labels = dict(self.labels)
        gone = [c for c in source if self.counts[c] == np.count_nonzero(self.codes[cells] == c)]
        for c in gone:
            labels.pop(int(c), None)
        self._edit(f"unassigned {len(cells):,} cells of {listing(source)}", cells, 0, labels)
        self.clear_selection()
        return len(cells)

    def _edit(self, text: str, cells: np.ndarray, code: int, labels: dict | None = None) -> None:
        cells = np.asarray(cells, np.int64)
        old = self.codes[cells]
        moved = old != code
        cells, old = cells[moved].astype(np.int32), old[moved].copy()
        self.undo_stack.append(Edit(text, cells, old, dict(self.labels)))
        del self.undo_stack[:-UNDO_LIMIT]
        self.history.append(text)
        self.codes[cells] = code
        if labels is not None:
            self.labels = labels
        self._codes_changed(cells, old)

    def _codes_changed(self, cells: np.ndarray, old: np.ndarray) -> None:
        self.ocodes[self.rank[cells]] = self.codes[cells]
        self.stats.change(cells, old, self.codes)
        self.sel_version += 1
        self.codes_version += 1
        self._update_stats()
        self._notify(CLUSTERING)

    def can_undo(self) -> bool:
        return bool(self.undo_stack)

    def undo(self) -> str:
        """Undo the last edit; the selection keeps the cells (cell mode) or the clusters that still exist."""
        if not self.undo_stack:
            raise ValueError("nothing to undo")
        e = self.undo_stack.pop()
        self.history.pop()
        now = self.codes[e.cells].copy()
        self.codes[e.cells] = e.old
        self.labels = e.labels
        self._codes_changed(e.cells, now)
        self.clusters = {c for c in self.clusters if c < len(self.counts) and self.counts[c] > 0}
        self._selection_changed(gates_end=self.cell_mask is None)
        return e.text

    # ---- autosave and resume
    def autosave_args(self) -> dict:
        """Arguments of io.write_autosave."""
        return {"codes": self.codes, "source": self.clustering.name, "source_digest": digest(self.clustering.codes),
                "markers": self.inputs.names, "labels": self.labels, "history": self.history,
                "next_code": self.next_code}

    def can_resume(self, doc: dict) -> bool:
        """Does an autosave (io.read_autosave) come from these cells and one of these clusterings?"""
        try:
            c = self.inputs.clustering(doc["source"])
        except KeyError:
            return False
        return (doc.get("n_cells") == self.inputs.n and doc.get("markers") == self.inputs.names
                and doc.get("source_digest") == digest(c.codes) and len(doc.get("codes", ())) == self.inputs.n)

    def resume(self, doc: dict) -> None:
        """Continue an autosaved working copy. Its edits are in the history, but cannot be undone."""
        if not self.can_resume(doc):
            raise ValueError("this autosave does not come from these cells and clusterings")
        self.set_clustering(doc["source"], notify=False)
        self.codes = np.asarray(doc["codes"], np.int16).copy()
        self.labels = {int(k): str(v) for k, v in doc.get("labels", {}).items()}
        self.history = [str(h) for h in doc.get("history", [])]
        self.next_code = max(int(doc.get("next_code", 1)), int(self.codes.max(initial=0)) + 1)
        self._rebuild()
        self._reference()
        self._notify(CLUSTERING)

    # ---- result
    def result(self) -> dict:
        """Arguments of io.write_result for an applied session."""
        return {"codes": self.codes, "source": self.clustering.name,
                "labels": {int(c): self.labels[c] for c in self.present if c in self.labels},
                "history": list(self.history),
                "settings": {"markers": [self.inputs.names[i] for i in self.markers_on],
                             "spread": self.spread_name, "spread_floor": self.floor}}

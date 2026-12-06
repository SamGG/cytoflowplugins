"""Minimum spanning tree of the clusters: one node per cluster (area: its size), edges joining the clusters with
the closest medians on the markers in use (each divided by IQR_marker). Nodes keep their place when the tree
changes (an edit, other markers); "Lay out again" starts from scratch.

Click a node: select its cluster (Ctrl: add or remove). With a cluster selection, the other nodes are grey; in
cell mode, the nodes holding selected cells keep their colour."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from ..model.session import CLUSTERING, MARKERS, SELECTION, SPREAD, Session
from ..model.tree import layout, mst
from .common import DIM, Hub, ctrl, plot_widget

SMALL, BIG = 6, 22               # node diameters in pixels, smallest and largest cluster
MAX_LABELS = 300                 # numbers drawn on the nodes up to this many clusters
PICK = 4                         # pixels around a node that still pick it


class TreeView(QWidget):
    TIP = ("Minimum spanning tree of the cluster medians (markers in use, each divided by IQR_marker); node area: "
           "cluster size. Click a node: select the cluster (Ctrl: add or remove)")

    def __init__(self, session: Session, hub: Hub, lut: np.ndarray):
        super().__init__()
        self.s, self.lut = session, lut
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        bar = QHBoxLayout()
        self.state = QLabel()
        self.state.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.state, 1)
        self.menu = QMenu(self)
        self.show_labels = self.menu.addAction("Cluster numbers")
        self.show_labels.setCheckable(True)
        self.show_labels.setChecked(True)
        self.show_labels.toggled.connect(lambda *a: self.restyle())
        self.menu.addAction("Lay out again", self.relayout)
        button = QToolButton()
        button.setText("...")
        button.setToolTip("Options of this view")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setMenu(self.menu)
        bar.addWidget(button)
        lay.addLayout(bar)
        self.pw = plot_widget()
        self.pw.setToolTip(self.TIP)
        for name in ("left", "bottom"):
            self.pw.hideAxis(name)
        self.vb = self.pw.getViewBox()
        self.vb.setAspectLocked(True)
        self.vb.setMouseEnabled(False, False)
        lay.addWidget(self.pw)
        self.edges_item = pg.PlotCurveItem(pen=pg.mkPen((120, 120, 120), width=1.2), connect="pairs")
        self.nodes = pg.ScatterPlotItem(pxMode=True)
        self.nodes.setZValue(5)
        self.pw.addItem(self.edges_item)
        self.pw.addItem(self.nodes)
        self.labels: list[pg.TextItem] = []
        self.pos: dict[int, np.ndarray] = {}   # code -> position, kept from one layout to the next
        self.codes = np.empty(0, np.int64)
        self.xy = np.empty((0, 2))
        self.edges = np.empty((0, 2), np.int64)
        self.sizes = np.empty(0)
        self._key = None
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.refresh)
        hub.changed.connect(self.on_change)
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.refresh()

    def on_change(self, what: str) -> None:
        if what in (CLUSTERING, MARKERS, SPREAD, SELECTION):
            self.timer.start()

    # ---- the tree
    def refresh(self) -> None:
        s = self.s
        key = (s.codes_version, tuple(s.markers_on), s.spread_name, s.floor)
        if key != self._key:
            self._key = key
            self.build()
        self.restyle()

    def build(self, fresh: bool = False) -> None:
        s = self.s
        codes, markers = s.present, s.markers_on
        self.codes = codes
        if not len(codes) or not len(markers):
            self.xy, self.edges = np.empty((0, 2)), np.empty((0, 2), np.int64)
            self.state.setText("no marker in use" if not len(markers) else "no cluster")
            self._draw_structure()
            return
        points = s.median[codes][:, markers] / s.iqr_marker[markers]
        self.edges = mst(points)
        prev = None
        if not fresh and self.pos:
            prev = np.array([self.pos.get(int(c), (np.nan, np.nan)) for c in codes], np.float64)
        self.xy = layout(self.edges, len(codes), prev)
        self.pos = {int(c): self.xy[i] for i, c in enumerate(codes)}
        self.state.setText(f"{len(codes)} clusters, {len(markers)} markers")
        self._draw_structure()
        self.vb.autoRange(padding=0.08)

    def relayout(self) -> None:
        self.pos = {}
        self.build(fresh=True)
        self.restyle()

    def _draw_structure(self) -> None:
        if len(self.edges):
            seg = self.xy[self.edges.ravel()]
            self.edges_item.setData(seg[:, 0], seg[:, 1])
        else:
            self.edges_item.setData([], [])
        n = self.s.counts[self.codes].astype(np.float64) if len(self.codes) else np.empty(0)
        top = n.max() if len(n) else 1
        self.sizes = SMALL + (BIG - SMALL) * np.sqrt(n / max(top, 1))
        for t in self.labels:
            self.vb.removeItem(t)
        self.labels = []
        if len(self.codes) <= MAX_LABELS:
            for i, c in enumerate(self.codes):
                t = pg.TextItem(str(c), color=(40, 40, 40), anchor=(-0.15, 1.0))
                t.setPos(*self.xy[i])
                t.setZValue(6)
                self.vb.addItem(t)
                self.labels.append(t)

    def restyle(self) -> None:
        s = self.s
        if not len(self.codes):
            self.nodes.setData([], [])
            return
        colours = self.lut[self.codes].copy()
        pens = [pg.mkPen((60, 60, 60), width=0.8)] * len(self.codes)
        if s.mode == "cells":
            colours[s.selected_counts()[self.codes] == 0] = DIM
        elif s.clusters:
            chosen = np.isin(self.codes, list(s.clusters))
            colours[~chosen] = DIM
            pens = [pg.mkPen("k", width=2.2) if c else pens[0] for c in chosen]
        self.nodes.setData(x=self.xy[:, 0], y=self.xy[:, 1], size=self.sizes,
                           brush=[pg.mkBrush(*c) for c in colours], pen=pens, data=self.codes)
        for t in self.labels:
            t.setVisible(self.show_labels.isChecked())

    # ---- picking
    def node_at(self, scene_pos) -> int | None:
        """Cluster of the node at a point of the scene, None if there is none."""
        if not len(self.codes):
            return None
        best, which = None, None
        for i, (x, y) in enumerate(self.xy):
            p = self.vb.mapViewToScene(pg.Point(float(x), float(y)))
            d = ((p.x() - scene_pos.x()) ** 2 + (p.y() - scene_pos.y()) ** 2) ** 0.5
            if d <= self.sizes[i] / 2 + PICK and (best is None or d < best):
                best, which = d, int(self.codes[i])
        return which

    def clicked(self, ev) -> None:
        pos = ev.scenePos()
        if ev.button() != Qt.MouseButton.LeftButton or not self.vb.sceneBoundingRect().contains(pos):
            return
        c = self.node_at(pos)
        if c is not None:
            self.s.select_clusters([c], add=ctrl(ev))
        elif not ctrl(ev):
            self.s.clear_selection()

"""Number of cells of every cluster (log scale), in the order of the heatmap. In cell mode, the part of each bar
in colour is the fraction of the cluster that is selected."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ..model.session import Session
from .common import DIM, Hub, ctrl, plot_widget, tick_step


class Sizes(QWidget):
    def __init__(self, session: Session, hub: Hub, lut: np.ndarray):
        super().__init__()
        self.s, self.lut = session, lut
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.pw = plot_widget()
        self.pw.setLabel("left", "cells (log10)")
        self.pw.setLabel("bottom", "cluster")
        self.pw.setToolTip("Click a bar: select the cluster (Ctrl: add or remove). With cells selected, the "
                           "coloured part of a bar is the fraction of the cluster selected")
        self.vb = self.pw.getViewBox()
        self.vb.setMouseEnabled(False, False)
        self.bars = self.part = None
        self.fraction = None
        lay.addWidget(self.pw)
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.refresh)
        hub.changed.connect(lambda what: self.timer.start())
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.vb.sigResized.connect(lambda *a: self.ticks())
        self.refresh()

    def refresh(self) -> None:
        s = self.s
        rows = s.rows()
        for item in (self.bars, self.part):
            if item is not None:
                self.pw.removeItem(item)
        self.part = None
        x = np.arange(len(rows))
        height = np.log10(np.maximum(s.counts[rows], 1))
        colours = self.lut[rows].copy()
        if s.mode == "cells":
            # the whole bar in grey, the selected fraction of the cluster filled with its colour
            self.fraction = s.selected_counts()[rows] / np.maximum(s.counts[rows], 1)
            self.bars = pg.BarGraphItem(x=x, height=height, width=0.8, brush=pg.mkBrush(*DIM), pen=None)
            keep = self.fraction > 0
            self.part = pg.BarGraphItem(x=x[keep], height=height[keep] * self.fraction[keep], width=0.8,
                                        brushes=[pg.mkBrush(*c) for c in colours[keep]], pen=None)
        else:
            self.fraction = None
            if s.clusters:
                colours[~np.isin(rows, list(s.clusters))] = DIM
            self.bars = pg.BarGraphItem(x=x, height=height, width=0.8,
                                        brushes=[pg.mkBrush(*c) for c in colours], pen=None)
        self.pw.addItem(self.bars)
        if self.part is not None:
            self.pw.addItem(self.part)
        self.ticks()
        self.vb.setRange(xRange=(-0.6, len(rows) - 0.4), yRange=(0, np.log10(max(s.counts.max(), 10)) * 1.05),
                         padding=0)

    def ticks(self) -> None:
        rows = self.s.rows()
        step = tick_step(len(rows), self.vb.width(), 24)
        self.pw.getAxis("bottom").setTicks([[(i, str(c)) for i, c in enumerate(rows)][::step]])

    def clicked(self, ev) -> None:
        pos = ev.scenePos()
        if ev.button() != Qt.MouseButton.LeftButton or not self.vb.sceneBoundingRect().contains(pos):
            return
        i = int(round(self.vb.mapSceneToView(pos).x()))
        rows = self.s.rows()
        if 0 <= i < len(rows):
            self.s.select_clusters([rows[i]], add=ctrl(ev))

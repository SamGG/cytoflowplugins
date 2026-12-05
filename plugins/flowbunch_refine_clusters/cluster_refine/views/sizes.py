"""Number of cells of every cluster (log scale), in the order of the heatmap."""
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
        self.pw.setToolTip("Click a bar: select the cluster (Ctrl: add or remove)")
        self.vb = self.pw.getViewBox()
        self.vb.setMouseEnabled(False, False)
        self.bars = None
        lay.addWidget(self.pw)
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.refresh)
        hub.changed.connect(lambda what: self.timer.start())
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.vb.sigResized.connect(lambda *a: self.ticks())
        self.refresh()

    def refresh(self) -> None:
        s = self.s
        rows = s.present
        if self.bars is not None:
            self.pw.removeItem(self.bars)
        colours = self.lut[rows].copy()
        if s.clusters:
            colours[~np.isin(rows, list(s.clusters))] = DIM
        self.bars = pg.BarGraphItem(x=np.arange(len(rows)), height=np.log10(np.maximum(s.counts[rows], 1)),
                                    width=0.8, brushes=[pg.mkBrush(*c) for c in colours], pen=None)
        self.pw.addItem(self.bars)
        self.ticks()
        self.vb.setRange(xRange=(-0.6, len(rows) - 0.4), yRange=(0, np.log10(max(s.counts.max(), 10)) * 1.05),
                         padding=0)

    def ticks(self) -> None:
        rows = self.s.present
        step = tick_step(len(rows), self.vb.width(), 24)
        self.pw.getAxis("bottom").setTicks([[(i, str(c)) for i, c in enumerate(rows)][::step]])

    def clicked(self, ev) -> None:
        pos = ev.scenePos()
        if ev.button() != Qt.MouseButton.LeftButton or not self.vb.sceneBoundingRect().contains(pos):
            return
        i = int(round(self.vb.mapSceneToView(pos).x()))
        if 0 <= i < len(self.s.present):
            self.s.select_clusters([self.s.present[i]], add=ctrl(ev))

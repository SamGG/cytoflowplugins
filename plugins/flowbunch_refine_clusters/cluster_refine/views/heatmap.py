"""Median of every cluster (rows) on the markers in use (columns), scaled to the limits of each marker."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ..model.session import Session
from .common import Hub, ctrl, plot_widget, tick_step

ROW_PIXELS, COLUMN_PIXELS = 14, 42       # room for one label


class MedianHeatmap(QWidget):
    def __init__(self, session: Session, hub: Hub):
        super().__init__()
        self.s = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.pw = plot_widget()
        self.pw.setToolTip("Click a row: select the cluster (Ctrl: add or remove)")
        self.vb = self.pw.getViewBox()
        self.vb.invertY(True)
        self.vb.setMouseEnabled(False, False)
        self.img = pg.ImageItem(axisOrder="row-major")
        self.img.setLookupTable(pg.colormap.get("viridis").getLookupTable(nPts=256))
        self.vb.addItem(self.img)
        self.marks = pg.ScatterPlotItem(symbol="t2", size=10, brush=pg.mkBrush(220, 0, 0), pen=None)
        self.vb.addItem(self.marks)
        lay.addWidget(self.pw)
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.refresh)
        hub.changed.connect(lambda what: self.timer.start())
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.vb.sigResized.connect(lambda *a: self.ticks())
        self.refresh()

    def refresh(self) -> None:
        s, inp = self.s, self.s.inputs
        rows, cols = s.present, s.markers_on
        lo, hi = inp.lo[cols], inp.hi[cols]
        m = (s.median[rows][:, cols] - lo) / (hi - lo) if len(rows) and cols else np.zeros((1, 1))
        self.img.setImage(np.nan_to_num(m).astype(np.float32), levels=(0, 1), autoLevels=False)
        self.img.setRect(QRectF(0, 0, m.shape[1], m.shape[0]))
        sel = [i for i, c in enumerate(rows) if c in s.clusters]
        self.marks.setData([-0.6] * len(sel), [i + 0.5 for i in sel])
        self.vb.setRange(xRange=(-1.2, m.shape[1]), yRange=(0, m.shape[0]), padding=0)
        self.ticks()

    def ticks(self) -> None:
        """As many labels as the size of the plot allows."""
        s, rows, cols = self.s, self.s.present, self.s.markers_on
        step = tick_step(len(rows), self.vb.height(), ROW_PIXELS)
        self.pw.getAxis("left").setTicks([[(i + 0.5, self.row_name(c)) for i, c in enumerate(rows)][::step]])
        step = tick_step(len(cols), self.vb.width(), COLUMN_PIXELS)
        self.pw.getAxis("bottom").setTicks(
            [[(i + 0.5, s.inputs.names[j]) for i, j in enumerate(cols)][::step]])

    def row_name(self, code: int) -> str:
        label = self.s.label(code)
        return f"{code} {label[:14]}" if label else str(code)

    def select_row(self, r: int, add: bool = False) -> None:
        rows = self.s.present
        if 0 <= r < len(rows):
            self.s.select_clusters([rows[r]], add=add)

    def clicked(self, ev) -> None:
        pos = ev.scenePos()
        if ev.button() == Qt.MouseButton.LeftButton and self.vb.sceneBoundingRect().contains(pos):
            self.select_row(int(np.floor(self.vb.mapSceneToView(pos).y())), add=ctrl(ev))

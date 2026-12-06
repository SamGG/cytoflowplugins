"""Median of every cluster (rows) on the markers in use (columns), scaled to the limits of each marker.

Rows: by cluster number, along the minimum spanning tree, or by a hierarchical clustering of the medians (the
order is shared with the cluster sizes). Drag a column sideways to move its marker (in every view)."""
from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..model.session import ROW_ORDERS, Session
from .common import Hub, cluster_name, ctrl, plot_widget, small_combo, tick_step

ROW_PIXELS, COLUMN_PIXELS = 14, 42       # room for one label
ROW_TEXT = {"number": "cluster number", "tree": "spanning tree", "hierarchical": "hierarchical clustering"}


class MedianHeatmap(QWidget):
    def __init__(self, session: Session, hub: Hub):
        super().__init__()
        self.s = session
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Rows:"))
        self.order = small_combo([ROW_TEXT[k] for k in ROW_ORDERS], chars=8)
        self.order.setCurrentIndex(ROW_ORDERS.index(session.row_order))
        self.order.setToolTip("Order of the clusters, here and in the cluster sizes: by number, along the "
                              "minimum spanning tree, or by a hierarchical clustering (average linkage) of the "
                              "medians on the markers in use, each divided by IQR_marker")
        self.order.currentIndexChanged.connect(lambda i: session.set_row_order(ROW_ORDERS[i]))
        bar.addWidget(self.order, 1)
        lay.addLayout(bar)
        self.pw = plot_widget()
        self.pw.setToolTip("Click a row: select the cluster (Ctrl: add or remove). Drag a column sideways: move "
                           "the marker")
        self.vb = self.pw.getViewBox()
        self.vb.invertY(True)
        self.vb.setMouseEnabled(False, False)
        self.img = pg.ImageItem(axisOrder="row-major")
        self.img.setLookupTable(pg.colormap.get("viridis").getLookupTable(nPts=256))
        self.vb.addItem(self.img)
        self.marks = pg.ScatterPlotItem(symbol="t2", size=10, brush=pg.mkBrush(220, 0, 0), pen=None)
        self.vb.addItem(self.marks)
        self.drop_line = pg.InfiniteLine(angle=90, pen=pg.mkPen((220, 0, 0), width=3))
        self.drop_line.setVisible(False)
        self.vb.addItem(self.drop_line)
        self.moving = None                    # column being moved
        self._pan = self.vb.mouseDragEvent
        self.vb.mouseDragEvent = self._drag
        lay.addWidget(self.pw)
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self.refresh)
        hub.changed.connect(lambda what: self.timer.start())
        self.pw.scene().sigMouseClicked.connect(self.clicked)
        self.vb.sigResized.connect(lambda *a: self.ticks())
        self.refresh()

    def refresh(self) -> None:
        s, inp = self.s, self.s.inputs
        rows, cols = s.rows(), s.markers_on
        if self.order.currentIndex() != ROW_ORDERS.index(s.row_order):
            self.order.blockSignals(True)
            self.order.setCurrentIndex(ROW_ORDERS.index(s.row_order))
            self.order.blockSignals(False)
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
        s, rows, cols = self.s, self.s.rows(), self.s.markers_on
        step = tick_step(len(rows), self.vb.height(), ROW_PIXELS)
        self.pw.getAxis("left").setTicks([[(i + 0.5, self.row_name(c)) for i, c in enumerate(rows)][::step]])
        step = tick_step(len(cols), self.vb.width(), COLUMN_PIXELS)
        self.pw.getAxis("bottom").setTicks(
            [[(i + 0.5, s.inputs.names[j]) for i, j in enumerate(cols)][::step]])

    def row_name(self, code: int) -> str:
        return cluster_name(self.s, code)

    def select_row(self, r: int, add: bool = False) -> None:
        rows = self.s.rows()
        if 0 <= r < len(rows):
            self.s.select_clusters([rows[r]], add=add)

    def clicked(self, ev) -> None:
        pos = ev.scenePos()
        if ev.button() == Qt.MouseButton.LeftButton and self.vb.sceneBoundingRect().contains(pos):
            self.select_row(int(np.floor(self.vb.mapSceneToView(pos).y())), add=ctrl(ev))

    # ---- moving a column
    def move_column(self, a: int, gap: int) -> None:
        """Move the column a to the gap before the column `gap` (len(columns): after the last one)."""
        cols = self.s.markers_on
        if not 0 <= a < len(cols):
            return
        position = gap - 1 if gap > a else gap
        if position != a:
            self.s.move_marker(cols[a], position)

    def _drag(self, ev, axis=None) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            self._pan(ev, axis=axis)
            return
        ev.accept()
        n = len(self.s.markers_on)
        x = self.vb.mapSceneToView(ev.scenePos()).x()
        if ev.isStart():
            a = int(np.floor(self.vb.mapSceneToView(ev.buttonDownScenePos()).x()))
            self.moving = a if 0 <= a < n else None
        if self.moving is None:
            return
        gap = int(min(max(round(x), 0), n))
        self.drop_line.setPos(gap)
        self.drop_line.setVisible(True)
        if ev.isFinish():
            self.drop_line.setVisible(False)
            a, self.moving = self.moving, None
            self.move_column(a, gap)
